from datetime import datetime
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from app.schemas.examples import ANALYTICS_RESPONSE_EXAMPLE
from app.schemas.prediction import PredictionSource
from app.utils.disease_labels import DISEASE_INDEX, DISEASE_LABELS


class DiseaseDistributionItem(BaseModel):
    disease: str = Field(json_schema_extra={"enum": DISEASE_LABELS})
    count: int = Field(ge=0)

    @field_validator("disease")
    @classmethod
    def validate_disease(cls, value: str) -> str:
        if value not in DISEASE_INDEX:
            raise ValueError("disease must be one of the 15 supported labels")
        return value


class MonthlyPredictionItem(BaseModel):
    month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    count: int = Field(ge=0)


class RecentPredictionItem(BaseModel):
    prediction_id: UUID
    patient_id: UUID
    patient_name: str
    predicted_disease: str
    class_index: int = Field(ge=0, lt=15, strict=True)
    source: PredictionSource
    prediction_source: PredictionSource
    ai_model_version: str | None
    model_version: str | None
    inference_time_ms: float | None = Field(
        ge=0,
        allow_inf_nan=False,
    )
    inference_time: float | None = Field(
        ge=0,
        allow_inf_nan=False,
        validation_alias="inference_time_ms",
    )
    confidence: float
    uncertainty: float
    gradcam_available: bool
    created_at: datetime

    @field_validator("predicted_disease")
    @classmethod
    def validate_predicted_disease(cls, value: str) -> str:
        if value not in DISEASE_INDEX:
            raise ValueError("predicted_disease must be one of the 15 supported labels")
        return value

    @model_validator(mode="after")
    def validate_class_index(self) -> "RecentPredictionItem":
        if self.class_index != DISEASE_INDEX[self.predicted_disease]:
            raise ValueError("class_index must match predicted_disease")
        return self


class DashboardAnalyticsResponse(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [ANALYTICS_RESPONSE_EXAMPLE]
        }
    )

    total_patients: int = Field(ge=0)
    total_predictions: int = Field(ge=0)
    predictions_today: int = Field(ge=0)
    predictions_this_month: int = Field(ge=0)
    disease_distribution: list[DiseaseDistributionItem]
    most_common_disease: DiseaseDistributionItem | None = None
    top_diseases: list[DiseaseDistributionItem] = Field(default_factory=list)
    average_confidence: float | None = Field(
        default=None,
        ge=0,
        le=1,
        allow_inf_nan=False,
    )
    average_uncertainty: float | None = Field(
        default=None,
        ge=0,
        le=1,
        allow_inf_nan=False,
    )
    monthly_predictions: list[MonthlyPredictionItem]
    recent_predictions: list[RecentPredictionItem]
