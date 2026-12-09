import asyncio
import http.client
from dataclasses import replace
from datetime import date, datetime, time, timedelta, timezone
from email.message import Message
from math import ceil
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import UUID, uuid4

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models.patient import Patient
from app.models.prediction import Prediction
from app.models.prediction_report import PredictionReport
from app.models.user import User
from app.schemas.report import (
    ReportSearchItem,
    ReportSortField,
    ReportSortOrder,
)
from app.services.audit_service import (
    AuditAction,
    AuditContext,
    record_audit_log,
)
from app.services.report_pdf import ReportData, build_report_pdf
from app.utils.disease_labels import DISEASE_INDEX
from app.utils.sql import contains_pattern

MAX_REMOTE_IMAGE_BYTES = 8 * 1024 * 1024
REMOTE_IMAGE_FETCH_TIMEOUT_SECONDS = 8
ALLOWED_REMOTE_IMAGE_CONTENT_TYPES = {"image/jpeg", "image/png"}
MAX_REPORT_SEARCH_OFFSET = 100_000


class PredictionNotFoundError(Exception):
    """Raised when a report is requested for a missing prediction."""


class ReportNotFoundError(Exception):
    """Raised when a stored report does not exist."""


class InvalidReportSearchQueryError(ValueError):
    """Raised when report search filters or pagination are invalid."""


class _NoRedirectHandler(HTTPRedirectHandler):
    def redirect_request(
        self,
        _req: Request,
        _fp: http.client.HTTPResponse,
        _code: int,
        _msg: str,
        _headers: Message,
        _newurl: str,
    ) -> None:
        return None


def _allowed_hosts(hosts_config: str) -> set[str]:
    return {
        host.strip().rstrip(".").lower()
        for host in hosts_config.split(",")
        if host.strip()
    }


def _fetch_remote_image(url: str, hosts_config: str) -> bytes | None:
    allowed_hosts = _allowed_hosts(hosts_config)
    if not allowed_hosts:
        return None

    try:
        parsed_url = urlsplit(url)
        hostname = parsed_url.hostname
        port = parsed_url.port
        if (
            parsed_url.scheme.lower() != "https"
            or hostname is None
            or parsed_url.username is not None
            or parsed_url.password is not None
            or port not in (None, 443)
        ):
            return None
        normalized_host = hostname.rstrip(".").encode("idna").decode("ascii").lower()
    except (UnicodeError, ValueError):
        return None

    if normalized_host not in allowed_hosts:
        return None

    try:
        request = Request(
            url,
            headers={"Accept": "image/jpeg, image/png"},
            method="GET",
        )
        opener = build_opener(_NoRedirectHandler())
        with opener.open(request, timeout=REMOTE_IMAGE_FETCH_TIMEOUT_SECONDS) as response:
            if response.status != 200:
                return None
            content_type = response.headers.get("Content-Type", "").split(";", 1)[0]
            if content_type.strip().lower() not in ALLOWED_REMOTE_IMAGE_CONTENT_TYPES:
                return None

            content_length = response.headers.get("Content-Length")
            if content_length is not None and int(content_length) > MAX_REMOTE_IMAGE_BYTES:
                return None

            image_data = response.read(MAX_REMOTE_IMAGE_BYTES + 1)
            if len(image_data) > MAX_REMOTE_IMAGE_BYTES:
                return None
            return image_data or None
    except (
        HTTPError,
        URLError,
        http.client.HTTPException,
        TimeoutError,
        OSError,
        ValueError,
    ):
        return None


