import unittest
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy.dialects import postgresql

from app.auth.dependencies import get_current_doctor
from app.models.prediction import Prediction
from app.models.user import User, UserRole
from app.schemas.patient import PatientCreate
from app.schemas.prediction import PredictionCreate
from app.services.analytics_service import get_dashboard_analytics
from app.services.patient_service import create_patient, get_patient, list_patients
from app.services.prediction_service import (
    create_prediction,
    get_prediction,
    list_predictions,
)
from app.utils.disease_labels import DISEASE_LABELS
from app.services.report_service import (
    PredictionNotFoundError,
    ReportNotFoundError,
    create_prediction_report,
    get_prediction_report,
)


class _EmptyScalars:
    def all(self) -> list[object]:
        return []


class _Result:
    def mappings(self) -> "_Result":
        return self

    def one(self) -> dict[str, object]:
        return {
            "total_patients": 0,
            "total_predictions": 0,
            "predictions_today": 0,
            "predictions_this_month": 0,
            "average_confidence": None,
            "average_uncertainty": None,
        }

    def all(self) -> list[object]:
        return []

    def scalar_one_or_none(self) -> None:
        return None

    def one_or_none(self) -> None:
        return None


class _FakeSession:
    def __init__(self, scalar_values: list[object] | None = None) -> None:
        self.statements = []
        self.added = []
        self.scalar_values = iter(scalar_values or [])

    async def scalar(self, statement: object) -> object | None:
        self.statements.append(statement)
        return next(self.scalar_values, None)

    async def scalars(self, statement: object) -> _EmptyScalars:
        self.statements.append(statement)
        return _EmptyScalars()

    async def execute(self, statement: object) -> _Result:
        self.statements.append(statement)
        return _Result()

    def add(self, instance: object) -> None:
        self.added.append(instance)

    async def commit(self) -> None:
        return None

    async def refresh(self, instance: object) -> None:
        return None


class DoctorScopingTests(unittest.IsolatedAsyncioTestCase):
    def assert_scoped(self, statements: list[object], doctor_id: object) -> None:
        self.assertTrue(statements)
        for statement in statements:
            compiled = statement.compile(dialect=postgresql.dialect())
            self.assertIn(doctor_id, compiled.params.values())

    async def test_only_doctors_pass_the_data_access_dependency(self) -> None:
        doctor = User(
            id=uuid4(),
            full_name="Doctor",
            email="doctor@example.com",
            password_hash="hash",
            role=UserRole.DOCTOR.value,
        )
        admin = User(
            id=uuid4(),
            full_name="Admin",
            email="admin@example.com",
            password_hash="hash",
            role=UserRole.ADMIN.value,
        )

        self.assertIs(await get_current_doctor(doctor), doctor)
        with self.assertRaises(HTTPException) as raised:
            await get_current_doctor(admin)
        self.assertEqual(raised.exception.status_code, 403)

    async def test_patient_create_and_reads_are_doctor_scoped(self) -> None:
        doctor_id = uuid4()
        db = _FakeSession([None, None, 0])
        patient = await create_patient(
            db,
            doctor_id,
            PatientCreate(
                patient_id="P-1",
                name="Example",
                age=40,
                gender="Other",
            ),
        )
        self.assertEqual(patient.doctor_id, doctor_id)
        await get_patient(db, doctor_id, patient.id)
        await list_patients(
            db,
            doctor_id=doctor_id,
            search=None,
            page=1,
            page_size=20,
        )
        self.assert_scoped(db.statements, doctor_id)

    async def test_prediction_create_and_reads_are_doctor_scoped(self) -> None:
        doctor_id, patient_id = uuid4(), uuid4()
        db = _FakeSession([patient_id, None, 0])
        prediction = await create_prediction(
            db,
            doctor_id,
            PredictionCreate(
                patient_id=patient_id,
                predicted_disease=DISEASE_LABELS[0],
                confidence=0.9,
                uncertainty=0.1,
                image_path="temporary://example",
            ),
        )
        self.assertEqual(prediction.patient_id, patient_id)
        self.assertEqual(prediction.source, "Manual")
        self.assertIsNone(prediction.ai_model_version)
        self.assertIsNone(prediction.inference_time_ms)
        self.assertFalse(prediction.gradcam_available)
        await get_prediction(db, doctor_id, prediction.prediction_id)
        await list_predictions(
            db,
            doctor_id=doctor_id,
            patient_id=None,
            page=1,
            page_size=20,
        )
        self.assert_scoped(db.statements, doctor_id)

    async def test_report_create_and_download_are_doctor_scoped(self) -> None:
        doctor_id = uuid4()
        db = _FakeSession()
        with self.assertRaises(PredictionNotFoundError):
            await create_prediction_report(db, doctor_id, uuid4())
        with self.assertRaises(ReportNotFoundError):
            await get_prediction_report(db, doctor_id, uuid4())
        self.assert_scoped(db.statements, doctor_id)

    async def test_analytics_queries_are_doctor_scoped(self) -> None:
        doctor_id = uuid4()
        db = _FakeSession()
        await get_dashboard_analytics(db, doctor_id)
        self.assert_scoped(db.statements, doctor_id)

    def test_prediction_has_indexes_for_requested_query_fields(self) -> None:
        indexed_fields = {
            tuple(column.name for column in index.columns)
            for index in Prediction.__table__.indexes
        }
        self.assertIn(
            ("patient_id", "created_at", "prediction_id"),
            indexed_fields,
        )
        self.assertIn(("created_at",), indexed_fields)
        self.assertIn(("predicted_disease",), indexed_fields)


if __name__ == "__main__":
    unittest.main()
