from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import case, func, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.patient import Patient
from app.models.prediction import Prediction
from app.schemas.analytics import (
    DashboardAnalyticsResponse,
    DiseaseDistributionItem,
    MonthlyPredictionItem,
    RecentPredictionItem,
)
from app.utils.disease_labels import DISEASE_INDEX, DISEASE_LABELS

RECENT_PREDICTIONS_LIMIT = 10


def _shift_month(value: datetime, months: int) -> datetime:
    month_index = value.year * 12 + value.month - 1 + months
    year, zero_based_month = divmod(month_index, 12)
    return value.replace(year=year, month=zero_based_month + 1)


async def get_dashboard_analytics(
    db: AsyncSession,
    doctor_id: UUID,
) -> DashboardAnalyticsResponse:
    now = datetime.now(timezone.utc)
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    tomorrow_start = today_start + timedelta(days=1)
    current_month = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    first_month = _shift_month(current_month, -11)
    month_after_current = _shift_month(current_month, 1)

    # All doctor-owned predictions are reached through this join; patients are
    # the ownership boundary, so every query below filters on Patient.doctor_id.
    owned = Prediction.patient_id == Patient.id

    patient_count = (
        select(func.count(Patient.id))
        .where(Patient.doctor_id == doctor_id)
        .scalar_subquery()
    )
    # An aggregate without GROUP BY always yields exactly one row, so an empty
    # database produces zero counts and NULL averages instead of no result.
    summary = (
        await db.execute(
            select(
                patient_count.label("total_patients"),
                func.count(Prediction.prediction_id).label("total_predictions"),
                func.count(Prediction.prediction_id)
                .filter(
                    Prediction.created_at >= today_start,
                    Prediction.created_at < tomorrow_start,
                )
                .label("predictions_today"),
                func.count(Prediction.prediction_id)
                .filter(
                    Prediction.created_at >= current_month,
                    Prediction.created_at < month_after_current,
                )
                .label("predictions_this_month"),
                func.avg(Prediction.confidence).label("average_confidence"),
                func.avg(Prediction.uncertainty).label("average_uncertainty"),
            )
            .select_from(Prediction)
            .join(Patient, owned)
            .where(Patient.doctor_id == doctor_id)
        )
    ).mappings().one()

    month_bucket = case(
        (
            (Prediction.created_at >= first_month)
            & (Prediction.created_at < month_after_current),
            func.date_trunc(
                "month",
                func.timezone("UTC", Prediction.created_at),
            ),
        ),
        else_=None,
    )
    first_month_bucket = first_month.replace(tzinfo=None)
    month_after_current_bucket = month_after_current.replace(tzinfo=None)
    disease_grouping = func.grouping(Prediction.predicted_disease)
    month_grouping = func.grouping(month_bucket)
    distribution_rows = (
        await db.execute(
            select(
                Prediction.predicted_disease.label("disease"),
                month_bucket.label("month"),
                func.count(Prediction.prediction_id).label("count"),
                disease_grouping.label("disease_grouping"),
            )
            .join(Patient, owned)
            .where(Patient.doctor_id == doctor_id)
            .group_by(
                func.grouping_sets(
                    tuple_(Prediction.predicted_disease),
                    tuple_(month_bucket),
                )
            )
            .having(
                (month_grouping == 1)
                | (
                    (month_bucket >= first_month_bucket)
                    & (month_bucket < month_after_current_bucket)
                )
            )
        )
    ).mappings().all()

    recent_rows = (
        await db.execute(
            select(
                Prediction.prediction_id,
                Prediction.patient_id,
                Patient.name.label("patient_name"),
                Prediction.predicted_disease,
                Prediction.class_index,
                Prediction.source,
                Prediction.source.label("prediction_source"),
                Prediction.ai_model_version,
                Prediction.ai_model_version.label("model_version"),
                Prediction.inference_time_ms,
                Prediction.inference_time_ms.label("inference_time"),
                Prediction.confidence,
                Prediction.uncertainty,
                Prediction.gradcam_available,
                Prediction.created_at,
            )
            .join(Patient, owned)
            .where(Patient.doctor_id == doctor_id)
            .order_by(Prediction.created_at.desc(), Prediction.prediction_id.asc())
            .limit(RECENT_PREDICTIONS_LIMIT)
        )
    ).mappings().all()

    monthly_counts = {
        _shift_month(first_month, offset).strftime("%Y-%m"): 0
        for offset in range(12)
    }
    disease_counts = {disease: 0 for disease in DISEASE_LABELS}
    for row in distribution_rows:
        if row["disease_grouping"] == 0:
            if row["disease"] in disease_counts:
                disease_counts[row["disease"]] = row["count"]
        else:
            monthly_counts[row["month"].strftime("%Y-%m")] = row["count"]
    disease_rows = sorted(
        disease_counts.items(),
        key=lambda item: (-item[1], DISEASE_INDEX[item[0]]),
    )
    most_common_disease = (
        next((item for item in disease_rows if item[1] > 0), None)
    )
    top_diseases = [item for item in disease_rows if item[1] > 0][:5]

    return DashboardAnalyticsResponse(
        total_patients=summary["total_patients"],
        total_predictions=summary["total_predictions"],
        predictions_today=summary["predictions_today"],
        predictions_this_month=summary["predictions_this_month"],
        disease_distribution=[
            DiseaseDistributionItem(disease=disease, count=count)
            for disease, count in disease_rows
        ],
        most_common_disease=(
            DiseaseDistributionItem(
                disease=most_common_disease[0],
                count=most_common_disease[1],
            )
            if most_common_disease is not None
            else None
        ),
        top_diseases=[
            DiseaseDistributionItem(disease=disease, count=count)
            for disease, count in top_diseases
        ],
        average_confidence=summary["average_confidence"],
        average_uncertainty=summary["average_uncertainty"],
        monthly_predictions=[
            MonthlyPredictionItem(month=month, count=count)
            for month, count in monthly_counts.items()
        ],
        recent_predictions=[
            RecentPredictionItem(**row) for row in recent_rows
        ],
    )
