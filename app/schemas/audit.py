from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

AuditSearch = Annotated[str | None, Field(max_length=100)]
AuditSortField = Literal["timestamp", "action", "resource"]
AuditSortOrder = Literal["asc", "desc"]


class AuditLogRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    doctor_id: UUID
    action: str
    resource: str
    resource_id: str | None
    ip_address: str | None
    user_agent: str | None
    timestamp: datetime


class AuditLogListResponse(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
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
                }
            ]
        }
    )

    items: list[AuditLogRead]
    total: int = Field(ge=0)
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
    total_pages: int = Field(ge=0)
