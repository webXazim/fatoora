#!/usr/bin/env python3
"""Read-only public checks for all four CrescentSphere sign-in services."""

from __future__ import annotations

import json
import argparse
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen


PRODUCTS = {
    "CS Fatoora": {
        "origin": "https://docs.crescentsphere.com",
        "status": "/api/v1/auth/federation/status/",
        "peer": "https://connect.crescentsphere.com",
    },
    "CS Connect": {
        "origin": "https://connect.crescentsphere.com",
        "status": "/api/v1/accounts/federation/status/",
        "peer": "https://docs.crescentsphere.com",
    },
}


def public_json(url: str, *, origin: str | None = None) -> dict:
    headers = {"Accept": "application/json", "User-Agent": "CrescentSphere cross-login readiness"}
    if origin:
        headers["Origin"] = origin
    request = Request(url, headers=headers)
    with urlopen(request, timeout=8) as response:
        if urlparse(response.geturl()).netloc != urlparse(url).netloc:
            raise ValueError("Unexpected cross-host redirect")
        if response.status != 200:
            raise ValueError(f"HTTP {response.status}")
        payload = json.load(response)
    if not isinstance(payload, dict):
        raise ValueError("Expected a JSON object")
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pair-only", action="store_true", help="Check only Docs and Connect during their URL repair.")
    args = parser.parse_args()
    problems: list[str] = []
    for name, product in PRODUCTS.items():
        status_url = product["origin"] + product["status"]
        try:
            status = public_json(status_url)
        except (HTTPError, URLError, OSError, ValueError, json.JSONDecodeError) as exc:
            problems.append(f"{name}: status endpoint unavailable ({type(exc).__name__})")
            continue
        if status.get("enabled") is not True:
            problems.append(f"{name}: federation is disabled")
            continue
        if name == "CS Connect" and not args.pair_only:
            providers = status.get("providers", {})
            for provider in ("notes", "mail", "mailer"):
                if providers.get(provider) is not True:
                    problems.append(f"CS Connect: {provider} account provider is unavailable")
        session_url = status.get("session_account_url")
        parsed = urlparse(session_url) if isinstance(session_url, str) else None
        if not parsed or f"{parsed.scheme}://{parsed.netloc}" != product["peer"]:
            problems.append(f"{name}: peer account URL does not point to {product['peer']}")
            continue
        try:
            peer_status = public_json(session_url, origin=product["origin"])
        except (HTTPError, URLError, OSError, ValueError, json.JSONDecodeError) as exc:
            problems.append(f"{name}: peer account endpoint unavailable ({type(exc).__name__})")
            continue
        if not isinstance(peer_status.get("signed_in"), bool):
            problems.append(f"{name}: peer account endpoint returned an unexpected response")
            continue
        print(f"PASS: {name} points to a reachable {product['peer']} account endpoint")

    if not args.pair_only:
        for name, origin, path, fields in (
            ("CS Mail", "https://mail.crescentsphere.com", "/api/auth/connect/config", ("client_id", "authorize_url", "redirect_uri")),
            ("CS Mailer", "https://mailer.crescentsphere.com", "/api/v1/auth/connect/config", ("clientId", "authorizeUrl", "redirectUri")),
        ):
            try:
                response = public_json(origin + path)
                config = response.get("data", response)
                if not isinstance(config, dict) or config.get("enabled") is not True:
                    problems.append(f"{name}: CS Connect sign-in is disabled")
                    continue
                client, authorize, callback = (config.get(field) for field in fields)
                if not client or authorize != "https://connect.crescentsphere.com/o/authorize/" or callback != origin + "/auth/connect/callback":
                    problems.append(f"{name}: OAuth client or production URLs are misconfigured")
                    continue
                print(f"PASS: {name} advertises the canonical CS Connect authorization URL and callback")
            except (HTTPError, URLError, OSError, ValueError, json.JSONDecodeError) as exc:
                problems.append(f"{name}: sign-in config endpoint unavailable ({type(exc).__name__})")

    for problem in problems:
        print(f"FAIL: {problem}")
    if problems:
        print("Cross-account sign-in is not ready. Do not advertise it as available across products.")
        return 1
    print("Public sign-in configuration checks passed. Complete interactive first-use, returning-user and account-linking tests before release.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
