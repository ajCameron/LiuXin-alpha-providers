"""Crossref and OpenAlex works, with synthetic responses only."""

from urllib.parse import parse_qs, urlsplit

import pytest
from LiuXin_alpha.providers.api import (
    ExternalIdentifier,
    PartialDate,
    ProviderAssetNotFound,
    ProviderRecordNotFound,
    ProviderRecordRef,
    ProviderUnsupported,
)
from LiuXin_alpha.providers.registry import ProviderRegistry

CROSSREF = "https://api.crossref.org"
OPENALEX = "https://api.openalex.org"


def respond(provider, responses):
    calls = []

    def serve(url):
        calls.append(url)
        result = responses.pop(0)
        if isinstance(result, BaseException):
            raise result
        return result

    provider.client.json = serve
    return calls


def query(url):
    return {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}


def crossref_work(**extra):
    return {
        "DOI": "10.1000/XYZ.1",
        "title": ["A <i>Study</i>"],
        "subtitle": ["Of things"],
        "container-title": ["Journal of Tests"],
        "publisher": "Test Press",
        "type": "journal-article",
        "language": "en",
        "volume": "3",
        "issue": "2",
        "page": "10-20",
        "issued": {"date-parts": [[2020, 5]]},
        "author": [
            {
                "given": "Ada",
                "family": "Lovelace",
                "sequence": "first",
                "ORCID": "https://orcid.org/0000-0002-1825-0097",
                "affiliation": [],
            },
            {"name": "Test Consortium", "sequence": "additional"},
            {"affiliation": []},
        ],
        "editor": [{"given": "Grace", "family": "Hopper"}],
        "abstract": "<jats:p>Results &amp; more.</jats:p>",
        "license": [{"URL": "http://creativecommons.org/licenses/by/4.0/"}],
        "ISBN": ["978-0-306-40615-7", "not an isbn"],
        "ISSN": ["1234-5678"],
        "relation": {
            "is-preprint-of": [{"id-type": "doi", "id": "10.1000/FINAL"}],
            "has-review": [{"id-type": "uri", "id": "https://example.test/r"}],
        },
        "updated-by": [{"DOI": "10.1000/retraction", "type": "retraction"}],
        "indexed": {"date-time": "2026-01-01T00:00:00Z"},
        "is-referenced-by-count": 5,
        **extra,
    }


def crossref():
    from liuxin_provider_crossref.provider import Provider

    return Provider("cr", {})


def test_crossref_work_claims_identifiers_and_relations():
    p = crossref()
    assert not p.description.capabilities.assets
    calls = respond(p, [{"status": "ok", "message": crossref_work()}])
    ref = ProviderRecordRef("cr", "work", "10.1000/xyz.1")
    record = ProviderRegistry([p]).get_record(ref)
    assert calls == [f"{CROSSREF}/works/10.1000/xyz.1"]
    assert record.ref == ref and record.source_uri == "https://doi.org/10.1000/xyz.1"
    values = {(c.field, c.value) for c in record.claims}
    assert {
        ("title", "A <i>Study</i>"),
        ("subtitle", "Of things"),
        ("container-title", "Journal of Tests"),
        ("publisher", "Test Press"),
        ("type", "journal-article"),
        ("language", "en"),
        ("volume", "3"),
        ("issue", "2"),
        ("pages", "10-20"),
        ("publication-date", PartialDate(2020, 5)),
        ("author", "Ada Lovelace"),
        ("author", "Test Consortium"),
        ("editor", "Grace Hopper"),
        ("description", "Results & more."),
        ("license", "http://creativecommons.org/licenses/by/4.0/"),
    } <= values
    contributors = [c.value for c in record.claims if c.field == "crossref.contributor"]
    assert contributors[0] == (
        '{"family": "Lovelace", "given": "Ada", '
        '"orcid": "https://orcid.org/0000-0002-1825-0097", '
        '"role": "author", "sequence": "first"}'
    )
    assert len(contributors) == 3
    assert [(i.namespace, i.value) for i in record.identifiers] == [
        ("doi", "10.1000/xyz.1"),
        ("isbn", "9780306406157"),
        ("issn", "1234-5678"),
    ]
    assert [(r.predicate, r.target.external_id) for r in record.relations] == [
        ("is-preprint-of", "10.1000/final"),
        ("updated-by", "10.1000/retraction"),
    ]


