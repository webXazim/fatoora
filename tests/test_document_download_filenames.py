from io import BytesIO
from types import SimpleNamespace

import pytest

from apps.api.v1.common.file_responses import build_file_response


def document(code="vat_invoice", number="113", **extra):
    return SimpleNamespace(
        id="draft-id", definition=SimpleNamespace(code=code, name=""),
        document_number=number, status="issued", metadata={}, **extra,
    )


@pytest.mark.parametrize("code,number,fmt,expected", [
    ("vat_invoice", "113", "pdf", "VAT_Invoice_113.pdf"),
    ("credit_note", "CN-113", "pdf", "Credit_Note_CN-113.pdf"),
    ("purchase_order", "PO-42", "docx", "Purchase_Order_PO-42.docx"),
    ("quotation", "", "pdf", "Quotation_draft-id.pdf"),
    ("vat_invoice", "../INV / 001\r\n", "pdf", "VAT_Invoice_INV_001.pdf"),
])
def test_inline_download_identifies_document_without_changing_bytes(code, number, fmt, expected):
    source = document(code, number, generated_file_content=b"original-output",
                      generated_file_name=f"113.{fmt}", generated_file_mime_type="application/pdf")
    response = build_file_response(source, as_attachment=True, requested_format=fmt)
    assert response["Content-Disposition"] == f"attachment; filename*=UTF-8''{expected}"
    assert response.content == b"original-output"


@pytest.mark.parametrize("selection,suffix", [(None, ""), ("blank", "-blank-letterhead"), ("explicit", "-letterhead")])
def test_stored_artifact_gets_friendly_name_and_keeps_frozen_stationery(selection, suffix):
    class StoredFile(BytesIO):
        name = "documents/113_v1.pdf"

        def open(self, mode):
            self.seek(0)

    output = {"paper_layout": "letterhead", "letterhead_selection": selection} if selection else {}
    artifact = SimpleNamespace(file=StoredFile(b"stored-output"), kind="pdf", mime_type="application/pdf",
                               size_bytes=13, checksum="sha256", metadata={"output_snapshot": output})
    source = document(current_artifact=artifact)
    response = build_file_response(source, as_attachment=True, requested_format="pdf")
    try:
        assert response["Content-Disposition"] == f'attachment; filename="VAT_Invoice_113{suffix}.pdf"'
        assert b"".join(response.streaming_content) == b"stored-output"
        assert response["ETag"] == '"sha256"'
    finally:
        response.close()


def test_draft_preview_uses_readable_title_and_preserves_preview_shell():
    source = document(generated_file_content=b"%PDF draft", generated_file_name="113.pdf",
                      generated_file_mime_type="application/pdf")
    source.status = "draft"
    response = build_file_response(source, as_attachment=False, requested_format="pdf")
    assert response["Content-Type"].startswith("text/html")
    assert b"<title>VAT_Invoice_113.pdf</title>" in response.content
    assert b"#toolbar=0&navpanes=0" in response.content


def test_generation_result_without_definition_keeps_renderer_filename():
    source = SimpleNamespace(content=b"%PDF issued", filename="VAT_Invoice_113.pdf",
                             mime_type="application/pdf", metadata={"source_document_status": "issued"})
    response = build_file_response(source, as_attachment=False, requested_format="pdf")
    assert response["Content-Type"] == "application/pdf"
    assert response["Content-Disposition"] == "inline; filename*=UTF-8''VAT_Invoice_113.pdf"
    assert response.content == b"%PDF issued"
