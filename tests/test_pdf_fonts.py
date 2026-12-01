from __future__ import annotations

from apps.common import pdf as pdf_module


class _FakeFace:
    def __init__(self, supported_text: str):
        self.charToGlyph = {ord(char): index for index, char in enumerate(supported_text)}


class _FakeTTFont:
    def __init__(self, name: str, path: str):
        self.name = name
        self.path = path
        if "bad" in path:
            self.face = _FakeFace("فاتورة ضريبية")
        else:
            self.face = _FakeFace(
                "Invoice VAT Amount Total Customer فاتورة ضريبية"
                + pdf_module.shape_ar("فاتورة ضريبية")
            )


def test_ensure_pdf_fonts_skips_configured_font_without_latin_glyphs(
    monkeypatch,
    settings,
    tmp_path,
):
    bad_regular = tmp_path / "bad-Regular.ttf"
    bad_bold = tmp_path / "bad-Bold.ttf"
    bad_regular.touch()
    bad_bold.touch()

    registered_paths = []

    settings.DOCGEN_PDF_FONT_REGULAR = str(bad_regular)
    settings.DOCGEN_PDF_FONT_BOLD = str(bad_bold)
    monkeypatch.setattr(pdf_module, "TTFont", _FakeTTFont)
    monkeypatch.setattr(
        pdf_module.pdfmetrics,
        "registerFont",
        lambda font: registered_paths.append(font.path),
    )

    pdf_module.ensure_pdf_fonts.cache_clear()

    assert pdf_module.ensure_pdf_fonts() == ("DocGenSans", "DocGenSansBold")
    assert registered_paths
    assert str(bad_regular) not in registered_paths
    assert str(bad_bold) not in registered_paths
