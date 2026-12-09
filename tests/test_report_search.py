import unittest
from datetime import date, datetime, timezone
from uuid import uuid4

from sqlalchemy.dialects import postgresql

from app.services.report_service import (
    InvalidReportSearchQueryError,
    search_prediction_reports,
)
from app.utils.disease_labels import DISEASE_LABELS


class _Result:
    def __init__(self, rows: list[dict[str, object]]) -> None:
        self.rows = rows

    def mappings(self) -> "_Result":
        return self

    def all(self) -> list[dict[str, object]]:
        return self.rows


class _FakeSession:
    def __init__(
        self,
        rows: list[dict[str, object]] | None = None,
        count: int | None = None,
    ) -> None:
        self.rows = rows or []
        self.count = count
        self.statements: list[object] = []

    async def execute(self, statement: object) -> _Result:
        self.statements.append(statement)
        return _Result(self.rows)

    async def scalar(self, statement: object) -> int | None:
        self.statements.append(statement)
        return self.count


class ReportSearchTests(unittest.IsolatedAsyncioTestCase):
    async def test_report_search_is_scoped_filtered_sorted_and_metadata_only(self) -> None:
        doctor_id = uuid4()
        patient_id = uuid4()
        prediction_id = uuid4()
        report_id = uuid4()
        generated_at = datetime(2026, 12, 1, tzinfo=timezone.utc)
        db = _FakeSession(
            [
                {
                    "report_id": report_id,
                    "prediction_id": prediction_id,
                    "patient_id": patient_id,
                    "patient_identifier": "P-42",
                    "patient_name": "Alex Morgan",
                    "predicted_disease": DISEASE_LABELS[7],
                    "class_index": 7,
                    "confidence": 0.94,
                    "uncertainty": 0.06,
                    "source": "AI",
                    "ai_model_version": "DenseNet121",
                    "inference_time_ms": 125.4,
                    "filename": "prediction-report.pdf",
                    "content_type": "application/pdf",
                    "file_size_bytes": 2048,
                    "generated_at": generated_at,
                    "total_count": 1,
                }
            ]
        )

        items, total, total_pages = await search_prediction_reports(
            db,
            doctor_id=doctor_id,
            patient_id=patient_id,
            search="Alex_%",
            date_from=date(2026, 12, 1),
            date_to=date(2026, 12, 31),
            page=1,
            page_size=20,
            sort_by="patient_name",
            sort_order="asc",
        )

        self.assertEqual(items[0].report_id, report_id)
        self.assertEqual((total, total_pages), (1, 1))
        self.assertEqual(len(db.statements), 1)
        compiled = db.statements[0].compile(dialect=postgresql.dialect())
        sql = str(compiled)
        self.assertIn("patients.doctor_id =", sql)
        self.assertIn("patients.id =", sql)
        self.assertIn("prediction_reports.generated_at >=", sql)
        self.assertIn("prediction_reports.generated_at <", sql)
        self.assertIn("ORDER BY patients.name ASC, prediction_reports.report_id ASC", sql)
        self.assertIn("%Alex\\_\\%%", compiled.params.values())
        self.assertNotIn("pdf_data", sql)

    async def test_invalid_date_range_is_rejected_before_querying(self) -> None:
        db = _FakeSession()

        with self.assertRaisesRegex(
            InvalidReportSearchQueryError,
            "date_from must be on or before date_to",
        ):
            await search_prediction_reports(
                db,
                doctor_id=uuid4(),
                date_from=date(2026, 12, 31),
                date_to=date(2026, 12, 1),
            )

        self.assertEqual(db.statements, [])


if __name__ == "__main__":
    unittest.main()
