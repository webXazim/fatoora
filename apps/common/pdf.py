from __future__ import annotations

from functools import lru_cache
from pathlib import Path
import logging

try:
    import arabic_reshaper
    from bidi.algorithm import get_display
except Exception:  # pragma: no cover - keeps non-Arabic smoke tests importable without optional shaping deps
    arabic_reshaper = None

    def get_display(value):
        return value
from django.conf import settings
from reportlab.lib import colors
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

logger = logging.getLogger(__name__)


def shape_ar(text: str | None) -> str:
    if not text:
        return ''
    value = str(text)
    if arabic_reshaper is None:
        return value
    return get_display(arabic_reshaper.reshape(value))


FINAL_DOCUMENT_STATUSES = {
    "issued",
    "sent",
    "accepted",
    "partially_fulfilled",
    "fulfilled",
    "partially_paid",
    "paid",
    "applied",
    "archived",
}

ZATCA_PHASE1_DOCUMENT_CODES = {"vat_invoice", "credit_note", "debit_note"}
ZATCA_PHASE1_EXPERIENCES = {"phase1", "phase1_classic", "zatca_phase1"}


def should_watermark_preview(document, payload: dict | None = None) -> bool:
    if getattr(document, "_docgen_render_as_final", False):
        return False
    if is_zatca_phase1_document(document=document, payload=payload):
        return False
    status = str(getattr(document, "status", "") or "").strip().lower()
    return status not in FINAL_DOCUMENT_STATUSES


def is_zatca_phase1_document(*, document=None, payload: dict | None = None) -> bool:
    data = payload or {}
    code = _document_code(document=document, payload=data)
    if code not in ZATCA_PHASE1_DOCUMENT_CODES:
        return False

    workspace_area = _payload_text(data, "workspace_area", "workspace").lower()
    invoice_experience = _payload_text(data, "invoice_experience", "experience").lower()
    phase2_lane = _payload_text(data, "phase2_lane", "lane").lower()

    if workspace_area == "phase2" or phase2_lane in {"b2b", "b2c"}:
        return False
    if workspace_area in ZATCA_PHASE1_EXPERIENCES or invoice_experience in ZATCA_PHASE1_EXPERIENCES:
        return True

    metadata = getattr(document, "metadata", None)
    if isinstance(metadata, dict):
        metadata_workspace = _payload_text(metadata, "workspace_area", "workspace").lower()
        metadata_experience = _payload_text(metadata, "invoice_experience", "experience").lower()
        if metadata_workspace in ZATCA_PHASE1_EXPERIENCES or metadata_experience in ZATCA_PHASE1_EXPERIENCES:
            return True

    return False


def _document_code(*, document=None, payload: dict | None = None) -> str:
    payload = payload or {}
    for key in ("document_code", "module", "definition_code"):
        value = str(payload.get(key) or "").strip().lower()
        if value:
            return value

    definition = getattr(document, "definition", None)
    return str(
        getattr(definition, "code", "")
        or getattr(document, "document_code", "")
        or getattr(document, "module", "")
        or ""
    ).strip().lower()


def _payload_text(payload: dict, *keys: str) -> str:
    for key in keys:
        value = str(payload.get(key) or "").strip()
        if value:
            return value
    return ""


def draw_preview_watermark(
    pdf,
    *,
    page_width: float,
    page_height: float,
    font_bold: str,
) -> None:
    pdf.saveState()
    # Some PDF previewers ignore ExtGState alpha. Use a pre-blended gray so
    # the preview watermark stays faint even when transparency is not honored.
    pdf.setFillColor(colors.HexColor("#D1D5DB"))
    pdf.translate(page_width / 2, page_height / 2)
    pdf.rotate(34)
    pdf.setFont(font_bold, 48)
    pdf.drawCentredString(0, 0, "PREVIEW ONLY")
    pdf.setFont(font_bold, 10)
    pdf.drawCentredString(0, -11 * mm, "FOR REVIEW ONLY - NOT VALID FOR PRINT OR SUBMISSION")
    pdf.restoreState()


def _font_supports_text(font: TTFont, text: str) -> bool:
    char_to_glyph = getattr(getattr(font, 'face', None), 'charToGlyph', {}) or {}
    return all(ord(char) in char_to_glyph for char in text if not char.isspace())


