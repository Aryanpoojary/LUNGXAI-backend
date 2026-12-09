from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, Index, String, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (
        Index(
            "ix_audit_logs_action_trgm",
            "action",
            postgresql_using="gin",
            postgresql_ops={"action": "gin_trgm_ops"},
        ),
        Index(
            "ix_audit_logs_resource_trgm",
            "resource",
            postgresql_using="gin",
            postgresql_ops={"resource": "gin_trgm_ops"},
        ),
        Index(
            "ix_audit_logs_resource_id_trgm",
            "resource_id",
            postgresql_using="gin",
            postgresql_ops={"resource_id": "gin_trgm_ops"},
        ),
        Index(
            "ix_audit_logs_ip_address_trgm",
            "ip_address",
            postgresql_using="gin",
            postgresql_ops={"ip_address": "gin_trgm_ops"},
        ),
        Index(
            "ix_audit_logs_user_agent_trgm",
            "user_agent",
            postgresql_using="gin",
            postgresql_ops={"user_agent": "gin_trgm_ops"},
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )
    doctor_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "users.id",
            name="fk_audit_logs_doctor_id_users",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    resource: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    ip_address: Mapped[str | None] = mapped_column(String(45), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(512), nullable=True)
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


Index(
    "ix_audit_logs_doctor_timestamp",
    AuditLog.doctor_id,
    AuditLog.timestamp.desc(),
    AuditLog.id.desc(),
)
Index(
    "ix_audit_logs_doctor_action_timestamp",
    AuditLog.doctor_id,
    AuditLog.action,
    AuditLog.timestamp.desc(),
    AuditLog.id.desc(),
)
Index(
    "ix_audit_logs_doctor_resource_timestamp",
    AuditLog.doctor_id,
    AuditLog.resource,
    AuditLog.timestamp.desc(),
    AuditLog.id.desc(),
)
