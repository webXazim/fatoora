from __future__ import annotations

import base64
import hashlib
import json
from html import escape
from io import BytesIO
from pathlib import PurePosixPath
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile
import xml.etree.ElementTree as ET

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
CUSTOM_NS = "urn:crescentsphere:universal-document:1"
CUSTOM_PART = "customXml/crescentsphere-universal-document.xml"
MAX_DOCX_BYTES = 20 * 1024 * 1024
MAX_ENTRY_COUNT = 256
MAX_UNCOMPRESSED_BYTES = 64 * 1024 * 1024

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"


class UniversalDocxError(ValueError):
    pass


def _canonical_bytes(document: dict) -> bytes:
    return json.dumps(document, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _validate_universal_document(document: object) -> dict:
    if not isinstance(document, dict):
        raise UniversalDocxError("Universal Document state must be a JSON object.")
    if document.get("schemaVersion") != 12:
        raise UniversalDocxError("Unsupported Universal Document schema version.")
    metadata = document.get("metadata")
    content = document.get("content")
    if not isinstance(metadata, dict) or not isinstance(metadata.get("title"), str):
        raise UniversalDocxError("Universal Document metadata is incomplete.")
    if not isinstance(content, dict) or content.get("type") != "doc":
        raise UniversalDocxError("Universal Document content is incomplete.")
    return document


def _safe_text(value: object) -> str:
    return str(value or "").replace("\x00", "")


def _xml_run(text: str, marks: list[dict] | None = None) -> str:
    marks = marks or []
    props: list[str] = []
    for mark in marks:
        mark_type = str(mark.get("type") or "") if isinstance(mark, dict) else ""
        if mark_type == "bold": props.append("<w:b/>")
        elif mark_type == "italic": props.append("<w:i/>")
        elif mark_type == "underline": props.append('<w:u w:val="single"/>')
        elif mark_type == "strike": props.append("<w:strike/>")
    preserve = ' xml:space="preserve"' if text[:1].isspace() or text[-1:].isspace() else ""
    return f"<w:r>{'<w:rPr>'+''.join(props)+'</w:rPr>' if props else ''}<w:t{preserve}>{escape(text)}</w:t></w:r>"


def _inline_runs(content: object) -> str:
    if not isinstance(content, list):
        return ""
    out: list[str] = []
    for child in content:
        if not isinstance(child, dict):
            continue
        kind = str(child.get("type") or "")
        if kind == "text":
            out.append(_xml_run(_safe_text(child.get("text")), child.get("marks") if isinstance(child.get("marks"), list) else None))
        elif kind == "hardBreak":
            out.append("<w:r><w:br/></w:r>")
        elif kind == "pageBreak":
            out.append('<w:r><w:br w:type="page"/></w:r>')
        elif kind in {"dynamicField", "crossReference", "footnoteReference", "caption"}:
            attrs = child.get("attrs") if isinstance(child.get("attrs"), dict) else {}
            label = attrs.get("text") or attrs.get("label") or attrs.get("displayText") or attrs.get("value") or ""
            out.append(_xml_run(_safe_text(label)))
        elif kind == "image":
            attrs = child.get("attrs") if isinstance(child.get("attrs"), dict) else {}
            alt = attrs.get("alt") or attrs.get("title") or "Image"
            out.append(_xml_run(f"[{_safe_text(alt)}]"))
        else:
            nested = child.get("content")
            if isinstance(nested, list):
                out.append(_inline_runs(nested))
    return "".join(out)


def _paragraph(node: dict, prefix: str = "") -> str:
    kind = str(node.get("type") or "paragraph")
    attrs = node.get("attrs") if isinstance(node.get("attrs"), dict) else {}
    style = ""
    if kind == "heading":
        level = max(1, min(6, int(attrs.get("level") or 1)))
        style = f'<w:pPr><w:pStyle w:val="Heading{level}"/></w:pPr>'
    runs = _inline_runs(node.get("content"))
    if prefix:
        runs = _xml_run(prefix) + runs
    return f"<w:p>{style}{runs or '<w:r><w:t></w:t></w:r>'}</w:p>"


def _table(node: dict) -> str:
    rows: list[str] = []
    for row in node.get("content") or []:
        if not isinstance(row, dict): continue
        cells: list[str] = []
        for cell in row.get("content") or []:
            if not isinstance(cell, dict): continue
            paragraphs = []
            for p in cell.get("content") or []:
                if isinstance(p, dict): paragraphs.append(_paragraph(p))
            cells.append(f"<w:tc><w:tcPr/><w:p>{'' if paragraphs else '<w:r><w:t></w:t></w:r>'}</w:p>{''.join(paragraphs)}</w:tc>")
        rows.append(f"<w:tr>{''.join(cells)}</w:tr>")
    return f'<w:tbl><w:tblPr><w:tblBorders><w:top w:val="single" w:sz="4"/><w:left w:val="single" w:sz="4"/><w:bottom w:val="single" w:sz="4"/><w:right w:val="single" w:sz="4"/><w:insideH w:val="single" w:sz="4"/><w:insideV w:val="single" w:sz="4"/></w:tblBorders></w:tblPr>{"".join(rows)}</w:tbl>'


def _blocks(content: object, list_prefix: str = "") -> str:
    if not isinstance(content, list): return ""
    out: list[str] = []
    for node in content:
        if not isinstance(node, dict): continue
        kind = str(node.get("type") or "")
        if kind in {"paragraph", "heading"}:
            out.append(_paragraph(node, list_prefix))
        elif kind in {"bulletList", "orderedList"}:
            ordered = kind == "orderedList"
            start = int((node.get("attrs") or {}).get("start") or 1) if isinstance(node.get("attrs"), dict) else 1
            for index, item in enumerate(node.get("content") or []):
                if not isinstance(item, dict): continue
                prefix = f"{start + index}. " if ordered else "• "
                children = item.get("content") or []
                first = True
                for child in children:
                    if not isinstance(child, dict): continue
                    if child.get("type") in {"paragraph", "heading"}:
                        out.append(_paragraph(child, prefix if first else "")); first = False
                    else:
                        out.append(_blocks([child]))
        elif kind == "table": out.append(_table(node))
        elif kind == "pageBreak": out.append('<w:p><w:r><w:br w:type="page"/></w:r></w:p>')
        elif kind == "horizontalRule": out.append('<w:p><w:pPr><w:pBdr><w:bottom w:val="single" w:sz="4"/></w:pBdr></w:pPr></w:p>')
        elif isinstance(node.get("content"), list): out.append(_blocks(node.get("content")))
    return "".join(out)


def _section_xml(document: dict) -> str:
    setup = document.get("pageSetup") if isinstance(document.get("pageSetup"), dict) else {}
    size = str(setup.get("pageSize") or "A4")
    landscape = str(setup.get("orientation") or "portrait") == "landscape"
    dims = (11906, 16838) if size == "A4" else (12240, 15840)
    w, h = (dims[1], dims[0]) if landscape else dims
    margins = setup.get("marginMm") if isinstance(setup.get("marginMm"), dict) else {}
    def twips(key: str, fallback: float) -> int:
        try: return max(0, int(float(margins.get(key, fallback)) * 56.6929))
        except (TypeError, ValueError): return int(fallback * 56.6929)
    orient = ' w:orient="landscape"' if landscape else ""
    return (f'<w:sectPr><w:pgSz w:w="{w}" w:h="{h}"{orient}/>'
            f'<w:pgMar w:top="{twips("top",25.4)}" w:right="{twips("right",25.4)}" '
            f'w:bottom="{twips("bottom",25.4)}" w:left="{twips("left",25.4)}" w:header="720" w:footer="720" w:gutter="0"/></w:sectPr>')


def _word_document_xml(document: dict) -> bytes:
    body = _blocks((document.get("content") or {}).get("content") if isinstance(document.get("content"), dict) else [])
    xml = f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="{W}" xmlns:r="{R}"><w:body>{body}{_section_xml(document)}</w:body></w:document>'''
    return xml.encode("utf-8")


def _custom_xml(document: dict, word_document_xml: bytes) -> bytes:
    canonical = _canonical_bytes(document)
    encoded = base64.b64encode(canonical).decode("ascii")
    digest = hashlib.sha256(canonical).hexdigest()
    word_digest = hashlib.sha256(word_document_xml).hexdigest()
    return (f'''<?xml version="1.0" encoding="UTF-8"?>
<cs:universalDocument xmlns:cs="{CUSTOM_NS}" schemaVersion="12" encoding="base64-json" sha256="{digest}" wordDocumentSha256="{word_digest}"><cs:payload>{encoded}</cs:payload></cs:universalDocument>''').encode("utf-8")


def export_universal_docx(document: object) -> tuple[bytes, str]:
    state = _validate_universal_document(document)
    document_xml = _word_document_xml(state)
    custom_xml = _custom_xml(state, document_xml)
    content_types = f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
<Override PartName="/{CUSTOM_PART}" ContentType="application/xml"/>
<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>
</Types>'''
    root_rels = f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="{PKG_REL}"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/></Relationships>'''
    styles = f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:styles xmlns:w="{W}"><w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>{''.join(f'<w:style w:type="paragraph" w:styleId="Heading{i}"><w:name w:val="heading {i}"/><w:basedOn w:val="Normal"/><w:qFormat/></w:style>' for i in range(1,7))}</w:styles>'''
    title = escape(_safe_text((state.get("metadata") or {}).get("title"))[:240])
    core = f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?><cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>{title}</dc:title><dc:creator>CS Fatoora Universal Document</dc:creator></cp:coreProperties>'''
    stream = BytesIO()
    with ZipFile(stream, "w", ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", root_rels)
        archive.writestr("word/document.xml", document_xml)
        archive.writestr("word/styles.xml", styles)
        archive.writestr("word/_rels/document.xml.rels", f'<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="{PKG_REL}"/>')
        archive.writestr(CUSTOM_PART, custom_xml)
        archive.writestr("docProps/core.xml", core)
    return stream.getvalue(), hashlib.sha256(_canonical_bytes(state)).hexdigest()


def _validate_archive(archive: ZipFile) -> None:
    infos = archive.infolist()
    if len(infos) > MAX_ENTRY_COUNT:
        raise UniversalDocxError("DOCX contains too many package entries.")
    total = 0
    for info in infos:
        path = PurePosixPath(info.filename)
        if info.flag_bits & 0x1:
            raise UniversalDocxError("Encrypted DOCX packages cannot be imported.")
        if path.is_absolute() or ".." in path.parts:
            raise UniversalDocxError("DOCX contains an unsafe package path.")
        total += int(info.file_size or 0)
        if total > MAX_UNCOMPRESSED_BYTES:
            raise UniversalDocxError("DOCX expands beyond the safe import limit.")
        lowered = info.filename.lower()
        if lowered.endswith(("vbaproject.bin", ".exe", ".dll", ".js", ".vbs", ".ps1")):
            raise UniversalDocxError("Macro-enabled or executable DOCX content is not accepted.")


def _verify_relationships(archive: ZipFile) -> None:
    for info in archive.infolist():
        if not info.filename.lower().endswith(".rels"): continue
        try: root = ET.fromstring(archive.read(info.filename))
        except ET.ParseError as exc: raise UniversalDocxError("DOCX relationships are malformed.") from exc
        for rel in root:
            if str(rel.attrib.get("TargetMode") or "").lower() == "external":
                raise UniversalDocxError("DOCX external relationships are not accepted for secure import.")


def _import_exact(archive: ZipFile) -> dict | None:
    if CUSTOM_PART not in archive.namelist(): return None
    try: root = ET.fromstring(archive.read(CUSTOM_PART))
    except ET.ParseError as exc: raise UniversalDocxError("Embedded Universal Document state is malformed.") from exc
    if root.tag != f"{{{CUSTOM_NS}}}universalDocument" or root.attrib.get("schemaVersion") != "12":
        raise UniversalDocxError("Embedded Universal Document state has an unsupported schema.")
    word_digest = root.attrib.get("wordDocumentSha256")
    if word_digest and "word/document.xml" in archive.namelist():
        current_word_digest = hashlib.sha256(archive.read("word/document.xml")).hexdigest()
        if current_word_digest != word_digest:
            # A Word-compatible editor changed the visible document after export.
            # Never restore the stale embedded state over newer Word edits.
            return None
    payload = root.find(f"{{{CUSTOM_NS}}}payload")
    if payload is None or not payload.text:
        raise UniversalDocxError("Embedded Universal Document state is empty.")
    try:
        raw = base64.b64decode(payload.text, validate=True)
        if len(raw) > MAX_UNCOMPRESSED_BYTES: raise ValueError("too large")
        state = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise UniversalDocxError("Embedded Universal Document state could not be decoded.") from exc
    state = _validate_universal_document(state)
    digest = hashlib.sha256(_canonical_bytes(state)).hexdigest()
    if root.attrib.get("sha256") != digest:
        raise UniversalDocxError("Embedded Universal Document checksum verification failed.")
    return state


def _word_to_tiptap(archive: ZipFile) -> dict:
    if "word/document.xml" not in archive.namelist():
        raise UniversalDocxError("DOCX does not contain word/document.xml.")
    try: root = ET.fromstring(archive.read("word/document.xml"))
    except ET.ParseError as exc: raise UniversalDocxError("Word document XML is malformed.") from exc
    content: list[dict] = []
    body = root.find(f"{{{W}}}body")
    if body is None: return {"type":"doc","content":[{"type":"paragraph"}]}
    for element in body:
        if element.tag == f"{{{W}}}p":
            texts: list[dict] = []
            for run in element.findall(f"{{{W}}}r"):
                run_props = run.find(f"{{{W}}}rPr")
                marks: list[dict] = []
                if run_props is not None:
                    if run_props.find(f"{{{W}}}b") is not None: marks.append({"type":"bold"})
                    if run_props.find(f"{{{W}}}i") is not None: marks.append({"type":"italic"})
                    if run_props.find(f"{{{W}}}u") is not None: marks.append({"type":"underline"})
                    if run_props.find(f"{{{W}}}strike") is not None: marks.append({"type":"strike"})
                for child in run:
                    if child.tag == f"{{{W}}}t":
                        item={"type":"text","text":child.text or ""}
                        if marks: item["marks"]=marks
                        texts.append(item)
                    elif child.tag == f"{{{W}}}br":
                        if child.attrib.get(f"{{{W}}}type") == "page": texts.append({"type":"pageBreak"})
                        else: texts.append({"type":"hardBreak"})
            p_props=element.find(f"{{{W}}}pPr")
            style_value=""
            if p_props is not None:
                style=p_props.find(f"{{{W}}}pStyle")
                if style is not None: style_value=style.attrib.get(f"{{{W}}}val","")
            if style_value.lower().startswith("heading"):
                digits="".join(ch for ch in style_value if ch.isdigit())
                level=max(1,min(6,int(digits or "1")))
                content.append({"type":"heading","attrs":{"level":level},"content":texts} if texts else {"type":"heading","attrs":{"level":level}})
            else:
                content.append({"type":"paragraph","content":texts} if texts else {"type":"paragraph"})
        elif element.tag == f"{{{W}}}tbl":
            rows=[]
            for tr in element.findall(f"{{{W}}}tr"):
                cells=[]
                for tc in tr.findall(f"{{{W}}}tc"):
                    paragraphs=[]
                    for p in tc.findall(f"{{{W}}}p"):
                        text="".join(t.text or "" for t in p.iter(f"{{{W}}}t"))
                        paragraphs.append({"type":"paragraph","content":[{"type":"text","text":text}]} if text else {"type":"paragraph"})
                    cells.append({"type":"tableCell","content":paragraphs or [{"type":"paragraph"}]})
                rows.append({"type":"tableRow","content":cells})
            content.append({"type":"table","content":rows})
    return {"type":"doc","content":content or [{"type":"paragraph"}]}


def _word_page_setup(archive: ZipFile) -> dict | None:
    try: root=ET.fromstring(archive.read("word/document.xml"))
    except (KeyError, ET.ParseError): return None
    sect=root.find(f".//{{{W}}}sectPr")
    if sect is None: return None
    pg=sect.find(f"{{{W}}}pgSz"); mar=sect.find(f"{{{W}}}pgMar")
    if pg is None: return None
    try:
        width=int(pg.attrib.get(f"{{{W}}}w","11906")); height=int(pg.attrib.get(f"{{{W}}}h","16838"))
    except ValueError: return None
    landscape=pg.attrib.get(f"{{{W}}}orient")=="landscape" or width>height
    short,long=sorted((width,height))
    size="Letter" if abs(short-12240)<700 and abs(long-15840)<700 else "A4"
    def mm(key: str, default: float) -> float:
        if mar is None: return default
        try: return round(int(mar.attrib.get(f"{{{W}}}{key}",str(int(default*56.6929))))/56.6929,2)
        except ValueError: return default
    return {"pageSize":size,"orientation":"landscape" if landscape else "portrait","margins":"custom","marginMm":{"top":mm("top",25.4),"right":mm("right",25.4),"bottom":mm("bottom",25.4),"left":mm("left",25.4)}}


def import_universal_docx(raw: bytes) -> dict:
    if not raw or len(raw) > MAX_DOCX_BYTES:
        raise UniversalDocxError("DOCX must be between 1 byte and 20 MB.")
    try:
        with ZipFile(BytesIO(raw), "r") as archive:
            _validate_archive(archive)
            _verify_relationships(archive)
            exact=_import_exact(archive)
            if exact is not None:
                return {"kind":"exact","document":exact,"sha256":hashlib.sha256(_canonical_bytes(exact)).hexdigest()}
            return {"kind":"word","content":_word_to_tiptap(archive),"pageSetup":_word_page_setup(archive)}
    except BadZipFile as exc:
        raise UniversalDocxError("The selected file is not a valid DOCX package.") from exc
