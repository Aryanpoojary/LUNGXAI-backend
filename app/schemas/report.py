from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.examples import REPORT_SEARCH_RESPONSE_EXAMPLE
from app.schemas.prediction import PredictionSource
from app.utils.disease_labels import DISEASE_INDEX, DISEASE_LABELS
ReportSortField = Literal[
    "generated_at",
    "filename",
    "patient_name",
    "predicted_disease",
]
ReportSortOrder = Literal["asc", "desc"]


class ReportSearchItem(BaseModel):
    report_id: UUID
    prediction_id: UUID
    patient_id: UUID
    patient_identifier: str
    patient_name: str
    predicted_disease: str = Field(json_schema_extra={"enum": DISEASE_LABELS})
    class_index: int = Field(ge=0, lt=15, strict=True)
    confidence: float = Field(ge=0, le=1, allow_inf_nan=False)
    uncertainty: float = Field(ge=0, le=1, allow_inf_nan=False)
    source: PredictionSource
    ai_model_version: str | None
    inference_time_ms: float | None = Field(
        ge=0,
        allow_inf_nan=False,
    )
    filename: str
    content_type: str
    file_size_bytes: int = Field(gt=0)
    generated_at: datetime

    @field_validator("predicted_disease")
    @classmethod
    def validate_predicted_disease(cls, value: str) -> str:
        if value not in DISEASE_INDEX:
            raise ValueError("predicted_disease must be one of the 15 supported labels")
        return value

    @model_validator(mode="after")
    def validate_class_index(self) -> "ReportSearchItem":
        if self.class_index != DISEASE_INDEX[self.predicted_disease]:
            raise ValueError("class_index must match predicted_disease")
        return self


class ReportSearchResponse(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [REPORT_SEARCH_RESPONSE_EXAMPLE]
        }
    )

    items: list[ReportSearchItem]
    total: int = Field(ge=0)
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
    total_pages: int = Field(ge=0)