def test_crossref_revision_ignores_reindexing_and_citation_counts():
    from liuxin_provider_crossref.provider import Provider

    p = Provider("cr", {})
    base = p._record(crossref_work())
    churn = p._record(
        crossref_work(
            indexed={"date-time": "2026-12-01T00:00:00Z"},
            score=12.5,
            **{"is-referenced-by-count": 9},
        )
    )
    edited = p._record(crossref_work(title=["Another"]))
    assert base.revision == churn.revision != edited.revision


def test_crossref_search_pages_within_the_offset_window():
    p = crossref()
    page = {
        "message": {
            "total-results": 3,
            "items": [crossref_work(DOI="10.1000/a"), crossref_work(DOI="10.1000/b")],
        }
    }
    calls = respond(p, [page, page])
    registry = ProviderRegistry([p])
    first = registry.search("cr", "Pride and Prejudice", limit=2)
    assert [r.ref.external_id for r in first.items] == ["10.1000/a", "10.1000/b"]
    assert query(calls[0]) == {
        "query.bibliographic": "Pride and Prejudice",
        "rows": "2",
        "offset": "0",
    }
    registry.search("cr", "Pride and Prejudice", cursor=first.next_cursor, limit=500)
    assert query(calls[1])["offset"] == "2" and query(calls[1])["rows"] == "100"


def test_crossref_window_limits_rows():
    p = crossref()
    calls = respond(p, [{"message": {"total-results": 20000, "items": []}}])
    assert p.search_page("q", 9990, 50) == ((), None)
    assert query(calls[0])["rows"] == "10"
    assert p.search_page("q", 10000, 50) == ((), None)
    assert len(calls) == 1


def test_crossref_lookups_and_polite_pool_contact():
    from liuxin_provider_crossref.provider import Provider

    p = crossref()
    calls = respond(
        p,
        [
            {"message": crossref_work()},
            ProviderAssetNotFound("gone"),
            {"message": {"total-results": 0, "items": []}},
            {"message": {"total-results": 0, "items": []}},
        ],
    )
    registry = ProviderRegistry([p])
    found = registry.lookup(
        "cr", ExternalIdentifier("doi", "https://doi.org/10.1000/XYZ.1")
    )
    assert [r.ref.external_id for r in found.items] == ["10.1000/xyz.1"]
    missing = registry.lookup("cr", ExternalIdentifier("doi", "10.1000/missing"))
    assert missing.items == ()
    registry.lookup("cr", ExternalIdentifier("isbn", "978-0-306-40615-7"))
    registry.lookup("cr", ExternalIdentifier("issn", "1234-567x"))
    assert calls[1] == f"{CROSSREF}/works/10.1000/missing"
    assert query(calls[2])["filter"] == "isbn:9780306406157"
    assert query(calls[3])["filter"] == "issn:1234-567X"
    assert all("mailto" not in url for url in calls)
    assert registry.lookup("cr", ExternalIdentifier("doi", "not-a-doi")).items == ()
    assert registry.lookup("cr", ExternalIdentifier("isbn", "123")).items == ()
    assert len(calls) == 4
    with pytest.raises(ProviderUnsupported):
        registry.lookup("cr", ExternalIdentifier("oclc", "1"))

    polite = Provider("cr", {"mailto": "library@example.invalid"})
    calls = respond(polite, [{"message": crossref_work()}])
    polite.load("work", "10.1000/xyz.1")
    assert query(calls[0]) == {"mailto": "library@example.invalid"}
    for bad in ("", "no-at-sign", "a@b@c.d", ["x@example.invalid"]):
        with pytest.raises(ValueError):
            Provider("cr", {"mailto": bad})


