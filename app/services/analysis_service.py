import asyncio
import struct
import tempfile
import zipfile
from pathlib import Path
from time import perf_counter
from uuid import UUID, uuid4

from fastapi import UploadFile
from PIL import Image, UnidentifiedImageError
from pydicom import dcmread
from pydicom.encaps import generate_frames
from pydicom.errors import InvalidDicomError
from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.analysis import AnalysisResponse
from app.schemas.prediction import PredictionCreate, PredictionSource
from app.services.ai_contracts import AIAnalyzer
from app.services.audit_service import (
    AuditAction,
    AuditContext,
    record_audit_log,
)
from app.services.ai_inference_service import AIIntegrationContractError
from app.services.patient_service import get_patient
from app.services.prediction_service import (
    PredictionPatientNotFoundError,
    create_prediction,
)

MAX_ANALYSIS_IMAGE_BYTES = 25 * 1024 * 1024
MAX_ANALYSIS_IMAGE_PIXELS = 30_000_000
MIN_ANALYSIS_IMAGE_DIMENSION = 32
MAX_UPLOAD_FILENAME_LENGTH = 255
UPLOAD_CHUNK_BYTES = 64 * 1024
ALLOWED_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".dcm", ".dicom"}
DICOM_SUFFIXES = {".dcm", ".dicom"}
ALLOWED_IMAGE_CONTENT_TYPES = {
    ".png": {"image/png"},
    ".jpg": {"image/jpeg"},
    ".jpeg": {"image/jpeg"},
    ".dcm": {"application/dicom"},
    ".dicom": {"application/dicom"},
}
EXECUTABLE_SIGNATURES = (
    b"MZ",
    b"\x7fELF",
    b"\xfe\xed\xfa\xce",
    b"\xce\xfa\xed\xfe",
    b"\xfe\xed\xfa\xcf",
    b"\xcf\xfa\xed\xfe",
    b"\xca\xfe\xba\xbe",
    b"#!",
)


class AnalysisPatientNotFoundError(Exception):
    """Raised when analysis references a missing patient."""


class InvalidUploadedImageError(Exception):
    """Raised when an upload is not a supported, valid image."""


class UploadedImageTooLargeError(Exception):
    """Raised when an upload exceeds the supported size."""


class AnalysisInferenceError(Exception):
    """Raised when the AI service violates its result contract."""


def _validate_image_file(image_path: Path, suffix: str) -> None:
    with image_path.open("rb") as image_file:
        header = image_file.read(1024)
        image_file.seek(128)
        is_dicom = image_file.read(4) == b"DICM"

    if any(header.startswith(signature) for signature in EXECUTABLE_SIGNATURES):
        raise InvalidUploadedImageError("Executable files are not allowed")
    if b"%PDF-" in header:
        raise InvalidUploadedImageError("PDF files are not allowed")
    if zipfile.is_zipfile(image_path):
        raise InvalidUploadedImageError("ZIP files are not allowed")

    if is_dicom:
        _validate_dicom_file(image_path, suffix)
        return

    try:
        with Image.open(image_path) as image:
            image_format = image.format
            width, height = image.size
            if (
                width < MIN_ANALYSIS_IMAGE_DIMENSION
                or height < MIN_ANALYSIS_IMAGE_DIMENSION
                or width * height > MAX_ANALYSIS_IMAGE_PIXELS
            ):
                raise InvalidUploadedImageError(
                    "Image dimensions must be at least 32x32 and within the supported pixel limit"
                )
            if image_format == "PNG":
                valid_suffix = suffix == ".png"
            elif image_format == "JPEG":
                valid_suffix = suffix in {".jpg", ".jpeg"}
            else:
                valid_suffix = False
            if not valid_suffix:
                raise InvalidUploadedImageError(
                    "Image content does not match a supported filename extension"
                )
            image.verify()
        with Image.open(image_path) as image:
            image.load()
    except (
        Image.DecompressionBombError,
        OSError,
        UnidentifiedImageError,
        ValueError,
    ) as exc:
        raise InvalidUploadedImageError("Upload is not a valid PNG or JPEG image") from exc


