import unittest

from fastapi import FastAPI, Response
from sqlalchemy.exc import SQLAlchemyError

from app.api.routes.health import health_check
from app.services.ai_inference_service import AIInferenceService


class _FakeSession:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error

    async def execute(self, statement: object) -> None:
        if self.error is not None:
            raise self.error


def _ai_service() -> AIInferenceService:
    return AIInferenceService(
        model=object(),
        preprocess_image=lambda _path: object(),
        predict=lambda _model, _image: {},
        generate_gradcam=lambda _model, _image, _index: "gradcam.png",
        estimate_uncertainty=lambda _model, _image: 0.0,
    )


def _request(app: FastAPI):
    from starlette.requests import Request

    return Request(
        {
            "type": "http",
            "app": app,
            "method": "GET",
            "path": "/health",
            "headers": [],
            "query_string": b"",
        }
    )


class HealthEndpointTests(unittest.IsolatedAsyncioTestCase):
    async def test_returns_healthy_status_when_dependencies_are_available(self) -> None:
        app = FastAPI()
        app.state.ai_service = _ai_service()
        response = Response()

        result = await health_check(_request(app), response, _FakeSession())

        self.assertEqual(response.status_code, 200)
        self.assertEqual(result.status, "ok")
        self.assertEqual(result.api_status, "ok")
        self.assertEqual(result.postgresql_status, "connected")
        self.assertEqual(result.ai_model_status, "loaded")
        self.assertTrue(result.version)
        self.assertTrue(result.environment)
        self.assertIsNotNone(result.timestamp.tzinfo)
        self.assertGreaterEqual(result.uptime_seconds, 0)

    async def test_returns_degraded_status_when_postgresql_is_unavailable(self) -> None:
        app = FastAPI()
        app.state.ai_service = _ai_service()
        response = Response()

        result = await health_check(
            _request(app),
            response,
            _FakeSession(SQLAlchemyError("database unavailable")),
        )

        self.assertEqual(response.status_code, 503)
        self.assertEqual(result.status, "degraded")
        self.assertEqual(result.postgresql_status, "unavailable")

    async def test_returns_degraded_status_when_postgresql_check_times_out(self) -> None:
        app = FastAPI()
        app.state.ai_service = _ai_service()
        response = Response()

        result = await health_check(
            _request(app),
            response,
            _FakeSession(TimeoutError()),
        )

        self.assertEqual(response.status_code, 503)
        self.assertEqual(result.status, "degraded")
        self.assertEqual(result.postgresql_status, "unavailable")

    async def test_returns_degraded_status_when_ai_model_is_not_loaded(self) -> None:
        app = FastAPI()
        app.state.ai_service = None
        response = Response()

        result = await health_check(_request(app), response, _FakeSession())

        self.assertEqual(response.status_code, 503)
        self.assertEqual(result.status, "degraded")
        self.assertEqual(result.ai_model_status, "not_loaded")


if __name__ == "__main__":
    unittest.main()
