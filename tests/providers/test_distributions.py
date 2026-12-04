"""Opt-in check of all independently built wheels in a fresh installed environment."""

import json
import os
import subprocess
from pathlib import Path

import pytest


def test_installed_bundle_without_source_path(tmp_path):
    python = os.environ.get("LIUXIN_PROVIDER_INSTALLED_PYTHON")
    if not python:
        pytest.skip(
            "build/install wheels, then select their isolated Python interpreter"
        )
    result = subprocess.run(
        [
            python,
            "-I",
            str(Path(__file__).with_name("installed_probe.py")),
            str(tmp_path),
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert len(report["contributions"]) == 16
    assert report["configured_instances"] == 17
