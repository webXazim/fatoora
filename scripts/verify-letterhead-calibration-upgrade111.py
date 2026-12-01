from pathlib import Path
import ast
import sys

def calibrated_geometry_resolved(source: str) -> bool:
    """Check returned geometry structurally, including blank-paper conditionals.

    Uploaded stationery must still return calibrated first/continuation margins
    and the calibration revision together. Whitespace and conditional blank-paper
    reservations should not cause a release preflight failure.
    """
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return False
    resolver = next((node for node in tree.body if isinstance(node, ast.FunctionDef)
                     and node.name == "resolve_document_output"), None)
    if resolver is None or not any(isinstance(node, ast.ClassDef) and node.name == "ResolvedPageMargins" for node in tree.body):
        return False

    def contains_call(expression, function, *arguments):
        if expression is None:
            return False
        return any(
            isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == function
            and len(node.args) == len(arguments)
            and all((isinstance(arg, ast.Name) and arg.id == expected) if index == 0
                    else (isinstance(arg, ast.Constant) and arg.value == expected)
                    for index, (arg, expected) in enumerate(zip(node.args, arguments)))
            for node in ast.walk(expression)
        )

    for node in ast.walk(resolver):
        if not isinstance(node, ast.Return) or not isinstance(node.value, ast.Call):
            continue
        result = node.value
        if not isinstance(result.func, ast.Name) or result.func.id != "ResolvedDocumentOutput":
            continue
        fields = {keyword.arg: keyword.value for keyword in result.keywords}
        if (contains_call(fields.get("first_margins_mm"), "_margins", "version", "first")
                and contains_call(fields.get("continuation_margins_mm"), "_margins", "version", "continuation")
                and contains_call(fields.get("calibration_revision"), "_calibration_revision", "version")):
            return True
    return False


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    errors = []

    paths = {
        "rust_api": root / "rust/services/api/src/letterhead_api.rs",
        "rust_main": root / "rust/services/api/src/main.rs",
        "frontend_api": root / "frontend/fatoora/src/features/business-admin/server/letterheads.ts",
        "frontend_ui": root / "frontend/fatoora/src/features/business-admin/components/BusinessBrandingLetterheads.tsx",
        "foundation": root / "frontend/fatoora/src/features/business-admin/components/BusinessSettings.tsx",
        "css": root / "frontend/fatoora/src/styles/v2/pages/business-administration.css",
        "resolver": root / "apps/documents/output_preferences.py",
    }

    for label, path in paths.items():
        if not path.exists():
            errors.append(f"missing {label}: {path}")

    if not errors:
        c = {key: path.read_text(errors="replace") for key, path in paths.items()}
        checks = [
            ("calibration route", "/versions/{version_id}/calibration" in c["rust_main"] and "letterhead_api::calibrate_handler" in c["rust_main"]),
            ("owner-only calibration", "if !scope.can_manage { return manage_forbidden(); }" in c["rust_api"] and "calibrate_handler" in c["rust_api"]),
            ("current-version guard", "letterhead_calibration_stale_version" in c["rust_api"] and "current_version_id != Some(version_id)" in c["rust_api"]),
            ("optimistic calibration revision", "expected_calibration_revision" in c["rust_api"] and "letterhead_calibration_conflict" in c["rust_api"]),
            ("server-side safe-area validation", "MIN_CONTENT_WIDTH_MM" in c["rust_api"] and "MIN_CONTENT_HEIGHT_MM" in c["rust_api"] and "letterhead_calibration_safe_area_too_small" in c["rust_api"]),
            ("paper geometry validation", "paper_dimensions_mm" in c["rust_api"] and all(v in c["rust_api"] for v in ["210.0", "215.9", "279.4", "355.6"])),
            ("first and continuation persistence", all(v in c["rust_api"] for v in ["first_top_mm=$1", "continuation_top_mm=$5", "continuation_bottom_mm=$7"])),
            ("calibration audit", "business.letterhead.calibrated" in c["rust_api"] and "calibration_revision" in c["rust_api"]),
            ("calibration state returned", "calibration_revision: i64" in c["rust_api"] and "calibrated_at: Option<String>" in c["rust_api"]),
            ("renderer-facing geometry resolved", calibrated_geometry_resolved(c["resolver"])),
            ("typed frontend calibration API", "LetterheadCalibrationInput" in c["frontend_api"] and "calibrateLetterheadVersion" in c["frontend_api"] and "useCalibrateLetterheadVersion" in c["frontend_api"]),
            ("production mutation authority", "useCalibrateLetterheadVersion" in c["foundation"] and "onCalibrate:" in c["foundation"] and "calibrateLetterheadVersionMutation.isPending" in c["foundation"]),
            ("calibrate action", ">Calibrate<" in c["frontend_ui"] and "openCalibration" in c["frontend_ui"]),
            ("first/following page controls", "First page" in c["frontend_ui"] and "Continuation page" in c["frontend_ui"] and "Following pages" in c["frontend_ui"]),
            ("four-edge margin controls", all(f'label="{v}"' in c["frontend_ui"] for v in ["Top", "Right", "Bottom", "Left"])),
            ("live safe-area overlay", "safeArea(version, margins)" in c["frontend_ui"] and "ui-v2-letterhead-calibration__safe-area" in c["frontend_ui"]),
            ("paper ratio handling", "PAPER_DIMENSIONS_MM" in c["frontend_ui"] and "aspectRatio" in c["frontend_ui"]),
            ("image paper mismatch warning", "imageAspectWarning" in c["frontend_ui"] and "uploaded image aspect ratio differs" in c["frontend_ui"]),
            ("copy first-page geometry", "Copy first page" in c["frontend_ui"] and "continuationMarginsMm: cloneMargins(current.firstMarginsMm)" in c["frontend_ui"]),
            ("private PDF page-aware preview", "page={previewPage}" in c["frontend_ui"] and 'URL.createObjectURL(blob)' in c["frontend_ui"] and 'LetterheadPdfPreview' in c["frontend_ui"] and '<iframe' not in c["frontend_ui"]),
            ("calibration UI styles", "ui-v2-letterhead-calibration-layer" in c["css"] and "ui-v2-letterhead-calibration__margin-grid" in c["css"]),
        ]
        errors.extend(label for label, ok in checks if not ok)

    if errors:
        print("Upgrade 111 CS Fatoora letterhead calibration verification FAILED")
        for item in errors:
            print("-", item)
        sys.exit(1)

    print("Upgrade 111 CS Fatoora letterhead calibration verification PASSED")


if __name__ == "__main__":
    main()
