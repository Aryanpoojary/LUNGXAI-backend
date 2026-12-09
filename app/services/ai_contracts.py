from collections.abc import Mapping
from pathlib import Path
from typing import Protocol

from app.schemas.analysis import AIAnalysisResult


class AIAnalyzer(Protocol):
    @property
    def model_version(self) -> str: ...

    async def analyze(self, image_path: str) -> AIAnalysisResult: ...


class LoadModel(Protocol):
    def __call__(self) -> object: ...


class PreprocessImage(Protocol):
    def __call__(self, image_path: str) -> object: ...


class Predict(Protocol):
    def __call__(
        self,
        model: object,
        processed_image: object,
    ) -> Mapping[str, object]: ...


class GenerateGradcam(Protocol):
    def __call__(
        self,
        model: object,
        processed_image: object,
        class_index: int,
    ) -> str | Path: ...


class EstimateUncertainty(Protocol):
    def __call__(self, model: object, processed_image: object) -> float: ...
