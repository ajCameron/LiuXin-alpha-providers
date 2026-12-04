"""LC name authorities and HathiTrust lookups, with synthetic responses only."""

import json
from urllib.parse import parse_qs, urlsplit

import pytest
from LiuXin_alpha.providers.api import (
    ExternalIdentifier,
    PartialDate,
    ProviderRecordNotFound,
    ProviderRecordRef,
    ProviderUnavailable,
    ProviderUnsupported,
)
from LiuXin_alpha.providers.registry import ProviderRegistry

MADS = "http://www.loc.gov/mads/rdf/v1#"
NAME = "http://id.loc.gov/authorities/names/n79032879"


def respond(provider, responses):
    """Serve queued bodies: bytes through ``read``, objects through ``json``."""
    calls = []

    def serve(url):
        calls.append(url)
        result = responses.pop(0)
        if isinstance(result, BaseException):
            raise result
        return result

    provider.client.read = serve
    provider.client.json = serve
    return calls


def authority(**extra):
    main = {
        "@id": NAME,
        "@type": [MADS + "PersonalName", MADS + "Authority"],
        MADS + "authoritativeLabel": [{"@value": "Austen, Jane, 1775-1817"}],
        MADS + "hasVariant": [{"@id": "_:b1"}],
        MADS + "identifiesRWO": [{"@id": "http://id.loc.gov/rwo/agents/n79032879"}],
        MADS + "hasCloseExternalAuthority": [
            {"@id": "http://www.wikidata.org/entity/Q36322"},
            {"@id": "http://viaf.org/viaf/102333412"},
            {"@id": "http://viaf.org/viaf/sourceID/LC%7Cn79032879#skos_Concept"},
        ],
        MADS + "hasExactExternalAuthority": [
            {"@id": "http://isni.org/isni/0000000121200982"}
        ],
        **extra,
    }
    return json.dumps(
        [
            main,
            {
                "@id": "_:b1",
                MADS + "variantLabel": [{"@value": "Austen, J. (Jane), 1775-1817"}],
            },
            {
                "@id": "http://id.loc.gov/rwo/agents/n79032879",
                MADS + "birthDate": [{"@id": "_:b2"}],
                MADS + "deathDate": [{"@value": "1817-07-18"}],
            },
            {
                "@id": "_:b2",
                "http://www.w3.org/2000/01/rdf-schema#label": [
                    {"@value": "1775-12-16"}
                ],
            },
        ]
    ).encode()


def test_loc_name_authority_claims_identifiers_and_replacement():
    from liuxin_provider_loc_names.provider import Provider

    p = Provider("lcnaf", {})
    replaced = {
        MADS + "useInstead": [{"@id": "http://id.loc.gov/authorities/names/n80000001"}]
    }
    calls = respond(p, [authority(), authority(**replaced)])
    record = p.get_record(ProviderRecordRef("lcnaf", "name", "n79032879"))
    assert calls[0] == "https://id.loc.gov/authorities/names/n79032879.json"
    assert record.source_uri == "https://id.loc.gov/authorities/names/n79032879.html"
    values = [(c.field, c.value) for c in record.claims]
    assert values == [
        ("name", "Austen, Jane, 1775-1817"),
        ("alias", "Austen, J. (Jane), 1775-1817"),
        ("loc.type", "PersonalName"),
        ("birth-date", PartialDate(1775, 12, 16)),
        ("death-date", PartialDate(1817, 7, 18)),
    ]
    # Exact matches come before close ones; VIAF source-record links are skipped.
    assert record.identifiers == (
        ExternalIdentifier("lcnaf", "n79032879"),
        ExternalIdentifier("isni", "0000000121200982"),
        ExternalIdentifier("wikidata", "Q36322"),
        ExternalIdentifier("viaf", "102333412"),
    )
    assert record.relations == ()
    moved = p.get_record(record.ref)
    assert moved.relations[0].predicate == "replaced-by"
    assert moved.relations[0].target == ProviderRecordRef("lcnaf", "name", "n80000001")
    with pytest.raises(ProviderUnsupported):
        ProviderRegistry([p]).assets(record.ref)


def test_loc_name_search_uses_one_based_suggest2_paging():
    from liuxin_provider_loc_names.provider import Provider

    p = Provider("lcnaf", {"rdftype": "PersonalName"})
    hits = {
        "q": "austen",
        "count": 3,
        "pagesize": 2,
        "start": 1,
        "hits": [
            {
                "suggestLabel": "Austen, Jane, 1775-1817",
                "uri": NAME,
                "aLabel": "Austen, Jane, 1775-1817",
                "token": "n79032879",
            },
            {"uri": "http://id.loc.gov/authorities/subjects/sh85000001", "aLabel": "X"},
        ],
    }
    calls = respond(p, [hits, {"count": 3, "hits": []}])
    page = p.search("austen", limit=2)
    sent = parse_qs(urlsplit(calls[0]).query)
    assert urlsplit(calls[0]).path == "/authorities/names/suggest2/"
    assert sent["offset"] == ["1"] and sent["count"] == ["2"]
    assert sent["searchtype"] == ["keyword"] and sent["rdftype"] == ["PersonalName"]
    assert [r.ref.external_id for r in page.items] == ["n79032879"]
    assert page.items[0].claims[0].value == "Austen, Jane, 1775-1817"
    assert page.next_cursor is not None
    p.search("austen", limit=2, cursor=page.next_cursor)
    assert parse_qs(urlsplit(calls[1]).query)["offset"] == ["3"]


