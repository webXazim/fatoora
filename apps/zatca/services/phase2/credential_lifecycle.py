from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from django.utils import timezone


@dataclass(frozen=True, slots=True)
class CredentialLifecycleStatus:
    status: str
    message: str
    days_until_expiry: int | None
    renewal_required: bool
    revocation_required: bool

    def as_dict(self) -> dict:
        return {
            'status': self.status,
            'message': self.message,
            'days_until_expiry': self.days_until_expiry,
            'renewal_required': self.renewal_required,
            'revocation_required': self.revocation_required,
        }


def evaluate_credential_lifecycle(profile) -> CredentialLifecycleStatus:
    explicit = str(getattr(profile, 'production_credential_status', '') or '').strip().lower()
    if explicit in {'revoked', 'revocation_pending'}:
        return CredentialLifecycleStatus(
            status=explicit,
            message='Production CSID is revoked or awaiting authoritative revocation evidence. Live transport is blocked and a replacement EGS is required.',
            days_until_expiry=None,
            renewal_required=False,
            revocation_required=True,
        )

    expires_at = getattr(profile, 'certificate_expires_at', None)
    if expires_at is None:
        if explicit == 'not_issued':
            return CredentialLifecycleStatus(
                status='not_issued',
                message='Production CSID has not been issued for this EGS.',
                days_until_expiry=None,
                renewal_required=False,
                revocation_required=False,
            )
        return CredentialLifecycleStatus(
            status='unknown',
            message='Production certificate expiry could not be parsed from the stored CSID. Keep live cutover blocked until certificate metadata is refreshed.',
            days_until_expiry=None,
            renewal_required=True,
            revocation_required=False,
        )

    now = timezone.now()
    if expires_at <= now:
        return CredentialLifecycleStatus(
            status='expired',
            message='Production CSID certificate is expired. Renew the credential before any live submission.',
            days_until_expiry=0,
            renewal_required=True,
            revocation_required=False,
        )

    days = max(0, int((expires_at - now).total_seconds() // 86400))
    if expires_at <= now + timedelta(days=30):
        return CredentialLifecycleStatus(
            status='renewal_due',
            message='Production CSID expires within 30 days. Use the dedicated credential-renewal workflow with a fresh FATOORA OTP.',
            days_until_expiry=days,
            renewal_required=True,
            revocation_required=False,
        )

    return CredentialLifecycleStatus(
        status='valid',
        message='Production credential generation is active and the certificate is not near expiry.',
        days_until_expiry=days,
        renewal_required=False,
        revocation_required=False,
    )
