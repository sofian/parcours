"""Redirected output is UTF-8 whatever the system's own encoding is."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

SAMPLE_REPO = Path(__file__).resolve().parents[1] / "fixtures" / "sample_repo"


@pytest.mark.parametrize("args, expected", [
    (["list", "exhibitions"], "Festival Światło"),
    (["--help"], "Usage:"),
])
def test_redirected_output_is_utf8(args, expected):
    env = {name: value for name, value in os.environ.items() if name not in ("PYTHONIOENCODING", "PYTHONUTF8")}
    # Elsewhere than on Windows, stand in for a non-UTF-8 system encoding.
    env.update(LC_ALL="C", PYTHONUTF8="0", PYTHONCOERCECLOCALE="0")
    result = subprocess.run(
        [sys.executable, "-c", "from parcours.cli.main import app; app()", *args],
        cwd=SAMPLE_REPO, env=env, capture_output=True,
    )
    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")
    assert expected in result.stdout.decode("utf-8")
