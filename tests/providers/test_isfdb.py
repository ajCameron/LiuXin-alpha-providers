"""ISFDB publication lookups, with synthetic responses only."""

import pytest
from LiuXin_alpha.providers.api import (
    ExternalIdentifier,
    PartialDate,
    ProviderAssetNotFound,
    ProviderRecordNotFound,
    ProviderRecordRef,
    ProviderUnavailable,
    ProviderUnsupported,
)
from LiuXin_alpha.providers.registry import ProviderRegistry

BASE = "https://www.isfdb.org/cgi-bin/rest"

FIRST = """
<Publication>
  <Record>100</Record>
  <Title>Der Wüstenplanet</Title>
  <Authors><Author>Frank Herbert</Author></Authors>
  <Year>1967-06-00</Year>
  <Isbn>0-441-17271-7</Isbn>
  <Catalog>17271</Catalog>
  <Publisher>Ace Books</Publisher>
  <PubSeries>Ace SF</PubSeries>
  <PubSeriesNum>12</PubSeriesNum>
  <Price>$0.95</Price>
  <Pages>544</Pages>
  <Binding>pb</Binding>
  <Type>NOVEL</Type>
  <Tag>DNMRSB1967</Tag>
  <CoverArtists><Artist>John Schoenherr</Artist></CoverArtists>
  <TransTitles><TransTitle>Der Wuestenplanet</TransTitle></TransTitles>
  <Note>First &lt;i&gt;Ace&lt;/i&gt; printing.</Note>
  <External_IDs>
    <External_ID>
      <IDtype>12</IDtype>
      <IDtypeName>OCLC/WorldCat</IDtypeName>
      <IDvalue>1234567</IDvalue>
    </External_ID>
    <External_ID><IDtypeName>FantLab</IDtypeName><IDvalue>99</IDvalue></External_ID>
    <External_ID><IDtypeName>Open Library</IDtypeName><IDvalue>OL1M</IDvalue></External_ID>
  </External_IDs>
  <Webpages><Webpage>https://example.test/dune</Webpage></Webpages>
</Publication>
"""
SECOND = """
<Publication>
  <Record>101</Record>
  <Title>Dune</Title>
  <Year>0000-00-00</Year>
  <Pages>vii+412</Pages>
</Publication>
"""


def document(*publications):
    body = "".join(publications)
    return (
        '<?xml version="1.0" encoding="iso-8859-1" ?>\n'
        f"<ISFDB><Records>{len(publications)}</Records>"
        f"<Publications>{body}</Publications></ISFDB>"
    ).encode("iso-8859-1")


def respond(provider, responses):
    calls = []

    def serve(url):
        calls.append(url)
        result = responses.pop(0)
        if isinstance(result, BaseException):
            raise result
        return result

    provider.client.read = serve
    return calls


def provider():
    from liuxin_provider_isfdb.provider import Provider

    return Provider("isfdb", {})


def test_isbn_lookup_reads_every_publication_with_claims_and_identifiers():
    p = provider()
    assert not p.description.capabilities.search
    assert p.description.capabilities.lookup
    calls = respond(p, [document(FIRST, SECOND)])
    page = ProviderRegistry([p]).lookup(
        "isfdb", ExternalIdentifier("isbn", "0-441-17271-7")
    )
    assert calls == [f"{BASE}/getpub.cgi?0441172717"]
    first, second = page.items
    assert first.ref == ProviderRecordRef("isfdb", "publication", "100")
    assert first.source_uri == "https://www.isfdb.org/cgi-bin/pl.cgi?100"
    values = {(c.field, c.value) for c in first.claims}
    assert {
        ("title", "Der Wüstenplanet"),
        ("author", "Frank Herbert"),
        ("cover-artist", "John Schoenherr"),
        ("transliterated-title", "Der Wuestenplanet"),
        ("publisher", "Ace Books"),
        ("publisher-series", "Ace SF"),
        ("publisher-series-index", "12"),
        ("format", "pb"),
        ("isfdb.type", "NOVEL"),
        ("price", "$0.95"),
        ("catalog-number", "17271"),
        ("note", "First <i>Ace</i> printing."),
        ("webpage", "https://example.test/dune"),
        ("publication-date", PartialDate(1967, 6)),
        ("extent", "544"),
        ("page-count", 544),
    } <= values
    assert [(i.namespace, i.value) for i in first.identifiers] == [
        ("isfdb", "100"),
        ("isbn", "0441172717"),
        ("oclc", "1234567"),
        ("fantlab", "99"),
        ("openlibrary", "OL1M"),
    ]
    # Unknown dates are dropped; page counts are only kept when numeric.
    fields = {c.field: c.value for c in second.claims}
    assert "publication-date" not in fields
    assert fields["extent"] == "vii+412" and "page-count" not in fields
    assert first.revision and first.revision != second.revision


