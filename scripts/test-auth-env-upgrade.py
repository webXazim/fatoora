"""Regression checks for immutable MFA key upgrades; uses temporary QA files only."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import os
import runpy
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).with_name("auth_env.py")
UPGRADE = runpy.run_path(str(SCRIPT))["ensure_auth_mfa_key"]


class AuthEnvUpgradeTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / ".env"

    def upgrade(self, **options):
        output = StringIO()
        with redirect_stdout(output):
            UPGRADE(self.path, **options)
        return output.getvalue()

    def test_missing_key_is_saved_once_and_other_settings_are_preserved(self):
        original = "# existing configuration\nSECRET_KEY=qa-unchanged-signing-key\nCUSTOM_UNKNOWN_SETTING=preserve-me"
        self.path.write_text(original)
        output = self.upgrade()
        saved = self.path.read_text()
        self.assertTrue(saved.startswith(original + "\n"))
        key = saved.split("AUTH_MFA_ENCRYPTION_KEY=", 1)[1].strip()
        self.assertGreaterEqual(len(key), 32)
        self.assertNotIn(key, output)
        self.upgrade()
        self.assertEqual(self.path.read_text(), saved)
        if os.name == "posix":
            self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)

    def test_blank_key_is_replaced_without_duplicate_assignment(self):
        self.path.write_text("BEFORE=unchanged\nAUTH_MFA_ENCRYPTION_KEY='' # not initialized\nAFTER=unchanged\n")
        self.upgrade()
        saved = self.path.read_text()
        self.assertEqual(saved.count("AUTH_MFA_ENCRYPTION_KEY="), 1)
        self.assertTrue(saved.startswith("BEFORE=unchanged\n"))
        self.assertTrue(saved.endswith("AFTER=unchanged\n"))

    def test_valid_quoted_key_is_preserved_byte_for_byte(self):
        original = "AUTH_MFA_ENCRYPTION_KEY='qa-enrolled-key-" + "x" * 48 + "' # keep this key\nOTHER=value\n"
        self.path.write_text(original)
        self.upgrade()
        self.assertEqual(self.path.read_text(), original)
        self.upgrade(check_only=True)
        self.assertEqual(self.path.read_text(), original)

    def test_invalid_or_duplicate_key_is_never_rotated(self):
        for content in ["AUTH_MFA_ENCRYPTION_KEY=short\n", "AUTH_MFA_ENCRYPTION_KEY=REQUIRED_GENERATE_INDEPENDENT_RANDOM_SECRET\n", "AUTH_MFA_ENCRYPTION_KEY='broken\n", "AUTH_MFA_ENCRYPTION_KEY=#ambiguous-existing-key-" + "x" * 48 + "\n", "AUTH_MFA_ENCRYPTION_KEY=\nAUTH_MFA_ENCRYPTION_KEY=\n"]:
            with self.subTest(content=content):
                self.path.write_text(content)
                with self.assertRaises(ValueError):
                    self.upgrade()
                self.assertEqual(self.path.read_text(), content)

    def test_literal_hash_and_inline_comment_do_not_change_an_existing_key(self):
        content = "AUTH_MFA_ENCRYPTION_KEY=qa-" + "x" * 48 + "#literal # operator comment\n"
        self.path.write_text(content)
        self.upgrade()
        self.assertEqual(self.path.read_text(), content)

    def test_preflight_check_does_not_generate_a_key(self):
        self.path.write_text("OTHER=value\n")
        with self.assertRaisesRegex(ValueError, "--auth-only"):
            self.upgrade(check_only=True)
        self.assertEqual(self.path.read_text(), "OTHER=value\n")

    def test_cli_auth_only_does_not_require_a_domain_or_expose_key(self):
        self.path.write_text("OTHER=value\n")
        command = [sys.executable, str(SCRIPT.with_name("configure-vps.py")), "--env-file", str(self.path), "--auth-only"]
        result = subprocess.run(command, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        key = self.path.read_text().split("AUTH_MFA_ENCRYPTION_KEY=", 1)[1].strip()
        self.assertNotIn(key, result.stdout + result.stderr)
        checked = subprocess.run([sys.executable, str(SCRIPT.with_name("configure-vps.py")), "--env-file", str(self.path), "--check-auth"], text=True, capture_output=True)
        self.assertEqual(checked.returncode, 0, checked.stderr)

    def test_control_scripts_load_via_runpy_without_scripts_on_python_path(self):
        for filename in ["configure-vps.py", "vps_preflight.py"]:
            with self.subTest(filename=filename):
                script = SCRIPT.with_name(filename)
                result = subprocess.run([
                    sys.executable, "-I", "-c",
                    "import runpy,sys; ns=runpy.run_path(sys.argv[1]); assert callable(ns['ensure_auth_mfa_key']); assert callable(ns['main'])",
                    str(script),
                ], cwd=self.path.parent, text=True, capture_output=True)
                self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
