#!/usr/bin/env python3
"""Read-only/non-promoting smoke check for the authoritative Rust renderer."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import uuid
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


def request_json(url: str, token: str, business_id: str, *, method: str = "GET", body=None, idem=None):
    data = None if body is None else json.dumps(body).encode("utf-8")
    headers = {
        "Authorization": f"Bearer {token}",
        "X-Business-ID": business_id,
        "Accept": "application/json",
    }
    if data is not None:
        headers["Content-Type"] = "application/json"
    if idem:
        headers["Idempotency-Key"] = idem
    req = Request(url, data=data, headers=headers, method=method)
    with urlopen(req, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def request_bytes(url: str, token: str, business_id: str) -> tuple[bytes, str]:
    req = Request(
        url,
        headers={
            "Authorization": f"Bearer {token}",
            "X-Business-ID": business_id,
            "Accept": "*/*",
        },
        method="GET",
    )
    with urlopen(req, timeout=60) as response:
        return response.read(), response.headers.get("Content-Type", "")


def unwrap(value):
    if isinstance(value, dict) and "data" in value and isinstance(value["data"], (dict, list)):
        return value["data"]
    return value


def main() -> int:
    parser = argparse.ArgumentParser(description="Smoke-test the native Rust PDF/DOCX renderer without promoting artifacts.")
    parser.add_argument("--base-url", required=True, help="Example: https://example.com/api/v1")
    parser.add_argument("--token", required=True)
    parser.add_argument("--business-id", required=True)
    parser.add_argument("--document-id", required=True)
    parser.add_argument("--format", choices=("pdf", "docx"), default="pdf")
    parser.add_argument("--variant", choices=("standard", "letterhead"), default="standard")
    parser.add_argument("--timeout-seconds", type=int, default=120)
    parser.add_argument("--output-file", default="", help="Optional path to save the generated artifact for visual review.")
    args = parser.parse_args()

    base = args.base_url.rstrip("/")
    idem = f"renderer-smoke:{args.document_id}:{args.format}:{args.variant}:{uuid.uuid4()}"
    body = {
        "document_id": args.document_id,
        "requested_format": args.format,
        "promote_artifact": False,
        "preview_only": True,
        "pdf_variant": args.variant if args.format == "pdf" else None,
    }
    try:
        receipt = unwrap(request_json(f"{base}/generation/jobs/", args.token, args.business_id, method="POST", body=body, idem=idem))
        job_id = str(receipt.get("job_id") or "")
        if not job_id:
            raise RuntimeError("generation job response did not contain job_id")
        deadline = time.monotonic() + args.timeout_seconds
        status = {}
        while time.monotonic() < deadline:
            status = unwrap(request_json(f"{base}/generation/jobs/{job_id}/", args.token, args.business_id))
            job_state = str(status.get("job_state") or "").lower()
            run_state = str(status.get("run_status") or "").lower()
            if "succeeded" in (job_state, run_state):
                break
            if job_state in {"failed", "cancelled"} or run_state in {"failed", "cancelled"}:
                raise RuntimeError(status.get("error_message") or status.get("error_code") or "renderer job failed")
            time.sleep(0.5)
        artifact_id = str(status.get("artifact_id") or "")
        if not artifact_id:
            raise RuntimeError("renderer smoke test timed out before producing an artifact")
        query = urlencode({"format": args.format, "artifact_id": artifact_id})
        content, content_type = request_bytes(f"{base}/documents/{args.document_id}/preview/?{query}", args.token, args.business_id)
        if args.format == "pdf" and not content.startswith(b"%PDF-"):
            raise RuntimeError("native renderer output does not have a PDF signature")
        if args.format == "docx" and not content.startswith(b"PK"):
            raise RuntimeError("native renderer output does not have an OOXML ZIP signature")
        checksum = hashlib.sha256(content).hexdigest()
        if args.output_file:
            from pathlib import Path
            output = Path(args.output_file)
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_bytes(content)
        expected = str(status.get("checksum") or "").strip().lower()
        if expected and checksum != expected:
            raise RuntimeError(f"download checksum mismatch: expected {expected}, got {checksum}")
        print(json.dumps({
            "ok": True,
            "job_id": job_id,
            "artifact_id": artifact_id,
            "format": args.format,
            "variant": args.variant if args.format == "pdf" else None,
            "content_type": content_type,
            "size_bytes": len(content),
            "sha256": checksum,
            "promoted": False,
            "output_file": args.output_file or None,
        }, indent=2))
        return 0
    except (HTTPError, URLError, RuntimeError, ValueError) as exc:
        print(f"Rust renderer smoke test failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
