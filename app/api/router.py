from fastapi import APIRouter

from app.api.routes.audit import router as audit_router
from app.api.routes.analysis import router as analysis_router
from app.api.routes.analytics import router as analytics_router
from app.api.routes.densenet import router as densenet_router
from app.api.routes.health import router as health_router
from app.api.routes.patients import router as patients_router
from app.api.routes.predictions import router as predictions_router
from app.api.routes.reports import router as reports_router
from app.auth.routes.auth import router as auth_router

api_router = APIRouter()
api_router.include_router(health_router, tags=["health"])
api_router.include_router(audit_router)
api_router.include_router(auth_router)
api_router.include_router(analysis_router)
api_router.include_router(analytics_router)
api_router.include_router(patients_router)
api_router.include_router(predictions_router)
api_router.include_router(reports_router)
api_router.include_router(densenet_router)
