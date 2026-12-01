#!/usr/bin/env python3
"""Source preflight for fail-closed delivery and explicit verification requests."""
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]

checks = [
    (
        ROOT / "apps/accounts/services.py",
        [
            "class AccountEmailDeliveryError",
            "message.send(fail_silently=False)",
            "otp.delete()",
            "Account OTP email submission failed",
        ],
    ),
    (
        ROOT / "apps/api/v1/views/auth.py",
        [
            "except AccountEmailDeliveryError:",
            '"code": "email_delivery_unavailable"',
            "status=status.HTTP_503_SERVICE_UNAVAILABLE",
            "transaction.set_rollback(True)",
        ],
    ),
    (
        ROOT / "config/mailer_email_backend.py",
        [
            "class MailerAPIError",
            "def _mailer_http_error",
            'receipt.get("data", {}).get("status") != "queued"',
        ],
    ),
    (
        ROOT / "frontend/fatoora/src/pages/EmailVerificationPage.tsx",
        [
            "readAuthCodeState('verify-email'",
            "writeAuthCodeState('verify-email'",
            "clearAuthCodeState('verify-email')",
            "useState(restored?.resendAt || 0)",
            'const purpose = "email_verification";',
            "onClick={resend}",
        ],
    ),
    (
        ROOT / "frontend/fatoora/src/pages/AuthRedirectPage.tsx",
        ["&sent=1", "writeAuthCodeState('verify-email'"],
    ),
    (
        ROOT / "frontend/fatoora/src/lib/authCodeState.ts",
        ["export function readAuthCodeState", "export function writeAuthCodeState", "export function authCodeRetrySeconds"],
    ),
]

FRONTEND = "frontend/fatoora/src/pages/EmailVerificationPage.tsx"


def validate(root: Path) -> list[str]:
    failures = []
    sources = {}
    for original, needles in checks:
        relative = original.relative_to(ROOT).as_posix()
        path = root / relative
        if not path.is_file():
            failures.append(f"missing file: {relative}")
            sources[relative] = ""
            continue
        text = sources[relative] = path.read_text(encoding="utf-8")
        for needle in needles:
            if needle not in text:
                failures.append(f"{relative} missing marker: {needle}")

    frontend = sources[FRONTEND]
    # Only the explicit button handler may request mail. Restoring the old
    # useEffect request would reintroduce the reload/cooldown failure.
    resend = re.search(r"const resend\s*=\s*async\s*\(\)\s*=>\s*\{(?P<body>[\s\S]*?)\n  \};", frontend)
    sends = list(re.finditer(r"\bsendOtpApi\s*\(", frontend))
    if not resend or len(sends) != 1 or not (resend.start("body") <= sends[0].start() < resend.end("body")):
        failures.append("Verification email must be sent only inside the explicit resend handler")
    if re.search(r"\bresend\s*\(|\buseEffect\s*\(\s*resend\b", frontend):
        failures.append("Verification resend must not be invoked during page loading or effects")
    if resend:
        for marker in ["actionPending.current", "Date.now() < resendAt", "result.resend_available_at", "result.expires_at", "authCodeRetrySeconds(err)", "setError(extractError(err));"]:
            if marker not in resend.group("body"):
                failures.append(f"Explicit verification resend missing protection: {marker}")
    if "sendOtpApi({ email, purpose }).catch(() => undefined)" in frontend:
        failures.append("EmailVerificationPage silently discards OTP send failures")

    services = sources["apps/accounts/services.py"]
    if "def send_account_otp_email" not in services:
        failures.append("Account OTP email delivery function is missing")
    else:
        otp_section = services.split("def send_account_otp_email", 1)[1].split("# ---------------------------------------------------------------------------", 1)[0]
        if "fail_silently=True" in otp_section:
            failures.append("Account OTP delivery still uses fail_silently=True")
    return failures


def main() -> int:
    failures = validate(ROOT)
    if failures:
        print("Account Mailer delivery hardening verification FAILED")
        for failure in failures:
            print(f" - {failure}")
        return 1
    print("PASS: Account OTP delivery fails closed, clears unsent challenges, surfaces retryable Mailer failures, and requires explicit sends with reload-safe deadlines.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
