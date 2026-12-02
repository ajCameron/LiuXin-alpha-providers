"""Exercise the real entry point when the independent package is installed."""

import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import metadata
from pathlib import Path

import live_probe
import pytest
from conftest import rdf
from LiuXin_alpha.plugins.provider_host import (
    ProviderConfiguration,
    open_provider_plugins,
)
from LiuXin_alpha.providers.registry import ProviderRegistry


def test_installed_distribution_factory(catalogue):
    try:
        distribution = metadata.distribution("liuxin-provider-gutenberg")
    except metadata.PackageNotFoundError:
        pytest.skip("Install this independent package to exercise its entry point.")
    entry = next(
        ep for ep in distribution.entry_points if ep.group == "liuxin.providers"
    )
    assert entry.name == "gutenberg"
    with open_provider_plugins(
        [ProviderConfiguration("gutenberg", "installed", {"catalogue": str(catalogue)})]
    ) as providers:
        page = ProviderRegistry(providers).search("installed", "café")
        assert len(page.items) == 4
        assert {record.ref.provider_id for record in page.items} == {"installed"}


@pytest.mark.parametrize("scenario", ["success", "redirect", "stale-size"])
def test_live_worker_with_installed_plugin_and_local_mirror(tmp_path, scenario):
    """Exercise the live harness offline, including its real HTTP audit hook."""
    try:
        metadata.distribution("liuxin-provider-gutenberg")
    except metadata.PackageNotFoundError:
        pytest.skip("Install this independent package to exercise its entry point.")
    payload = b"Project Gutenberg: original test bytes, not an ebook."
    document = rdf(size=len(payload))
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append(self.path)
            if scenario == "redirect":
                self.send_response(302)
                self.send_header("Location", "/generated/1342/pg1342.rdf")
                self.end_headers()
                return
            self.send_response(200)
            body = document if self.path.endswith(".rdf") else payload
            if scenario == "stale-size" and self.path.endswith(".txt"):
                body += b"changed"
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        environment = dict(os.environ)
        environment.update(
            {
                "LIUXIN_RUN_LIVE_PROVIDER_TESTS": "1",
                "LIUXIN_LIVE_GUTENBERG_GENERATED_MIRROR": f"http://127.0.0.1:{server.server_port}/generated/",
                "LIUXIN_LIVE_GUTENBERG_BOOK_ID": "1342",
            }
        )
        result = subprocess.run(
            [sys.executable, str(Path(live_probe.__file__)), str(tmp_path)],
            env=environment,
            capture_output=True,
            text=True,
            timeout=live_probe.PROCESS_TIMEOUT,
            check=False,
        )
    finally:
        server.shutdown()
        server.server_close()
        worker.join()
    if scenario == "success":
        assert result.returncode == 0, result.stderr
        report = json.loads(result.stdout)
        assert report["requests"] == 2
        assert report["asset_bytes"] == len(payload)
        assert (tmp_path / "selected.txt").read_bytes() == payload
    else:
        assert result.returncode != 0
        assert not (tmp_path / "selected.txt").exists()
        assert (
            "unbudgeted" if scenario == "redirect" else "size differs"
        ) in result.stderr
    assert requests == (
        ["/generated/1342/pg1342.rdf"]
        if scenario == "redirect"
        else ["/generated/1342/pg1342.rdf", "/generated/1342/pg1342.txt"]
    )
