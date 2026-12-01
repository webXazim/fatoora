from pathlib import Path

from django.conf import settings
from django.http import FileResponse, Http404


def auth_brand_asset(request, service):
    if service not in {"connect", "docs", "mail", "mailer", "notes", "keylang"}:
        raise Http404
    path = Path(settings.BASE_DIR) / "apps/accounts/auth_assets" / f"{service}.svg"
    return FileResponse(path.open("rb"), content_type="image/svg+xml")
