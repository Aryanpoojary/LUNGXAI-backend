from datetime import date, datetime, time, timedelta, timezone
from math import ceil, isfinite
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.patient import Patient
from app.models.prediction import Prediction
from app.models.prediction_report import PredictionReport
from app.schemas.prediction import (
    PredictionCreate,
    PredictionSource,
    PredictionSortField,
    PredictionSortOrder,
)
from app.services.audit_service import (
    AuditAction,
    AuditContext,
    record_audit_log,
)
from app.utils.sql import contains_pattern
from app.utils.disease_labels import DISEASE_INDEX

MAX_PREDICTION_OFFSET = 1_000_000


class InvalidPredictionListQueryError(ValueError):
    """Raised when prediction filters or pagination parameters are invalid."""


class PredictionPatientNotFoundError(Exception):
    """Raised when a prediction references a patient that does not exist."""


class PredictionHasReportError(Exception):
    """Raised when deleting a prediction would orphan generated reports."""


async def create_prediction(
    db: AsyncSession,
    doctor_id: UUID,
    prediction_data: PredictionCreate,
    *,
    audit_context: AuditContext | None = None,
    source: PredictionSource = PredictionSource.MANUAL,
    ai_model_version: str | None = None,
    inference_time_ms: float | None = None,
) -> Prediction:
    if inference_time_ms is not None and (
        not isfinite(inference_time_ms) or inference_time_ms < 0
    ):
        raise ValueError("Inference time must be finite and non-negative")
    if source is PredictionSource.AI and (
        not ai_model_version
        or inference_time_ms is None
    ):
        raise ValueError(
            "AI predictions require a model version and non-negative inference time"
        )
    if ai_model_version is not None and len(ai_model_version) > 64:
        raise ValueError("AI model version must be at most 64 characters")

    owned_patient_id = await db.scalar(
        select(Patient.id).where(
            Patient.id == prediction_data.patient_id,
            Patient.doctor_id == doctor_id,
        )
    )
    if owned_patient_id is None:
        raise PredictionPatientNotFoundError

    prediction = Prediction(
        patient_id=owned_patient_id,
        predicted_disease=prediction_data.predicted_disease,
        class_index=DISEASE_INDEX[prediction_data.predicted_disease],
        confidence=prediction_data.confidence,
        uncertainty=prediction_data.uncertainty,
        probabilities=prediction_data.probabilities,
        gradcam_path=prediction_data.gradcam_path,
        source=source.value,
        ai_model_version=ai_model_version,
        inference_time_ms=inference_time_ms,
        gradcam_available=bool(prediction_data.gradcam_path),
        image_path=prediction_data.image_path,
    )
    db.add(prediction)
    try:
        if audit_context is not None:
            await db.flush()
            await record_audit_log(
                db,
                doctor_id=doctor_id,
                action=AuditAction.PREDICTION_CREATED,
                resource="prediction",
                resource_id=prediction.prediction_id,
                context=audit_context,
            )
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        if getattr(exc.orig, "constraint_name", None) == "fk_predictions_patient_id_patients":
            raise PredictionPatientNotFoundError from exc
        raise

    await db.refresh(prediction)
    return prediction


async def get_prediction(
    db: AsyncSession,
    doctor_id: UUID,
    prediction_id: UUID,
) -> Prediction | None:
    return await db.scalar(
        select(Prediction)
        .join(Patient)
        .where(
            Prediction.prediction_id == prediction_id,
            Patient.doctor_id == doctor_id,
        )
    )


