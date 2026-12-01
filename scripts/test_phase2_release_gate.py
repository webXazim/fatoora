#!/usr/bin/env python3
"""Regression checks for false-success release qualification, without a database."""
import contextlib
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import phase2_production_release_gate as gate
from rust_test_gate import run_required_rust_test


class ReleaseGateTests(unittest.TestCase):
    def test_native_filter_matching_no_tests_is_rejected(self):
        # An executable can succeed without running any test (libtest behavior).
        with self.assertRaisesRegex(RuntimeError, "Required native qualification test is missing"):
            run_required_rust_test([sys.executable, "-c", "print('0 tests, 0 benchmarks')"], "sdk::required")

    def test_native_qualification_requires_the_exact_test_name(self):
        command = [sys.executable, "-c", "print('sdk::required_extra: test')"]
        with self.assertRaisesRegex(RuntimeError, "missing"):
            run_required_rust_test(command, "sdk::required")

    def test_native_qualification_executes_the_present_test_and_preserves_failure(self):
        code = "import sys; print('sdk::required: test'); sys.exit(0 if '--list' in sys.argv else 7)"
        with self.assertRaises(subprocess.CalledProcessError) as error:
            run_required_rust_test([sys.executable, "-c", code], "sdk::required")
        self.assertEqual(error.exception.returncode, 7)

    def run_gate(self, *args):
        commands = []
        with patch.object(gate, "_default_env", return_value={}), patch.object(
            gate, "run", side_effect=lambda name, command, **kwargs: commands.append(command)
        ), contextlib.redirect_stdout(io.StringIO()) as output:
            status = gate.main(list(args))
        return status, output.getvalue(), commands

    def test_complete_local_run_passes_and_requires_unskipped_pytest(self):
        status, output, commands = self.run_gate("--sdk-archive", "fixture.zip")
        self.assertEqual(status, 0)
        self.assertIn("Local Phase 2 release checks passed", output)
        pytest_command = next(command for command in commands if "pytest" in command)
        self.assertIn("scripts.phase2_pytest_gate", pytest_command)

    def test_partial_runs_never_return_a_release_pass(self):
        for option in ("--control-plane-only", "--sdk-docker", "--skip-frontend",
                       "--skip-django-deploy-check", "--skip-pytest"):
            with self.subTest(option=option):
                status, output, _ = self.run_gate("--sdk-archive", "fixture.zip", option)
                self.assertEqual(status, 2)
                self.assertIn("complete local Phase 2 release gate was NOT run", output)

    def test_reusing_dependencies_and_database_does_not_skip_qualification(self):
        status, _, _ = self.run_gate("--sdk-archive", "fixture.zip", "--skip-npm-ci", "--reuse-test-db")
        self.assertEqual(status, 0)

    def test_pytest_plugin_rejects_skips_but_preserves_passes_and_failures(self):
        for source, expected in (
            ("def test_check(): assert True\n", 0),
            ("import pytest\ndef test_check(): pytest.skip('SDK unavailable')\n", 1),
            ("import pytest\n@pytest.mark.skip(reason='SDK unavailable')\ndef test_check(): pass\n", 1),
            ("import pytest\npytest.skip('SDK unavailable', allow_module_level=True)\n", 5),
            ("def test_check(): assert False\n", 1),
        ):
            with self.subTest(source=source), tempfile.TemporaryDirectory(prefix="phase2-gate-") as folder:
                path = Path(folder) / "test_required.py"
                path.write_text(source)
                result = subprocess.run(
                    [sys.executable, "-m", "pytest", "-p", "scripts.phase2_pytest_gate", "-q", str(path)],
                    cwd=folder, capture_output=True, text=True,
                    env={**os.environ, "PYTHONPATH": str(gate.ROOT), "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"},
                )
                self.assertEqual(result.returncode, expected, result.stdout + result.stderr)

    def test_disabling_terminal_output_cannot_hide_required_skips(self):
        with tempfile.TemporaryDirectory(prefix="phase2-gate-") as folder:
            path = Path(folder) / "test_required.py"
            path.write_text("import pytest\ndef test_check(): pytest.skip('SDK unavailable')\n")
            result = subprocess.run(
                [sys.executable, "-m", "pytest", "-p", "scripts.phase2_pytest_gate", "-p", "no:terminal", str(path)],
                cwd=folder, capture_output=True, text=True,
                env={**os.environ, "PYTHONPATH": str(gate.ROOT), "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"},
            )
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn("required tests were skipped", result.stderr)


if __name__ == "__main__":
    unittest.main()
