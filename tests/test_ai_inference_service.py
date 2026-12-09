import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app.api.routes.analysis import get_ai_inference_service
from app.services.ai_inference_service import (
    AIImplementationUnavailableError,
    load_ai_inference_service,
)
from app.utils.disease_labels import DISEASE_LABELS


class AIInferenceServiceTests(unittest.IsolatedAsyncioTestCase):
    def test_analysis_dependency_accepts_an_injected_service_implementation(self) -> None:
        implementation = SimpleNamespace(
            model_version="test-model",
            analyze=lambda _path: None,
        )
        request = SimpleNamespace(
            app=SimpleNamespace(
                state=SimpleNamespace(ai_service=implementation),
            )
        )

        self.assertIs(get_ai_inference_service(request), implementation)

    async def test_service_calls_the_defined_functions_in_order(self) -> None:
        calls: list[str] = []

        def load_model() -> object:
            calls.append("load_model")
            return object()

        def preprocess_image(image_path: str) -> object:
            calls.append("preprocess_image")
            return image_path

        def predict(model: object, processed_image: object) -> dict[str, object]:
            calls.append("predict")
            probabilities = [0.0] * len(DISEASE_LABELS)
            probabilities[7] = 0.95
            return {
                "predicted_disease": DISEASE_LABELS[7],
                "confidence": 0.95,
                "probabilities": probabilities,
                "class_index": 7,
                "uncertainty": 0.05,
                "gradcam_path": "pre-generated-gradcam.png",
                "model_version": "DenseNet121",
            }

        def generate_gradcam(
            model: object,
            processed_image: object,
            class_index: int,
        ) -> str:
            calls.append("generate_gradcam")
            return "gradcam.png"

        def estimate_uncertainty(
            model: object,
            processed_image: object,
        ) -> float:
            calls.append("estimate_uncertainty")
            return 0.05

        modules = [
            SimpleNamespace(load_model=load_model),
            SimpleNamespace(preprocess_image=preprocess_image),
            SimpleNamespace(predict=predict),
            SimpleNamespace(generate_gradcam=generate_gradcam),
            SimpleNamespace(estimate_uncertainty=estimate_uncertainty),
        ]
        with patch(
            "app.services.ai_inference_service.import_module",
            side_effect=modules,
        ):
            service = await load_ai_inference_service()

        result = await service.analyze("scan.png")

        self.assertEqual(
            calls,
            [
                "load_model",
                "preprocess_image",
                "predict",
                "generate_gradcam",
                "estimate_uncertainty",
            ],
        )
        self.assertEqual(result.predicted_disease, DISEASE_LABELS[7])
        self.assertEqual(len(result.probability_map), 15)
        self.assertEqual(result.gradcam_path, "gradcam.png")

    async def test_missing_implementation_is_reported_as_unavailable(self) -> None:
        error = ModuleNotFoundError(
            "No module named 'app.services.model_loader'",
            name="app.services.model_loader",
        )
        with patch(
            "app.services.ai_inference_service.import_module",
            side_effect=error,
        ):
            with self.assertRaises(AIImplementationUnavailableError):
                await load_ai_inference_service()


if __name__ == "__main__":
    unittest.main()
