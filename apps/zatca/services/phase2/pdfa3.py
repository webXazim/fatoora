from __future__ import annotations

import hashlib
import os
import re
import shlex
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from django.conf import settings


PDF_DATE_FORMAT = "D:%Y%m%d%H%M%SZ"


@dataclass(frozen=True)
class PdfA3ValidationResult:
    """Business-safe PDF/A-3 validation result.

    The local XML attachment helper can create the associated-file structure that
    a PDF/A-3 invoice package needs, but only an external validator can certify
    real PDF/A-3 conformance. Keep this result explicit so the product never
    claims PDF/A-3 from a best-effort embed alone.
    """

    status: str
    label: str
    can_claim_pdfa3: bool = False
    xml_embedded: bool = False
    validator: str = ""
    return_code: int | None = None
    message: str = ""
    details: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "label": self.label,
            "can_claim_pdfa3": self.can_claim_pdfa3,
            "xml_embedded": self.xml_embedded,
            "validator": self.validator,
            "return_code": self.return_code,
            "message": self.message,
            "details": self.details,
            "policy": (
                "Do not label customer output as PDF/A-3 unless can_claim_pdfa3 is true. "
                "When false, describe the output as a PDF with embedded ZATCA XML."
            ),
        }


@dataclass(frozen=True)
class PdfXmlAttachmentResult:
    content: bytes
    filename: str
    checksum: str
    size_bytes: int
    validation: PdfA3ValidationResult | None = None


def _pdf_string(value: str) -> bytes:
    text = str(value or "")
    escaped = (
        text.replace("\\", "\\\\")
        .replace("(", "\\(")
        .replace(")", "\\)")
        .replace("\r", "\\r")
        .replace("\n", "\\n")
    )
    return f"({escaped})".encode("utf-8")


def _pdf_name(value: str) -> bytes:
    raw = str(value or "application/xml").encode("utf-8")
    safe = bytearray()
    for byte in raw:
        char = chr(byte)
        if char.isalnum() or char in {"-", "_", "."}:
            safe.append(byte)
        else:
            safe.extend(f"#{byte:02X}".encode("ascii"))
    return bytes(safe)


def _find_startxref(pdf_content: bytes) -> int:
    match = re.search(rb"startxref\s+(\d+)\s+%%EOF\s*$", pdf_content, flags=re.DOTALL)
    if not match:
        raise ValueError("PDF startxref marker was not found.")
    return int(match.group(1))


def _find_root_reference(pdf_content: bytes) -> tuple[int, int]:
    trailer_matches = list(re.finditer(rb"trailer\s*<<(.*?)>>", pdf_content, flags=re.DOTALL))
    if not trailer_matches:
        raise ValueError("PDF trailer dictionary was not found.")
    trailer = trailer_matches[-1].group(1)
    match = re.search(rb"/Root\s+(\d+)\s+(\d+)\s+R", trailer)
    if not match:
        raise ValueError("PDF root catalog reference was not found.")
    return int(match.group(1)), int(match.group(2))


def _find_max_object_number(pdf_content: bytes) -> int:
    numbers = [int(match.group(1)) for match in re.finditer(rb"(?m)^(\d+)\s+\d+\s+obj\b", pdf_content)]
    if not numbers:
        raise ValueError("PDF object table was not found.")
    return max(numbers)


def _find_object_body(pdf_content: bytes, object_number: int, generation: int) -> bytes:
    pattern = rb"(?ms)^%d\s+%d\s+obj\s*(.*?)\s*endobj" % (object_number, generation)
    matches = list(re.finditer(pattern, pdf_content))
    if not matches:
        raise ValueError(f"PDF object {object_number} {generation} was not found.")
    return matches[-1].group(1).strip()


