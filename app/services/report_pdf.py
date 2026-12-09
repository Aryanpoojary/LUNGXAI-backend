from dataclasses import dataclass
from datetime import datetime, timezone
from html import escape
from io import BytesIO
from pathlib import Path
from threading import Lock
from uuid import UUID

import reportlab
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    Flowable,
    Frame,
    Image as ReportImage,
    KeepTogether,
    PageTemplate,
    Paragraph,
    BaseDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from app.utils.disease_labels import DISEASE_INDEX, DISEASE_LABELS

MAX_REPORT_IMAGE_PIXELS = 20_000_000
REPORT_FONT = "LungXAI-Vera"
REPORT_BOLD_FONT = "LungXAI-Vera-Bold"

PAGE_WIDTH, _ = A4
MARGIN = 19 * mm
CONTENT_WIDTH = PAGE_WIDTH - 2 * MARGIN
THUMBNAIL_COLUMN_WIDTH = 52 * mm

NAVY = colors.HexColor("#183B56")
TEAL = colors.HexColor("#1F7A8C")
LIGHT_FILL = colors.HexColor("#F0F5F8")
BORDER = colors.HexColor("#C8D4DE")
MUTED = colors.HexColor("#5B6B79")
PALE_TEAL = colors.HexColor("#E6F2F4")

_FONT_LOCK = Lock()
_FONTS_REGISTERED = False


@dataclass(frozen=True)
class ReportData:
    report_id: UUID
    doctor_name: str
    patient_details: list[tuple[str, str]]
    prediction_id: str
    predicted_disease: str
    confidence: float
    uncertainty: float
    probabilities: dict[str, float] | None
    predicted_at: datetime
    generated_at: datetime
    xray_image: bytes | None
    gradcam_image: bytes | None
    gradcam_was_provided: bool
    doctor_email: str | None = None
    prediction_source: str = "Manual"
    model_version: str | None = None
    inference_time_ms: float | None = None