def test_loc_name_lookup_and_refusals():
    from liuxin_provider_loc_names.provider import Provider

    with pytest.raises(ValueError):
        Provider("lcnaf", {"rdftype": "Person Name"})
    p = Provider("lcnaf", {})
    calls = respond(
        p, [authority(), b"not json", json.dumps([{"@id": "_:x"}]).encode()]
    )
    found = p.lookup(ExternalIdentifier("lcnaf", "N 79032879")).items[0]
    assert found.ref.external_id == "n79032879"
    with pytest.raises(ProviderUnavailable):
        p.get_record(ProviderRecordRef("lcnaf", "name", "n79032879"))
    with pytest.raises(ProviderRecordNotFound):
        p.get_record(ProviderRecordRef("lcnaf", "name", "n79032879"))
    for identity in ("../x", "sh85000001", "n1?x=y", "https://id.loc.gov/x"):
        with pytest.raises(ProviderRecordNotFound):
            p.get_record(ProviderRecordRef("lcnaf", "name", identity))
    with pytest.raises(ProviderUnsupported):
        p.lookup(ExternalIdentifier("isbn", "9780000000001"))
    assert len(calls) == 3


VOLUMES = {
    "records": {
        "001234567": {
            "recordURL": "https://catalog.hathitrust.org/Record/001234567",
            "titles": ["Pride and prejudice."],
            "isbns": [],
            "issns": [],
            "oclcs": ["424023"],
            "lccns": ["2003556443"],
            "publishDates": ["1813"],
        }
    },
    "items": [
        {
            "orig": "University of Michigan",
            "fromRecord": "001234567",
            "htid": "mdp.39015012345678",
            "itemURL": "https://hdl.handle.net/2027/mdp.39015012345678",
            "rightsCode": "pd",
            "lastUpdate": "20230101",
            "enumcron": False,
            "usRightsString": "Full view",
        },
        {
            "orig": "Elsewhere",
            "fromRecord": "999999999",
            "htid": "x.1",
            "rightsCode": "ic",
            "usRightsString": "Limited (search only)",
        },
    ],
}


def test_hathitrust_lookup_rights_and_record_identity():
    from liuxin_provider_hathitrust.provider import Provider

    p = Provider("ht", {})
    calls = respond(p, [VOLUMES, VOLUMES])
    page = p.lookup(ExternalIdentifier("oclc", "424023"))
    assert (
        calls[0] == "https://catalog.hathitrust.org/api/volumes/brief/oclc/424023.json"
    )
    record = page.items[0]
    assert record.ref == ProviderRecordRef("ht", "record", "001234567")
    values = [(c.field, c.value) for c in record.claims]
    assert ("title", "Pride and prejudice.") in values
    assert ("publication-date", PartialDate(1813)) in values
    assert ("rights", "Full view") in values
    assert ("hathitrust.rights-code", "pd") in values
    items = [json.loads(v) for f, v in values if f == "hathitrust.item"]
    assert [item["htid"] for item in items] == ["mdp.39015012345678"]
    assert ("hathitrust.rights-code", "ic") not in values
    assert set(record.identifiers) == {
        ExternalIdentifier("hathitrust", "001234567"),
        ExternalIdentifier("oclc", "424023"),
        ExternalIdentifier("lccn", "2003556443"),
    }
    assert p.get_record(record.ref) == record
    assert calls[1].endswith("/brief/recordnumber/001234567.json")


def test_hathitrust_has_no_search_and_validates_before_io():
    from liuxin_provider_hathitrust.provider import Provider

    p = Provider("ht", {})
    calls = respond(p, [])
    assert not p.description.capabilities.search
    with pytest.raises(ProviderUnsupported):
        ProviderRegistry([p]).search("ht", "pride")
    assert p.lookup(ExternalIdentifier("isbn", "not-an-isbn")).items == ()
    assert p.lookup(ExternalIdentifier("oclc", "../1")).items == ()
    with pytest.raises(ProviderUnsupported):
        p.lookup(ExternalIdentifier("doi", "10.1000/1"))
    for identity in ("../x", "12345678", "001234567?x", "a\\b"):
        with pytest.raises(ProviderRecordNotFound):
            p.get_record(ProviderRecordRef("ht", "record", identity))
    assert calls == []
