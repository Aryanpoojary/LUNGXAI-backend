from typing import Annotated
import json

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.openapi import endpoint_description, error_response
from app.auth.dependencies import get_current_doctor
from app.database.session import get_db
from app.models.user import User
from app.schemas.analytics import DashboardAnalyticsResponse
from app.schemas.examples import ANALYTICS_RESPONSE_EXAMPLE
from app.services.analytics_service import get_dashboard_analytics

router = APIRouter(
    prefix="/analytics",
    tags=["analytics"],
)


@router.get(
    "/dashboard",
    response_model=DashboardAnalyticsResponse,
    summary="Get dashboard analytics",
    description=endpoint_description(
        "Return doctor-scoped patient and prediction totals, disease distribution, monthly trends, and recent predictions.",
        "GET /analytics/dashboard with an Authorization: Bearer <access-token> header.",
        json.dumps(ANALYTICS_RESPONSE_EXAMPLE, separators=(",", ":")),
        [
            "401 Unauthorized — access token is missing or invalid.",
            "403 Forbidden — caller is not an active doctor.",
        ],
        ["200 OK", "401 Unauthorized", "403 Forbidden"],
    ),
    responses={
        401: error_response(
            "Authentication required",
            "Could not validate credentials",
        ),
        403: error_response(
            "Doctor access required",
            "Doctor role required",
        ),
    },
)
async def read_dashboard_analytics(
    db: Annotated[AsyncSession, Depends(get_db)],
    doctor: Annotated[User, Depends(get_current_doctor)],
) -> DashboardAnalyticsResponse:
    return await get_dashboard_analytics(db, doctor.id)
