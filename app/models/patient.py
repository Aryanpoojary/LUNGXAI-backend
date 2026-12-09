from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import (
    Index,
    CheckConstraint,
    DateTime,
    ForeignKey,
    String,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base

if TYPE_CHECKING:
    from app.models.prediction import Prediction
    from app.models.user import User


class Patient(Base):
    __tablename__ = "patients"
    __table_args__ = (
        CheckConstraint("age >= 0 AND age <= 130", name="age_range"),
        UniqueConstraint(
            "doctor_id",
            "patient_id",
            name="uq_patients_doctor_id_patient_id",
        ),
        Index("ix_patients_doctor_name_id", "doctor_id", "name", "id"),
        Index("ix_patients_doctor_gender_age", "doctor_id", "gender", "age"),
        Index(
            "ix_patients_name_trgm",
            "name",
            postgresql_using="gin",
            postgresql_ops={"name": "gin_trgm_ops"},
        ),
        Index(
            "ix_patients_patient_id_trgm",
            "patient_id",
            postgresql_using="gin",
            postgresql_ops={"patient_id": "gin_trgm_ops"},
        ),
        Index(
            "ix_patients_email_trgm",
            "email",
            postgresql_using="gin",
            postgresql_ops={"email": "gin_trgm_ops"},
        ),
        Index(
            "ix_patients_phone_trgm",
            "phone",
            postgresql_using="gin",
            postgresql_ops={"phone": "gin_trgm_ops"},
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    doctor_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "users.id",
            name="fk_patients_doctor_id_users",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    patient_id: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    age: Mapped[int] = mapped_column(nullable=False)
    gender: Mapped[str] = mapped_column(String(32), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    address: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    doctor: Mapped["User"] = relationship(back_populates="patients")
    predictions: Mapped[list["Prediction"]] = relationship(
        back_populates="patient",
        passive_deletes="all",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


Index(
    "ix_patients_doctor_created_at_id",
    Patient.doctor_id,
    Patient.created_at.desc(),
    Patient.id.asc(),
)
Index(
    "ix_patients_doctor_updated_at_id",
    Patient.doctor_id,
    Patient.updated_at.desc(),
    Patient.id.asc(),
)
