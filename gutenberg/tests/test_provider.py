"""Exercise real SQLite snapshots, source identity and request-bound paging."""

import sqlite3
from dataclasses import replace
from types import SimpleNamespace
from xml.etree.ElementTree import ParseError

import pytest
from conftest import make_archive, rdf
from LiuXin_alpha.core.factory import create_core
from LiuXin_alpha.providers.api import (
    ExternalIdentifier,
    ProviderCursorError,
    ProviderRecordRef,
)
from LiuXin_alpha.providers.registry import ProviderRegistry

from liuxin_provider_gutenberg.catalogue import build_catalogue, parse_record
from liuxin_provider_gutenberg.plugin import open_provider


def test_metadata_fidelity_and_core_queries_without_canonical_writes(catalogue):
    with open_provider("pg", {"catalogue": str(catalogue)}) as source:
        core = create_core(
            library=SimpleNamespace(database=object()),
            providers=[source],
            preferences={},
        )
        try:
            result = core.query(
                "providers.search", {"provider_id": "pg", "query": "CAFÉ", "limit": 2}
            )
            assert len(result["items"]) == 2
            registry = core.providers
            record = registry.lookup(
                "pg", ExternalIdentifier("gutenberg", "1342")
            ).items[0]
            assert registry.get_record(record.ref) == record
            claims = {c.field: c.value for c in record.claims}
            assert claims["title"] == "An Example: Café & Tea"
            assert claims["contributor.trl"] == "Translator, Bob"
            assert claims["gutenberg_release_date"] == "2020-01-02"
            assert "publication_date" not in claims
            assert record.source_uri == "https://www.gutenberg.org/ebooks/1342"
            asset = registry.assets(record.ref).items[0]
            assert asset.size_bytes == 6 and asset.digests == ()
        finally:
            core.shutdown()


@pytest.mark.parametrize("operation", ["enumerate_records", "search", "lookup"])
@pytest.mark.parametrize("limit", [1, 3, 100])
def test_every_page_round_trips_and_exhausts(catalogue, operation, limit):
    with open_provider("pg", {"catalogue": str(catalogue)}) as source:
        registry = ProviderRegistry([source])
        args = {
            "enumerate_records": (),
            "search": ("example",),
            "lookup": (ExternalIdentifier("gutenberg", "1342"),),
        }[operation]
        cursor = None
        ids = []
        while True:
            page = getattr(registry, operation)("pg", *args, cursor=cursor, limit=limit)
            for record in page.items:
                assert registry.get_record(record.ref) == record
                ids.append(record.ref.external_id)
            if page.status == "complete":
                break
            cursor = page.next_cursor
        assert ids == (["1342"] if operation == "lookup" else ["1", "2", "10", "1342"])


def test_query_text_is_literal_and_identifier_matching_exact(catalogue):
    with open_provider("pg", {"catalogue": str(catalogue)}) as source:
        registry = ProviderRegistry([source])
        assert registry.search("pg", "%' OR 1=1 --").items == ()
        for identifier in (
            ExternalIdentifier("isbn", "1342"),
            ExternalIdentifier("gutenberg", "01342"),
        ):
            assert registry.lookup("pg", identifier).items == ()


def test_cursor_binding_and_replaced_snapshot(catalogue, tmp_path):
    with open_provider("pg", {"catalogue": str(catalogue)}) as source:
        registry = ProviderRegistry([source])
        cursor = registry.search("pg", "example", limit=1).next_cursor
        for change in (
            {"token": "0001"},
            {"token": "99"},
            {"provider_id": "other"},
            {"snapshot_id": "old"},
        ):
            with pytest.raises(ProviderCursorError):
                registry.search("pg", "example", cursor=replace(cursor, **change))
        with pytest.raises(ProviderCursorError):
            registry.search("pg", "different", cursor=cursor)
        archive = make_archive(tmp_path / "refresh.tar.bz2", [rdf(3, "New book")])
        build_catalogue(archive, catalogue)
        # Existing open connection remains pinned to the old snapshot on POSIX.
        assert registry.get_record(ProviderRecordRef("pg", "ebook", "1"))
    with open_provider("pg", {"catalogue": str(catalogue)}) as refreshed:
        with pytest.raises(ProviderCursorError):
            ProviderRegistry([refreshed]).search("pg", "example", cursor=cursor)


@pytest.mark.parametrize("bad", [b"not XML", b"<!DOCTYPE evil><rdf/>", rdf(0)])
def test_bad_refresh_preserves_existing_catalogue(catalogue, tmp_path, bad):
    before = catalogue.read_bytes()
    with pytest.raises((ValueError, ParseError)):
        build_catalogue(
            make_archive(tmp_path / "bad.tar.bz2", [rdf(999), bad]), catalogue
        )
    assert catalogue.read_bytes() == before
    assert not list(tmp_path.glob(".gutenberg-*"))


def test_duplicate_records_do_not_publish_partial_snapshot(catalogue, tmp_path):
    before = catalogue.read_bytes()
    with pytest.raises(sqlite3.IntegrityError):
        build_catalogue(
            make_archive(tmp_path / "duplicate.tar.bz2", [rdf(1), rdf(1)]), catalogue
        )
    assert catalogue.read_bytes() == before


def test_build_does_not_overwrite_an_unrelated_file(tmp_path):
    destination = tmp_path / "valuable.sqlite"
    destination.write_bytes(b"unrelated existing data")
    archive = make_archive(tmp_path / "source.tar.bz2", [rdf(1)])
    with pytest.raises(sqlite3.DatabaseError):
        build_catalogue(archive, destination)
    assert destination.read_bytes() == b"unrelated existing data"


def test_source_xml_rejects_entity_expansion():
    with pytest.raises(ValueError, match="Unsupported"):
        parse_record(
            b'<!DOCTYPE foo [<!ENTITY x SYSTEM "file:///etc/passwd">]><foo>&x;</foo>'
        )


@pytest.mark.parametrize(
    "options",
    [
        {},
        {"catalogue": "x", "surprise": True},
        {"catalogue": "x", "timeout": True},
        {"catalogue": "x", "main_mirror": 42},
    ],
)
def test_bad_configuration_is_rejected_before_open(options):
    with pytest.raises(ValueError):
        with open_provider("pg", options):
            pass
