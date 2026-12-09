import asyncio
from datetime import UTC, datetime
from time import monotonic
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.openapi import endpoint_description, json_response_example
from app.database.session import get_db
from app.config import get_settings
from app.utils.constants import HEALTH_STATUS_OK

router = APIRouter()
HEALTH_CHECK_TIMEOUT_SECONDS = 2
_PROCESS_STARTED_AT = monotonic()


class HealthResponse(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "status": "ok",
                    "api_status": "ok",
                    "postgresql_status": "connected",
                    "ai_model_status": "loaded",
                    "version": "0.0.0+local",
                    "environment": "production",
                    "timestamp": "2026-12-05T00:00:00Z",
                    "uptime_seconds": 3600.0,
                }
            ]
        }
    )

    status: Literal["ok", "degraded"]
    api_status: Literal["ok"] = HEALTH_STATUS_OK
    postgresql_status: Literal["connected", "unavailable"]
    ai_model_status: Literal["loaded", "not_loaded"]
    version: str
    environment: str
    timestamp: datetime
    uptime_seconds: float


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="Check API health",
    description=endpoint_description(
        "Check API, PostgreSQL, and AI model status.",
        "GET /health",
        '{"status":"ok","api_status":"ok","postgresql_status":"connected","ai_model_status":"loaded","version":"0.0.0+local","environment":"production","timestamp":"2026-12-05T00:00:00Z","uptime_seconds":3600.0}',
        ["503 Service Unavailable — PostgreSQL or AI model is unavailable."],
        ["200 OK", "503 Service Unavailable"],
        authorization_requirements="No authentication required; this endpoint is public.",
    ),
    responses={
        200: json_response_example(
            "API and dependencies are available",
            "Operational response",
            {
                "status": "ok",
                "api_status": "ok",
                "postgresql_status": "connected",
                "ai_model_status": "loaded",
                "version": "0.0.0+local",
                "environment": "production",
                "timestamp": "2026-12-05T00:00:00Z",
                "uptime_seconds": 3600.0,
            },
        ),
        503: json_response_example(
            "PostgreSQL or the AI model is unavailable",
            "Degraded response",
            {
                "status": "degraded",
                "api_status": "ok",
                "postgresql_status": "unavailable",
                "ai_model_status": "not_loaded",
                "version": "0.0.0+local",
                "environment": "production",
                "timestamp": "2026-12-05T00:00:00Z",
                "uptime_seconds": 3600.0,
            },
        ),
    },
)
async def health_check(
    request: Request,
    response: Response,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> HealthResponse:
    try:
        async with asyncio.timeout(HEALTH_CHECK_TIMEOUT_SECONDS):
            await db.execute(select(1))
        postgresql_status = "connected"
    except (SQLAlchemyError, TimeoutError):
        postgresql_status = "unavailable"

    ai_service = getattr(request.app.state, "ai_service", None)
    ai_model_status = "loaded" if ai_service is not None else "not_loaded"
    is_healthy = (
        postgresql_status == "connected"
        and ai_model_status == "loaded"
    )
    health_status = "ok" if is_healthy else "degraded"
    response.status_code = 200 if is_healthy else 503
    settings = get_settings()

    return HealthResponse(
        status=health_status,
        postgresql_status=postgresql_status,
        ai_model_status=ai_model_status,
        version=settings.app_version,
        environment=settings.environment,
        timestamp=datetime.now(UTC),
        uptime_seconds=max(0.0, monotonic() - _PROCESS_STARTED_AT),
    )
