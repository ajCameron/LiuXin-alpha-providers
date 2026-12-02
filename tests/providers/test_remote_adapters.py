"""Source semantics exercised with deterministic responses and no public I/O."""

import json
from urllib.parse import parse_qs, urlsplit

import pytest

from LiuXin_alpha.providers.api import (
    ExternalIdentifier,
    PartialDate,
    ProviderCursorError,
    ProviderRecordNotFound,
    ProviderRecordRef,
    ProviderUnavailable,
    ProviderUnsupported,
)
from LiuXin_alpha.providers.registry import ProviderRegistry


def respond(provider, responses):
    calls = []

    def get(url):
        calls.append(url)
        result = responses.pop(0)
        if isinstance(result, BaseException):
            raise result
        return result

    provider.client.json = get
    return calls


def test_openlibrary_work_edition_author_identity_and_lookup():
    from liuxin_provider_openlibrary.provider import Provider

    p = Provider("ol", {})
    work = {
        "key": "/works/OL1W",
        "title": "One",
        "authors": [{"author": {"key": "/authors/OL2A"}}],
        "covers": [-1, 42],
    }
    edition = {
        "key": "/books/OL3M",
        "title": "Edition",
        "works": [{"key": "/works/OL1W"}],
        "isbn_13": ["9780000000001"],
        "publish_date": "1999",
    }
    calls = respond(
        p, [work, {"key": "/authors/OL2A", "name": "Writer"}, edition, edition]
    )
    record, assets = p.load("work", "OL1W")
    assert record.ref == ProviderRecordRef("ol", "work", "OL1W")
    assert assets[0].roles == ("cover",)
    assert p.get_record(record.relations[0].target).claims[0].value == "Writer"
    result = p.lookup(ExternalIdentifier("isbn", "978-0000000001")).items[0]
    assert result.ref.kind == "edition"
    assert result.relations[0].target == record.ref
    assert PartialDate(1999) in [c.value for c in result.claims]
    assert p.get_record(result.ref) == result
    assert "/isbn/9780000000001.json" in calls[2]


def test_openlibrary_work_legacy_works_prose_is_not_an_edition_relation():
    from liuxin_provider_openlibrary.provider import Provider

    p = Provider("ol", {})
    respond(
        p,
        [
            {
                "key": "/works/OL1W",
                "title": "One",
                "works": ["Source collection label"],
                "first_publish_date": "1813",
            }
        ],
    )
    record, _ = p.load("work", "OL1W")
    assert record.relations == ()
    assert any(
        c.field == "openlibrary.works" and c.value == "Source collection label"
        for c in record.claims
    )
    assert PartialDate(1813) in [c.value for c in record.claims]


def test_google_public_domain_assets_key_scope_and_dates():
    from liuxin_provider_google_books.provider import Provider

    with pytest.raises(ProviderUnavailable):
        Provider("g", {})
    p = Provider("g", {"api_key": "secret-key"})
    volume = {
        "id": "ID_a",
        "etag": "v1",
        "volumeInfo": {
            "title": "Book",
            "authors": ["A", "B"],
            "publishedDate": "2001-04",
            "industryIdentifiers": [{"type": "ISBN_13", "identifier": "9780000000001"}],
            "imageLinks": {"thumbnail": "http://books.google.com/cover?id=ID_a"},
        },
        "accessInfo": {
            "publicDomain": True,
            "epub": {
                "isAvailable": True,
                "downloadLink": "https://books.google.com/download.epub?id=ID_a",
                "acsTokenLink": "https://books.google.com/drm",
            },
        },
    }
    calls = respond(p, [volume, {"items": [volume], "totalItems": 4}, volume])
    record, assets = p.load("volume", "ID_a")
    assert PartialDate(2001, 4) in [c.value for c in record.claims]
    assert {a.roles[0] for a in assets} == {"cover", "publication"}
    assert all("secret-key" not in str(a) for a in assets)
    assert parse_qs(urlsplit(calls[0]).query)["key"] == ["secret-key"]
    page = ProviderRegistry([p]).search("g", "book", limit=1)
    assert page.next_cursor is not None and page.snapshot_id is None
    assert p.get_record(page.items[0].ref).ref == record.ref
    with pytest.raises(ProviderCursorError):
        p.search("other", cursor=page.next_cursor)
    volume["accessInfo"]["publicDomain"] = False
    respond(p, [volume])
    assert all(a.roles == ("cover",) for a in p.load("volume", "ID_a")[1])