def test_lookup_pages_through_matches_and_rejects_unusable_values():
    p = provider()
    calls = respond(p, [document(FIRST, SECOND), document(FIRST, SECOND)])
    registry = ProviderRegistry([p])
    isbn = ExternalIdentifier("isbn", "0441172717")
    first = registry.lookup("isfdb", isbn, limit=1)
    assert [r.ref.external_id for r in first.items] == ["100"]
    rest = registry.lookup("isfdb", isbn, cursor=first.next_cursor, limit=1)
    assert [r.ref.external_id for r in rest.items] == ["101"]
    assert rest.next_cursor is None and len(calls) == 2
    for bad in (
        ExternalIdentifier("isbn", "not-an-isbn"),
        ExternalIdentifier("oclc", "12 34"),
        ExternalIdentifier("isfdb", "0"),
    ):
        assert registry.lookup("isfdb", bad).items == ()
    assert len(calls) == 2
    with pytest.raises(ProviderUnsupported):
        registry.lookup("isfdb", ExternalIdentifier("doi", "10.1000/x"))
    with pytest.raises(ProviderUnsupported):
        registry.search("isfdb", "Dune")


def test_external_identifier_lookups_quote_the_isfdb_type():
    p = provider()
    calls = respond(p, [document(FIRST), document(), document()])
    registry = ProviderRegistry([p])
    found = registry.lookup("isfdb", ExternalIdentifier("oclc", "1234567"))
    assert [r.ref.external_id for r in found.items] == ["100"]
    registry.lookup("isfdb", ExternalIdentifier("openlibrary", "OL1M"))
    registry.lookup("isfdb", ExternalIdentifier("asin", "B0764JW7DK"))
    assert calls == [
        f"{BASE}/getpub_by_ID.cgi?OCLC%2FWorldCat+1234567",
        f"{BASE}/getpub_by_ID.cgi?Open%20Library+OL1M",
        f"{BASE}/getpub_by_ID.cgi?ASIN+B0764JW7DK",
    ]


def test_get_record_by_publication_number():
    p = provider()
    calls = respond(
        p,
        [
            document(FIRST),
            document(SECOND),
            ProviderAssetNotFound("gone"),
        ],
    )
    registry = ProviderRegistry([p])
    ref = ProviderRecordRef("isfdb", "publication", "100")
    assert registry.get_record(ref).ref == ref
    assert calls == [f"{BASE}/getpub_by_internal_ID.cgi?100"]
    with pytest.raises(ProviderRecordNotFound):
        registry.get_record(ref)  # The source answered with another record.
    with pytest.raises(ProviderRecordNotFound):
        registry.get_record(ref)
    for bad in (
        ProviderRecordRef("isfdb", "publication", "01"),
        ProviderRecordRef("isfdb", "title", "100"),
    ):
        with pytest.raises(ProviderRecordNotFound):
            registry.get_record(bad)
    assert len(calls) == 3


def test_missing_records_and_unsafe_documents():
    p = provider()
    respond(
        p,
        [
            ProviderAssetNotFound("gone"),
            document(),
            b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><ISFDB/>',
            b"Invalid ISBN",
        ],
    )
    registry = ProviderRegistry([p])
    isbn = ExternalIdentifier("isbn", "9780441172719")
    assert registry.lookup("isfdb", isbn).items == ()
    assert registry.lookup("isfdb", isbn).items == ()
    with pytest.raises(ProviderUnavailable):
        registry.lookup("isfdb", isbn)
    with pytest.raises(ProviderUnavailable):
        registry.lookup("isfdb", isbn)


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("1975-00-00", PartialDate(1975)),
        ("1975-06-00", PartialDate(1975, 6)),
        ("1975-06-02", PartialDate(1975, 6, 2)),
        ("0000-00-00", None),
        ("8888-00-00", None),
        ("9999-00-00", None),
        ("1975-13-00", "1975-13-00"),
        ("c. 1975", "c. 1975"),
    ],
)
def test_isfdb_dates_keep_their_precision(text, value):
    from liuxin_provider_isfdb.provider import _date

    claim = _date(text)
    assert (None if claim is None else claim.value) == value
