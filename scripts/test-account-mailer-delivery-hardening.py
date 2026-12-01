"""Regressions for the deployment gate, using disposable source copies only."""
from pathlib import Path
import runpy
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
VERIFIER = runpy.run_path(str(Path(__file__).with_name("verify-account-mailer-delivery-hardening.py")))
FRONTEND = VERIFIER["FRONTEND"]


class DeliveryPreflightTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        for original, _ in VERIFIER["checks"]:
            target = self.root / original.relative_to(ROOT)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(original.read_text(encoding="utf-8"), encoding="utf-8")

    def replace(self, relative, before, after):
        path = self.root / relative
        source = path.read_text(encoding="utf-8")
        self.assertIn(before, source)
        path.write_text(source.replace(before, after), encoding="utf-8")

    def errors(self):
        return VERIFIER["validate"](self.root)

    def test_current_reload_safe_flow_passes_without_old_mount_send_markers(self):
        self.assertEqual(self.errors(), [])

    def test_restoring_an_automatic_mount_send_is_rejected(self):
        self.replace(FRONTEND, "  const purpose =", "  useEffect(() => { void sendOtpApi({ email, purpose }); }, []);\n  const purpose =")
        self.assertTrue(any("only inside the explicit" in error for error in self.errors()))

    def test_calling_resend_from_an_effect_is_rejected(self):
        self.replace(FRONTEND, "  const purpose =", "  useEffect(() => { void resend(); }, []);\n  const purpose =")
        self.assertTrue(any("page loading or effects" in error for error in self.errors()))

    def test_omitting_delivery_error_feedback_is_rejected(self):
        self.replace(FRONTEND, "setError(extractError(err));", "void err;")
        self.assertTrue(any("missing protection: setError" in error for error in self.errors()))

    def test_losing_saved_deadlines_is_rejected(self):
        self.replace(FRONTEND, "useState(restored?.resendAt || 0)", "useState(0)")
        self.assertTrue(any("restored?.resendAt" in error for error in self.errors()))

    def test_accepting_unqueued_mailer_receipts_is_rejected(self):
        self.replace("config/mailer_email_backend.py", 'receipt.get("data", {}).get("status") != "queued"', "False")
        self.assertTrue(any("config/mailer_email_backend.py" in error for error in self.errors()))

    def test_missing_frontend_reports_a_failure_without_crashing(self):
        (self.root / FRONTEND).unlink()
        self.assertIn(f"missing file: {FRONTEND}", self.errors())


if __name__ == "__main__":
    unittest.main()
