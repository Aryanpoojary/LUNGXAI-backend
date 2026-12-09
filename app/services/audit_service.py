from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from enum import StrEnum
from math import ceil
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_log import AuditLog
from app.schemas.audit import AuditLogRead, AuditSortField, AuditSortOrder
from app.utils.sql import contains_pattern

MAX_AUDIT_OFFSET = 100_000
MAX_USER_AGENT_LENGTH = 512


class AuditAction(StrEnum):
    DOCTOR_LOGIN = "doctor.login"
    DOCTOR_LOGOUT = "doctor.logout"
    PATIENT_CREATED = "patient.created"
    PATIENT_UPDATED = "patient.updated"
    PATIENT_DELETED = "patient.deleted"
    PREDICTION_CREATED = "prediction.created"
    REPORT_DOWNLOADED = "report.downloaded"
    ANALYSIS_STARTED = "analysis.started"
    ANALYSIS_COMPLETED = "analysis.completed"


class InvalidAuditListQueryError(ValueError):
    """Raised when audit log filters or pagination are invalid."""


@dataclass(frozen=True, slots=True)
class AuditContext:
    ip_address: str | None
    user_agent: str | None


async def record_audit_log(
    db: AsyncSession,
    *,
    doctor_id: UUID,
    action: AuditAction,
    resource: str,
    resource_id: UUID | str | None,
    context: AuditContext,
) -> None:
    db.add(
        AuditLog(
            doctor_id=doctor_id,
            action=action.value,
            resource=resource,
            resource_id=str(resource_id) if resource_id is not None else None,
            ip_address=context.ip_address,
            user_agent=(
                context.user_agent[:MAX_USER_AGENT_LENGTH]
                if context.user_agent
                else None
            ),
        )
    )
    await db.flush()


async def list_audit_logs(
    db: AsyncSession,
    *,
    doctor_id: UUID,
    page: int = 1,
    page_size: int = 20,
    date_from: date | None = None,
    date_to: date | None = None,
    action: AuditAction | None = None,
    search: str | None = None,
    sort_by: AuditSortField = "timestamp",
    sort_order: AuditSortOrder = "desc",
) -> tuple[list[AuditLogRead], int, int]:
    if page < 1:
        raise InvalidAuditListQueryError("page must be at least 1")
    if page_size < 1 or page_size > 100:
        raise InvalidAuditListQueryError("page_size must be between 1 and 100")
    offset = (page - 1) * page_size
    if offset > MAX_AUDIT_OFFSET:
        raise InvalidAuditListQueryError(
            "Requested page is too deep; narrow the filters or choose a smaller page"
        )
    if date_from is not None and date_to is not None and date_from > date_to:
        raise InvalidAuditListQueryError(
            "date_from must be on or before date_to"
        )
    sort_columns = {
        "timestamp": AuditLog.timestamp,
        "action": AuditLog.action,
        "resource": AuditLog.resource,
    }
    if sort_by not in sort_columns:
        raise InvalidAuditListQueryError("Unsupported audit sort field")
    if sort_order not in ("asc", "desc"):
        raise InvalidAuditListQueryError("sort_order must be 'asc' or 'desc'")

    filters = [AuditLog.doctor_id == doctor_id]
    if action is not None:
        filters.append(AuditLog.action == action.value)
    if date_from is not None:
        filters.append(
            AuditLog.timestamp
            >= datetime.combine(date_from, time.min, tzinfo=timezone.utc)
        )
    if date_to is not None:
        if date_to == date.max:
            filters.append(
                AuditLog.timestamp
                <= datetime.combine(date_to, time.max, tzinfo=timezone.utc)
            )
        else:
            filters.append(
                AuditLog.timestamp
                < datetime.combine(
                    date_to + timedelta(days=1),
                    time.min,
                    tzinfo=timezone.utc,
                )
            )
    search_term = search.strip() if search is not None else ""
    if search_term:
        pattern = contains_pattern(search_term)
        filters.append(
            or_(
                AuditLog.action.ilike(pattern, escape="\\"),
                AuditLog.resource.ilike(pattern, escape="\\"),
                AuditLog.resource_id.ilike(pattern, escape="\\"),
                AuditLog.ip_address.ilike(pattern, escape="\\"),
                AuditLog.user_agent.ilike(pattern, escape="\\"),
            )
        )

    sort_column = sort_columns[sort_by]
    primary_order = sort_column.asc() if sort_order == "asc" else sort_column.desc()
    tie_breakers = (
        (AuditLog.id.asc(),)
        if sort_by == "timestamp" and sort_order == "asc"
        else (AuditLog.id.desc(),)
        if sort_by == "timestamp"
        else (AuditLog.timestamp.desc(), AuditLog.id.desc())
    )
    result = await db.execute(
        select(AuditLog, func.count().over())
        .where(*filters)
        .order_by(primary_order, *tie_breakers)
        .offset(offset)
        .limit(page_size)
    )
    rows = result.all()
    if rows:
        items = [AuditLogRead.model_validate(row[0]) for row in rows]
        total_count = int(rows[0][1])
    else:
        total = await db.scalar(
            select(func.count(AuditLog.id)).where(*filters)
        )
        items = []
        total_count = int(total or 0)

    total_pages = ceil(total_count / page_size) if total_count else 0
    return items, total_count, total_pages
