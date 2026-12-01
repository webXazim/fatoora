"""Django email transport for CrescentSphere Mailer's production API."""

import base64
import json
import os
import socket
import ssl
import uuid
from email.utils import formataddr, parseaddr
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from django.core.mail.backends.base import BaseEmailBackend
from django.core.exceptions import ImproperlyConfigured


class MailerAPIError(RuntimeError):
    """Structured failure returned by the CrescentSphere Mailer API."""

    def __init__(self, message: str, *, status_code: int | None = None, code: str = "mailer_error"):
        self.status_code = status_code
        self.code = code
        super().__init__(message)


def _mailer_http_error(exc: HTTPError) -> MailerAPIError:
    code = "mailer_http_error"
    message = f"Mailer API returned HTTP {exc.code}"
    try:
        raw = exc.read().decode("utf-8", errors="replace")
        payload = json.loads(raw) if raw else {}
        if isinstance(payload, dict):
            provider_code = str(payload.get("code") or "").strip()
            provider_message = str(payload.get("message") or "").strip()
            if provider_code:
                code = provider_code
            if provider_message:
                message = f"Mailer API rejected the email: {provider_message}"
    except Exception:
        pass
    return MailerAPIError(message, status_code=exc.code, code=code)


class MailerEmailBackend(BaseEmailBackend):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.endpoint = os.environ.get("CS_MAILER_API_URL", "").strip()
        self.api_key = os.environ.get("CS_MAILER_API_KEY", "").strip()
        parts = urlsplit(self.endpoint)
        if parts.scheme != "https" or not parts.netloc or parts.path != "/api/v1/emails":
            raise ImproperlyConfigured("CS_MAILER_API_URL must be an HTTPS /api/v1/emails endpoint")
        if not self.api_key.startswith("cs_live_"):
            raise ImproperlyConfigured("CS_MAILER_API_KEY must be a production sending key")

    def send_messages(self, email_messages):
        count = 0
        for message in email_messages:
            try:
                sent = self._send(message)
            except Exception:
                if not self.fail_silently:
                    raise
            else:
                count += int(sent)
        return count

    def _send(self, message):
        if not message.recipients():
            return False
        display_name, sender = parseaddr(message.from_email or "")
        if not sender.lower().endswith("@crescentsphere.com"):
            raise ValueError("Application sender must use crescentsphere.com")
        configured_brand = os.environ.get("DOCGEN_PRODUCT_NAME", "CS Fatoora").strip() or "CS Fatoora"
        brand_name = "CS Fatoora" if configured_brand.casefold() in {"cs docs", "docgen", "cs notes", "crescentsphere notes", "crescent sphere notes"} else configured_brand
        legacy_display_name = display_name.casefold() in {"cs docs", "docgen", "cs notes", "crescentsphere notes", "crescent sphere notes"}
        branded_from = message.from_email if display_name and not legacy_display_name else formataddr((brand_name, sender))
        headers = message.extra_headers or {}
        if set(headers) - {"Message-ID"}:
            raise ValueError("Mailer API does not support custom email headers")
        reply_to = message.reply_to or []
        if len(reply_to) > 1:
            raise ValueError("Mailer API supports one Reply-To address")
        html = None
        for content, content_type in getattr(message, "alternatives", []):
            if content_type != "text/html" or html is not None:
                raise ValueError("Mailer API supports one HTML alternative")
            html = content
        attachments = []
        for attachment in message.attachments:
            if not isinstance(attachment, tuple) or len(attachment) != 3:
                raise ValueError("Mailer API supports ordinary file attachments only")
            filename, content, content_type = attachment
            if isinstance(content, str):
                content = content.encode("utf-8")
            attachments.append({
                "filename": filename,
                "content": base64.b64encode(content).decode("ascii"),
                "content_type": content_type or "application/octet-stream",
            })
        payload = {
            "from": branded_from,
            "to": message.to or [],
            "cc": message.cc or [],
            "bcc": message.bcc or [],
            "subject": message.subject,
            "text": message.body,
            "html": html,
            "reply_to": reply_to[0] if reply_to else None,
            "attachments": attachments,
            "environment": "production",
        }
        stable_id = headers.get("Message-ID") or str(uuid.uuid4())
        request = Request(
            self.endpoint,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
                "Idempotency-Key": f"notes-{uuid.uuid5(uuid.NAMESPACE_URL, stable_id)}",
            },
            method="POST",
        )
        try:
            with urlopen(request, timeout=15) as response:
                if response.status not in (200, 201, 202):
                    raise RuntimeError(f"Mailer API returned HTTP {response.status}")
                receipt = json.load(response)
                if receipt.get("data", {}).get("status") != "queued" or not receipt["data"].get("id"):
                    raise RuntimeError("Mailer API did not return a queued email receipt")
        except HTTPError as exc:
            raise _mailer_http_error(exc) from exc
        except TimeoutError as exc:
            raise MailerAPIError("Mailer API request timed out", code="mailer_timeout") from exc
        except URLError as exc:
            if isinstance(exc.reason, ssl.SSLCertVerificationError):
                code = "mailer_tls_error"
            elif isinstance(exc.reason, socket.gaierror):
                code = "mailer_dns_error"
            elif isinstance(exc.reason, (TimeoutError, socket.timeout)):
                code = "mailer_timeout"
            else:
                code = "mailer_unreachable"
            raise MailerAPIError("Mailer API could not be reached", code=code) from exc
        return True