async def list_predictions(
    db: AsyncSession,
    *,
    doctor_id: UUID,
    patient_id: UUID | None,
    page: int,
    page_size: int,
    search: str | None = None,
    disease: str | None = None,
    source: PredictionSource | None = None,
    min_confidence: float | None = None,
    max_confidence: float | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    sort_by: PredictionSortField = "created_at",
    sort_order: PredictionSortOrder = "desc",
) -> tuple[list[Prediction], int, int]:
    if page < 1:
        raise InvalidPredictionListQueryError("page must be at least 1")
    if page_size < 1 or page_size > 100:
        raise InvalidPredictionListQueryError("page_size must be between 1 and 100")
    offset = (page - 1) * page_size
    if offset > MAX_PREDICTION_OFFSET:
        raise InvalidPredictionListQueryError(
            "Requested page is too deep; narrow the filters or choose a smaller page"
        )
    for value in (min_confidence, max_confidence):
        if value is not None and not 0 <= value <= 1:
            raise InvalidPredictionListQueryError(
                "Confidence filters must be between 0 and 1"
            )
    if (
        min_confidence is not None
        and max_confidence is not None
        and min_confidence > max_confidence
    ):
        raise InvalidPredictionListQueryError(
            "min_confidence must be less than or equal to max_confidence"
        )
    if date_from is not None and date_to is not None and date_from > date_to:
        raise InvalidPredictionListQueryError(
            "date_from must be on or before date_to"
        )
    sort_columns = {
        "created_at": Prediction.created_at,
        "confidence": Prediction.confidence,
        "uncertainty": Prediction.uncertainty,
        "predicted_disease": Prediction.predicted_disease,
    }
    if sort_by not in sort_columns:
        raise InvalidPredictionListQueryError("Unsupported prediction sort field")
    if sort_order not in ("asc", "desc"):
        raise InvalidPredictionListQueryError("sort_order must be 'asc' or 'desc'")

    # The join is both the ownership boundary and the source of searchable patient fields.
    filters = [Patient.doctor_id == doctor_id]
    if patient_id is not None:
        filters.append(Prediction.patient_id == patient_id)
    if disease is not None:
        disease_filter = disease.strip()
        if not disease_filter:
            raise InvalidPredictionListQueryError("disease filter must not be blank")
        if disease_filter not in DISEASE_INDEX:
            raise InvalidPredictionListQueryError(
                "disease filter must be one of the 15 supported labels"
            )
        filters.append(Prediction.predicted_disease == disease_filter)
    if source is not None:
        filters.append(Prediction.source == source.value)
    if min_confidence is not None:
        filters.append(Prediction.confidence >= min_confidence)
    if max_confidence is not None:
        filters.append(Prediction.confidence <= max_confidence)
    if date_from is not None:
        filters.append(
            Prediction.created_at
            >= datetime.combine(date_from, time.min, tzinfo=timezone.utc)
        )
    if date_to is not None:
        if date_to == date.max:
            end_of_day = datetime.combine(
                date_to,
                time.max,
                tzinfo=timezone.utc,
            )
            filters.append(Prediction.created_at <= end_of_day)
        else:
            day_after = datetime.combine(
                date_to + timedelta(days=1),
                time.min,
                tzinfo=timezone.utc,
            )
            filters.append(Prediction.created_at < day_after)
    search_term = search.strip() if search is not None else ""
    if search_term:
        pattern = contains_pattern(search_term)
        filters.append(
            or_(
                Patient.name.ilike(pattern, escape="\\"),
                Patient.patient_id.ilike(pattern, escape="\\"),
                Prediction.predicted_disease.ilike(pattern, escape="\\"),
            )
        )

    sort_column = sort_columns[sort_by]
    primary_order = sort_column.asc() if sort_order == "asc" else sort_column.desc()

    result = await db.execute(
        select(Prediction, func.count().over())
        .join(Patient, Prediction.patient_id == Patient.id)
        .where(*filters)
        .order_by(primary_order, Prediction.prediction_id.asc())
        .offset(offset)
        .limit(page_size)
    )
    rows = result.all()
    if rows:
        predictions = [row[0] for row in rows]
        total_count = int(rows[0][1])
    else:
        total = await db.scalar(
            select(func.count(Prediction.prediction_id))
            .join(Patient, Prediction.patient_id == Patient.id)
            .where(*filters)
        )
        predictions = []
        total_count = int(total or 0)

    total_pages = ceil(total_count / page_size) if total_count else 0
    return predictions, total_count, total_pages


async def delete_prediction(
    db: AsyncSession,
    doctor_id: UUID,
    prediction_id: UUID,
) -> bool:
    prediction = await get_prediction(db, doctor_id, prediction_id)
    if prediction is None:
        return False

    existing_report_id = await db.scalar(
        select(PredictionReport.report_id)
        .where(PredictionReport.prediction_id == prediction.prediction_id)
        .limit(1)
    )
    if existing_report_id is not None:
        raise PredictionHasReportError

    await db.delete(prediction)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        if (
            getattr(exc.orig, "constraint_name", None)
            == "fk_prediction_reports_prediction_id_predictions"
        ):
            raise PredictionHasReportError from exc
        raise
    return True
