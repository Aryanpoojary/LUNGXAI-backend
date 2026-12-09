import asyncio
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from importlib import import_module
from os import fspath
from types import ModuleType
from typing import cast

from pydantic import ValidationError

from app.config import get_settings
from app.schemas.analysis import AIAnalysisResult, ModelPredictionResult
from app.services.ai_contracts import (
    EstimateUncertainty,
    GenerateGradcam,
    LoadModel,
    Predict,
    PreprocessImage,
)

AI_MODULES = (
    "app.services.model_loader",
    "app.services.preprocessing",
    "app.services.prediction",
    "app.services.gradcam",
    "app.services.uncertainty",
)


class AIImplementationUnavailableError(Exception):
    """Raised when the model loader or AI implementation is not ready."""


class AIIntegrationContractError(Exception):
    """Raised when AI functions return values outside their agreed contract."""


@dataclass(slots=True)
class AIInferenceService:
    model: object
    preprocess_image: PreprocessImage
    predict: Predict
    generate_gradcam: GenerateGradcam
    estimate_uncertainty: EstimateUncertainty
    model_version: str = "unknown"
    _inference_lock: asyncio.Lock = field(default_factory=asyncio.Lock, init=False)

    async def analyze(self, image_path: str) -> AIAnalysisResult:
        async with self._inference_lock:
            return await asyncio.to_thread(self._analyze_sync, image_path)

    def _analyze_sync(self, image_path: str) -> AIAnalysisResult:
        processed_image = self.preprocess_image(image_path)
        if processed_image is None:
            raise AIIntegrationContractError(
                "preprocess_image returned no model input"
            )

        raw_prediction = self.predict(self.model, processed_image)
        if not isinstance(raw_prediction, Mapping):
            raise AIIntegrationContractError(
                "predict must return a mapping matching ModelPredictionResult"
            )
        try:
            prediction = ModelPredictionResult.model_validate(dict(raw_prediction))
        except ValidationError as exc:
            raise AIIntegrationContractError(
                "predict returned an invalid result"
            ) from exc

        raw_gradcam_path = self.generate_gradcam(
            self.model,
            processed_image,
            prediction.class_index,
        )
        try:
            gradcam_path = fspath(raw_gradcam_path)
        except TypeError as exc:
            raise AIIntegrationContractError(
                "generate_gradcam must return a filesystem path"
            ) from exc
        if not isinstance(gradcam_path, str):
            raise AIIntegrationContractError(
                "generate_gradcam must return a string filesystem path"
            )
        uncertainty = self.estimate_uncertainty(self.model, processed_image)
        try:
            result = prediction.model_dump()
            result.update(
                gradcam_path=gradcam_path,
                uncertainty=uncertainty,
            )
            return AIAnalysisResult.model_validate(result)
        except ValidationError as exc:
            raise AIIntegrationContractError(
                "Grad-CAM or uncertainty function returned an invalid result"
            ) from exc


def _required_callable(
    module: ModuleType,
    function_name: str,
) -> Callable[..., object]:
    function = getattr(module, function_name, None)
    if not callable(function):
        raise AIIntegrationContractError(
            f"{module.__name__}.{function_name} must be callable"
        )
    return function


async def load_ai_inference_service() -> AIInferenceService:
    try:
        modules = [import_module(module_name) for module_name in AI_MODULES]
    except ModuleNotFoundError as exc:
        if exc.name in AI_MODULES:
            raise AIImplementationUnavailableError(
                f"AI module {exc.name} is not implemented"
            ) from exc
        raise

    load_model = cast(LoadModel, _required_callable(modules[0], "load_model"))
    preprocess_image = cast(
        PreprocessImage,
        _required_callable(modules[1], "preprocess_image"),
    )
    predict = cast(Predict, _required_callable(modules[2], "predict"))
    generate_gradcam = cast(
        GenerateGradcam,
        _required_callable(modules[3], "generate_gradcam"),
    )
    estimate_uncertainty = cast(
        EstimateUncertainty,
        _required_callable(modules[4], "estimate_uncertainty"),
    )

    model = await asyncio.to_thread(load_model)
    if model is None:
        raise AIImplementationUnavailableError(
            "model_loader.load_model returned no model"
        )

    return AIInferenceService(
        model=model,
        preprocess_image=preprocess_image,
        predict=predict,
        generate_gradcam=generate_gradcam,
        estimate_uncertainty=estimate_uncertainty,
        model_version=get_settings().ai_model_version,
    )
