import unittest
from datetime import datetime, timezone
from io import BytesIO
from uuid import uuid4

from PIL import Image

from app.services.report_pdf import ReportData, build_report_pdf
from app.services.report_service import _fetch_remote_image
from app.utils.disease_labels import DISEASE_LABELS


def _png(color: tuple[int, int, int]) -> bytes:
    buffer = BytesIO()
    Image.new("RGB", (120, 90), color).save(buffer, format="PNG")
    return buffer.getvalue()


def _report_data(**overrides: object) -> ReportData:
    values: dict[str, object] = {
        "report_id": uuid4(),
        "doctor_name": "Dr. Asha Rao",
        "doctor_email": "asha.rao@example.org",
        "patient_details": [
            ("Patient ID", "P-42"),
            ("Name", "Jo <Smith> & Co"),
            ("Age", "36"),
            ("Gender", "Female"),
            ("Phone", ""),
            ("Email", "jo@example.com"),
            ("Address", "1 Main St\nSpringfield"),
        ],
        "prediction_id": str(uuid4()),
        "predicted_disease": DISEASE_LABELS[7],
        "prediction_source": "AI",
        "model_version": "lungxai-test-v1",
        "inference_time_ms": 125.4,
        "confidence": 0.91,
        "uncertainty": 0.07,
        "probabilities": {
            label: (0.91 if index == 7 else 0.09 / 14)
            for index, label in enumerate(DISEASE_LABELS)
        },
        "predicted_at": datetime(2026, 12, 4, 3, 30, tzinfo=timezone.utc),
        "generated_at": datetime(2026, 12, 4, 4, 0, tzinfo=timezone.utc),
        "xray_image": _png((90, 90, 90)),
        "gradcam_image": _png((200, 60, 30)),
        "gradcam_was_provided": True,
    }
    values.update(overrides)
    return ReportData(**values)  # type: ignore[arg-type]


class ReportPdfTests(unittest.TestCase):
    def test_full_report_renders_a_pdf(self) -> None:
        pdf = build_report_pdf(_report_data())
        self.assertTrue(pdf.startswith(b"%PDF"))

    def test_missing_images_and_probabilities_fall_back_to_placeholders(self) -> None:
        pdf = build_report_pdf(
            _report_data(
                xray_image=None,
                gradcam_image=None,
                gradcam_was_provided=False,
                probabilities=None,
            )
        )
        self.assertTrue(pdf.startswith(b"%PDF"))

    def test_corrupt_images_do_not_break_the_report(self) -> None:
        pdf = build_report_pdf(
            _report_data(xray_image=b"not an image", gradcam_image=b"garbage")
        )
        self.assertTrue(pdf.startswith(b"%PDF"))

    def test_large_probability_table_and_metadata_render(self) -> None:
        probabilities = {label: 1 / 15 for label in DISEASE_LABELS}
        pdf = build_report_pdf(
            _report_data(
                probabilities=probabilities,
                xray_image=None,
                gradcam_image=None,
            )
        )
        self.assertTrue(pdf.startswith(b"%PDF"))

    def test_legacy_report_data_without_optional_model_metadata_renders(self) -> None:
        pdf = build_report_pdf(
            _report_data(
                doctor_email=None,
                prediction_source="Manual",
                model_version=None,
                inference_time_ms=None,
            )
        )
        self.assertTrue(pdf.startswith(b"%PDF"))

    def test_remote_images_are_only_fetched_from_allowed_https_hosts(self) -> None:
        self.assertIsNone(_fetch_remote_image("temporary://abc", "cdn.example.com"))
        self.assertIsNone(_fetch_remote_image("http://cdn.example.com/a.png", "cdn.example.com"))
        self.assertIsNone(_fetch_remote_image("https://evil.example.com/a.png", "cdn.example.com"))
        self.assertIsNone(_fetch_remote_image("https://cdn.example.com/a.png", ""))


if __name__ == "__main__":
    unittest.main()
