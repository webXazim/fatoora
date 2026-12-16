SSH_ADMIN_ORIGIN = "http://localhost:18084"


def valid_production_csrf_origins(origins: list[str], *, ssh_admin_enabled: bool) -> bool:
    """Require a public HTTPS origin and allow the exact SSH admin origin when enabled."""
    if (SSH_ADMIN_ORIGIN in origins) != ssh_admin_enabled:
        return False
    public_origins = [origin for origin in origins if origin != SSH_ADMIN_ORIGIN]
    return bool(public_origins) and all(
        origin.startswith("https://")
        and "*" not in origin
        and not any(marker in origin.lower() for marker in ("localhost", "127.0.0.1", "0.0.0.0", "[::1]"))
        for origin in public_origins
    )