def test_crossref_rejects_other_or_invalid_works():
    p = crossref()
    calls = respond(p, [{"message": crossref_work(DOI="10.1000/other")}])
    registry = ProviderRegistry([p])
    with pytest.raises(ProviderRecordNotFound):
        registry.get_record(ProviderRecordRef("cr", "work", "10.1000/xyz.1"))
    for bad in ("10.1000/XYZ.1", "doi:10.1000/xyz.1", "nonsense"):
        with pytest.raises(ProviderRecordNotFound):
            registry.get_record(ProviderRecordRef("cr", "work", bad))
    assert len(calls) == 1


def openalex_work(**extra):
    return {
        "id": "https://openalex.org/W2741809807",
        "doi": "https://doi.org/10.7717/PEERJ.4375",
        "display_name": "The state of OA",
        "publication_date": "2018-02-13",
        "publication_year": 2018,
        "language": "en",
        "type": "article",
        "ids": {
            "openalex": "https://openalex.org/W2741809807",
            "doi": "https://doi.org/10.7717/peerj.4375",
            "mag": 2741809807,
            "pmid": "https://pubmed.ncbi.nlm.nih.gov/29456894",
            "pmcid": "https://www.ncbi.nlm.nih.gov/pmc/articles/5815332",
        },
        "authorships": [
            {
                "author_position": "first",
                "author": {
                    "id": "https://openalex.org/A5023888391",
                    "display_name": "Heather Piwowar",
                    "orcid": "https://orcid.org/0000-0003-1613-5981",
                },
                "raw_author_name": "H. Piwowar",
            },
            {"author": None, "raw_author_name": "Jason Priem"},
            {"author": {"display_name": ""}},
        ],
        "primary_location": {
            "source": {"display_name": "PeerJ", "host_organization_name": "PeerJ"}
        },
        "biblio": {"volume": "6", "issue": None, "first_page": "e4375"},
        "abstract_inverted_index": {
            "Despite": [0],
            "growing": [1],
            "interest": [2, 4],
            "in": [3],
        },
        "keywords": [{"display_name": "Open access"}],
        "open_access": {"oa_status": "gold", "oa_url": "https://peerj.com/4375.pdf"},
        "updated_date": "2026-11-30T05:00:00",
        **extra,
    }


def openalex(**options):
    from liuxin_provider_openalex.provider import Provider

    return Provider("oa", options)


def test_openalex_work_claims_and_identifiers():
    p = openalex()
    calls = respond(p, [openalex_work()])
    ref = ProviderRecordRef("oa", "work", "W2741809807")
    record = ProviderRegistry([p]).get_record(ref)
    assert calls == [f"{OPENALEX}/works/W2741809807"]
    assert record.ref == ref
    assert record.source_uri == "https://openalex.org/W2741809807"
    assert record.revision == "2026-11-30T05:00:00"
    values = {(c.field, c.value) for c in record.claims}
    assert {
        ("title", "The state of OA"),
        ("publication-date", PartialDate(2018, 2, 13)),
        ("language", "en"),
        ("type", "article"),
        ("author", "Heather Piwowar"),
        ("author", "Jason Priem"),
        ("container-title", "PeerJ"),
        ("publisher", "PeerJ"),
        ("volume", "6"),
        ("pages", "e4375"),
        ("description", "Despite growing interest in interest"),
        ("subject", "Open access"),
        ("openalex.oa-status", "gold"),
        ("openalex.oa-url", "https://peerj.com/4375.pdf"),
    } <= values
    assert not any(c.field == "issue" for c in record.claims)
    authorships = [c.value for c in record.claims if c.field == "openalex.authorship"]
    assert authorships == [
        '{"name": "Heather Piwowar", "openalex": "A5023888391", '
        '"orcid": "https://orcid.org/0000-0003-1613-5981", '
        '"position": "first", "raw_name": "H. Piwowar"}',
        '{"name": "Jason Priem", "raw_name": "Jason Priem"}',
    ]
    assert [(i.namespace, i.value) for i in record.identifiers] == [
        ("openalex", "W2741809807"),
        ("doi", "10.7717/peerj.4375"),
        ("pmid", "29456894"),
        ("mag", "2741809807"),
        ("pmcid", "PMC5815332"),
    ]


