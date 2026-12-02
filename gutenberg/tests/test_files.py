"""Exercise actual HTTP streaming and staged file publication on a local server."""

import hashlib
import io
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from LiuXin_alpha.providers.api import (
    ProviderAssetNotFound,
    ProviderAssetRef,
    ProviderAssetStream,
    ProviderRecordRef,
    ProviderUnavailable,
    ProviderUnsupported,
)
from LiuXin_alpha.providers.registry import ProviderRegistry
from LiuXin_alpha.storage.api.errors import StorageAlreadyExists

from liuxin_provider_gutenberg.cli import fetch
from liuxin_provider_gutenberg.plugin import open_provider
from liuxin_provider_gutenberg.transport import asset_url, mirror_root


@pytest.fixture
def mirror():
    state = {"status": 200, "body": b"abcdef", "size": 6, "requests": []}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            state["requests"].append(self.path)
            self.send_response(state["status"])
            if state["status"] == 302:
                self.send_header("Location", "https://example.invalid/elsewhere")
            self.send_header("Content-Length", str(state["size"]))
            self.end_headers()
            self.wfile.write(state["body"])

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/generated/", state
    finally:
        server.shutdown()
        server.server_close()
        worker.join()


def test_real_stream_to_filesystem_store(catalogue, tmp_path, mirror):
    root, state = mirror
    target = tmp_path / "acquired.txt"
    with open_provider(
        "pg", {"catalogue": str(catalogue), "generated_mirror": root}
    ) as source:
        registry = ProviderRegistry([source])
        ref = ProviderAssetRef(
            "pg", "https://www.gutenberg.org/cache/epub/1342/pg1342.txt"
        )
        receipt = fetch(registry, ref, target)
        assert target.read_bytes() == b"abcdef"
        assert receipt["sha256"] == hashlib.sha256(b"abcdef").hexdigest()
        assert receipt["size_bytes"] == 6
        assert state["requests"] == ["/generated/1342/pg1342.txt"]
        with pytest.raises(StorageAlreadyExists):
            fetch(registry, ref, target)
        assert target.read_bytes() == b"abcdef"


@pytest.mark.parametrize(
    "failure", ["truncated", "wrong-size", "missing", "server-error", "redirect"]
)
def test_failure_does_not_publish_partial_destination(
    catalogue, tmp_path, mirror, failure
):
    root, state = mirror
    if failure == "truncated":
        state["body"] = b"a"
    elif failure == "wrong-size":
        state["size"] = 1
    else:
        state["status"] = {"missing": 404, "server-error": 503, "redirect": 302}[
            failure
        ]
    target = tmp_path / "must-not-exist.txt"
    with open_provider(
        "pg", {"catalogue": str(catalogue), "generated_mirror": root}
    ) as source:
        with pytest.raises((ProviderUnavailable, ProviderAssetNotFound)):
            fetch(
                ProviderRegistry([source]),
                ProviderAssetRef(
                    "pg", "https://www.gutenberg.org/cache/epub/1342/pg1342.txt"
                ),
                target,
            )
    assert not target.exists()
    assert len(state["requests"]) == 1


def test_unknown_source_url_never_becomes_a_network_request(catalogue, mirror):
    root, state = mirror
    with open_provider(
        "pg", {"catalogue": str(catalogue), "generated_mirror": root}
    ) as source:
        with pytest.raises(ProviderAssetNotFound):
            with ProviderRegistry([source]).open_asset(
                ProviderAssetRef("pg", "http://localhost/secret")
            ):
                pass
    assert state["requests"] == []


@pytest.mark.parametrize(
    "uri,expected",
    [
        (
            "https://www.gutenberg.org/files/1342/1342.txt",
            "https://mirror.invalid/main/1/3/4/1342/1342.txt",
        ),
        (
            "https://www.gutenberg.org/cache/generated/1342/pg1342.epub",
            "https://mirror.invalid/generated/1342/pg1342.epub",
        ),
        (
            "https://www.gutenberg.org/ebooks/1342.epub3.images",
            "https://mirror.invalid/generated/1342/pg1342-images-3.epub",
        ),
    ],
)
def test_collection_mapping(uri, expected):
    assert (
        asset_url(
            uri,
            1342,
            "https://mirror.invalid/main/",
            "https://mirror.invalid/generated/",
        )
        == expected
    )


@pytest.mark.parametrize(
    "uri",
    [
        "file:///etc/passwd",
        "https://evil.invalid/cache/epub/1342/book.txt",
        "https://www.gutenberg.org/cache/epub/1342/../../secret",
        "https://www.gutenberg.org/cache/epub/1342/%2e%2e/secret",
        "https://www.gutenberg.org/cache/epub/1342/%252e%252e/secret",
        "https://www.gutenberg.org/cache/epub/1342/book.txt?token=private",
        "https://www.gutenberg.org/ebooks/1342.unknown",
    ],
)
def test_unsupported_locations_fail_closed(uri):
    with pytest.raises(ProviderUnsupported):
        asset_url(
            uri,
            1342,
            "https://mirror.invalid/main/",
            "https://mirror.invalid/generated/",
        )


@pytest.mark.parametrize(
    "root",
    [
        "file:///tmp/",
        "https://user:pass@mirror.invalid/",
        "https://www.gutenberg.org/",
        "https://mirror.invalid/?secret=x",
    ],
)
def test_bad_mirror_configuration(root):
    with pytest.raises(ValueError):
        mirror_root(root)


def test_early_exit_closes_response(catalogue, monkeypatch):
    from liuxin_provider_gutenberg import provider

    response = io.BytesIO(b"abcdef")
    response.headers = {"Content-Length": "6"}
    monkeypatch.setattr(provider, "open_response", lambda *args: response)
    with open_provider(
        "pg",
        {"catalogue": str(catalogue), "generated_mirror": "https://mirror.invalid/"},
    ) as source:
        with ProviderRegistry([source]).open_asset(
            ProviderAssetRef(
                "pg", "https://www.gutenberg.org/cache/epub/1342/pg1342.txt"
            )
        ) as opened:
            assert opened.reader.read(1) == b"a"
        assert response.closed


def test_source_cleanup_failure_aborts_destination(catalogue, tmp_path):
    """Closing a remote source must succeed before destination publication."""
    with open_provider(
        "pg",
        {"catalogue": str(catalogue), "generated_mirror": "https://mirror.invalid/"},
    ) as source:
        ref = ProviderAssetRef(
            "pg", "https://www.gutenberg.org/cache/epub/1342/pg1342.txt"
        )
        asset = source.assets(ProviderRecordRef("pg", "ebook", "1342")).items[0]

        @contextmanager
        def fails_closing(ref):
            with io.BytesIO(b"abcdef") as stream:
                yield ProviderAssetStream(asset, stream)
            raise OSError("close failed")

        source.open_asset = fails_closing
        destination = tmp_path / "not-published.txt"
        with pytest.raises(ProviderUnavailable):
            fetch(ProviderRegistry([source]), ref, destination)
        assert not destination.exists()
