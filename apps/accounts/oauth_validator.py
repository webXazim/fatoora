"""Serialize OAuth issuance with account recovery and factor changes."""
from datetime import timedelta
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone
from oauthlib.oauth2 import InvalidGrantError
from oauth2_provider.models import get_grant_model, get_refresh_token_model
from oauth2_provider.oauth2_validators import OAuth2Validator
from . import models


class AccountOAuthValidator(OAuth2Validator):
    def invalidate_authorization_code(self, client_id, code, request, *args, **kwargs):
        # OAuthlib calls this after save_bearer_token. This request already
        # consumed its grant atomically with persistence; the parent would
        # otherwise report invalid_grant after creating valid credentials.
        if getattr(request, "_cs_consumed_grant", None) == (request.client.pk, code):
            request._cs_consumed_grant = None
            return
        return super().invalidate_authorization_code(client_id, code, request, *args, **kwargs)

    def account(self, user, request):
        current = get_user_model().objects.select_for_update().get(pk=user.pk)
        verified = bool(getattr(current, "email_verified", getattr(current, "is_email_verified", False)))
        require_verified = getattr(settings, "AUTH_REQUIRE_EMAIL_VERIFICATION", False) or getattr(settings, "DOCGEN_REQUIRE_EMAIL_VERIFICATION", False)
        if not current.is_active or current.password != user.password or current.email != user.email or (require_verified and not verified):
            raise InvalidGrantError(request=request)
        return current

    @transaction.atomic
    def save_authorization_code(self, client_id, code, request, *args, **kwargs):
        sid = getattr(request.user, "_cs_cookie_factor_sid", None)
        current = self.account(request.user, request)
        enabled = models.AccountAuthenticator.objects.filter(user=current, enabled_at__isnull=False).exists() or bool(getattr(current, "two_factor_enabled", False))
        if enabled:
            try:
                if hasattr(models, "UserSession"):
                    proof = models.UserSession.objects.filter(pk=sid, user=current, mfa_verified=True, revoked_at__isnull=True, expires_at__gt=timezone.now()).exists()
                else:
                    proof = models.AccountSession.objects.filter(session_id=sid, user=current, metadata__mfa_verified=True, revoked_at__isnull=True, ended_at__isnull=True, created_at__gt=timezone.now()-timedelta(days=7)).exists()
            except (ValueError, TypeError):
                proof = False
            if not proof:
                raise InvalidGrantError(request=request)
        request.user = current
        return super().save_authorization_code(client_id, code, request, *args, **kwargs)

    def _save_bearer_token(self, token, request, *args, **kwargs):
        # The parent wraps this hook in a transaction. Lock account first, as
        # recovery/factor changes do, then recheck and consume the original grant.
        if request.grant_type == "client_credentials":
            return super()._save_bearer_token(token, request, *args, **kwargs)
        current = self.account(request.user, request)
        request.user = current
        if request.grant_type == "authorization_code":
            grant = get_grant_model().objects.select_for_update().filter(code=request.code, application=request.client, user=current, expires__gt=timezone.now()).first()
            if grant is None:
                raise InvalidGrantError(request=request)
            grant.delete()  # Atomic with token persistence; concurrent replay fails.
        elif request.grant_type == "refresh_token":
            refresh = get_refresh_token_model().objects.select_for_update().filter(token=request.refresh_token, application=request.client, user=current, revoked__isnull=True).first()
            if refresh is None:
                raise InvalidGrantError(request=request)
            request.refresh_token_instance = refresh
        else:
            raise InvalidGrantError(request=request)
        result = super()._save_bearer_token(token, request, *args, **kwargs)
        if request.grant_type == "authorization_code":
            request._cs_consumed_grant = (request.client.pk, request.code)
        return result
