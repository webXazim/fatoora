"""Targeted immutable MFA-key upgrades for Docs production environments."""
from __future__ import annotations
import os
from pathlib import Path
import re
import secrets
import shlex
import tempfile

PLACEHOLDER_PATTERN = re.compile(
    r"(?:change[-_ ]?me|replace[-_ ]?(?:me|with)|required_|example\.com|your[-_ ])",
    re.IGNORECASE,
)


def is_placeholder(value: str | None) -> bool:
    if not value or not value.strip():
        return False
    return bool(PLACEHOLDER_PATTERN.search(value.strip().strip("\"'")))


def write_private_env(path: Path, content: str) -> None:
    """Atomically replace a dotenv file without creating a public secret window."""
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temporary_path = Path(temporary_name)
    try:
        os.chmod(temporary_path, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_path, path)
        os.chmod(path, 0o600)
    except BaseException:
        try:
            os.close(descriptor)
        except OSError:
            pass
        temporary_path.unlink(missing_ok=True)
        raise


def ensure_auth_mfa_key(path: Path, *, check_only: bool = False) -> int:
    """Upgrade just the immutable MFA key, preserving every other setting."""
    content = path.read_text(encoding="utf-8-sig")
    lines = content.splitlines(keepends=True)
    pattern = re.compile(r"^\s*(?:export\s+)?AUTH_MFA_ENCRYPTION_KEY\s*=\s*(.*?)\s*$")
    entries = [(index, match.group(1)) for index, line in enumerate(lines)
               if (match := pattern.match(line))]
    if len(entries) > 1:
        raise ValueError("Duplicate AUTH_MFA_ENCRYPTION_KEY assignments; refusing to change the encryption key.")
    value = ""
    if entries:
        raw = entries[0][1]
        if raw.startswith(("'", '"')):
            try:
                parsed = shlex.split(raw, comments=True, posix=True)
            except ValueError:
                raise ValueError("Malformed AUTH_MFA_ENCRYPTION_KEY; restore the existing key from secure configuration.") from None
            if len(parsed) != 1:
                raise ValueError("Malformed AUTH_MFA_ENCRYPTION_KEY; restore the existing key from secure configuration.")
            value = parsed[0]
        elif raw.startswith("#"):
            raise ValueError("Ambiguous AUTH_MFA_ENCRYPTION_KEY; quote a key starting with # or leave the assignment empty for initialization.")
        else:
            # Dotenv treats # as an inline comment only after whitespace.
            value = re.split(r"\s+#", raw, maxsplit=1)[0].strip()
    if value:
        if len(value) < 32 or is_placeholder(value):
            raise ValueError("AUTH_MFA_ENCRYPTION_KEY is invalid; refusing to replace a nonempty encryption key. Restore the correct dedicated key of at least 32 characters.")
        print("AUTH_MFA_ENCRYPTION_KEY is configured; existing key preserved.")
        return 0
    if check_only:
        raise ValueError("AUTH_MFA_ENCRYPTION_KEY is missing. Initialize it once with: python3 scripts/configure-vps.py --env-file " + str(path) + " --auth-only; preserve and back up the resulting key.")
    assignment = "AUTH_MFA_ENCRYPTION_KEY=" + secrets.token_urlsafe(48) + "\n"
    if entries:
        lines[entries[0][0]] = assignment
        updated = "".join(lines)
    else:
        updated = content + ("\n" if content and not content.endswith("\n") else "") + assignment
    write_private_env(path, updated)
    print("Initialized AUTH_MFA_ENCRYPTION_KEY in " + path.name + "; value not printed. Preserve and back up this key before enrolling authenticators.")
    return 0