def test_openalex_key_stays_in_the_request_only():
    p = openalex(api_key="synthetic-openalex-key")
    calls = respond(p, [openalex_work()])
    record, _ = p.load("work", "W2741809807")
    assert query(calls[0]) == {"api_key": "synthetic-openalex-key"}
    assert "synthetic-openalex-key" not in repr(record)
    with pytest.raises(ValueError):
        openalex(api_key="")


def test_openalex_merged_work_points_to_its_replacement():
    p = openalex()
    respond(p, [openalex_work(id="https://openalex.org/W99")])
    record, _ = p.load("work", "W2741809807")
    assert record.ref == ProviderRecordRef("oa", "work", "W2741809807")
    assert record.claims == ()
    assert [(r.predicate, r.target.external_id) for r in record.relations] == [
        ("replaced-by", "W99")
    ]


def test_openalex_search_pages_from_any_offset():
    p = openalex()
    results = [openalex_work(id=f"https://openalex.org/W{n}") for n in range(1, 11)]
    calls = respond(
        p,
        [
            {"meta": {"count": 12}, "results": results},
            {"meta": {"count": 12}, "results": results[:2]},
        ],
    )
    registry = ProviderRegistry([p])
    items, after = p.search_page("open access", 5, 10)
    assert query(calls[0]) == {"search": "open access", "per_page": "10", "page": "1"}
    assert [r.ref.external_id for r in items] == [f"W{n}" for n in range(6, 11)]
    assert after == 10
    page = registry.search("oa", "open access", limit=10)
    assert query(calls[1])["page"] == "1"
    assert len(page.items) == 2 and page.next_cursor is not None
    assert p.search_page("q", 10000, 10) == ((), None)
    assert len(calls) == 2


def test_openalex_lookups_by_identifier():
    p = openalex()
    calls = respond(
        p,
        [
            openalex_work(),
            openalex_work(),
            openalex_work(),
            openalex_work(),
            ProviderAssetNotFound("gone"),
        ],
    )
    registry = ProviderRegistry([p])
    for identifier in (
        ExternalIdentifier("doi", "https://doi.org/10.7717/PEERJ.4375"),
        ExternalIdentifier("pmid", "29456894"),
        ExternalIdentifier("pmcid", "pmc5815332"),
        ExternalIdentifier("openalex", "https://openalex.org/W2741809807"),
    ):
        found = registry.lookup("oa", identifier)
        assert [r.ref.external_id for r in found.items] == ["W2741809807"]
    assert registry.lookup("oa", ExternalIdentifier("mag", "1")).items == ()
    assert [urlsplit(url).path for url in calls] == [
        "/works/doi:10.7717/peerj.4375",
        "/works/pmid:29456894",
        "/works/pmcid:PMC5815332",
        "/works/W2741809807",
        "/works/mag:1",
    ]
    for bad in (
        ExternalIdentifier("doi", "nonsense"),
        ExternalIdentifier("pmid", "abc"),
        ExternalIdentifier("openalex", "A123"),
    ):
        assert registry.lookup("oa", bad).items == ()
    assert len(calls) == 5
    with pytest.raises(ProviderUnsupported):
        registry.lookup("oa", ExternalIdentifier("isbn", "9780306406157"))


@pytest.mark.parametrize(
    "index",
    [
        {"word": [-1]},
        {"word": [20000]},
        {"word": ["0"]},
        {"word": 0},
        {},
    ],
)
def test_openalex_ignores_unusable_abstract_indexes(index):
    p = openalex()
    record = p._record(openalex_work(abstract_inverted_index=index))
    assert not any(c.field == "description" for c in record.claims)


def test_openalex_rejects_invalid_work_identities():
    p = openalex()
    respond(p, [openalex_work(id="https://example.test/W1")])
    registry = ProviderRegistry([p])
    with pytest.raises(ProviderRecordNotFound):
        registry.get_record(ProviderRecordRef("oa", "work", "W2741809807"))
    for bad in ("w1", "W01", "A1"):
        with pytest.raises(ProviderRecordNotFound):
            registry.get_record(ProviderRecordRef("oa", "work", bad))
