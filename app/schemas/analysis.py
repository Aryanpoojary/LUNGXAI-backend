from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.examples import ANALYSIS_RESPONSE_EXAMPLE
from app.schemas.prediction import PredictionSource
from app.utils.disease_labels import DISEASE_LABELS

Probability = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]


class ModelPredictionResult(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    predicted_disease: str = Field(
        min_length=1,
        max_length=128,
        json_schema_extra={"enum": DISEASE_LABELS},
    )
    confidence: Probability
    probabilities: list[Probability] = Field(min_length=15, max_length=15)
    class_index: int = Field(ge=0, lt=15, strict=True)
    uncertainty: Probability
    gradcam_path: str = Field(min_length=1, max_length=1024)
    model_version: str = Field(min_length=1, max_length=64)

    @model_validator(mode="after")
    def validate_class_label(self) -> "ModelPredictionResult":
        if self.predicted_disease not in DISEASE_LABELS:
            raise ValueError("predicted_disease must be one of the 15 supported labels")
        expected = DISEASE_LABELS[self.class_index]
        if self.predicted_disease != expected:
            raise ValueError(
                "predicted_disease must match the label for class_index"
            )
        return self

    @property
    def probability_map(self) -> dict[str, float]:
        return dict(zip(DISEASE_LABELS, self.probabilities, strict=True))


class AIAnalysisResult(ModelPredictionResult):
    pass


class AnalysisResponse(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [ANALYSIS_RESPONSE_EXAMPLE]
        }
    )

    prediction_id: UUID
    patient_id: UUID
    predicted_disease: str = Field(json_schema_extra={"enum": DISEASE_LABELS})
    source: PredictionSource
    ai_model_version: str | None
    prediction_source: PredictionSource
    model_version: str | None
    inference_time_ms: float = Field(ge=0, allow_inf_nan=False)
    inference_time: float = Field(
        ge=0,
        allow_inf_nan=False,
    )
    confidence: Probability
    probabilities: dict[str, Probability]
    class_index: int = Field(ge=0, lt=15, strict=True)
    uncertainty: Probability
    gradcam_path: str
    gradcam_available: bool
    created_at: datetime

    @model_validator(mode="after")
    def validate_disease_and_probabilities(self) -> "AnalysisResponse":
        if self.predicted_disease not in DISEASE_LABELS:
            raise ValueError("predicted_disease must be one of the 15 supported labels")
        if self.predicted_disease != DISEASE_LABELS[self.class_index]:
            raise ValueError(
                "predicted_disease must match the label for class_index"
            )
        if set(self.probabilities) != set(DISEASE_LABELS):
            raise ValueError("probabilities must include all 15 supported labels")
        return self


class PathologyPrediction(BaseModel):
    label: str
    probability: float
    threshold: float
    detected: bool


class DenseNetAnalyzeResponse(BaseModel):
    detected_pathologies: list[PathologyPrediction]
    all_predictions: list[PathologyPrediction]
    no_finding_score: float


class GradcamResponse(BaseModel):
    gradcam_path: str
    gradcam_base64: str
    target_class: str
    target_index: int
    probability: float


class ModelInfoResponse(BaseModel):
    img_size: int
    num_classes: int
    class_names: list[str]
    best_thresholds: list[float]
    mean_test_macro_roc_auc: float
    model_loaded: bool
