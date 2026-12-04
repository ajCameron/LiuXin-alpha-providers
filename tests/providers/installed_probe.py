"""Run with -I in an installed-wheel environment, never through a source path."""

import io
import json
import sys
import tarfile
from importlib import metadata
from pathlib import Path

from LiuXin_alpha.plugins.provider_host import (
    ProviderConfiguration,
    installed_provider_plugins,
    open_provider_plugins,
)
from LiuXin_alpha.providers.api import MetadataClaim, ProviderRecordRef, SourceRecord
from LiuXin_alpha.providers.index import build_index
from LiuXin_alpha.providers.registry import ProviderRegistry


def main(directory):
    def no_network(event, args):
        if event in ("socket.connect", "urllib.Request"):
            raise AssertionError("Passive installation probe attempted network access")

    sys.addaudithook(no_network)
    expected = {
        "local-files",
        "opds",
        "gutenberg",
        "openlibrary",
        "google-books",
        "internet-archive",
        "wikidata",
        "calibre",
        "loc-names",
        "dnb",
        "bnf",
        "loc-catalogue",
        "hathitrust",
        "isfdb",
        "crossref",
        "openalex",
    }
    before = {name for name in sys.modules if name.startswith("liuxin_provider_")}
    discovered = installed_provider_plugins()
    assert expected == {row.name for row in discovered}, discovered
    assert {
        name for name in sys.modules if name.startswith("liuxin_provider_")
    } == before
    root = directory / "source"
    root.mkdir()
    index = directory / "local.sqlite"
    build_index(
        index,
        [
            (
                SourceRecord(
                    ProviderRecordRef("original", "file", "one"),
                    (MetadataClaim("title", "One"),),
                ),
                (),
            )
        ],
        kind="local-files",
        metadata={"root": str(root)},
    )
    calibre = directory / "calibre.sqlite"
    build_index(calibre, [], kind="calibre", metadata={"root": str(root)})
    from liuxin_provider_gutenberg.catalogue import build_catalogue

    raw = b"""<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns:dcterms="http://purl.org/dc/terms/" xmlns:pgterms="http://www.gutenberg.org/2009/pgterms/"><pgterms:ebook rdf:about="ebooks/1"><dcterms:title>One</dcterms:title></pgterms:ebook></rdf:RDF>"""
    archive = directory / "rdf.tar"
    with tarfile.open(archive, "w") as tar:
        info = tarfile.TarInfo("1/pg1.rdf")
        info.size = len(raw)
        tar.addfile(info, io.BytesIO(raw))
    gutenberg = directory / "gutenberg.sqlite"
    build_catalogue(archive, gutenberg)
    configurations = [
        ProviderConfiguration(
            "local-files", "first", {"root": str(root), "catalogue": str(index)}
        ),
        ProviderConfiguration(
            "local-files", "second", {"root": str(root), "catalogue": str(index)}
        ),
        ProviderConfiguration(
            "calibre", "cal", {"root": str(root), "catalogue": str(calibre)}
        ),
        ProviderConfiguration(
            "opds",
            "feed",
            {
                "url": "https://example.test/feed",
                "state_path": str(directory / "opds.sqlite"),
            },
        ),
        ProviderConfiguration("gutenberg", "pg", {"catalogue": str(gutenberg)}),
        ProviderConfiguration("openlibrary", "ol", {}),
        ProviderConfiguration(
            "google-books", "google", {"api_key": "synthetic-installation-test-key"}
        ),
        ProviderConfiguration("internet-archive", "ia", {}),
        ProviderConfiguration("wikidata", "wd", {}),
        ProviderConfiguration("loc-names", "lcnaf", {}),
        ProviderConfiguration("dnb", "dnb", {}),
        ProviderConfiguration("bnf", "bnf", {}),
        ProviderConfiguration("loc-catalogue", "lc", {}),
        ProviderConfiguration("hathitrust", "ht", {}),
        ProviderConfiguration("isfdb", "isfdb", {}),
        ProviderConfiguration("crossref", "cr", {}),
        ProviderConfiguration(
            "openalex", "oa", {"api_key": "synthetic-installation-test-key"}
        ),
    ]
    with open_provider_plugins(configurations) as providers:
        registry = ProviderRegistry(providers)
        assert len(registry.descriptions()) == 17
        first = registry.enumerate_records("first").items[0]
        second = registry.enumerate_records("second").items[0]
        assert first.ref != second.ref
        assert registry.get_record(first.ref) == first
        assert registry.search("pg", "One").items
    for distribution in (
        "liuxin-alpha",
        "liuxin-provider-gutenberg",
        "liuxin-provider-openlibrary",
        "liuxin-provider-google-books",
        "liuxin-provider-internet-archive",
        "liuxin-provider-wikidata",
        "liuxin-provider-calibre",
        "liuxin-provider-loc-names",
        "liuxin-provider-library-catalogues",
        "liuxin-provider-hathitrust",
        "liuxin-provider-isfdb",
        "liuxin-provider-crossref",
        "liuxin-provider-openalex",
        "liuxin-providers-standard",
    ):
        info = metadata.distribution(distribution)
        assert any("licenses/LICENSE" in str(path) for path in info.files or ()), (
            distribution
        )
        assert not any("handoff" in str(path).lower() for path in info.files or ()), (
            distribution
        )
    print(
        json.dumps(
            {
                "contributions": sorted(expected),
                "configured_instances": 17,
                "network_requests": 0,
            }
        )
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