def _inject_catalog_entries(catalog_body: bytes, *, names_object_number: int, filespec_object_number: int) -> bytes:
    if not catalog_body.startswith(b"<<") or not catalog_body.endswith(b">>"):
        raise ValueError("PDF root catalog is not a dictionary.")
    if b"/EmbeddedFiles" in catalog_body and b"/AF" in catalog_body:
        return catalog_body
    insert_at = catalog_body.rfind(b">>")
    additions = (
        b"\n/Names << /EmbeddedFiles "
        + str(names_object_number).encode("ascii")
        + b" 0 R >>"
        + b"\n/AF ["
        + str(filespec_object_number).encode("ascii")
        + b" 0 R]"
    )
    return catalog_body[:insert_at] + additions + b"\n" + catalog_body[insert_at:]


def inspect_embedded_xml_structure(pdf_content: bytes) -> dict[str, Any]:
    """Lightweight structural inspection; this is not PDF/A-3 certification."""
    content = bytes(pdf_content or b"")
    has_pdf_header = content.startswith(b"%PDF-")
    has_embedded_files = b"/EmbeddedFiles" in content
    has_associated_files = b"/AF" in content
    has_data_relationship = b"/AFRelationship /Data" in content or b"/AFRelationship/Data" in content
    has_xml_subtype = b"/Subtype /text#2Fxml" in content or b"/Subtype /application#2Fxml" in content or b"xml" in content.lower()
    xml_stream_count = len(re.findall(rb"\.xml\)", content, flags=re.IGNORECASE))
    return {
        "has_pdf_header": has_pdf_header,
        "has_embedded_files_name_tree": has_embedded_files,
        "has_associated_file_catalog_entry": has_associated_files,
        "has_data_relationship": has_data_relationship,
        "has_xml_subtype_or_filename": has_xml_subtype,
        "xml_filename_references": xml_stream_count,
        "structure_complete_for_embedded_xml": bool(
            has_pdf_header
            and has_embedded_files
            and has_associated_files
            and has_data_relationship
            and has_xml_subtype
        ),
    }


def _validator_command() -> str:
    return str(getattr(settings, "ZATCA_PHASE2_PDF_A3_VALIDATOR_COMMAND", "") or "").strip()


def _validator_timeout() -> int:
    return max(5, int(getattr(settings, "ZATCA_PHASE2_PDF_A3_VALIDATOR_TIMEOUT_SECONDS", 60)))


def _normalize_validator_output(stdout: str, stderr: str) -> str:
    text = "\n".join(part.strip() for part in [stdout, stderr] if part and part.strip())
    if len(text) > 6000:
        return f"{text[:6000]}...[truncated:{len(text)} chars]"
    return text


def _command_parts(command_template: str, pdf_path: str) -> list[str]:
    split = lambda value: shlex.split(value, posix=os.name != "nt")
    if "{pdf_path}" in command_template:
        parts = split(command_template.format(pdf_path=pdf_path))
    else:
        parts = [*split(command_template), pdf_path]
    if os.name == "nt" and parts and parts[0].lower().endswith(".sh"):
        bash = shutil.which("bash")
        if bash:
            if os.path.normcase(bash).endswith(os.path.normcase(r"Windows\System32\bash.EXE")):
                def as_wsl_path(value: str) -> str:
                    drive, tail = os.path.splitdrive(value)
                    if not drive:
                        return value.replace("\\", "/")
                    return f"/mnt/{drive[0].lower()}/{tail.lstrip('\\/').replace(chr(92), '/')}"

                parts = [as_wsl_path(part) if os.path.isabs(part) else part for part in parts]
            parts.insert(0, bash)
    elif os.name == "nt" and parts and parts[0].lower().endswith((".cmd", ".bat")):
        command_processor = os.environ.get("COMSPEC") or shutil.which("cmd.exe") or "cmd.exe"
        parts = [command_processor, "/d", "/s", "/c", *parts]
    return parts


