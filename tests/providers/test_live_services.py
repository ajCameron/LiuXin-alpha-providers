"""No public network requests occur unless both explicit live switches are set."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.providers import live_services_probe as probe


def test_live_service(tmp_path):
    if os.environ.get("LIUXIN_RUN_LIVE_PROVIDER_TESTS") != "1" or not os.environ.get(
        "LIUXIN_LIVE_PROVIDER"
    ):
        pytest.skip("set live opt-in and select one provider explicitly")
    result = subprocess.run(
        [sys.executable, str(Path(probe.__file__)), str(tmp_path)],
        capture_output=True,
        text=True,
        timeout=probe.PROCESS_TIMEOUT,
        env=os.environ.copy(),
    )
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert 1 <= report["requests"] <= probe.REQUEST_LIMIT
    assert report["asset_bytes"] is None or report["asset_bytes"] <= probe.ASSET_LIMIT


def test_live_worker_requires_explicit_opt_in(tmp_path, monkeypatch):
    monkeypatch.delenv("LIUXIN_RUN_LIVE_PROVIDER_TESTS", raising=False)
    with pytest.raises(RuntimeError, match="opt-in"):
        probe.run(tmp_path)


def test_live_worker_requires_one_service(tmp_path, monkeypatch):
    monkeypatch.setenv("LIUXIN_RUN_LIVE_PROVIDER_TESTS", "1")
    monkeypatch.setenv("LIUXIN_LIVE_PROVIDER", "all")
    with pytest.raises(RuntimeError, match="exactly one"):
        probe.run(tmp_path)
