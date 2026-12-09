from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.openapi import endpoint_description, error_response
from app.auth.dependencies import get_current_doctor
from app.database.session import get_db
from app.models.user import User
from app.schemas.audit import AuditLogListResponse
from app.schemas.audit import AuditSortField, AuditSortOrder
from app.services.audit_service import (
    AuditAction,
    InvalidAuditListQueryError,
    list_audit_logs,
)

router = APIRouter(
    prefix="/audit",
    tags=["audit"],
)


@router.get(
    "",
    response_model=AuditLogListResponse,
    summary="List audit logs",
    description=endpoint_description(
        "List the authenticated doctor's audit events, newest first.",
        "GET /audit?page=1&page_size=20&action=patient.created&date_from=2026-12-01&sort_by=timestamp&sort_order=desc",
        '{"items":[{"id":"550e8400-e29b-41d4-a716-446655440030","doctor_id":"550e8400-e29b-41d4-a716-446655440010","action":"patient.created","resource":"patient","resource_id":"550e8400-e29b-41d4-a716-446655440000","ip_address":"192.0.2.10","user_agent":"Example Browser","timestamp":"2026-12-05T00:00:00Z"}],"total":1,"page":1,"page_size":20,"total_pages":1}',
        [
            "401 Unauthorized — access token is missing or invalid.",
            "403 Forbidden — caller is not an active doctor.",
            "422 Unprocessable Entity — filters or pagination are invalid.",
        ],
        ["200 OK", "401 Unauthorized", "403 Forbidden", "422 Unprocessable Entity"],
    ),
    responses={
        200: {
            "description": "Audit events owned by the authenticated doctor.",
            "content": {
                "application/json": {
                    "examples": {
                        "success": {
                            "summary": "Audit log page",
                            "value": {
                                "items": [
                                    {
                                        "id": "550e8400-e29b-41d4-a716-446655440030",
                                        "doctor_id": "550e8400-e29b-41d4-a716-446655440010",
                                        "action": "patient.created",
                                        "resource": "patient",
                                        "resource_id": "550e8400-e29b-41d4-a716-446655440000",
                                        "ip_address": "192.0.2.10",
                                        "user_agent": "Example Browser",
                                        "timestamp": "2026-12-05T00:00:00Z",
                                    }
                                ],
                                "total": 1,
                                "page": 1,
                                "page_size": 20,
                                "total_pages": 1,
                            },
                        }
                    }
                }
            },
        },
        401: error_response(
            "Authentication required",
            "Could not validate credentials",
        ),
        403: error_response(
            "Doctor access required",
            "Doctor role required",
        ),
        422: error_response(
            "Invalid audit filters",
            "date_from must be on or before date_to",
        ),
    },
)
async def list_audit_logs_route(
    db: Annotated[AsyncSession, Depends(get_db)],
    doctor: Annotated[User, Depends(get_current_doctor)],
    page: Annotated[int, Query(ge=1, examples=[1])] = 1,
    page_size: Annotated[int, Query(ge=1, le=100, examples=[20])] = 20,
    date_from: Annotated[date | None, Query(examples=["2026-12-01"])] = None,
    date_to: Annotated[date | None, Query(examples=["2026-12-31"])] = None,
    action: Annotated[
        AuditAction | None,
        Query(examples=[AuditAction.PATIENT_CREATED.value]),
    ] = None,
    search: Annotated[str | None, Query(max_length=100, examples=["patient"])] = None,
    sort_by: Annotated[
        AuditSortField,
        Query(examples=["timestamp"]),
    ] = "timestamp",
    sort_order: Annotated[
        AuditSortOrder,
        Query(examples=["desc"]),
    ] = "desc",
) -> AuditLogListResponse:
    try:
        items, total, total_pages = await list_audit_logs(
            db,
            doctor_id=doctor.id,
            page=page,
            page_size=page_size,
            date_from=date_from,
            date_to=date_to,
            action=action,
            search=search,
            sort_by=sort_by,
            sort_order=sort_order,
        )
    except InvalidAuditListQueryError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    return AuditLogListResponse(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )
