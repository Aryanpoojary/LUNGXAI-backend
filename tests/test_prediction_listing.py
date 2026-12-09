import unittest
from datetime import date, datetime, time, timezone
from uuid import uuid4

from sqlalchemy.dialects import postgresql

from app.models.prediction import Prediction
from app.schemas.prediction import PredictionRead, PredictionSource
from app.services.prediction_service import (
    InvalidPredictionListQueryError,
    list_predictions,
)
from app.utils.disease_labels import DISEASE_LABELS


class _Result:
    def __init__(self, rows: list[tuple[Prediction, int]]) -> None:
        self.rows = rows

    def all(self) -> list[tuple[Prediction, int]]:
        return self.rows


class _FakeSession:
    def __init__(
        self,
        rows: list[tuple[Prediction, int]] | None = None,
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


class PredictionListingTests(unittest.IsolatedAsyncioTestCase):
    def test_prediction_read_exposes_backward_compatible_metadata(self) -> None:
        prediction = Prediction(
            prediction_id=uuid4(),
            patient_id=uuid4(),
            predicted_disease=DISEASE_LABELS[0],
            class_index=0,
            confidence=0.95,
            uncertainty=0.05,
            source=PredictionSource.MANUAL.value,
            ai_model_version=None,
            inference_time_ms=None,
            gradcam_available=False,
            gradcam_path=None,
            image_path="manual://entry",
            created_at=datetime(2026, 12, 5, tzinfo=timezone.utc),
        )

        response = PredictionRead.model_validate(prediction)

        self.assertEqual(response.source, PredictionSource.MANUAL)
        self.assertIsNone(response.ai_model_version)
        self.assertIsNone(response.inference_time_ms)
        self.assertFalse(response.gradcam_available)
        self.assertEqual(response.created_at, prediction.created_at)

    async def test_filters_sort_and_ownership_use_a_single_window_count_query(self) -> None:
        doctor_id = uuid4()
        patient_id = uuid4()
        prediction = Prediction(
            prediction_id=uuid4(),
            patient_id=patient_id,
            predicted_disease=DISEASE_LABELS[7],
            class_index=7,
            confidence=0.9,
            uncertainty=0.1,
            image_path="scan.png",
        )
        db = _FakeSession([(prediction, 25)])

        items, total, total_pages = await list_predictions(
            db,
            doctor_id=doctor_id,
            patient_id=patient_id,
            search="Jo_%",
            disease=DISEASE_LABELS[7],
            source=PredictionSource.AI,
            min_confidence=0.5,
            max_confidence=0.95,
            date_from=date(2026, 1, 1),
            date_to=date(2026, 1, 31),
            page=2,
            page_size=10,
            sort_by="confidence",
            sort_order="asc",
        )

        self.assertEqual(items, [prediction])
        self.assertEqual((total, total_pages), (25, 3))
        self.assertEqual(len(db.statements), 1)
        compiled = db.statements[0].compile(dialect=postgresql.dialect())
        sql = str(compiled)
        self.assertIn("count(*) OVER", sql)
        self.assertIn("patients.doctor_id =", sql)
        self.assertIn("predictions.patient_id =", sql)
        self.assertIn("predictions.predicted_disease =", sql)
        self.assertIn("predictions.source =", sql)
        self.assertIn("predictions.confidence >=", sql)
        self.assertIn("predictions.confidence <=", sql)
        self.assertIn("predictions.created_at >=", sql)
        self.assertIn("predictions.created_at <", sql)
        self.assertIn("ORDER BY predictions.confidence ASC, predictions.prediction_id ASC", sql)
        self.assertIn(doctor_id, compiled.params.values())
        self.assertIn("%Jo\\_\\%%", compiled.params.values())

    async def test_empty_page_falls_back_to_filtered_total_count(self) -> None:
        db = _FakeSession(count=23)
        items, total, total_pages = await list_predictions(
            db, doctor_id=uuid4(), patient_id=None, page=4, page_size=10
        )

        self.assertEqual(items, [])
        self.assertEqual((total, total_pages), (23, 3))
        self.assertEqual(len(db.statements), 2)

    async def test_maximum_date_to_does_not_overflow(self) -> None:
        db = _FakeSession(count=0)

        await list_predictions(
            db,
            doctor_id=uuid4(),
            patient_id=None,
            page=1,
            page_size=10,
            date_to=date.max,
        )

        compiled = db.statements[0].compile(dialect=postgresql.dialect())
        self.assertIn("predictions.created_at <=", str(compiled))
        self.assertIn(
            datetime.combine(date.max, time.max, tzinfo=timezone.utc),
            compiled.params.values(),
        )

    async def test_invalid_filters_are_rejected_before_querying(self) -> None:
        db = _FakeSession()
        invalid_queries = [
            {"min_confidence": 0.9, "max_confidence": 0.1},
            {"min_confidence": 1.5},
            {"date_from": date(2026, 2, 1), "date_to": date(2026, 1, 1)},
            {"disease": "  "},
            {"disease": "unsupported label"},
            {"page": 100_002, "page_size": 10},
        ]
        for extra in invalid_queries:
            with self.subTest(extra=extra):
                params = {"page": 1, "page_size": 10, **extra}
                with self.assertRaises(InvalidPredictionListQueryError):
                    await list_predictions(
                        db, doctor_id=uuid4(), patient_id=None, **params
                    )
        self.assertEqual(db.statements, [])


if __name__ == "__main__":
    unittest.main()