async def create_prediction_report(
    db: AsyncSession,
    doctor_id: UUID,
    prediction_id: UUID,
    *,
    audit_context: AuditContext | None = None,
) -> PredictionReport:
    result = await db.execute(
        select(
            Prediction,
            Patient,
            User.full_name.label("doctor_name"),
            User.email.label("doctor_email"),
        )
        .join(Patient, Prediction.patient_id == Patient.id)
        .join(User, Patient.doctor_id == User.id)
        .where(
            Prediction.prediction_id == prediction_id,
            Patient.doctor_id == doctor_id,
        )
    )
    report_row = result.one_or_none()
    if report_row is None:
        raise PredictionNotFoundError
    prediction, patient, doctor_name, doctor_email = report_row

    patient_details = [
        ("Patient ID", patient.patient_id),
        ("Name", patient.name),
        ("Age", str(patient.age)),
        ("Gender", patient.gender),
        ("Phone", patient.phone or ""),
        ("Email", patient.email or ""),
        ("Address", patient.address or ""),
    ]
    report_data = ReportData(
        report_id=uuid4(),
        doctor_name=doctor_name or "Not provided",
        doctor_email=doctor_email,
        patient_details=patient_details,
        prediction_id=str(prediction.prediction_id),
        predicted_disease=prediction.predicted_disease,
        prediction_source=prediction.source,
        model_version=prediction.ai_model_version,
        inference_time_ms=prediction.inference_time_ms,
        confidence=prediction.confidence,
        uncertainty=prediction.uncertainty,
        probabilities=prediction.probabilities,
        predicted_at=prediction.created_at,
        generated_at=datetime.now(timezone.utc),
        xray_image=None,
        gradcam_image=None,
        gradcam_was_provided=prediction.gradcam_path is not None,
    )
    xray_url = prediction.image_path
    gradcam_url = prediction.gradcam_path
    await db.rollback()

    allowed_hosts = get_settings().gradcam_allowed_hosts
    # Only allow-listed HTTPS sources are fetched; anything else (e.g. temporary://)
    # leaves a placeholder in the report.
    xray_image, gradcam_image = await asyncio.gather(
        asyncio.to_thread(_fetch_remote_image, xray_url, allowed_hosts),
        asyncio.to_thread(_fetch_remote_image, gradcam_url, allowed_hosts)
        if gradcam_url
        else asyncio.sleep(0, result=None),
    )
    pdf_data = await asyncio.to_thread(
        build_report_pdf,
        replace(report_data, xray_image=xray_image, gradcam_image=gradcam_image),
    )

    report_id = report_data.report_id
    report = PredictionReport(
        report_id=report_id,
        prediction_id=prediction_id,
        filename=f"prediction-report-{report_id}.pdf",
        content_type="application/pdf",
        file_size_bytes=len(pdf_data),
        pdf_data=pdf_data,
    )
    db.add(report)
    if audit_context is not None:
        await record_audit_log(
            db,
            doctor_id=doctor_id,
            action=AuditAction.REPORT_DOWNLOADED,
            resource="report",
            resource_id=report_id,
            context=audit_context,
        )
    await db.commit()
    await db.refresh(report)
    return report


async def get_prediction_report(
    db: AsyncSession,
    doctor_id: UUID,
    report_id: UUID,
    *,
    audit_context: AuditContext | None = None,
) -> PredictionReport:
    report = await db.scalar(
        select(PredictionReport)
        .join(Prediction)
        .join(Patient)
        .where(
            PredictionReport.report_id == report_id,
            Patient.doctor_id == doctor_id,
        )
    )
    if report is None:
        raise ReportNotFoundError
    if audit_context is not None:
        await record_audit_log(
            db,
            doctor_id=doctor_id,
            action=AuditAction.REPORT_DOWNLOADED,
            resource="report",
            resource_id=report.report_id,
            context=audit_context,
        )
        await db.commit()
    return report