def test_internet_archive_private_and_original_derived_assets():
    from liuxin_provider_internet_archive.provider import Provider

    p = Provider("ia", {})
    data = {
        "metadata": {"identifier": "item", "title": "Archive", "creator": ["A", "B"]},
        "files": [
            {"name": "a book.pdf", "source": "original", "size": "4", "md5": "abcd"},
            {"name": "text.txt", "source": "derivative", "size": "2"},
            {"name": "private.pdf", "source": "original", "private": "true"},
            {"name": "../escape", "source": "original"},
        ],
    }
    respond(p, [data])
    _, assets = p.load("item", "item")
    assert len(assets) == 2
    assert assets[0].size_bytes == 4 and assets[0].digests[0].value == "abcd"
    assert "%20" in assets[0].locations[0].locator
    assert assets[1].roles == ("publication", "derivative")
    data["metadata"]["access-restricted-item"] = "true"
    respond(p, [data])
    assert p.load("item", "item")[1] == ()


def test_wikidata_multilingual_claims_uncertainty_and_no_assets():
    from liuxin_provider_wikidata.provider import Provider

    p = Provider("wd", {})
    statement = {
        "rank": "normal",
        "mainsnak": {
            "snaktype": "value",
            "datavalue": {
                "value": {
                    "time": "+1999-00-00T00:00:00Z",
                    "precision": 9,
                    "before": 0,
                    "after": 0,
                    "calendarmodel": "http://www.wikidata.org/entity/Q1985727",
                }
            },
        },
        "references": [{"hash": "ref"}],
    }
    data = {
        "entities": {
            "Q1": {
                "id": "Q1",
                "lastrevid": 23,
                "labels": {"en": {"value": "Book"}, "fr": {"value": "Livre"}},
                "claims": {
                    "P577": [statement],
                    "P50": [
                        {
                            "mainsnak": {
                                "snaktype": "value",
                                "datavalue": {
                                    "value": {"entity-type": "item", "id": "Q2"}
                                },
                            }
                        }
                    ],
                },
            }
        }
    }
    respond(p, [data])
    record, assets = p.load("entity", "Q1")
    assert record.revision == "23" and assets == ()
    assert {(c.language, c.value) for c in record.claims if c.field == "label"} == {
        ("en", "Book"),
        ("fr", "Livre"),
    }
    assert PartialDate(1999) in [c.value for c in record.claims]
    assert record.relations[0].target == ProviderRecordRef("wd", "entity", "Q2")
    assert json.loads(
        next(c.value for c in record.claims if c.field == "wikidata.p577")
    )["references"] == [{"hash": "ref"}]
    with pytest.raises(ProviderUnsupported):
        ProviderRegistry([p]).assets(record.ref)


@pytest.mark.parametrize(
    "module,options,kind",
    [
        ("openlibrary", {}, "work"),
        ("google_books", {"api_key": "key"}, "volume"),
        ("internet_archive", {}, "item"),
        ("wikidata", {}, "entity"),
    ],
)
def test_remote_invalid_identity_never_performs_io(module, options, kind):
    import importlib

    p = importlib.import_module("liuxin_provider_" + module + ".provider").Provider(
        "source", options
    )
    calls = respond(p, [])
    for identity in ("../other", "https://attacker.test/x", "a?key=secret", "a\\b"):
        with pytest.raises(ProviderRecordNotFound):
            p.get_record(ProviderRecordRef("source", kind, identity))
    assert calls == []
    with pytest.raises(ProviderUnsupported):
        ProviderRegistry([p]).enumerate_records("source")


def test_wikidata_lookup_escapes_literals_and_whitelists_properties():
    from liuxin_provider_wikidata.provider import Provider

    p = Provider("wd", {})
    calls = respond(
        p,
        [
            {
                "results": {
                    "bindings": [
                        {"item": {"value": "http://www.wikidata.org/entity/Q1"}}
                    ]
                }
            }
        ],
    )
    value = 'bad" } UNION { ?x ?y ?z } #'
    result = p.lookup(ExternalIdentifier("doi", value))
    assert result.items[0].ref.external_id == "Q1"
    query = parse_qs(urlsplit(calls[0]).query)["query"][0]
    assert json.dumps(value.upper()) in query
    with pytest.raises(ProviderUnsupported):
        p.lookup(ExternalIdentifier("sql", "select"))


def test_internet_archive_paging_uses_stable_transport_windows():
    from liuxin_provider_internet_archive.provider import Provider

    p = Provider("ia", {})
    block = {
        "response": {
            "numFound": 103,
            "docs": [{"identifier": f"item{i}"} for i in range(100)],
        }
    }
    final = {
        "response": {
            "numFound": 103,
            "docs": [{"identifier": f"item{i}"} for i in range(100, 103)],
        }
    }
    calls = respond(p, [block, block, final])
    first = p.search("book", limit=3)
    second = p.search("book", limit=100, cursor=first.next_cursor)
    third = p.search("book", limit=10, cursor=second.next_cursor)
    assert len(first.items) == 3 and len(second.items) == 97 and len(third.items) == 3
    assert third.next_cursor is None
    assert [parse_qs(urlsplit(url).query)["page"] for url in calls] == [
        ["1"],
        ["1"],
        ["2"],
    ]
