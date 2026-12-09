import tempfile
import unittest
import zipfile
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from fastapi import UploadFile
from PIL import Image
from pydicom.dataset import FileDataset, FileMetaDataset
from pydicom.uid import ExplicitVRLittleEndian, SecondaryCaptureImageStorage, generate_uid
from starlette.datastructures import Headers

from app.schemas.analysis import AIAnalysisResult
from app.schemas.prediction import PredictionSource
from app.services.ai_inference_service import AIIntegrationContractError
from app.utils.disease_labels import DISEASE_LABELS
from app.services.analysis_service import (
    AnalysisInferenceError,
    InvalidUploadedImageError,
    UploadedImageTooLargeError,
    analyze_uploaded_image,
    save_upload_temporarily,
)


def _png_bytes(size: tuple[int, int] = (32, 32)) -> bytes:
    image = BytesIO()
    Image.new("RGB", size).save(image, format="PNG")
    return image.getvalue()


def _dicom_bytes(
    rows: int = 32,
    columns: int = 32,
    pixel_data: bytes | None = None,
) -> bytes:
    sop_instance_uid = generate_uid()
    file_meta = FileMetaDataset()
    file_meta.MediaStorageSOPClassUID = SecondaryCaptureImageStorage
    file_meta.MediaStorageSOPInstanceUID = sop_instance_uid
    file_meta.TransferSyntaxUID = ExplicitVRLittleEndian
    dataset = FileDataset(None, {}, file_meta=file_meta, preamble=b"\0" * 128)
    dataset.SOPClassUID = SecondaryCaptureImageStorage
    dataset.SOPInstanceUID = sop_instance_uid
    dataset.Rows = rows
    dataset.Columns = columns
    dataset.SamplesPerPixel = 1
    dataset.PhotometricInterpretation = "MONOCHROME2"
    dataset.BitsAllocated = 8
    dataset.BitsStored = 8
    dataset.HighBit = 7
    dataset.PixelRepresentation = 0
    dataset.PixelData = (
        pixel_data if pixel_data is not None else bytes(rows * columns)
    )
    output = BytesIO()
    dataset.save_as(output, enforce_file_format=True)
    return output.getvalue()


def _upload(
    contents: bytes,
    filename: str = "scan.png",
    content_type: str = "image/png",
) -> UploadFile:
    return UploadFile(
        file=BytesIO(contents),
        filename=filename,
        headers=Headers({"content-type": content_type}),
    )


