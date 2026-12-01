"""A release qualification cannot pass with unexecuted required tests.

Loaded explicitly by the Phase 2 release runner, not by ordinary developer runs.
"""
import sys


class RequiredTestsPlugin:
    def __init__(self):
        self.skipped = False

    def pytest_collectreport(self, report):
        self.skipped |= report.skipped

    def pytest_runtest_logreport(self, report):
        self.skipped |= report.skipped

    def pytest_sessionfinish(self, session, exitstatus):
        if exitstatus == 0 and self.skipped:
            message = "Phase 2 release gate incomplete: required tests were skipped"
            reporter = session.config.pluginmanager.get_plugin("terminalreporter")
            if reporter is not None:
                reporter.write_sep("=", message, red=True)
            else:
                print(message, file=sys.stderr)
            session.exitstatus = 1


def pytest_configure(config):
    config.pluginmanager.register(RequiredTestsPlugin(), "phase2-required-tests")
