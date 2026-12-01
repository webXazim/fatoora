from __future__ import annotations

import secrets
from urllib.parse import urlsplit

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from oauth2_provider.models import get_application_model


def validated_https_url(value: str, *, origin_only: bool = False) -> str:
    normalized = value.strip().rstrip("/") if origin_only else value.strip()
    parsed = urlsplit(normalized)
    if parsed.scheme != "https" or not parsed.netloc or parsed.username or parsed.password:
        raise CommandError("URLs must use HTTPS and include a valid hostname.")
    if parsed.fragment:
        raise CommandError("URLs must not contain fragments.")
    if origin_only and (parsed.path not in {"", "/"} or parsed.query):
        raise CommandError("Allowed origin must contain only scheme and hostname.")
    return normalized


class Command(BaseCommand):
    help = "Provision or explicitly rotate a confidential OAuth client for a peer Crescentsphere product."

    def add_arguments(self, parser):
        parser.add_argument("--name", required=True)
        parser.add_argument("--redirect-uri", required=True)
        parser.add_argument("--allowed-origin", required=True)
        parser.add_argument("--rotate", action="store_true")

    @transaction.atomic
    def handle(self, *args, **options):
        name = str(options["name"]).strip()
        if not name or len(name) > 255:
            raise CommandError("--name must contain 1 to 255 characters.")
        redirect_uri = validated_https_url(str(options["redirect_uri"]))
        allowed_origin = validated_https_url(str(options["allowed_origin"]), origin_only=True)
        Application = get_application_model()
        application = Application.objects.filter(name=name).first()
        if application is not None and not options["rotate"]:
            raise CommandError(
                f"OAuth application {name!r} already exists. Its plaintext secret cannot be recovered; "
                "use --rotate only when you intend to replace the peer credentials."
            )

        client_id = secrets.token_urlsafe(36)
        client_secret = secrets.token_urlsafe(64)
        if application is None:
            application = Application(name=name)
        application.client_id = client_id
        application.client_secret = client_secret
        application.client_type = Application.CLIENT_CONFIDENTIAL
        application.authorization_grant_type = Application.GRANT_AUTHORIZATION_CODE
        application.redirect_uris = redirect_uri
        application.allowed_origins = allowed_origin
        application.algorithm = Application.RS256_ALGORITHM
        application.skip_authorization = False
        application.hash_client_secret = True
        application.full_clean()
        application.save()

        self.stdout.write(f"FEDERATION_PEER_CLIENT_ID={client_id}")
        self.stdout.write(f"FEDERATION_PEER_CLIENT_SECRET={client_secret}")
