"""Explicit live probe with a request ceiling and a parent-enforced deadline."""

import importlib
import json
import os
import sys
from pathlib import Path

from LiuXin_alpha.providers.registry import ProviderRegistry

REQUEST_LIMIT = 5
PROCESS_TIMEOUT = 75
METADATA_LIMIT = 512 * 1024
ASSET_LIMIT = 128 * 1024
SERVICES = {
    "openlibrary",
    "google_books",
    "internet_archive",
    "wikidata",
    "opds",
    "loc_names",
    "dnb",
    "bnf",
    "loc_catalogue",
    "hathitrust",
    "isfdb",
    "crossref",
    "openalex",
}
# Services packaged together: selection -> (package suffix, provider class).
PACKAGED = {
    "dnb": ("library_catalogues", "DNBProvider"),
    "bnf": ("library_catalogues", "BnFProvider"),
    "loc_catalogue": ("library_catalogues", "LoCCatalogueProvider"),
}
# Lookup-only services use identifiers from their own API documentation.
LOOKUP = {"hathitrust": ("oclc", "424023"), "isfdb": ("isbn", "0439176832")}


def run(directory: Path) -> dict:
    if os.environ.get("LIUXIN_RUN_LIVE_PROVIDER_TESTS") != "1":
        raise RuntimeError("Live provider tests require explicit opt-in.")
    service = os.environ.get("LIUXIN_LIVE_PROVIDER", "")
    if service not in SERVICES:
        raise RuntimeError("Select exactly one supported live provider.")
    requests = []

    def audit(event, args):
        if event == "urllib.Request":
            url, data, headers, method = args
            if data is not None or method != "GET" or len(requests) >= REQUEST_LIMIT:
                raise RuntimeError("Live request budget exceeded.")
            requests.append(True)  # Never record credential-bearing URLs or headers.

    sys.addaudithook(audit)
    options = {}
    if service == "google_books":
        key = os.environ.get("LIUXIN_LIVE_GOOGLE_BOOKS_KEY")
        if not key:
            raise RuntimeError("Opted-in Google probe requires its API key.")
        options["api_key"] = key
    if service == "openalex" and os.environ.get("LIUXIN_LIVE_OPENALEX_KEY"):
        # Optional: without a key the probe uses OpenAlex's keyless allowance.
        options["api_key"] = os.environ["LIUXIN_LIVE_OPENALEX_KEY"]
    if service == "opds":
        from LiuXin_alpha.providers.opds import OPDSProvider

        url = os.environ.get("LIUXIN_LIVE_OPDS_URL")
        if not url:
            raise RuntimeError("Opted-in OPDS probe requires an explicit feed URL.")
        provider = OPDSProvider(
            "live", {"url": url, "state_path": str(directory / "opds.sqlite")}
        )
    else:
        package, name = PACKAGED.get(service, (service, "Provider"))
        module = importlib.import_module("liuxin_provider_" + package + ".provider")
        provider = getattr(module, name)("live", options)
    provider.client.timeout = 8
    provider.client.max_bytes = METADATA_LIMIT
    registry = ProviderRegistry([provider])
    try:
        if service == "opds":
            page = registry.browse("live", limit=1)
        elif service in LOOKUP:
            from LiuXin_alpha.providers.api import ExternalIdentifier

            page = registry.lookup(
                "live", ExternalIdentifier(*LOOKUP[service]), limit=1
            )
        else:
            page = registry.search("live", "Pride and Prejudice", limit=1)
        if not page.items:
            raise RuntimeError("Live source returned no smoke-test record.")
        record = registry.get_record(page.items[0].ref)
        report = {
            "provider": service,
            "record_kind": record.ref.kind,
            "record_id": record.ref.external_id,
            "claims": len(record.claims),
            "asset_bytes": None,
        }
        if provider.description.capabilities.assets:
            advertisements = registry.assets(record.ref, limit=20).items
            selected = next(
                (
                    a
                    for a in advertisements
                    if a.size_bytes is not None and a.size_bytes <= ASSET_LIMIT
                ),
                None,
            )
            if selected is not None:
                with registry.open_asset(selected.ref) as stream:
                    count = 0
                    while chunk := stream.reader.read(
                        min(8192, ASSET_LIMIT + 1 - count)
                    ):
                        count += len(chunk)
                        if count > ASSET_LIMIT:
                            raise RuntimeError("Live asset budget exceeded.")
                report["asset_bytes"] = count
        report["requests"] = len(requests)
        return report
    finally:
        close = getattr(provider, "close", None)
        if close is not None:
            close()


if __name__ == "__main__":
    try:
        print(json.dumps(run(Path(sys.argv[1])), sort_keys=True))
    except Exception as error:
        # Third-party exceptions can retain URLs/API keys; report only their class.
        from LiuXin_alpha.providers.api import ProviderError

        report = {"failed": type(error).__name__}
        if isinstance(error, ProviderError):
            report["detail"] = str(
                error
            )  # The registry/transport already sanitizes domain errors.
        print(json.dumps(report), file=sys.stderr)
        raise SystemExit(1) from None
