from pathlib import Path
import sys

root = Path(__file__).resolve().parents[1]
errors = []

files = {
    "models": root / "apps/documents/models.py",
    "enums": root / "apps/documents/enums.py",
    "resolver": root / "apps/documents/output_preferences.py",
    "migration": root / "apps/documents/migrations/0022_letterhead_output_foundation.py",
    "admin": root / "apps/documents/admin.py",
}
for label, path in files.items():
    if not path.exists():
        errors.append(f"missing {label}: {path}")

if not errors:
    content = {key: path.read_text() for key, path in files.items()}
    checks = [
        ("letterhead profile model", "class LetterheadProfile" in content["models"]),
        ("letterhead version model", "class LetterheadVersion" in content["models"]),
        ("letterhead default model", "class LetterheadDefault" in content["models"]),
        ("typed output preference model", "class DocumentOutputPreference" in content["models"]),
        ("first/continuation page geometry", all(marker in content["models"] for marker in ["first_top_mm", "continuation_top_mm", "continuation_page_index"])),
        ("private source/render assets", all(marker in content["models"] for marker in ["source_file", "render_file", "preview_file"])),
        ("version pin and lock", "letterhead_version" in content["models"] and "locked_at" in content["models"]),
        ("default hierarchy", "_resolve_default_profile" in content["resolver"] and "definition_id=document.definition_id" in content["resolver"] and "definition__isnull=True" in content["resolver"]),
        ("ready-only auto version", "version.status != \"ready\"" in content["resolver"]),
        ("legacy ui state compatibility", "legacy-ui-state" in content["resolver"] and "migrated_from_ui_state" in content["migration"]),
        ("migration is selective", 'if "layout" not in ui_state and "footer" not in ui_state' in content["migration"]),
        ("business default uniqueness", "unique_business_letterhead_default" in content["models"] and "unique_business_letterhead_default" in content["migration"]),
        ("document type default uniqueness", "unique_document_type_letterhead_default" in content["models"] and "unique_document_type_letterhead_default" in content["migration"]),
        ("admin registrations", all(marker in content["admin"] for marker in ["@admin.register(LetterheadProfile)", "@admin.register(LetterheadVersion)", "@admin.register(LetterheadDefault)", "@admin.register(DocumentOutputPreference)"])),
    ]
    errors.extend(label for label, ok in checks if not ok)

if errors:
    print("Upgrade 109 letterhead foundation verification FAILED")
    for item in errors:
        print("-", item)
    sys.exit(1)

print("Upgrade 109 letterhead foundation verification PASSED")