def validate_pdfa3_artifact(pdf_content: bytes) -> PdfA3ValidationResult:
    """Validate whether a generated PDF may be called PDF/A-3.

    Without an external validator command, the result intentionally remains
    unvalidated even if embedded XML structure exists. This protects the product
    from making an unsupported PDF/A-3 compliance claim.
    """
    structure = inspect_embedded_xml_structure(pdf_content)
    if not structure.get("has_pdf_header"):
        return PdfA3ValidationResult(
            status="invalid_pdf",
            label="Invalid PDF",
            can_claim_pdfa3=False,
            xml_embedded=False,
            message="The generated output is not a valid PDF byte stream.",
            details={"structure": structure},
        )

    xml_embedded = bool(structure.get("structure_complete_for_embedded_xml"))
    if not xml_embedded:
        return PdfA3ValidationResult(
            status="embedded_xml_missing",
            label="PDF XML attachment missing",
            can_claim_pdfa3=False,
            xml_embedded=False,
            message="The generated PDF does not contain the expected embedded XML associated-file structure.",
            details={"structure": structure},
        )

    command_template = _validator_command()
    if not command_template:
        return PdfA3ValidationResult(
            status="embedded_xml_unvalidated",
            label="PDF with embedded XML",
            can_claim_pdfa3=False,
            xml_embedded=True,
            message="External PDF/A-3 validation is not configured. Do not claim PDF/A-3 compliance for this artifact.",
            details={"structure": structure},
        )

    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
        tmp.write(bytes(pdf_content))
        tmp_path = tmp.name

    try:
        completed = subprocess.run(
            _command_parts(command_template, tmp_path),
            capture_output=True,
            text=True,
            timeout=_validator_timeout(),
            check=False,
        )
        output = _normalize_validator_output(completed.stdout or "", completed.stderr or "")
        is_valid = completed.returncode == 0
        return PdfA3ValidationResult(
            status="pdfa3_validated" if is_valid else "pdfa3_invalid",
            label="PDF/A-3 validated" if is_valid else "PDF/A-3 validation failed",
            can_claim_pdfa3=is_valid,
            xml_embedded=True,
            validator=command_template,
            return_code=completed.returncode,
            message=output or ("Validator exited successfully." if is_valid else "Validator reported a non-zero exit code."),
            details={"structure": structure},
        )
    except subprocess.TimeoutExpired as exc:
        return PdfA3ValidationResult(
            status="pdfa3_validator_timeout",
            label="PDF/A-3 validator timed out",
            can_claim_pdfa3=False,
            xml_embedded=True,
            validator=command_template,
            message=str(exc),
            details={"structure": structure},
        )
    except Exception as exc:
        return PdfA3ValidationResult(
            status="pdfa3_validator_failed",
            label="PDF/A-3 validator failed",
            can_claim_pdfa3=False,
            xml_embedded=True,
            validator=command_template,
            message=str(exc),
            details={"structure": structure},
        )
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass


def pdf_output_claim_label(validation: PdfA3ValidationResult | None) -> str:
    if validation is not None and validation.can_claim_pdfa3:
        return "Validated PDF/A-3 with embedded ZATCA XML"
    if validation is not None and validation.xml_embedded:
        return "PDF with embedded ZATCA XML"
    return "PDF"