class AnalysisUploadTests(unittest.IsolatedAsyncioTestCase):
    async def test_valid_png_is_saved_with_a_random_temporary_path(self) -> None:
        upload = _upload(_png_bytes(), filename="scan.png")

        temporary_path = await save_upload_temporarily(upload)
        try:
            self.assertTrue(temporary_path.is_file())
            self.assertEqual(temporary_path.parent, Path(tempfile.gettempdir()))
            self.assertTrue(temporary_path.name.startswith("lungxai-analysis-"))
        finally:
            temporary_path.unlink(missing_ok=True)

    async def test_rejects_malicious_and_double_extension_filenames(self) -> None:
        for filename in (
            "..\\..\\outside.png",
            "/tmp/outside.png",
            "scan.exe.png",
            "scan\u0000.png",
        ):
            with self.subTest(filename=filename):
                with self.assertRaises(InvalidUploadedImageError):
                    await save_upload_temporarily(
                        _upload(_png_bytes(), filename=filename)
                    )

    async def test_rejects_mime_mismatch(self) -> None:
        with self.assertRaises(InvalidUploadedImageError):
            await save_upload_temporarily(
                _upload(_png_bytes(), content_type="application/octet-stream")
            )

    async def test_rejects_corrupted_and_executable_files(self) -> None:
        with self.assertRaises(InvalidUploadedImageError):
            await save_upload_temporarily(_upload(b"\x89PNG\r\n\x1a\nbroken"))
        with self.assertRaises(InvalidUploadedImageError):
            await save_upload_temporarily(_upload(b"MZ" + bytes(128)))

    async def test_rejects_zip_and_pdf_files_with_specific_errors(self) -> None:
        zip_data = BytesIO()
        with zipfile.ZipFile(zip_data, mode="w") as archive:
            archive.writestr("payload.txt", "not an image")

        for contents, expected_error in (
            (zip_data.getvalue(), "ZIP files are not allowed"),
            (b"%PDF-1.7\nnot an image", "PDF files are not allowed"),
        ):
            with self.subTest(expected_error=expected_error):
                with self.assertRaisesRegex(
                    InvalidUploadedImageError,
                    expected_error,
                ):
                    await save_upload_temporarily(_upload(contents))

    async def test_rejects_oversized_upload(self) -> None:
        with patch("app.services.analysis_service.MAX_ANALYSIS_IMAGE_BYTES", 4):
            with self.assertRaises(UploadedImageTooLargeError):
                await save_upload_temporarily(_upload(_png_bytes()))

    async def test_rejects_unsupported_dimensions(self) -> None:
        with patch("app.services.analysis_service.MAX_ANALYSIS_IMAGE_PIXELS", 3):
            with self.assertRaises(InvalidUploadedImageError):
                await save_upload_temporarily(_upload(_png_bytes()))

    async def test_rejects_images_below_minimum_dimensions(self) -> None:
        with self.assertRaisesRegex(
            InvalidUploadedImageError,
            "at least 32x32",
        ):
            await save_upload_temporarily(_upload(_png_bytes((16, 32))))

    async def test_temporary_file_is_removed_after_validation_fails(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            with patch(
                "app.services.analysis_service.tempfile.tempdir",
                temporary_directory,
            ):
                with self.assertRaises(InvalidUploadedImageError):
                    await save_upload_temporarily(_upload(b"not an image"))

            self.assertEqual(list(Path(temporary_directory).iterdir()), [])

    async def test_validates_dicom_dimensions_and_pixel_data(self) -> None:
        upload = _upload(
            _dicom_bytes(),
            filename="scan.dcm",
            content_type="application/dicom",
        )

        temporary_path = await save_upload_temporarily(upload)
        try:
            self.assertTrue(temporary_path.is_file())
        finally:
            temporary_path.unlink(missing_ok=True)

    async def test_rejects_malformed_dicom_pixel_data(self) -> None:
        with self.assertRaises(InvalidUploadedImageError):
            await save_upload_temporarily(
                _upload(
                    _dicom_bytes(pixel_data=b"\0"),
                    filename="scan.dcm",
                    content_type="application/dicom",
                )
            )

    async def test_rejects_dicom_without_image_dimensions(self) -> None:
        with self.assertRaises(InvalidUploadedImageError):
            await save_upload_temporarily(
                _upload(
                    b"\0" * 128 + b"DICM" + b"invalid",
                    filename="scan.dcm",
                    content_type="application/dicom",
                )
            )

    async def test_temporary_file_is_removed_when_inference_fails(self) -> None:
        ai_service = SimpleNamespace(analyze=AsyncMock(side_effect=RuntimeError))
        upload = _upload(_png_bytes())

        with patch(
            "app.services.analysis_service.get_patient",
            new=AsyncMock(return_value=object()),
        ):
            with self.assertRaises(RuntimeError):
                await analyze_uploaded_image(
                    db=AsyncMock(),
                    ai_service=ai_service,
                    doctor_id=uuid4(),
                    patient_id=uuid4(),
                    image=upload,
                )

        temporary_path = Path(ai_service.analyze.await_args.args[0])
        self.assertFalse(temporary_path.exists())
        self.assertTrue(upload.file.closed)

    async def test_ai_contract_error_is_translated_at_service_boundary(self) -> None:
        ai_service = SimpleNamespace(
            analyze=AsyncMock(
                side_effect=AIIntegrationContractError("invalid inference result")
            )
        )
        upload = _upload(_png_bytes())

        with patch(
            "app.services.analysis_service.get_patient",
            new=AsyncMock(return_value=object()),
        ):
            with self.assertRaises(AnalysisInferenceError):
                await analyze_uploaded_image(
                    db=AsyncMock(),
                    ai_service=ai_service,
                    doctor_id=uuid4(),
                    patient_id=uuid4(),
                    image=upload,
                )

        temporary_path = Path(ai_service.analyze.await_args.args[0])
        self.assertFalse(temporary_path.exists())
        self.assertTrue(upload.file.closed)

    async def test_analysis_stores_ai_prediction_metadata(self) -> None:
        analysis_result = AIAnalysisResult(
            predicted_disease=DISEASE_LABELS[0],
            confidence=0.95,
            probabilities=[0.95] + [0.05 / 14] * 14,
            class_index=0,
            gradcam_path="gradcam.png",
            uncertainty=0.05,
            model_version="DenseNet121",
        )
        ai_service = SimpleNamespace(
            model_version="lungxai-test-v1",
            analyze=AsyncMock(return_value=analysis_result),
        )
        doctor_id, patient_id = uuid4(), uuid4()
        prediction_id = uuid4()
        created_at = datetime(2026, 12, 5, tzinfo=timezone.utc)
        stored_metadata: dict[str, object] = {}

        async def store_prediction(
            db: object,
            owner_id: object,
            prediction_data: object,
            **metadata: object,
        ) -> SimpleNamespace:
            stored_metadata.update(metadata)
            return SimpleNamespace(
                prediction_id=prediction_id,
                patient_id=patient_id,
                predicted_disease=DISEASE_LABELS[0],
                class_index=0,
                source=PredictionSource(metadata["source"]),
                ai_model_version=metadata["ai_model_version"],
                inference_time_ms=metadata["inference_time_ms"],
                confidence=0.95,
                uncertainty=0.05,
                gradcam_path="gradcam.png",
                gradcam_available=True,
                created_at=created_at,
            )

        with (
            patch(
                "app.services.analysis_service.get_patient",
                new=AsyncMock(return_value=object()),
            ),
            patch(
                "app.services.analysis_service.create_prediction",
                new=AsyncMock(side_effect=store_prediction),
            ),
        ):
            response = await analyze_uploaded_image(
                db=AsyncMock(),
                ai_service=ai_service,
                doctor_id=doctor_id,
                patient_id=patient_id,
                image=_upload(_png_bytes()),
            )

        self.assertEqual(stored_metadata["source"], PredictionSource.AI)
        self.assertEqual(
            stored_metadata["ai_model_version"],
            "DenseNet121",
        )
        self.assertGreaterEqual(stored_metadata["inference_time_ms"], 0)
        self.assertEqual(response.source, PredictionSource.AI)
        self.assertEqual(response.ai_model_version, "DenseNet121")
        self.assertEqual(response.model_version, "DenseNet121")
        self.assertEqual(response.created_at, created_at)
        self.assertTrue(response.gradcam_available)


if __name__ == "__main__":
    unittest.main()
