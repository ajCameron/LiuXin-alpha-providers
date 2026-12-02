"""Explicitly gated, two-request live mirror smoke test with a hard deadline."""

import json
import os
import subprocess
import sys
from pathlib import Path

import live_probe
import pytest

pytestmark = pytest.mark.live_provider


def test_live_metadata_and_file(tmp_path):
    if live_probe.settings(os.environ) is None:
        pytest.skip("Set LIUXIN_RUN_LIVE_PROVIDER_TESTS=1 and an explicit mirror.")
    # A subprocess bounds DNS stalls and slow trickle responses as well as socket
    # timeouts. It also keeps the request audit hook out of the wider pytest run.
    try:
        result = subprocess.run(
            [sys.executable, str(Path(live_probe.__file__)), str(tmp_path)],
            capture_output=True,
            text=True,
            timeout=live_probe.PROCESS_TIMEOUT,
            check=False,
        )
    except subprocess.TimeoutExpired:
        pytest.fail("Live probe exceeded its 90-second deadline.", pytrace=False)
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["requests"] == 2
    print(json.dumps(report, sort_keys=True))
