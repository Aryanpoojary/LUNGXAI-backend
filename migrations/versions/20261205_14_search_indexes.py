"""Optimize scoped search and report listings.

Revision ID: 20261205_14
Revises: 20261205_13
Create Date: 2026-12-05
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20261205_14"
down_revision: Union[str, None] = "20261205_13"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _create_trigram_index(index_name: str, table_name: str, column_name: str) -> None:
    op.create_index(
        index_name,
        table_name,
        [column_name],
        unique=False,
        postgresql_using="gin",
        postgresql_ops={column_name: "gin_trgm_ops"},
    )


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")

    op.drop_index("ix_patients_doctor_id", table_name="patients")
    op.create_index(
        "ix_patients_doctor_created_at_id",
        "patients",
        ["doctor_id", sa.text("created_at DESC"), "id"],
        unique=False,
    )
    op.create_index(
        "ix_patients_doctor_updated_at_id",
        "patients",
        ["doctor_id", sa.text("updated_at DESC"), "id"],
        unique=False,
    )
    op.create_index(
        "ix_patients_doctor_name_id",
        "patients",
        ["doctor_id", "name", "id"],
        unique=False,
    )
    op.create_index(
        "ix_patients_doctor_gender_age",
        "patients",
        ["doctor_id", "gender", "age"],
        unique=False,
    )
    _create_trigram_index("ix_patients_name_trgm", "patients", "name")
    _create_trigram_index("ix_patients_patient_id_trgm", "patients", "patient_id")
    _create_trigram_index("ix_patients_email_trgm", "patients", "email")
    _create_trigram_index("ix_patients_phone_trgm", "patients", "phone")

    op.drop_index("ix_predictions_patient_id", table_name="predictions")
    op.drop_index(
        "ix_predictions_patient_id_created_at",
        table_name="predictions",
    )
    op.create_index(
        "ix_predictions_patient_created_at_id",
        "predictions",
        ["patient_id", sa.text("created_at DESC"), "prediction_id"],
        unique=False,
    )
    op.create_index(
        "ix_predictions_patient_confidence_id",
        "predictions",
        ["patient_id", "confidence", "prediction_id"],
        unique=False,
    )
    op.create_index(
        "ix_predictions_patient_uncertainty_id",
        "predictions",
        ["patient_id", "uncertainty", "prediction_id"],
        unique=False,
    )
    _create_trigram_index(
        "ix_predictions_disease_trgm",
        "predictions",
        "predicted_disease",
    )

    op.drop_index(
        "ix_audit_logs_doctor_timestamp",
        table_name="audit_logs",
    )
    op.drop_index(
        "ix_audit_logs_doctor_action_timestamp",
        table_name="audit_logs",
    )
    op.create_index(
        "ix_audit_logs_doctor_timestamp",
        "audit_logs",
        ["doctor_id", sa.text("timestamp DESC"), sa.text("id DESC")],
        unique=False,
    )
    op.create_index(
        "ix_audit_logs_doctor_action_timestamp",
        "audit_logs",
        [
            "doctor_id",
            "action",
            sa.text("timestamp DESC"),
            sa.text("id DESC"),
        ],
        unique=False,
    )
    op.create_index(
        "ix_audit_logs_doctor_resource_timestamp",
        "audit_logs",
        [
            "doctor_id",
            "resource",
            sa.text("timestamp DESC"),
            sa.text("id DESC"),
        ],
        unique=False,
    )
    _create_trigram_index("ix_audit_logs_action_trgm", "audit_logs", "action")
    _create_trigram_index("ix_audit_logs_resource_trgm", "audit_logs", "resource")
    _create_trigram_index(
        "ix_audit_logs_resource_id_trgm",
        "audit_logs",
        "resource_id",
    )
    _create_trigram_index(
        "ix_audit_logs_ip_address_trgm",
        "audit_logs",
        "ip_address",
    )
    _create_trigram_index(
        "ix_audit_logs_user_agent_trgm",
        "audit_logs",
        "user_agent",
    )

    op.create_index(
        "ix_prediction_reports_generated_at_id",
        "prediction_reports",
        [sa.text("generated_at DESC"), sa.text("report_id DESC")],
        unique=False,
    )
    _create_trigram_index(
        "ix_prediction_reports_filename_trgm",
        "prediction_reports",
        "filename",
    )


def downgrade() -> None:
    op.drop_index(
        "ix_prediction_reports_filename_trgm",
        table_name="prediction_reports",
    )
    op.drop_index(
        "ix_prediction_reports_generated_at_id",
        table_name="prediction_reports",
    )

    for index_name in (
        "ix_audit_logs_user_agent_trgm",
        "ix_audit_logs_ip_address_trgm",
        "ix_audit_logs_resource_id_trgm",
        "ix_audit_logs_resource_trgm",
        "ix_audit_logs_action_trgm",
        "ix_audit_logs_doctor_resource_timestamp",
        "ix_audit_logs_doctor_action_timestamp",
        "ix_audit_logs_doctor_timestamp",
    ):
        op.drop_index(index_name, table_name="audit_logs")
    op.create_index(
        "ix_audit_logs_doctor_timestamp",
        "audit_logs",
        ["doctor_id", "timestamp"],
        unique=False,
    )
    op.create_index(
        "ix_audit_logs_doctor_action_timestamp",
        "audit_logs",
        ["doctor_id", "action", "timestamp"],
        unique=False,
    )

    op.drop_index("ix_predictions_disease_trgm", table_name="predictions")
    op.drop_index("ix_predictions_patient_uncertainty_id", table_name="predictions")
    op.drop_index("ix_predictions_patient_confidence_id", table_name="predictions")
    op.drop_index("ix_predictions_patient_created_at_id", table_name="predictions")
    op.create_index(
        "ix_predictions_patient_id",
        "predictions",
        ["patient_id"],
        unique=False,
    )
    op.create_index(
        "ix_predictions_patient_id_created_at",
        "predictions",
        ["patient_id", "created_at"],
        unique=False,
    )

    for index_name in (
        "ix_patients_phone_trgm",
        "ix_patients_email_trgm",
        "ix_patients_patient_id_trgm",
        "ix_patients_name_trgm",
        "ix_patients_doctor_gender_age",
        "ix_patients_doctor_name_id",
        "ix_patients_doctor_updated_at_id",
        "ix_patients_doctor_created_at_id",
    ):
        op.drop_index(index_name, table_name="patients")
    op.create_index(
        "ix_patients_doctor_id",
        "patients",
        ["doctor_id"],
        unique=False,
    )
