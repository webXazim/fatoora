from __future__ import annotations

import base64
from dataclasses import dataclass
from typing import Any

import requests
from requests import Response
from requests.adapters import HTTPAdapter
from rest_framework.exceptions import ValidationError
from urllib3.util.retry import Retry

from apps.zatca.enums import ZatcaEnvironment, ZatcaSubmissionAction, ZatcaTransportMode
from apps.zatca.services.phase2.config import (
    get_phase2_accept_version,
    get_phase2_http_config,
    get_phase2_submission_path,
    require_signed_xml_for_live,
    validate_live_transport_is_allowed,
)
from apps.zatca.services.phase2.credentials import resolve_profile_credentials
from apps.zatca.services.phase2.transport_hardening import classify_transport_response


@dataclass(frozen=True, slots=True)
class TransportResult:
    ok: bool
    http_status_code: int | None
    payload: dict[str, Any]
    external_reference: str
    remote_status: str
    remote_message: str
    remote_error_code: str
    remote_severity: str
    retryable: bool
    retry_after_seconds: int | None
    issues: list[dict[str, str]]
    issue_counts: dict[str, int]


def _build_basic_authorization(csid: str, secret: str) -> str:
    raw = f'{csid}:{secret}'.encode('utf-8')
    return 'Basic ' + base64.b64encode(raw).decode('ascii')


def _build_headers(*, credentials: dict, action: str, invoice_hash_b64: str) -> dict[str, str]:
    headers = {
        'Accept': 'application/json',
        'Accept-Language': 'en',
        'User-Agent': get_phase2_http_config().user_agent,
        'Clearance-Status': '1' if str(action) == ZatcaSubmissionAction.CLEARANCE else '0',
        'Accept-Version': get_phase2_accept_version(),
        'Authorization': _build_basic_authorization(credentials['csid'], credentials['secret']),
        'Content-Type': 'application/json',
    }
    if invoice_hash_b64:
        headers['InvoiceHash'] = invoice_hash_b64
    return headers


def _build_session() -> requests.Session:
    cfg = get_phase2_http_config()
    session = requests.Session()
    retries = Retry(
        total=cfg.max_retries,
        connect=cfg.max_retries,
        read=cfg.max_retries,
        backoff_factor=0.5,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset({'POST'}),
        raise_on_status=False,
    )
    adapter = HTTPAdapter(max_retries=retries)
    session.mount('https://', adapter)
    session.mount('http://', adapter)
    return session


def _first_non_empty(*values) -> str:
    for value in values:
        text = str(value or '').strip()
        if text:
            return text
    return ''


def _parse_retry_after_seconds(value: str | None) -> int | None:
    text = str(value or '').strip()
    if not text:
        return None
    try:
        return max(0, int(float(text)))
    except (TypeError, ValueError):
        return None


def _extract_remote_status(payload: dict[str, Any], http_status_code: int | None) -> tuple[str, str, bool]:
    status_tokens = [
        payload.get('reportingStatus'),
        payload.get('clearanceStatus'),
        payload.get('processingStatus'),
        payload.get('status'),
        payload.get('validationStatus'),
    ]
    validation_results = payload.get('validationResults') or payload.get('validation_results') or {}
    info_text = ''
    if isinstance(validation_results, dict):
        info_chunks = []
        for key in ('infoMessages', 'warningMessages', 'errorMessages', 'warnings', 'errors'):
            value = validation_results.get(key)
            if isinstance(value, list):
                info_chunks.extend(str(item) for item in value if item)
            elif value:
                info_chunks.append(str(value))
        info_text = ' | '.join(chunk.strip() for chunk in info_chunks if str(chunk).strip())

    message = _first_non_empty(
        payload.get('message'),
        payload.get('msg'),
        payload.get('errorMessage'),
        payload.get('error'),
        payload.get('warning'),
        info_text,
    )
    status = _first_non_empty(*status_tokens).lower()
    if not status:
        status = 'accepted' if http_status_code and 200 <= http_status_code < 300 else 'rejected'

    lowered_message = message.lower()
    ok = bool(http_status_code and 200 <= http_status_code < 300)
    if status in {'rejected', 'failed', 'error', 'invalid'}:
        ok = False
    if any(token in lowered_message for token in ('reject', 'fail', 'error', 'invalid')):
        ok = False
    if isinstance(validation_results, dict):
        for error_key in ('errorMessages', 'errors'):
            value = validation_results.get(error_key)
            if value:
                ok = False
                break
    return status, message, ok


def send_phase2_submission(*, profile, action: str, signed_xml_content: str, security_metadata: dict) -> TransportResult:
    if profile.transport_mode != ZatcaTransportMode.LIVE:
        raise ValidationError({'zatca': f"Transport mode '{profile.transport_mode}' is not a live transport mode."})

    base_url = validate_live_transport_is_allowed(environment=profile.environment)
    if profile.environment == ZatcaEnvironment.PRODUCTION:
        from apps.zatca.services.phase2.cutover import assert_production_cutover_allowed

        assert_production_cutover_allowed(profile=profile)
    if require_signed_xml_for_live() and not security_metadata.get('is_signed'):
        raise ValidationError({'zatca': 'Live ZATCA submission requires signed XML. Current document payload is not signed.'})

    credentials = resolve_profile_credentials(profile)
    cfg = get_phase2_http_config()
    url = f"{base_url.rstrip('/')}" + get_phase2_submission_path(environment=profile.environment, action=action)
    payload = {
        'invoiceHash': security_metadata.get('invoice_hash_sha256_base64') or security_metadata.get('xml_hash_sha256_base64', ''),
        'uuid': security_metadata.get('document_uuid', ''),
        'invoice': security_metadata.get('signed_xml_base64') or base64.b64encode(signed_xml_content.encode('utf-8')).decode('ascii'),
    }
    headers = _build_headers(credentials=credentials, action=action, invoice_hash_b64=payload['invoiceHash'])

    session = _build_session()
    response: Response = session.post(
        url,
        json=payload,
        headers=headers,
        timeout=(cfg.connect_timeout_seconds, cfg.read_timeout_seconds),
        verify=cfg.verify_ssl,
    )
    try:
        data = response.json()
    except ValueError:
        data = {'raw_text': response.text}

    retry_after_seconds = _parse_retry_after_seconds(response.headers.get('Retry-After'))
    classification = classify_transport_response(
        payload=data,
        http_status_code=response.status_code,
        retry_after_seconds=retry_after_seconds,
    )
    external_reference = _first_non_empty(
        data.get('requestID'),
        data.get('requestId'),
        data.get('clearanceStatus'),
        data.get('reportingStatus'),
        data.get('uuid'),
        response.headers.get('requestID'),
        response.headers.get('x-request-id'),
    )
    ok = (
        bool(response.status_code and 200 <= response.status_code < 300)
        and classification.severity != 'error'
        and not classification.has_errors
    )
    return TransportResult(
        ok=ok,
        http_status_code=response.status_code,
        payload=data,
        external_reference=external_reference,
        remote_status=classification.remote_status,
        remote_message=classification.remote_message,
        remote_error_code=classification.error_code,
        remote_severity=classification.severity,
        retryable=classification.retryable,
        retry_after_seconds=classification.retry_after_seconds,
        issues=classification.issues,
        issue_counts=classification.issue_counts,
    )
