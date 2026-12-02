"""Bounded live probe, run in a disposable subprocess by test_live.py.

This is test infrastructure, not an installed download command. Both opt-in and
an explicit generated mirror are required, including when invoked directly.
"""

import hashlib
import io
import json
import os
import re
import sys
import tarfile
from collections.abc import Generator, Mapping
from contextlib import contextmanager
from pathlib import Path

from LiuXin_alpha.plugins.provider_host import (
    ProviderConfiguration,
    open_provider_plugins,
)
from LiuXin_alpha.providers.api import (
    ExternalIdentifier,
    ProviderAssetRef,
    ProviderAssetStream,
    ProviderByteReader,
    ProviderRecordRef,
)
from LiuXin_alpha.providers.registry import ProviderRegistry

from liuxin_provider_gutenberg.catalogue import build_catalogue
from liuxin_provider_gutenberg.cli import fetch
from liuxin_provider_gutenberg.transport import asset_url, mirror_root, open_response

RDF_LIMIT = 256 * 1024
ASSET_LIMIT = 2 * 1024 * 1024
NETWORK_TIMEOUT = 15.0
PROCESS_TIMEOUT = 90


def settings(environ: Mapping[str, str]) -> tuple[str, str] | None:
    """Check both gates before any network or destination access."""
    if environ.get("LIUXIN_RUN_LIVE_PROVIDER_TESTS", "").strip().lower() not in {
        "1",
        "true",
        "yes",
        "on",
    }:
        return None
    value = environ.get("LIUXIN_LIVE_GUTENBERG_GENERATED_MIRROR", "").strip()
    if not value:
        raise ValueError("Set LIUXIN_LIVE_GUTENBERG_GENERATED_MIRROR explicitly.")
    root = mirror_root(value)
    assert root is not None
    book = environ.get("LIUXIN_LIVE_GUTENBERG_BOOK_ID", "1")
    if re.fullmatch(r"[1-9][0-9]{0,11}", book) is None:
        raise ValueError("Live Gutenberg book ID must be a canonical positive ID.")
    return root, book


class RequestBudget:
    """Permit each explicitly selected URL once, refusing redirects and retries.

    Installed as a Python audit hook only inside the disposable worker. It limits
    urllib requests made by this test; it is not a sandbox for untrusted plugins.
    """

    def __init__(self) -> None:
        self.remaining: set[str] = set()
        self.requests = 0

    def __call__(self, event: str, args: tuple[object, ...]) -> None:
        if event == "urllib.Request":
            url, data, _headers, method = args
            if (
                not isinstance(url, str)
                or url not in self.remaining
                or method != "GET"
                or data is not None
                or self.requests >= 2
            ):
                raise RuntimeError("Live probe refused an unbudgeted HTTP request.")
            self.remaining.remove(url)
            self.requests += 1


class LimitedReader:
    """Read at most the cap plus one overflow sentinel, even without HTTP length."""

    def __init__(self, reader: ProviderByteReader, limit: int) -> None:
        self.reader = reader
        self.remaining = limit

    def read(self, size: int, /) -> bytes:
        if size <= 0 or self.remaining < 0:
            raise ValueError("Invalid or exhausted live read budget.")
        chunk = self.reader.read(min(size, self.remaining + 1))
        self.remaining -= len(chunk)
        if self.remaining < 0:
            raise ValueError("Live response exceeded its byte budget.")
        return chunk


class LimitedRegistry(ProviderRegistry):
    """Apply the test's download cap around the real registry and adapter."""

    @contextmanager
    def open_asset(self, ref: ProviderAssetRef) -> Generator[ProviderAssetStream]:
        with super().open_asset(ref) as source:
            yield ProviderAssetStream(
                source.asset, LimitedReader(source.reader, ASSET_LIMIT)
            )


def probe(destination: Path) -> dict[str, object]:
    """Import one live RDF record and acquire its advertised generated text file."""
    config = settings(os.environ)
    if config is None:
        raise ValueError(
            "Live probe is disabled; set LIUXIN_RUN_LIVE_PROVIDER_TESTS=1."
        )
    root, book = config
    budget = RequestBudget()
    sys.addaudithook(budget)
    rdf_url = f"{root}{book}/pg{book}.rdf"
    budget.remaining.add(rdf_url)
    with open_response(rdf_url, root, NETWORK_TIMEOUT) as response:
        reader = LimitedReader(response, RDF_LIMIT)
        chunks = []
        while chunk := reader.read(64 * 1024):
            chunks.append(chunk)
        rdf = b"".join(chunks)
    archive_path = destination / "one-record.tar"
    with tarfile.open(archive_path, "w") as archive:
        member = tarfile.TarInfo(f"pg{book}.rdf")
        member.size = len(rdf)
        archive.addfile(member, io.BytesIO(rdf))
    catalogue = destination / "catalogue.sqlite"
    assert build_catalogue(archive_path, catalogue) == 1
    # Deliberately use real installed distribution discovery, not a fake factory.
    with open_provider_plugins(
        [
            ProviderConfiguration(
                "gutenberg",
                "live-gutenberg",
                {
                    "catalogue": str(catalogue),
                    "generated_mirror": root,
                    "timeout": NETWORK_TIMEOUT,
                },
            )
        ]
    ) as providers:
        registry = LimitedRegistry(providers)
        ref = ProviderRecordRef("live-gutenberg", "ebook", book)
        record = registry.get_record(ref)
        title = next(claim.value for claim in record.claims if claim.field == "title")
        assert isinstance(title, str) and title
        assert registry.lookup(
            ref.provider_id, ExternalIdentifier("gutenberg", book)
        ).items == (record,)
        assert registry.search(ref.provider_id, title).items == (record,)
        assert registry.enumerate_records(ref.provider_id).items == (record,)
        page = registry.assets(ref, limit=1000)
        assert page.status == "complete"
        candidates = {
            f"{scheme}://{host}/{path}"
            for scheme in ("http", "https")
            for host in ("gutenberg.org", "www.gutenberg.org")
            for path in (
                f"cache/epub/{book}/pg{book}.txt",
                f"cache/generated/{book}/pg{book}.txt",
                f"ebooks/{book}.txt.utf-8",
            )
        }
        asset = next(
            (item for item in page.items if item.ref.external_id in candidates), None
        )
        assert asset is not None, (
            "RDF does not advertise the expected generated text file."
        )
        assert asset.size_bytes is not None and 0 < asset.size_bytes <= ASSET_LIMIT
        print(
            json.dumps(
                {
                    "phase": "metadata-checked",
                    "book_id": book,
                    "rdf_bytes": len(rdf),
                    "asset_bytes": asset.size_bytes,
                }
            ),
            file=sys.stderr,
            flush=True,
        )
        budget.remaining.add(asset_url(asset.ref.external_id, int(book), None, root))
        target = destination / "selected.txt"
        receipt = fetch(registry, asset.ref, target)
        payload = target.read_bytes()
        assert receipt["size_bytes"] == len(payload) == asset.size_bytes
        assert receipt["sha256"] == hashlib.sha256(payload).hexdigest()
        assert b"Project Gutenberg" in payload[:8192]
        assert budget.requests == 2
        return {
            "book_id": book,
            "mirror": root,
            "rdf_bytes": len(rdf),
            "rdf_sha256": hashlib.sha256(rdf).hexdigest(),
            "asset_bytes": len(payload),
            "asset_sha256": receipt["sha256"],
            "requests": budget.requests,
        }


if __name__ == "__main__":
    print(json.dumps(probe(Path(sys.argv[1])), sort_keys=True))
