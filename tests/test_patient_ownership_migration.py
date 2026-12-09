import importlib.util
import unittest
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


MIGRATION_PATH = (
    Path(__file__).resolve().parents[1]
    / "migrations"
    / "versions"
    / "20261204_10_enforce_patient_doctor_ownership.py"
)
SPEC = importlib.util.spec_from_file_location(
    "patient_doctor_ownership_migration",
    MIGRATION_PATH,
)
if SPEC is None or SPEC.loader is None:
    raise RuntimeError(f"Unable to load migration at {MIGRATION_PATH}")

MIGRATION = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MIGRATION)


class _Result:
    def __init__(self, value: int) -> None:
        self.value = value

    def scalar_one(self) -> int:
        return self.value


class _Connection:
    def __init__(self, invalid_owner_count: int = 0) -> None:
        self.invalid_owner_count = invalid_owner_count

    def execute(self, statement: object) -> _Result:
        return _Result(self.invalid_owner_count)


class _Inspector:
    def get_columns(self, table_name: str) -> list[dict[str, object]]:
        return [{"name": "doctor_id", "nullable": True}]

    def get_foreign_keys(self, table_name: str) -> list[dict[str, object]]:
        return []

    def get_indexes(self, table_name: str) -> list[dict[str, object]]:
        return []

    def get_unique_constraints(
        self,
        table_name: str,
    ) -> list[dict[str, object]]:
        return [{"name": "uq_patients_patient_id", "column_names": ["patient_id"]}]


class PatientOwnershipMigrationTests(unittest.TestCase):
    def test_upgrade_requires_manual_mapping_before_enforcing_not_null(self) -> None:
        connection = _Connection(invalid_owner_count=3)
        operations = SimpleNamespace(get_bind=lambda: connection)

        with (
            patch.object(MIGRATION, "op", operations),
            patch.object(MIGRATION.sa, "inspect", return_value=_Inspector()),
        ):
            with self.assertRaisesRegex(
                RuntimeError,
                "3 patient record\\(s\\).*Manually map every affected patient",
            ):
                MIGRATION.upgrade()

    def test_upgrade_enforces_ownership_after_mapping_is_complete(self) -> None:
        connection = _Connection()
        operations: list[tuple[str, tuple[object, ...], dict[str, object]]] = []

        def record(name: str) -> Callable[..., None]:
            def operation(*args: object, **kwargs: object) -> None:
                operations.append((name, args, kwargs))

            return operation

        operation_proxy = SimpleNamespace(
            get_bind=lambda: connection,
            f=lambda name: name,
            alter_column=record("alter_column"),
            create_foreign_key=record("create_foreign_key"),
            create_index=record("create_index"),
            drop_constraint=record("drop_constraint"),
            create_unique_constraint=record("create_unique_constraint"),
        )
        with (
            patch.object(MIGRATION, "op", operation_proxy),
            patch.object(MIGRATION.sa, "inspect", return_value=_Inspector()),
        ):
            MIGRATION.upgrade()

        self.assertEqual(
            [name for name, _, _ in operations],
            [
                "alter_column",
                "create_foreign_key",
                "create_index",
                "drop_constraint",
                "create_unique_constraint",
            ],
        )


if __name__ == "__main__":
    unittest.main()