async def search_prediction_reports(
    db: AsyncSession,
    *,
    doctor_id: UUID,
    page: int = 1,
    page_size: int = 20,
    patient_id: UUID | None = None,
    prediction_id: UUID | None = None,
    disease: str | None = None,
    search: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    sort_by: ReportSortField = "generated_at",
    sort_order: ReportSortOrder = "desc",
) -> tuple[list[ReportSearchItem], int, int]:
    if page < 1:
        raise InvalidReportSearchQueryError("page must be at least 1")
    if page_size < 1 or page_size > 100:
        raise InvalidReportSearchQueryError(
            "page_size must be between 1 and 100"
        )
    offset = (page - 1) * page_size
    if offset > MAX_REPORT_SEARCH_OFFSET:
        raise InvalidReportSearchQueryError(
            "Requested page is too deep; narrow the filters or choose a smaller page"
        )
    if date_from is not None and date_to is not None and date_from > date_to:
        raise InvalidReportSearchQueryError(
            "date_from must be on or before date_to"
        )

    sort_columns = {
        "generated_at": PredictionReport.generated_at,
        "filename": PredictionReport.filename,
        "patient_name": Patient.name,
        "predicted_disease": Prediction.predicted_disease,
    }
    if sort_by not in sort_columns:
        raise InvalidReportSearchQueryError("Unsupported report sort field")
    if sort_order not in ("asc", "desc"):
        raise InvalidReportSearchQueryError("sort_order must be 'asc' or 'desc'")

    filters = [Patient.doctor_id == doctor_id]
    if patient_id is not None:
        filters.append(Patient.id == patient_id)
    if prediction_id is not None:
        filters.append(Prediction.prediction_id == prediction_id)
    if disease is not None:
        disease_filter = disease.strip()
        if not disease_filter:
            raise InvalidReportSearchQueryError("disease filter must not be blank")
        if disease_filter not in DISEASE_INDEX:
            raise InvalidReportSearchQueryError(
                "disease filter must be one of the 15 supported labels"
            )
        filters.append(Prediction.predicted_disease == disease_filter)
    if date_from is not None:
        filters.append(
            PredictionReport.generated_at
            >= datetime.combine(date_from, time.min, tzinfo=timezone.utc)
        )
    if date_to is not None:
        if date_to == date.max:
            filters.append(
                PredictionReport.generated_at
                <= datetime.combine(date_to, time.max, tzinfo=timezone.utc)
            )
        else:
            filters.append(
                PredictionReport.generated_at
                < datetime.combine(
                    date_to + timedelta(days=1),
                    time.min,
                    tzinfo=timezone.utc,
                )
            )
    search_term = search.strip() if search is not None else ""
    if search_term:
        pattern = contains_pattern(search_term)
        filters.append(
            or_(
                PredictionReport.filename.ilike(pattern, escape="\\"),
                Patient.name.ilike(pattern, escape="\\"),
                Patient.patient_id.ilike(pattern, escape="\\"),
                Prediction.predicted_disease.ilike(pattern, escape="\\"),
            )
        )

    sort_column = sort_columns[sort_by]
    primary_order = sort_column.asc() if sort_order == "asc" else sort_column.desc()
    tie_breakers = (
        (PredictionReport.report_id.asc(),)
        if sort_order == "asc"
        else (PredictionReport.report_id.desc(),)
    )
    result = await db.execute(
        select(
            PredictionReport.report_id,
            PredictionReport.prediction_id,
            Patient.id.label("patient_id"),
            Patient.patient_id.label("patient_identifier"),
            Patient.name.label("patient_name"),
            Prediction.predicted_disease,
            Prediction.class_index,
            Prediction.confidence,
            Prediction.uncertainty,
            Prediction.source,
            Prediction.ai_model_version,
            Prediction.inference_time_ms,
            PredictionReport.filename,
            PredictionReport.content_type,
            PredictionReport.file_size_bytes,
            PredictionReport.generated_at,
            func.count().over().label("total_count"),
        )
        .join(Prediction, PredictionReport.prediction_id == Prediction.prediction_id)
        .join(Patient, Prediction.patient_id == Patient.id)
        .where(*filters)
        .order_by(primary_order, *tie_breakers)
        .offset(offset)
        .limit(page_size)
    )
    rows = result.mappings().all()
    if rows:
        items = [
            ReportSearchItem.model_validate(
                {key: value for key, value in row.items() if key != "total_count"}
            )
            for row in rows
        ]
        total_count = int(rows[0]["total_count"])
    else:
        total = await db.scalar(
            select(func.count(PredictionReport.report_id))
            .join(Prediction, PredictionReport.prediction_id == Prediction.prediction_id)
            .join(Patient, Prediction.patient_id == Patient.id)
            .where(*filters)
        )
        items = []
        total_count = int(total or 0)

    total_pages = ceil(total_count / page_size) if total_count else 0
    return items, total_count, total_pages
