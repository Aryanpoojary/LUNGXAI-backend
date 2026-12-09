"""Use the NIH ChestX-ray14 15-class prediction taxonomy."""

from alembic import op
import sqlalchemy as sa

from app.utils.disease_labels import DISEASE_INDEX, DISEASE_LABELS

revision = "20261206_15"
down_revision = "20261205_14"
branch_labels = None
depends_on = None


def upgrade() -> None:
    connection = op.get_bind()
    predictions = sa.table(
        "predictions",
        sa.column("predicted_disease", sa.String()),
    )
    invalid_labels = connection.execute(
        sa.select(predictions.c.predicted_disease)
        .distinct()
        .where(predictions.c.predicted_disease.not_in(DISEASE_LABELS))
    ).scalars().all()
    if invalid_labels:
        labels = ", ".join(sorted(invalid_labels))
        raise RuntimeError(
            "Cannot apply NIH disease-label migration: predictions contain "
            f"unsupported labels ({labels}). Resolve these records explicitly "
            "before retrying; no prediction data was changed."
        )

    op.add_column(
        "predictions",
        sa.Column("class_index", sa.Integer(), nullable=True),
    )
    prediction_table = sa.table(
        "predictions",
        sa.column("predicted_disease", sa.String()),
        sa.column("class_index", sa.Integer()),
    )
    class_index = sa.case(
        DISEASE_INDEX,
        value=prediction_table.c.predicted_disease,
    )
    connection.execute(
        sa.update(prediction_table).values(class_index=class_index)
    )
    op.alter_column("predictions", "class_index", nullable=False)

    valid_class_label_pairs = " OR ".join(
        f"(class_index = {index} AND predicted_disease = '{label}')"
        for label, index in DISEASE_INDEX.items()
    )
    op.create_check_constraint(
        op.f("ck_predictions_valid_disease_class_index"),
        "predictions",
        f"({valid_class_label_pairs})",
    )
    op.create_index(
        "ix_predictions_class_index",
        "predictions",
        ["class_index"],
    )


def downgrade() -> None:
    op.drop_index("ix_predictions_class_index", table_name="predictions")
    op.drop_constraint(
        op.f("ck_predictions_valid_disease_class_index"),
        "predictions",
        type_="check",
    )
    op.drop_column("predictions", "class_index")