def _validate_dicom_file(image_path: Path, suffix: str) -> None:
    if suffix not in DICOM_SUFFIXES:
        raise InvalidUploadedImageError(
            "Image content does not match a supported filename extension"
        )

    try:
        dataset = dcmread(image_path, stop_before_pixels=False)
    except (
        EOFError,
        InvalidDicomError,
        OSError,
        struct.error,
        TypeError,
        ValueError,
    ) as exc:
        raise InvalidUploadedImageError(
            "Upload is not a valid DICOM Part 10 image"
        ) from exc

    pixel_data_keyword = next(
        (
            keyword
            for keyword in ("PixelData", "FloatPixelData", "DoubleFloatPixelData")
            if keyword in dataset
        ),
        None,
    )
    if pixel_data_keyword is None:
        raise InvalidUploadedImageError("DICOM image has no pixel data")

    try:
        width = int(dataset.Columns)
        height = int(dataset.Rows)
        frames = int(dataset.get("NumberOfFrames", 1))
        samples_per_pixel = int(dataset.get("SamplesPerPixel", 1))
        default_bits = {
            "FloatPixelData": 32,
            "DoubleFloatPixelData": 64,
        }.get(pixel_data_keyword, 0)
        bits_allocated = int(dataset.get("BitsAllocated", default_bits))
        pixel_data = dataset[pixel_data_keyword].value
        is_compressed = dataset.file_meta.TransferSyntaxUID.is_compressed
    except (AttributeError, TypeError, ValueError) as exc:
        raise InvalidUploadedImageError(
            "DICOM image metadata is not supported"
        ) from exc

    if (
        width < MIN_ANALYSIS_IMAGE_DIMENSION
        or height < MIN_ANALYSIS_IMAGE_DIMENSION
        or frames <= 0
        or samples_per_pixel <= 0
        or bits_allocated <= 0
        or width * height * frames > MAX_ANALYSIS_IMAGE_PIXELS
    ):
        raise InvalidUploadedImageError(
            "Image dimensions must be at least 32x32 and within the supported pixel limit"
        )

    if is_compressed and pixel_data_keyword != "PixelData":
        raise InvalidUploadedImageError("DICOM pixel data is malformed")
    if is_compressed:
        try:
            decoded_frames = list(
                generate_frames(pixel_data, number_of_frames=frames)
            )
        except (EOFError, ValueError, struct.error) as exc:
            raise InvalidUploadedImageError("DICOM pixel data is malformed") from exc
        if len(decoded_frames) != frames or any(not frame for frame in decoded_frames):
            raise InvalidUploadedImageError("DICOM pixel data is malformed")
    else:
        expected_bytes = (
            width * height * frames * samples_per_pixel * bits_allocated + 7
        ) // 8
        if len(pixel_data) not in {
            expected_bytes,
            expected_bytes + (expected_bytes % 2),
        }:
            raise InvalidUploadedImageError("DICOM pixel data is malformed")


def _validated_upload_suffix(filename: str | None) -> str:
    if (
        not filename
        or len(filename) > MAX_UPLOAD_FILENAME_LENGTH
        or filename != filename.strip()
        or filename.startswith(".")
        or ".." in filename
        or any(separator in filename for separator in ("/", "\\"))
        or any(
            character in '<>:"|?*' or ord(character) < 32 or ord(character) == 127
            for character in filename
        )
    ):
        raise InvalidUploadedImageError("Upload filename is invalid")

    suffixes = Path(filename).suffixes
    if len(suffixes) != 1:
        raise InvalidUploadedImageError(
            "Upload filename must have exactly one image extension"
        )
    suffix = suffixes[0].casefold()
    if suffix not in ALLOWED_IMAGE_SUFFIXES:
        raise InvalidUploadedImageError("Upload must be PNG, JPEG, or DICOM")
    return suffix


