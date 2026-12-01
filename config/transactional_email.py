"""Shared production email presentation; content and delivery remain service-owned."""
from html import escape
from pathlib import Path
import re
from urllib.parse import urlsplit

SERVICES = {"connect": "CS Connect", "docs": "CS Fatoora", "mail": "CS Mail", "mailer": "CS Mailer", "notes": "CS Notes", "keylang": "CS KeyLang"}
_SHELL = Path(__file__).with_name("transactional-email.html").read_text(encoding="utf-8")


def _safe_link(value: str) -> bool:
    try:
        parts = urlsplit(value)
    except ValueError:
        return False
    return parts.scheme in {"https", "http"} and bool(parts.hostname) and not any(ord(char) < 32 for char in value)


def layout(service: str, title: str, content: str, *, preheader: str = "", security_note: str = "") -> str:
    """Content is trusted HTML produced by the escaped builders below."""
    name = SERVICES[service]
    origin = f"https://{service}.crescentsphere.com"
    values = {
        "title": title, "service_name": name, "origin": origin,
        "host": f"{service}.crescentsphere.com",
        "logo_url": f"{origin}/email-assets/{service}.png",
        "preheader": preheader or f"{title} — {name}",
        "security_note": security_note or "If you did not request this email, you can ignore it. Never share sign-in codes, passwords or recovery secrets.",
    }
    # One substitution pass prevents user content from becoming template syntax.
    values = {key: escape(str(value), quote=True) for key, value in values.items()}
    values["content"] = content
    return re.sub(r"\{\{([a-z_]+)\}\}", lambda match: values[match[1]], _SHELL)


def render(service: str, title: str, text: str, *, code: str = "", code_label: str = "Your one-time code", action_url: str = "", action_label: str = "Continue", preheader: str = "", security_note: str = "", details: tuple = ()) -> str:
    paragraphs = [part.strip() for part in re.split(r"\n\s*\n", text.strip()) if part.strip()]
    if not action_url:
        action_url = next((part for part in paragraphs if "\n" not in part and " " not in part and _safe_link(part)), "")
    if action_url and not _safe_link(action_url):
        action_url = ""
    body = "".join(f'<p style="margin:0 0 16px;">{escape(part).replace(chr(10), "<br>")}</p>' for part in paragraphs if part != action_url and part != code)
    if code:
        body += f'<p style="margin:20px 0 8px;font-size:13px;color:#737373;">{escape(code_label)}</p><table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin-bottom:20px;"><tr><td align="center" style="padding:18px 12px;border:1px solid #e5e5e5;border-radius:10px;background:#fafafa;font-family:Consolas,monospace;font-size:30px;font-weight:700;letter-spacing:6px;color:#171717;">{escape(code)}</td></tr></table>'
    if details:
        rows = ''.join(f'<tr><td style="padding:6px 12px 6px 0;color:#737373;">{escape(str(label))}</td><td style="padding:6px 0;color:#171717;">{escape(str(value))}</td></tr>' for label, value in details if value)
        body += f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:16px 0;font-size:13px;line-height:1.6;">{rows}</table>'
    if action_url:
        url = escape(action_url, quote=True)
        body += f'<table role="presentation" cellpadding="0" cellspacing="0" border="0" style="margin:24px 0;"><tr><td bgcolor="#171717" style="border-radius:8px;background:#171717;"><a href="{url}" style="display:inline-block;padding:14px 22px;border:1px solid #171717;border-radius:8px;color:#ffffff;font-size:14px;font-weight:700;text-decoration:none;">{escape(action_label)}</a></td></tr></table><p style="margin:16px 0 6px;font-size:12px;color:#737373;">If the button does not work, copy this link into your browser:</p><p style="margin:0;font-size:12px;line-height:1.6;word-break:break-all;"><a href="{url}" style="color:#525252;text-decoration:underline;">{url}</a></p>'
    return layout(service, title, body, preheader=preheader.replace(code, "your one-time code") if code else preheader, security_note=security_note)