def format_utc(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def _register_report_fonts() -> None:
    global _FONTS_REGISTERED
    if _FONTS_REGISTERED:
        return

    with _FONT_LOCK:
        if _FONTS_REGISTERED:
            return
        font_directory = Path(reportlab.__file__).parent / "fonts"
        pdfmetrics.registerFont(TTFont(REPORT_FONT, str(font_directory / "Vera.ttf")))
        pdfmetrics.registerFont(
            TTFont(REPORT_BOLD_FONT, str(font_directory / "VeraBd.ttf"))
        )
        pdfmetrics.registerFontFamily(
            REPORT_FONT,
            normal=REPORT_FONT,
            bold=REPORT_BOLD_FONT,
            italic=REPORT_FONT,
            boldItalic=REPORT_BOLD_FONT,
        )
        _FONTS_REGISTERED = True


def _text(value: str, style: ParagraphStyle) -> Paragraph:
    return Paragraph(escape(value).replace("\n", "<br/>"), style)


class _PlaceholderBox(Flowable):
    """Dashed frame with centered text, used where no image is available."""

    def __init__(self, width: float, height: float, title: str, subtitle: str = "") -> None:
        super().__init__()
        self.width = width
        self.height = height
        self.title = title
        self.subtitle = subtitle

    def wrap(self, _available_width: float, _available_height: float) -> tuple[float, float]:
        return self.width, self.height

    def draw(self) -> None:
        canvas = self.canv
        canvas.saveState()
        canvas.setStrokeColor(BORDER)
        canvas.setFillColor(LIGHT_FILL)
        canvas.setDash(3, 2)
        canvas.rect(0, 0, self.width, self.height, stroke=1, fill=1)
        canvas.setDash()
        canvas.setFillColor(MUTED)
        center_y = self.height / 2
        canvas.setFont(REPORT_BOLD_FONT, 9)
        canvas.drawCentredString(self.width / 2, center_y + (2 if self.subtitle else -3), self.title)
        if self.subtitle:
            canvas.setFont(REPORT_FONT, 7.5)
            canvas.drawCentredString(self.width / 2, center_y - 9, self.subtitle)
        canvas.restoreState()


class _Bar(Flowable):
    """Horizontal bar showing a 0-1 value."""

    def __init__(self, value: float, width: float, color: colors.Color) -> None:
        super().__init__()
        self.value = min(max(value, 0.0), 1.0)
        self.width = width
        self.height = 4 * mm
        self.color = color

    def wrap(self, _available_width: float, _available_height: float) -> tuple[float, float]:
        return self.width, self.height

    def draw(self) -> None:
        canvas = self.canv
        canvas.saveState()
        canvas.setFillColor(colors.HexColor("#E3EAF0"))
        canvas.rect(0, 0, self.width, self.height, stroke=0, fill=1)
        canvas.setFillColor(self.color)
        canvas.rect(0, 0, self.width * self.value, self.height, stroke=0, fill=1)
        canvas.restoreState()


def _image_flowable(data: bytes, max_width: float, max_height: float) -> ReportImage | None:
    try:
        width, height = ImageReader(BytesIO(data)).getSize()
        if width <= 0 or height <= 0 or width * height > MAX_REPORT_IMAGE_PIXELS:
            return None
        scale = min(max_width / width, max_height / height)
        return ReportImage(BytesIO(data), width=width * scale, height=height * scale)
    except (OSError, TypeError, ValueError):
        return None


def _make_canvas_class(data: ReportData) -> type[Canvas]:
    class _ReportCanvas(Canvas):
        def __init__(self, *args: object, **kwargs: object) -> None:
            super().__init__(*args, **kwargs)
            self._saved_pages: list[dict[str, object]] = []

        def showPage(self) -> None:
            self._saved_pages.append(dict(self.__dict__))
            self._startPage()

        def save(self) -> None:
            total_pages = len(self._saved_pages)
            for state in self._saved_pages:
                self.__dict__.update(state)
                self._draw_page_chrome(total_pages)
                super().showPage()
            super().save()

        def _draw_page_chrome(self, total_pages: int) -> None:
            page_width, page_height = A4
            self.saveState()

            logo_width, logo_height = 34 * mm, 14 * mm
            logo_y = page_height - 11 * mm - logo_height
            self.setStrokeColor(BORDER)
            self.setFillColor(LIGHT_FILL)
            self.setDash(3, 2)
            self.rect(MARGIN, logo_y, logo_width, logo_height, stroke=1, fill=1)
            self.setDash()
            self.setFillColor(MUTED)
            self.setFont(REPORT_FONT, 7)
            self.drawCentredString(
                MARGIN + logo_width / 2,
                logo_y + logo_height / 2 - 2,
                "HOSPITAL LOGO PLACEHOLDER",
            )

            self.setFillColor(NAVY)
            self.setFont(REPORT_BOLD_FONT, 15)
            self.drawRightString(page_width - MARGIN, logo_y + 8 * mm, "LungXAI")
            self.setFillColor(MUTED)
            self.setFont(REPORT_FONT, 8.5)
            self.drawRightString(
                page_width - MARGIN, logo_y + 3.5 * mm, "AI-Assisted Chest X-ray Report"
            )
            self.setStrokeColor(TEAL)
            self.setLineWidth(1.2)
            self.line(MARGIN, logo_y - 3 * mm, page_width - MARGIN, logo_y - 3 * mm)

            self.setStrokeColor(BORDER)
            self.setLineWidth(0.5)
            self.line(MARGIN, 17 * mm, page_width - MARGIN, 17 * mm)
            self.setFillColor(MUTED)
            self.setFont(REPORT_FONT, 7)
            self.drawString(
                MARGIN,
                12.5 * mm,
                "CONFIDENTIAL - FOR AUTHORIZED CLINICAL USE",
            )
            self.drawString(
                MARGIN,
                8.5 * mm,
                f"Report ID {data.report_id}  |  Generated {format_utc(data.generated_at)}",
            )
            self.drawRightString(
                page_width - MARGIN,
                12.5 * mm,
                f"Page {self._pageNumber} of {total_pages}",
            )
            self.restoreState()

    return _ReportCanvas


def build_report_pdf(data: ReportData) -> bytes:
    _register_report_fonts()
    styles = getSampleStyleSheet()
    body = ParagraphStyle(
        "ReportBody",
        parent=styles["BodyText"],
        fontName=REPORT_FONT,
        fontSize=9,
        leading=13,
        textColor=NAVY,
    )
    label = ParagraphStyle(
        "ReportLabel",
        parent=body,
        fontName=REPORT_BOLD_FONT,
        textColor=MUTED,
        fontSize=8,
        leading=11,
    )
    title = ParagraphStyle(
        "ReportTitle",
        parent=body,
        fontName=REPORT_BOLD_FONT,
        fontSize=19,
        leading=24,
        textColor=NAVY,
        spaceAfter=1.5 * mm,
    )
    meta = ParagraphStyle("ReportMeta", parent=body, textColor=MUTED, fontSize=8.5)
    section = ParagraphStyle(
        "ReportSection",
        parent=body,
        fontName=REPORT_BOLD_FONT,
        fontSize=11,
        leading=14,
        textColor=NAVY,
        spaceBefore=5 * mm,
        spaceAfter=2.5 * mm,
    )
    headline = ParagraphStyle(
        "ReportHeadline",
        parent=body,
        fontName=REPORT_BOLD_FONT,
        fontSize=14,
        leading=18,
        textColor=NAVY,
    )
    caption = ParagraphStyle(
        "ReportCaption", parent=body, fontSize=7.5, leading=10, textColor=MUTED, alignment=TA_CENTER
    )

    def section_heading(text: str) -> Paragraph:
        return Paragraph(escape(text), section)

    def details_table(rows: list[tuple[str, object]], widths: list[float]) -> Table:
        cells = [
            [_text(name, label), value if isinstance(value, Flowable) else _text(value or "Not provided", body)]
            for name, value in rows
        ]
        table = Table(cells, colWidths=widths, hAlign="LEFT")
        table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (0, -1), LIGHT_FILL),
                    ("GRID", (0, 0), (-1, -1), 0.4, BORDER),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 6),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                    ("TOPPADDING", (0, 0), (-1, -1), 4.5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4.5),
                ]
            )
        )
        return table

    story: list[Flowable] = [
        Paragraph("Chest X-ray Analysis Report", title),
        Paragraph(
            f"Report ID {escape(str(data.report_id))}  •  Generated {escape(format_utc(data.generated_at))}",
            meta,
        ),
        Spacer(1, 2 * mm),
    ]

    doctor_table = details_table(
        [
            ("Doctor", data.doctor_name),
            ("Email", data.doctor_email or "Not provided"),
            ("Prediction date", format_utc(data.predicted_at)),
        ],
        [36 * mm, CONTENT_WIDTH - 36 * mm],
    )
    story += [section_heading("Doctor Information"), doctor_table]

    # Patient details sit beside the uploaded X-ray thumbnail.
    patient_column_width = CONTENT_WIDTH - THUMBNAIL_COLUMN_WIDTH - 5 * mm
    patient_table = details_table(
        data.patient_details,
        [30 * mm, patient_column_width - 30 * mm],
    )
    thumbnail_width = THUMBNAIL_COLUMN_WIDTH
    thumbnail_height = 56 * mm
    thumbnail: Flowable | None = (
        _image_flowable(data.xray_image, thumbnail_width, thumbnail_height)
        if data.xray_image is not None
        else None
    )
    if thumbnail is None:
        thumbnail = _PlaceholderBox(
            thumbnail_width,
            thumbnail_height,
            "X-RAY IMAGE",
            "Not available",
        )
    thumbnail_block = Table(
        [[thumbnail], [Paragraph("Uploaded X-ray", caption)]],
        colWidths=[thumbnail_width],
    )
    thumbnail_block.setStyle(
        TableStyle(
            [
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
            ]
        )
    )
    layout = Table(
        [[patient_table, thumbnail_block]],
        colWidths=[patient_column_width + 5 * mm, THUMBNAIL_COLUMN_WIDTH],
    )
    layout.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (0, 0), 5 * mm),
                ("RIGHTPADDING", (1, 0), (1, 0), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ]
        )
    )
    story += [section_heading("Patient Details"), layout]

    bar_width = 70 * mm
    result_table = details_table(
        [
            ("Predicted disease", Paragraph(escape(data.predicted_disease), headline)),
            ("Confidence", _metric_cell(data.confidence, bar_width, TEAL, body)),
            ("Uncertainty score", _metric_cell(data.uncertainty, bar_width, colors.HexColor("#C9822B"), body)),
            ("Prediction timestamp", format_utc(data.predicted_at)),
            ("Prediction source", data.prediction_source),
            (
                "AI model version",
                data.model_version or "Not recorded",
            ),
            (
                "Inference time",
                (
                    f"{data.inference_time_ms:.1f} ms"
                    if data.inference_time_ms is not None
                    else "Not recorded"
                ),
            ),
            ("Prediction ID", data.prediction_id),
        ],
        [42 * mm, CONTENT_WIDTH - 42 * mm],
    )
    story.append(KeepTogether([section_heading("AI Prediction"), result_table]))

    story += [
        section_heading("Disease Probabilities"),
        _probability_block(data, body, label),
    ]

    gradcam_flowable: Flowable | None = (
        _image_flowable(data.gradcam_image, 100 * mm, 58 * mm)
        if data.gradcam_image is not None
        else None
    )
    if gradcam_flowable is not None:
        gradcam_note = "Grad-CAM heat-map highlighting regions that influenced the prediction."
    else:
        gradcam_flowable = _PlaceholderBox(
            100 * mm,
            42 * mm,
            "GRAD-CAM PLACEHOLDER",
            "Visualisation not available",
        )
        gradcam_note = (
            "The Grad-CAM image could not be retrieved."
            if data.gradcam_was_provided
            else "No Grad-CAM image was provided for this prediction."
        )
    gradcam_block = Table([[gradcam_flowable], [Paragraph(gradcam_note, caption)]], colWidths=[CONTENT_WIDTH])
    gradcam_block.setStyle(
        TableStyle([("ALIGN", (0, 0), (-1, -1), "CENTER"), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)])
    )
    story.append(KeepTogether([section_heading("Grad-CAM Visualisation"), gradcam_block]))
    story.append(Spacer(1, 4 * mm))

    buffer = BytesIO()
    document = BaseDocTemplate(
        buffer,
        pagesize=A4,
        title="Chest X-ray Analysis Report",
        author="LungXAI",
    )
    page_height = A4[1]
    document.addPageTemplates(
        PageTemplate(
            id="report",
            frames=[
                Frame(
                    MARGIN,
                    24 * mm,
                    CONTENT_WIDTH,
                    page_height - 36 * mm - 24 * mm,
                    leftPadding=0,
                    rightPadding=0,
                    topPadding=0,
                    bottomPadding=0,
                )
            ],
        )
    )
    document.build(story, canvasmaker=_make_canvas_class(data))
    return buffer.getvalue()


