import unittest
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy.dialects import postgresql

from app.services.analytics_service import get_dashboard_analytics
from app.utils.disease_labels import DISEASE_LABELS


class _Result:
    def __init__(self, rows: list[dict[str, object]]) -> None:
        self.rows = rows

    def mappings(self) -> "_Result":
        return self

    def one(self) -> dict[str, object]:
        return self.rows[0]

    def all(self) -> list[dict[str, object]]:
        return self.rows


class _FakeSession:
    def __init__(self, results: list[list[dict[str, object]]]) -> None:
        self.results = iter(results)
        self.statements = []

    async def execute(self, statement: object) -> _Result:
        self.statements.append(statement)
        return _Result(next(self.results))


class AnalyticsServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_empty_database_returns_zeroes_and_no_averages(self) -> None:
        summary = {
            "total_patients": 0,
            "total_predictions": 0,
            "predictions_today": 0,
            "predictions_this_month": 0,
            "average_confidence": None,
            "average_uncertainty": None,
        }
        result = await get_dashboard_analytics(
            _FakeSession([[summary], [], []]), uuid4()
        )

        self.assertEqual(result.total_patients, 0)
        self.assertEqual(result.total_predictions, 0)
        self.assertEqual(result.predictions_today, 0)
        self.assertEqual(result.predictions_this_month, 0)
        self.assertIsNone(result.average_confidence)
        self.assertIsNone(result.average_uncertainty)
        self.assertEqual(
            [item.disease for item in result.disease_distribution],
            DISEASE_LABELS,
        )
        self.assertTrue(all(item.count == 0 for item in result.disease_distribution))
        self.assertIsNone(result.most_common_disease)
        self.assertEqual(result.top_diseases, [])
        self.assertEqual(result.recent_predictions, [])
        self.assertEqual(len(result.monthly_predictions), 12)

    async def test_populated_results_and_single_pass_summary_sql(self) -> None:
        recent = {
            "prediction_id": uuid4(),
            "patient_id": uuid4(),
            "patient_name": "Jo Smith",
            "predicted_disease": DISEASE_LABELS[7],
            "class_index": 7,
            "source": "AI",
            "prediction_source": "AI",
            "ai_model_version": "lungxai-test-v1",
            "model_version": "DenseNet121",
            "inference_time_ms": 125.4,
            "inference_time": 125.4,
            "confidence": 0.9,
            "uncertainty": 0.1,
            "gradcam_available": True,
            "created_at": datetime.now(timezone.utc),
        }
        month_start = datetime.now(timezone.utc).replace(
            day=1,
            hour=0,
            minute=0,
            second=0,
            microsecond=0,
        )
        db = _FakeSession(
            [
                [
                    {
                        "total_patients": 3,
                        "total_predictions": 5,
                        "predictions_today": 1,
                        "predictions_this_month": 4,
                        "average_confidence": 0.8,
                        "average_uncertainty": 0.2,
                    }
                ],
                [
                    {
                        "disease": DISEASE_LABELS[7],
                        "month": None,
                        "count": 5,
                        "disease_grouping": 0,
                    },
                    {
                        "disease": DISEASE_LABELS[0],
                        "month": None,
                        "count": 3,
                        "disease_grouping": 0,
                    },
                    {
                        "disease": None,
                        "month": month_start,
                        "count": 4,
                        "disease_grouping": 1,
                    },
                ],
                [recent],
            ]
        )
        result = await get_dashboard_analytics(db, uuid4())

        self.assertEqual(result.predictions_this_month, 4)
        self.assertEqual(result.disease_distribution[0].count, 5)
        self.assertEqual(
            len(result.disease_distribution),
            15,
        )
        self.assertEqual(result.most_common_disease.disease, DISEASE_LABELS[7])
        self.assertEqual(result.top_diseases[0].disease, DISEASE_LABELS[7])
        self.assertEqual(result.recent_predictions[0].patient_name, "Jo Smith")
        self.assertEqual(
            result.recent_predictions[0].source.value,
            "AI",
        )
        self.assertEqual(len(db.statements), 3)
        sql = str(db.statements[0].compile(dialect=postgresql.dialect()))
        self.assertEqual(sql.count("FILTER (WHERE"), 2)
        self.assertIn("avg(predictions.confidence)", sql)
        self.assertIn("SELECT count(patients.id)", sql)
        distribution_sql = str(
            db.statements[1].compile(dialect=postgresql.dialect())
        )
        self.assertIn("GROUPING SETS", distribution_sql)
        self.assertIn("grouping(predictions.predicted_disease)", distribution_sql)
        recent_sql = str(db.statements[2].compile(dialect=postgresql.dialect()))
        self.assertIn("LIMIT", recent_sql)


if __name__ == "__main__":
    unittest.main()
