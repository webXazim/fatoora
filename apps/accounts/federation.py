from __future__ import annotations

import base64
import hashlib
import secrets
from urllib.parse import urlencode, urlsplit

import requests
from django.conf import settings
from django.core.cache import cache
from django.http import HttpResponseRedirect
from rest_framework.exceptions import APIException, NotFound, ValidationError
from rest_framework.response import Response


STATE_COOKIE = "notes_federation_state"
STATE_TTL_SECONDS = 300
TICKET_TTL_SECONDS = 300


class FederationUnavailable(APIException):
    status_code = 503
    default_detail = "Cross-product sign-in is not configured."
    default_code = "federation_unavailable"


def peer_config() -> dict[str, str]:
    values = {
        "provider": str(getattr(settings, "FEDERATION_PEER_PROVIDER", "messenger")),
        "authorize_url": str(getattr(settings, "FEDERATION_PEER_AUTHORIZE_URL", "")),
        "token_url": str(getattr(settings, "FEDERATION_PEER_TOKEN_URL", "")),
        "userinfo_url": str(getattr(settings, "FEDERATION_PEER_USERINFO_URL", "")),
        "client_id": str(getattr(settings, "FEDERATION_PEER_CLIENT_ID", "")),
        "client_secret": str(getattr(settings, "FEDERATION_PEER_CLIENT_SECRET", "")),
        "redirect_uri": str(getattr(settings, "FEDERATION_CALLBACK_URL", "")),
        "frontend_callback": str(getattr(settings, "FEDERATION_FRONTEND_CALLBACK_URL", "")),
    }
    if not getattr(settings, "CROSS_SERVICE_LOGIN_ENABLED", False) or not getattr(settings, "FEDERATION_ENABLED", False) or not all(values.values()):
        raise FederationUnavailable()
    if not all(values[key].startswith("https://") for key in ("authorize_url", "token_url", "userinfo_url", "redirect_uri", "frontend_callback")):
        raise FederationUnavailable("Federation endpoints must use HTTPS.")
    production_hosts = {"docs.crescentsphere.com", "notes.crescentsphere.com", "crescentsphere.com"}
    if (str(getattr(settings, "APP_DOMAIN", "")).lower() in production_hosts
            or urlsplit(values["redirect_uri"]).hostname in production_hosts):
        peer_hosts = {urlsplit(values[key]).netloc for key in ("authorize_url", "token_url", "userinfo_url")}
        if peer_hosts != {"connect.crescentsphere.com"}:
            raise FederationUnavailable("The CS Connect federation origin is misconfigured.")
        if (urlsplit(values["redirect_uri"]).netloc != "docs.crescentsphere.com"
                or urlsplit(values["frontend_callback"]).netloc != "docs.crescentsphere.com"):
            raise FederationUnavailable("The CS Fatoora federation callback origin is misconfigured.")
    return values


def federation_is_configured() -> bool:
    try:
        peer_config()
    except FederationUnavailable:
        return False
    return True


def federation_peer_origin() -> str:
    config = peer_config()
    parsed = urlsplit(config["authorize_url"])
    return f"{parsed.scheme}://{parsed.netloc}"


def start_response(next_path: str = "/", identity_provider: str = "connect") -> Response:
    if identity_provider not in {"connect", "docs", "mail", "mailer", "notes", "keylang"}:
        raise ValidationError("Unknown account provider.")
    config = peer_config()
    safe_next = next_path if next_path.startswith("/") and not next_path.startswith("//") else "/"
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    cache.set(f"federation:state:{state}", {"verifier": verifier, "next": safe_next}, STATE_TTL_SECONDS)
    query = urlencode({
        "response_type": "code",
        "client_id": config["client_id"],
        "redirect_uri": config["redirect_uri"],
        "scope": "openid email profile",
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "identity_provider": identity_provider,
    })
    response = Response({"authorization_url": f'{config["authorize_url"]}?{query}'})
    response.set_cookie(STATE_COOKIE, state, max_age=STATE_TTL_SECONDS, secure=True, httponly=True, samesite="Lax", path="/")
    return response


def callback_response(request) -> HttpResponseRedirect:
    config = peer_config()
    state = str(request.query_params.get("state") or "")
    code = str(request.query_params.get("code") or "")
    if not state or not secrets.compare_digest(state, str(request.COOKIES.get(STATE_COOKIE) or "")):
        raise ValidationError({"detail": "The sign-in state is invalid or expired.", "code": "invalid_state"})
    state_data = cache.get(f"federation:state:{state}")
    if not state_data or not cache.add(f"federation:state-used:{state}", True, STATE_TTL_SECONDS):
        raise ValidationError({"detail": "This sign-in request has expired or was already used.", "code": "state_replayed"})
    cache.delete(f"federation:state:{state}")
    if request.query_params.get("error"):
        redirect = HttpResponseRedirect(f'{config["frontend_callback"]}?{urlencode({"error": "access_denied", "next": state_data["next"]})}')
        redirect.delete_cookie(STATE_COOKIE, path="/")
        return redirect
    if not code:
        raise ValidationError({"detail": "The identity provider did not return an authorization code."})
    try:
        token_response = requests.post(config["token_url"], data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": config["redirect_uri"],
            "client_id": config["client_id"],
            "client_secret": config["client_secret"],
            "code_verifier": state_data["verifier"],
        }, timeout=8, allow_redirects=False)
        token_response.raise_for_status()
        access_token = str(token_response.json().get("access_token") or "")
        if not access_token:
            raise ValueError("missing access token")
        profile_response = requests.get(
            config["userinfo_url"],
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=8,
            allow_redirects=False,
        )
        profile_response.raise_for_status()
        profile = profile_response.json()
    except (requests.RequestException, ValueError, TypeError) as exc:
        raise FederationUnavailable("The identity provider could not complete sign-in.") from exc
    if not profile.get("sub") or not profile.get("email") or profile.get("email_verified") is not True:
        raise ValidationError({"detail": "A verified provider email is required."})
    ticket = secrets.token_urlsafe(32)
    cache.set(f"federation:ticket:{ticket}", {"provider": config["provider"], "profile": profile}, TICKET_TTL_SECONDS)
    redirect = HttpResponseRedirect(f'{config["frontend_callback"]}?{urlencode({"ticket": ticket, "next": state_data["next"]})}')
    redirect.delete_cookie(STATE_COOKIE, path="/")
    return redirect


def get_ticket(ticket: str) -> dict:
    payload = cache.get(f"federation:ticket:{ticket}")
    if not payload or cache.get(f"federation:ticket-used:{ticket}"):
        raise NotFound("This sign-in ticket is invalid or expired.")
    return payload


def consume_ticket(ticket: str) -> None:
    if not cache.add(f"federation:ticket-used:{ticket}", True, TICKET_TTL_SECONDS):
        raise NotFound("This sign-in ticket is invalid or expired.")
    cache.delete(f"federation:ticket:{ticket}")
