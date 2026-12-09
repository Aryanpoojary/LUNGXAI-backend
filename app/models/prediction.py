from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    String,
    Text,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base
from app.models.patient import Patient
from app.utils.disease_labels import DISEASE_INDEX

if TYPE_CHECKING:
    from app.models.prediction_report import PredictionReport


class Prediction(Base):
    __tablename__ = "predictions"
    __table_args__ = (
        CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="confidence_range",
        ),
        CheckConstraint(
            "uncertainty >= 0 AND uncertainty <= 1",
            name="uncertainty_range",
        ),
        CheckConstraint(
            "source IN ('AI', 'Manual', 'Imported')",
            name="valid_source",
        ),
        CheckConstraint(
            " OR ".join(
                f"(class_index = {index} AND predicted_disease = '{label}')"
                for label, index in DISEASE_INDEX.items()
            ),
            name="valid_disease_class_index",
        ),
        CheckConstraint(
            "inference_time_ms IS NULL OR inference_time_ms >= 0",
            name="nonnegative_inference_time_ms",
        ),
        Index(
            "ix_predictions_patient_confidence_id",
            "patient_id",
            "confidence",
            "prediction_id",
        ),
        Index(
            "ix_predictions_patient_uncertainty_id",
            "patient_id",
            "uncertainty",
            "prediction_id",
        ),
        Index(
            "ix_predictions_disease_trgm",
            "predicted_disease",
            postgresql_using="gin",
            postgresql_ops={"predicted_disease": "gin_trgm_ops"},
        ),
        Index("ix_predictions_class_index", "class_index"),
    )

    prediction_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )
    patient_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("patients.id", ondelete="RESTRICT"),
        nullable=False,
    )
    predicted_disease: Mapped[str] = mapped_column(
        String(128),
        nullable=False,
        index=True,
    )
    class_index: Mapped[int] = mapped_column(nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    uncertainty: Mapped[float] = mapped_column(Float, nullable=False)
    probabilities: Mapped[dict[str, float] | None] = mapped_column(JSONB, nullable=True)
    gradcam_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    image_data: Mapped[str | None] = mapped_column(Text, nullable=True)
    gradcam_data: Mapped[str | None] = mapped_column(Text, nullable=True)
    source: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default="Manual",
        server_default=text("'Manual'"),
    )
    ai_model_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    inference_time_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    gradcam_available: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    image_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        index=True,
    )

    patient: Mapped[Patient] = relationship(back_populates="predictions")
    reports: Mapped[list["PredictionReport"]] = relationship(
        back_populates="prediction",
        passive_deletes="all",
    )


Index(
    "ix_predictions_patient_created_at_id",
    Prediction.patient_id,
    Prediction.created_at.desc(),
    Prediction.prediction_id.asc(),
)
