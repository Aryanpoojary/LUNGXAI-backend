import unittest
from datetime import date, datetime, time, timezone
from uuid import uuid4

from sqlalchemy.dialects import postgresql

from app.models.patient import Patient
from app.schemas.patient import PatientCreate, PatientUpdate
from app.services.patient_service import (
    InvalidPatientListQueryError,
    list_patients,
)


class _Result:
    def __init__(self, rows: list[tuple[Patient, int]]) -> None:
        self.rows = rows

    def all(self) -> list[tuple[Patient, int]]:
        return self.rows


class _FakeSession:
    def __init__(
        self,
        rows: list[tuple[Patient, int]] | None = None,
        count: int | None = None,
    ) -> None:
        self.rows = rows or []
        self.count = count
        self.statements = []

    async def execute(self, statement: object) -> _Result:
        self.statements.append(statement)
        return _Result(self.rows)

    async def scalar(self, statement: object) -> int | None:
        self.statements.append(statement)
        return self.count


class PatientListingTests(unittest.IsolatedAsyncioTestCase):
    async def test_filters_sort_and_page_use_a_single_window_count_query(self) -> None:
        doctor_id = uuid4()
        patient = Patient(
            id=uuid4(),
            doctor_id=doctor_id,
            patient_id="P-42",
            name="Jo_% Smith",
            age=36,
            gender="Female",
            phone=None,
            email=None,
            address=None,
        )
        db = _FakeSession([(patient, 25)])

        items, total, total_pages = await list_patients(
            db,
            doctor_id=doctor_id,
            search="P_%",
            name="Jo_%",
            patient_id="P-42",
            gender="Female",
            min_age=30,
            max_age=40,
            page=2,
            page_size=10,
            sort_by="age",
            sort_order="asc",
        )

        self.assertEqual(items, [patient])
        self.assertEqual((total, total_pages), (25, 3))
        self.assertEqual(len(db.statements), 1)
        compiled = db.statements[0].compile(dialect=postgresql.dialect())
        sql = str(compiled)
        self.assertIn("count(*) OVER", sql)
        self.assertIn("patients.doctor_id", sql)
        self.assertIn("patients.patient_id =", sql)
        self.assertIn("patients.age >=", sql)
        self.assertIn("patients.age <=", sql)
        self.assertIn("ORDER BY patients.age ASC, patients.id ASC", sql)
        self.assertIn(doctor_id, compiled.params.values())
        self.assertIn("%P\\_\\%%", compiled.params.values())
        self.assertIn("%Jo\\_\\%%", compiled.params.values())

    async def test_empty_page_falls_back_to_filtered_total_count(self) -> None:
        db = _FakeSession(count=23)
        items, total, total_pages = await list_patients(
            db,
            doctor_id=uuid4(),
            search=None,
            page=4,
            page_size=10,
        )

        self.assertEqual(items, [])
        self.assertEqual((total, total_pages), (23, 3))
        self.assertEqual(len(db.statements), 2)

    async def test_created_date_filters_are_inclusive_by_day(self) -> None:
        db = _FakeSession()

        await list_patients(
            db,
            doctor_id=uuid4(),
            search=None,
            page=1,
            page_size=20,
            date_from=date(2026, 1, 1),
            date_to=date(2026, 1, 31),
        )

        compiled = db.statements[0].compile(dialect=postgresql.dialect())
        sql = str(compiled)
        self.assertIn("patients.created_at >=", sql)
        self.assertIn("patients.created_at <", sql)
        self.assertIn(
            datetime.combine(date(2026, 2, 1), time.min, tzinfo=timezone.utc),
            compiled.params.values(),
        )

    async def test_conflicting_age_filters_and_deep_offsets_are_rejected(self) -> None:
        db = _FakeSession()
        with self.assertRaisesRegex(
            InvalidPatientListQueryError,
            "either age or an age range",
        ):
            await list_patients(
                db,
                doctor_id=uuid4(),
                search=None,
                age=35,
                min_age=30,
                page=1,
                page_size=20,
            )
        with self.assertRaisesRegex(InvalidPatientListQueryError, "too deep"):
            await list_patients(
                db,
                doctor_id=uuid4(),
                search=None,
                page=100_002,
                page_size=10,
            )
        self.assertEqual(db.statements, [])

    def test_patient_input_validation_matches_supported_gender_values(self) -> None:
        patient = PatientCreate(
            patient_id=" P-1 ",
            name=" Example ",
            age=40,
            gender="female",
            phone="+1 (555) 123-4567",
        )
        self.assertEqual(patient.gender, "Female")
        self.assertEqual(patient.patient_id, "P-1")

        with self.assertRaises(ValueError):
            PatientCreate(
                patient_id="P-2",
                name="Example",
                age=131,
                gender="Other",
            )
        with self.assertRaises(ValueError):
            PatientCreate(
                patient_id="P-3",
                name="Example",
                age=40,
                gender="Unknown",
            )
        with self.assertRaises(ValueError):
            PatientCreate(
                patient_id="P-4",
                name="Example",
                age=40,
                gender="Other",
                phone="123",
            )
        with self.assertRaises(ValueError):
            PatientUpdate(name=None)


if __name__ == "__main__":
    unittest.main()
