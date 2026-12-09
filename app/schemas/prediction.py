from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from app.schemas.examples import (
    PREDICTION_REQUEST_EXAMPLE,
    PREDICTION_RESPONSE_EXAMPLE,
)
from app.utils.disease_labels import DISEASE_INDEX, DISEASE_LABELS

Probability = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]


class PredictionSource(StrEnum):
    AI = "AI"
    MANUAL = "Manual"
    IMPORTED = "Imported"


PredictionSortField = Literal[
    "created_at",
    "confidence",
    "uncertainty",
    "predicted_disease",
]
PredictionSortOrder = Literal["asc", "desc"]


class PredictionCreate(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
        json_schema_extra={
            "examples": [PREDICTION_REQUEST_EXAMPLE]
        },
    )

    patient_id: UUID
    predicted_disease: str = Field(
        min_length=1,
        max_length=128,
        json_schema_extra={"enum": DISEASE_LABELS},
    )
    class_index: int | None = Field(default=None, ge=0, lt=15, strict=True)
    confidence: float = Field(ge=0, le=1, allow_inf_nan=False)
    uncertainty: float = Field(ge=0, le=1, allow_inf_nan=False)
    probabilities: dict[str, Probability] | None = None
    gradcam_path: str | None = Field(default=None, max_length=1024)
    image_path: str = Field(min_length=1, max_length=1024)

    @field_validator("probabilities")
    @classmethod
    def limit_probability_classes(
        cls, value: dict[str, float] | None
    ) -> dict[str, float] | None:
        if value is not None and not set(value).issubset(DISEASE_INDEX):
            raise ValueError("probabilities contains an unsupported disease label")
        return value

    @field_validator("predicted_disease")
    @classmethod
    def validate_predicted_disease(cls, value: str) -> str:
        if value not in DISEASE_INDEX:
            raise ValueError("predicted_disease must be one of the 15 supported labels")
        return value

    @model_validator(mode="after")
    def validate_class_index(self) -> "PredictionCreate":
        expected = DISEASE_INDEX[self.predicted_disease]
        if self.class_index is not None and self.class_index != expected:
            raise ValueError("class_index must match predicted_disease")
        self.class_index = expected
        return self


class PredictionRead(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "examples": [PREDICTION_RESPONSE_EXAMPLE]
        },
    )

    prediction_id: UUID
    patient_id: UUID
    predicted_disease: str = Field(json_schema_extra={"enum": DISEASE_LABELS})
    class_index: int = Field(ge=0, lt=15, strict=True)
    source: PredictionSource
    prediction_source: PredictionSource = Field(validation_alias="source")
    ai_model_version: str | None
    model_version: str | None = Field(validation_alias="ai_model_version")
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
    probabilities: dict[str, float] | None
    gradcam_path: str | None
    gradcam_available: bool
    image_path: str
    image_data: str | None = None
    gradcam_data: str | None = None
    created_at: datetime

    @field_validator("predicted_disease")
    @classmethod
    def validate_predicted_disease(cls, value: str) -> str:
        if value not in DISEASE_INDEX:
            raise ValueError("predicted_disease must be one of the 15 supported labels")
        return value

    @model_validator(mode="after")
    def validate_class_index(self) -> "PredictionRead":
        if self.class_index != DISEASE_INDEX[self.predicted_disease]:
            raise ValueError("class_index must match predicted_disease")
        if self.probabilities is not None and not set(self.probabilities).issubset(
            DISEASE_INDEX
        ):
            raise ValueError("probabilities contains an unsupported disease label")
        return self


class PredictionListResponse(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "items": [PREDICTION_RESPONSE_EXAMPLE],
                    "total": 1,
                    "page": 1,
                    "page_size": 20,
                    "total_pages": 1,
                }
            ]
        }
    )

    items: list[PredictionRead]
    total: int = Field(ge=0)
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
    total_pages: int = Field(ge=0)