def _font_supports_required_glyphs(path: str) -> bool:
    try:
        font = TTFont('DocGenProbe', path)
    except Exception:
        logger.exception('Failed to inspect PDF font %s.', path)
        return False

    return (
        _font_supports_text(font, 'Invoice VAT Amount Total Customer')
        and _font_supports_text(font, 'فاتورة ضريبية')
        and _font_supports_text(font, shape_ar('فاتورة ضريبية'))
    )


def _font_supports_arabic_glyphs(path: str) -> bool:
    try:
        font = TTFont('DocGenArabicProbe', path)
    except Exception:
        logger.exception('Failed to inspect PDF Arabic font %s.', path)
        return False

    return (
        _font_supports_text(font, 'فاتورة ضريبية')
        and _font_supports_text(font, shape_ar('فاتورة ضريبية'))
    )


@lru_cache(maxsize=1)
def ensure_pdf_fonts() -> tuple[str, str]:
    regular_candidates = [
        getattr(settings, 'DOCGEN_PDF_FONT_REGULAR', ''),
        '/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf',
        '/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf',
        '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
        '/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf',
        'C:/Windows/Fonts/arial.ttf',
    ]
    bold_candidates = [
        getattr(settings, 'DOCGEN_PDF_FONT_BOLD', ''),
        '/usr/share/fonts/truetype/noto/NotoNaskhArabic-Bold.ttf',
        '/usr/share/fonts/truetype/noto/NotoSansArabic-Bold.ttf',
        '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf',
        '/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf',
        'C:/Windows/Fonts/arialbd.ttf',
    ]

    def first_compatible(candidates: list[str]) -> str | None:
        for item in candidates:
            if item and Path(item).exists() and _font_supports_required_glyphs(item):
                return item
        return None

    regular_path = first_compatible(regular_candidates)
    bold_path = first_compatible(bold_candidates)

    if regular_path and bold_path:
        try:
            pdfmetrics.registerFont(TTFont('DocGenSans', regular_path))
            pdfmetrics.registerFont(TTFont('DocGenSansBold', bold_path))
            return 'DocGenSans', 'DocGenSansBold'
        except Exception:
            logger.exception('Failed to register configured PDF fonts; falling back to built-in fonts.')

    logger.warning('No compatible PDF font files were found; falling back to built-in Helvetica fonts.')
    return 'Helvetica', 'Helvetica-Bold'


@lru_cache(maxsize=1)
def ensure_pdf_arabic_fonts() -> tuple[str, str]:
    project_root = Path(__file__).resolve().parents[2]
    regular_candidates = [
        getattr(settings, 'DOCGEN_PDF_ARABIC_FONT_REGULAR', ''),
        str(project_root / 'vendor/fonts/NotoNaskhArabic-Regular.ttf'),
        '/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf',
    ]
    bold_candidates = [
        getattr(settings, 'DOCGEN_PDF_ARABIC_FONT_BOLD', ''),
        str(project_root / 'vendor/fonts/NotoNaskhArabic-Bold.ttf'),
        '/usr/share/fonts/truetype/noto/NotoNaskhArabic-Bold.ttf',
    ]

    def first_compatible(candidates: list[str]) -> str | None:
        for item in candidates:
            if item and Path(item).exists() and _font_supports_arabic_glyphs(item):
                return item
        return None

    regular_path = first_compatible(regular_candidates)
    bold_path = first_compatible(bold_candidates)

    if not regular_path or not bold_path:
        raise RuntimeError(
            'Noto Naskh Arabic fonts are required for Arabic PDF rendering. '
            'Install fonts-noto-core or provide DOCGEN_PDF_ARABIC_FONT_REGULAR '
            'and DOCGEN_PDF_ARABIC_FONT_BOLD.'
        )

    pdfmetrics.registerFont(TTFont('DocGenNotoNaskhArabic', regular_path))
    pdfmetrics.registerFont(TTFont('DocGenNotoNaskhArabicBold', bold_path))
    return 'DocGenNotoNaskhArabic', 'DocGenNotoNaskhArabicBold'
