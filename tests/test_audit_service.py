import unittest
from datetime import date, datetime, timezone
from uuid import uuid4

from sqlalchemy.dialects import postgresql

from app.models.audit_log import AuditLog
from app.services.audit_service import (
    AuditAction,
    AuditContext,
    InvalidAuditListQueryError,
    list_audit_logs,
    record_audit_log,
)


class _Result:
    def __init__(self, rows: list[tuple[AuditLog, int]]) -> None:
        self.rows = rows

    def all(self) -> list[tuple[AuditLog, int]]:
        return self.rows


class _FakeSession:
    def __init__(self, rows: list[tuple[AuditLog, int]] | None = None) -> None:
        self.rows = rows or []
        self.items: list[AuditLog] = []
        self.statements = []
        self.flush_count = 0

    def add(self, item: AuditLog) -> None:
        self.items.append(item)

    async def flush(self) -> None:
        self.flush_count += 1

    async def execute(self, statement: object) -> _Result:
        self.statements.append(statement)
        return _Result(self.rows)

    async def scalar(self, statement: object) -> int:
        self.statements.append(statement)
        return 0


class AuditServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_record_audit_log_flushes_a_bounded_event(self) -> None:
        db = _FakeSession()
        doctor_id = uuid4()
        resource_id = uuid4()
        context = AuditContext(
            ip_address="192.0.2.10",
            user_agent="A" * 600,
        )

        await record_audit_log(
            db,
            doctor_id=doctor_id,
            action=AuditAction.PATIENT_CREATED,
            resource="patient",
            resource_id=resource_id,
            context=context,
        )

        self.assertEqual(len(db.items), 1)
        self.assertEqual(db.items[0].doctor_id, doctor_id)
        self.assertEqual(db.items[0].action, "patient.created")
        self.assertEqual(db.items[0].resource, "patient")
        self.assertEqual(db.items[0].resource_id, str(resource_id))
        self.assertEqual(len(db.items[0].user_agent), 512)
        self.assertEqual(db.flush_count, 1)

    async def test_list_audit_logs_filters_by_doctor_and_sorts_newest_first(self) -> None:
        doctor_id = uuid4()
        event = AuditLog(
            id=uuid4(),
            doctor_id=doctor_id,
            action=AuditAction.PATIENT_CREATED.value,
            resource="patient",
            resource_id=str(uuid4()),
            ip_address="192.0.2.10",
            user_agent="Example Browser",
            timestamp=datetime(2026, 12, 4, tzinfo=timezone.utc),
        )
        db = _FakeSession([(event, 21)])

        items, total, total_pages = await list_audit_logs(
            db,
            doctor_id=doctor_id,
            page=2,
            page_size=10,
            date_from=date(2026, 12, 1),
            date_to=date(2026, 12, 5),
            action=AuditAction.PATIENT_CREATED,
            search="patient",
        )

        self.assertEqual(items[0].id, event.id)
        self.assertEqual((total, total_pages), (21, 3))
        compiled = db.statements[0].compile(dialect=postgresql.dialect())
        sql = str(compiled)
        self.assertIn("audit_logs.doctor_id =", sql)
        self.assertIn("audit_logs.action =", sql)
        self.assertIn("audit_logs.timestamp >=", sql)
        self.assertIn("audit_logs.timestamp <", sql)
        self.assertIn(
            "ORDER BY audit_logs.timestamp DESC, audit_logs.id DESC",
            sql,
        )
        self.assertIn(doctor_id, compiled.params.values())
        self.assertIn("%patient%", compiled.params.values())

    async def test_invalid_date_range_is_rejected_without_querying(self) -> None:
        db = _FakeSession()

        with self.assertRaisesRegex(
            InvalidAuditListQueryError,
            "date_from must be on or before date_to",
        ):
            await list_audit_logs(
                db,
                doctor_id=uuid4(),
                date_from=date(2026, 12, 5),
                date_to=date(2026, 12, 1),
            )

        self.assertEqual(db.statements, [])

    async def test_audit_sort_can_be_selected_with_stable_tie_breakers(self) -> None:
        db = _FakeSession()

        await list_audit_logs(
            db,
            doctor_id=uuid4(),
            sort_by="action",
            sort_order="asc",
        )

        compiled = db.statements[0].compile(dialect=postgresql.dialect())
        self.assertIn(
            "ORDER BY audit_logs.action ASC, audit_logs.timestamp DESC, audit_logs.id DESC",
            str(compiled),
        )


if __name__ == "__main__":
    unittest.main()
