"""Require the named native qualification test to exist before running it."""
import subprocess


def run_required_rust_test(command, test_name, *, env=None):
    # libtest returns exit code zero when a filter matches no tests. A stale or
    # wrong prebuilt binary must never qualify the SDK/signing path that way.
    listing = subprocess.run(
        [*command, "--list", "--ignored", "--exact", test_name],
        env=env, capture_output=True, text=True, check=True,
    )
    if listing.stdout.splitlines().count(f"{test_name}: test") != 1:
        raise RuntimeError(f"Required native qualification test is missing: {test_name}")
    subprocess.run([*command, "--ignored", "--exact", test_name, "--nocapture"], env=env, check=True)
