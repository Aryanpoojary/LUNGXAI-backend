import sys
from contextlib import asynccontextmanager
from typing import AsyncGenerator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

if sys.version_info < (3, 13):
    raise RuntimeError("LungXAI backend requires Python 3.13 or newer")

from app.api.router import api_router
from app.config import get_settings
from app.database.database import engine
from app.services.ai_inference_service import (
    AIImplementationUnavailableError,
    load_ai_inference_service,
)
from app.utils.logger import configure_logging, get_logger

settings = get_settings()
configure_logging(settings.log_level)
logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncGenerator[None, None]:
    application.state.db_engine = engine
    logger.info("Starting %s (%s)", settings.app_name, settings.environment)
    application.state.ai_service = None
    try:
        application.state.ai_service = await load_ai_inference_service()
    except AIImplementationUnavailableError as exc:
        logger.warning("AI inference is unavailable: %s", exc)

    application.state.densenet_bundle = None
    try:
        from app.services.model_loader import load_densenet_bundle

        application.state.densenet_bundle = load_densenet_bundle()
    except Exception as exc:
        logger.warning("DenseNet-121 model could not be loaded: %s", exc)

    try:
        yield
    finally:
        await engine.dispose()
        logger.info("Stopped %s", settings.app_name)


app = FastAPI(
    title=settings.app_name,
    debug=settings.debug,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=settings.cors_allow_credentials,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Accept", "Authorization", "Content-Type", "X-Request-ID"],
    expose_headers=["Content-Disposition", "X-Report-ID"],
)
app.include_router(api_router)
