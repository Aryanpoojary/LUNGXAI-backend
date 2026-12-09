"""Enforce mapped doctor ownership for patient records.

Revision ID: 20261204_10
Revises: 20261204_09
Create Date: 2026-12-04
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20261204_10"
down_revision: Union[str, None] = "20261204_09"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_PATIENT_ID_UNIQUE = "uq_patients_patient_id"
_DOCTOR_PATIENT_UNIQUE = "uq_patients_doctor_id_patient_id"
_DOCTOR_FOREIGN_KEY = "fk_patients_doctor_id_users"
_DOCTOR_INDEX = "ix_patients_doctor_id"


def _invalid_owner_count(connection: sa.Connection) -> int:
    result = connection.execute(
        sa.text(
            """
            SELECT count(*)
            FROM patients AS patient
            LEFT JOIN users AS doctor ON doctor.id = patient.doctor_id
            WHERE patient.doctor_id IS NULL
               OR doctor.id IS NULL
               OR doctor.role <> 'Doctor'
            """
        )
    )
    return result.scalar_one()


def _duplicates_across_doctors_count(connection: sa.Connection) -> int:
    result = connection.execute(
        sa.text(
            """
            SELECT count(*)
            FROM (
                SELECT patient_id
                FROM patients
                GROUP BY patient_id
                HAVING count(*) > 1
            ) AS duplicate_patient_ids
            """
        )
    )
    return result.scalar_one()


def upgrade() -> None:
    connection = op.get_bind()
    inspector = sa.inspect(connection)
    patient_columns = {
        column["name"]: column for column in inspector.get_columns("patients")
    }
    if "doctor_id" not in patient_columns:
        raise RuntimeError(
            "Cannot enforce patient ownership: patients.doctor_id is missing. "
            "Upgrade through revision 20261204_09 first."
        )

    invalid_owner_count = _invalid_owner_count(connection)
    if invalid_owner_count:
        raise RuntimeError(
            f"Cannot enforce patient ownership: {invalid_owner_count} patient "
            "record(s) have no verified Doctor owner. The prior schema has no "
            "patient-to-doctor ownership data. Manually map every affected "
            "patient to its correct Doctor, then rerun the migration."
        )

    if patient_columns["doctor_id"]["nullable"]:
        op.alter_column(
            "patients",
            "doctor_id",
            existing_type=sa.Uuid(as_uuid=True),
            nullable=False,
        )

    foreign_keys = inspector.get_foreign_keys("patients")
    if not any(
        foreign_key.get("constrained_columns") == ["doctor_id"]
        and foreign_key.get("referred_table") == "users"
        for foreign_key in foreign_keys
    ):
        op.create_foreign_key(
            op.f(_DOCTOR_FOREIGN_KEY),
            "patients",
            "users",
            ["doctor_id"],
            ["id"],
            ondelete="RESTRICT",
        )

    indexes = inspector.get_indexes("patients")
    if not any(index.get("column_names") == ["doctor_id"] for index in indexes):
        op.create_index(
            op.f(_DOCTOR_INDEX),
            "patients",
            ["doctor_id"],
            unique=False,
        )

    unique_constraints = inspector.get_unique_constraints("patients")
    global_unique = next(
        (
            constraint
            for constraint in unique_constraints
            if constraint.get("column_names") == ["patient_id"]
        ),
        None,
    )
    doctor_patient_unique = next(
        (
            constraint
            for constraint in unique_constraints
            if constraint.get("column_names") == ["doctor_id", "patient_id"]
        ),
        None,
    )
    if global_unique is not None:
        op.drop_constraint(
            global_unique["name"],
            "patients",
            type_="unique",
        )
    if doctor_patient_unique is None:
        op.create_unique_constraint(
            op.f(_DOCTOR_PATIENT_UNIQUE),
            "patients",
            ["doctor_id", "patient_id"],
        )


def downgrade() -> None:
    connection = op.get_bind()
    duplicate_count = _duplicates_across_doctors_count(connection)
    if duplicate_count:
        raise RuntimeError(
            f"Cannot downgrade patient ownership: {duplicate_count} external "
            "patient identifier(s) are used by multiple Doctors. Resolve those "
            "duplicates before restoring the global uniqueness constraint."
        )

    inspector = sa.inspect(connection)
    unique_constraints = inspector.get_unique_constraints("patients")
    doctor_patient_unique = next(
        (
            constraint
            for constraint in unique_constraints
            if constraint.get("column_names") == ["doctor_id", "patient_id"]
        ),
        None,
    )
    global_unique = next(
        (
            constraint
            for constraint in unique_constraints
            if constraint.get("column_names") == ["patient_id"]
        ),
        None,
    )
    if doctor_patient_unique is not None:
        op.drop_constraint(
            doctor_patient_unique["name"],
            "patients",
            type_="unique",
        )
    if global_unique is None:
        op.create_unique_constraint(
            op.f(_PATIENT_ID_UNIQUE),
            "patients",
            ["patient_id"],
        )

    indexes = inspector.get_indexes("patients")
    if any(index.get("column_names") == ["doctor_id"] for index in indexes):
        op.drop_index(op.f(_DOCTOR_INDEX), table_name="patients")

    foreign_keys = inspector.get_foreign_keys("patients")
    doctor_foreign_key = next(
        (
            foreign_key
            for foreign_key in foreign_keys
            if foreign_key.get("constrained_columns") == ["doctor_id"]
            and foreign_key.get("referred_table") == "users"
        ),
        None,
    )
    if doctor_foreign_key is not None:
        op.drop_constraint(
            doctor_foreign_key["name"],
            "patients",
            type_="foreignkey",
        )

    patient_columns = {
        column["name"]: column for column in inspector.get_columns("patients")
    }
    if patient_columns["doctor_id"]["nullable"] is False:
        op.alter_column(
            "patients",
            "doctor_id",
            existing_type=sa.Uuid(as_uuid=True),
            nullable=True,
        )
