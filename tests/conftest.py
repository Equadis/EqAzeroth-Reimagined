import os
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "tests"))


def pytest_configure(config):
    config.addinivalue_line("markers", "needs_runner: executes real HLSL through tests/harness/bin/hlslrun.exe (Windows, D3D11 WARP)")


@pytest.fixture(scope="session", autouse=True)
def _runner():
    """Build the WARP runner on demand. Tests that need it are skipped (never silently passed) if it cannot be built."""
    import ear_hlsl
    if not ear_hlsl.have_runner() and sys.platform == "win32":
        subprocess.run(["powershell", "-NoProfile", "-File", os.path.join(ROOT, "tests", "harness", "build.ps1")], capture_output=True)
    return ear_hlsl.have_runner()


@pytest.fixture(autouse=True)
def _skip_without_runner(request, _runner):
    if request.node.get_closest_marker("needs_runner") and not _runner:
        pytest.skip("hlslrun.exe is not available (needs Windows + MSVC)")