def _metric_cell(value: float, bar_width: float, color: colors.Color, style: ParagraphStyle) -> Table:
    cell = Table(
        [[Paragraph(f"<b>{value:.1%}</b> ({value:.4f})", style), _Bar(value, bar_width, color)]],
        colWidths=[38 * mm, bar_width],
    )
    cell.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ]
        )
    )
    return cell


def _probability_block(data: ReportData, body: ParagraphStyle, label: ParagraphStyle) -> Flowable:
    rows: list[list[object]] = [
        [_text("Disease", label), _text("Probability", label), _text("", label)]
    ]
    highlighted: list[int] = []
    probabilities = data.probabilities or {}
    ordered = sorted(
        (
            (disease, probabilities.get(disease, 0.0))
            for disease in DISEASE_LABELS
        ),
        key=lambda item: (-item[1], DISEASE_INDEX[item[0]]),
    )
    for index, (disease, probability) in enumerate(ordered, start=1):
        if disease == data.predicted_disease:
            highlighted.append(index)
        rows.append(
            [
                _text(disease, body),
                _text(f"{probability:.2%}", body),
                _Bar(probability, 70 * mm, TEAL),
            ]
        )
    table = Table(rows, colWidths=[50 * mm, 28 * mm, CONTENT_WIDTH - 78 * mm], repeatRows=1, hAlign="LEFT")
    style = [
        ("BACKGROUND", (0, 0), (-1, 0), LIGHT_FILL),
        ("GRID", (0, 0), (-1, -1), 0.4, BORDER),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]
    style += [("BACKGROUND", (0, row), (-1, row), colors.HexColor("#E6F2F4")) for row in highlighted]
    table.setStyle(TableStyle(style))
    return table