def embed_signed_xml_attachment(
    pdf_content: bytes,
    *,
    xml_content: str,
    filename: str,
    description: str = "ZATCA signed invoice XML",
) -> PdfXmlAttachmentResult:
    """
    Attach signed ZATCA XML to a ReportLab PDF as an associated file.

    This creates the PDF/A-3 critical structure (/AF + EmbeddedFiles) but does
    not by itself certify full PDF/A-3 conformance; external validation is still
    required before claiming production PDF/A-3 compliance.
    """
    if not isinstance(pdf_content, (bytes, bytearray)) or not bytes(pdf_content).startswith(b"%PDF-"):
        raise ValueError("A valid PDF byte stream is required.")

    normalized_xml = str(xml_content or "").strip()
    if not normalized_xml:
        raise ValueError("Signed XML content is required.")

    safe_filename = str(filename or "zatca-signed-invoice.xml").replace("\\", "/").split("/")[-1].strip()
    if not safe_filename.lower().endswith(".xml"):
        safe_filename = f"{safe_filename or 'zatca-signed-invoice'}.xml"

    base_pdf = bytes(pdf_content)
    xml_bytes = normalized_xml.encode("utf-8")
    previous_xref = _find_startxref(base_pdf)
    root_object_number, root_generation = _find_root_reference(base_pdf)
    max_object_number = _find_max_object_number(base_pdf)

    embedded_file_object = max_object_number + 1
    filespec_object = max_object_number + 2
    names_object = max_object_number + 3

    original_catalog = _find_object_body(base_pdf, root_object_number, root_generation)
    updated_catalog = _inject_catalog_entries(
        original_catalog,
        names_object_number=names_object,
        filespec_object_number=filespec_object,
    )

    now = datetime.now(timezone.utc).strftime(PDF_DATE_FORMAT)
    checksum = hashlib.md5(xml_bytes, usedforsecurity=False).hexdigest()
    checksum_hex = checksum.encode("ascii")
    filename_string = _pdf_string(safe_filename)
    description_string = _pdf_string(description)
    xml_subtype = _pdf_name("text/xml")

    objects: list[tuple[int, int, bytes]] = [
        (root_object_number, root_generation, updated_catalog),
        (
            embedded_file_object,
            0,
            (
                b"<< /Type /EmbeddedFile /Subtype /"
                + xml_subtype
                + b" /Params << /Size "
                + str(len(xml_bytes)).encode("ascii")
                + b" /CheckSum <"
                + checksum_hex
                + b"> /ModDate "
                + _pdf_string(now)
                + b" >> /Length "
                + str(len(xml_bytes)).encode("ascii")
                + b" >>\nstream\n"
                + xml_bytes
                + b"\nendstream"
            ),
        ),
        (
            filespec_object,
            0,
            (
                b"<< /Type /Filespec /F "
                + filename_string
                + b" /UF "
                + filename_string
                + b" /Desc "
                + description_string
                + b" /AFRelationship /Data /EF << /F "
                + str(embedded_file_object).encode("ascii")
                + b" 0 R /UF "
                + str(embedded_file_object).encode("ascii")
                + b" 0 R >> >>"
            ),
        ),
        (
            names_object,
            0,
            b"<< /Names [" + filename_string + b" " + str(filespec_object).encode("ascii") + b" 0 R] >>",
        ),
    ]

    output = bytearray(base_pdf)
    if not output.endswith(b"\n"):
        output.extend(b"\n")

    offsets: dict[tuple[int, int], int] = {}
    for object_number, generation, body in objects:
        offsets[(object_number, generation)] = len(output)
        output.extend(f"{object_number} {generation} obj\n".encode("ascii"))
        output.extend(body)
        output.extend(b"\nendobj\n")

    xref_offset = len(output)
    output.extend(b"xref\n")
    for object_number, generation, _body in objects:
        output.extend(f"{object_number} 1\n".encode("ascii"))
        output.extend(f"{offsets[(object_number, generation)]:010d} {generation:05d} n \n".encode("ascii"))
    output.extend(
        b"trailer\n<< /Size "
        + str(max_object_number + 4).encode("ascii")
        + b" /Root "
        + str(root_object_number).encode("ascii")
        + b" "
        + str(root_generation).encode("ascii")
        + b" R /Prev "
        + str(previous_xref).encode("ascii")
        + b" >>\nstartxref\n"
        + str(xref_offset).encode("ascii")
        + b"\n%%EOF\n"
    )

    final_content = bytes(output)
    validation = validate_pdfa3_artifact(final_content)
    return PdfXmlAttachmentResult(
        content=final_content,
        filename=safe_filename,
        checksum=hashlib.sha256(xml_bytes).hexdigest(),
        size_bytes=len(xml_bytes),
        validation=validation,
    )