async def save_upload_temporarily(image: UploadFile) -> Path:
    suffix = _validated_upload_suffix(image.filename)
    content_type = (image.content_type or "").partition(";")[0].strip().casefold()
    if content_type not in ALLOWED_IMAGE_CONTENT_TYPES[suffix]:
        raise InvalidUploadedImageError(
            "Upload content type does not match its filename extension"
        )

    temporary_file = tempfile.NamedTemporaryFile(
        mode="wb",
        prefix="lungxai-analysis-",
        suffix=suffix,
        delete=False,
    )
    temporary_path = Path(temporary_file.name)
    validated = False
    try:
        total_bytes = 0
        with temporary_file:
            while chunk := await image.read(UPLOAD_CHUNK_BYTES):
                total_bytes += len(chunk)
                if total_bytes > MAX_ANALYSIS_IMAGE_BYTES:
                    raise UploadedImageTooLargeError
                temporary_file.write(chunk)

        if total_bytes == 0:
            raise InvalidUploadedImageError("Uploaded file is empty")
        await asyncio.to_thread(_validate_image_file, temporary_path, suffix)
        validated = True
        return temporary_path
    finally:
        if not validated:
            temporary_path.unlink(missing_ok=True)


async def analyze_uploaded_image(
    db: AsyncSession,
    ai_service: AIAnalyzer,
    doctor_id: UUID,
    patient_id: UUID,
    image: UploadFile,
    *,
    audit_context: AuditContext | None = None,
) -> AnalysisResponse:
    temporary_path: Path | None = None
    try:
        patient = await get_patient(db, doctor_id, patient_id)
        if patient is None:
            raise AnalysisPatientNotFoundError

        analysis_id = uuid4()
        if audit_context is not None:
            await record_audit_log(
                db,
                doctor_id=doctor_id,
                action=AuditAction.ANALYSIS_STARTED,
                resource="analysis",
                resource_id=analysis_id,
                context=audit_context,
            )
            await db.commit()

        temporary_path = await save_upload_temporarily(image)
        inference_started = perf_counter()
        try:
            result = await ai_service.analyze(str(temporary_path))
        except AIIntegrationContractError as exc:
            raise AnalysisInferenceError from exc
        inference_time_ms = (perf_counter() - inference_started) * 1000
        prediction_data = PredictionCreate(
            patient_id=patient_id,
            predicted_disease=result.predicted_disease,
            class_index=result.class_index,
            confidence=result.confidence,
            uncertainty=result.uncertainty,
            probabilities=result.probability_map,
            gradcam_path=result.gradcam_path,
            image_path=f"temporary://{analysis_id}",
        )
        if audit_context is not None:
            await record_audit_log(
                db,
                doctor_id=doctor_id,
                action=AuditAction.ANALYSIS_COMPLETED,
                resource="analysis",
                resource_id=analysis_id,
                context=audit_context,
            )
        try:
            prediction = await create_prediction(
                db,
                doctor_id,
                prediction_data,
                audit_context=audit_context,
                source=PredictionSource.AI,
                ai_model_version=result.model_version,
                inference_time_ms=inference_time_ms,
            )
        except PredictionPatientNotFoundError as exc:
            raise AnalysisPatientNotFoundError from exc

        return AnalysisResponse(
            prediction_id=prediction.prediction_id,
            patient_id=prediction.patient_id,
            predicted_disease=prediction.predicted_disease,
            source=PredictionSource(prediction.source),
            ai_model_version=prediction.ai_model_version,
            prediction_source=PredictionSource(prediction.source),
            model_version=prediction.ai_model_version,
            inference_time_ms=prediction.inference_time_ms,
            inference_time=prediction.inference_time_ms,
            confidence=prediction.confidence,
            probabilities=result.probability_map,
            class_index=result.class_index,
            uncertainty=prediction.uncertainty,
            gradcam_path=prediction.gradcam_path or result.gradcam_path,
            gradcam_available=prediction.gradcam_available,
            created_at=prediction.created_at,
        )
    finally:
        try:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)
        finally:
            await image.close()
