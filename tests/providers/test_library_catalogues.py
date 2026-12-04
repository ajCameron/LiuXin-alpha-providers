"""National library catalogues over SRU, with synthetic responses and no public I/O."""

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

SRU11 = "http://www.loc.gov/zing/srw/"
MARC = "http://www.loc.gov/MARC21/slim"
MXC = "info:lc/xmlns/marcxchange-v2"


def respond(provider, responses):
    calls = []

    def read(url):
        calls.append(url)
        result = responses.pop(0)
        if isinstance(result, BaseException):
            raise result
        return result

    provider.client.read = read
    return calls


def params(url):
    return {key: value[0] for key, value in parse_qs(urlsplit(url).query).items()}


def sru(total, *records, namespace=SRU11):
    body = "".join(
        f"<record><recordSchema>s</recordSchema><recordPacking>xml</recordPacking>"
        f"<recordData>{record}</recordData><recordPosition>{i}</recordPosition></record>"
        for i, record in enumerate(records, 1)
    )
    return (
        f'<?xml version="1.0" encoding="UTF-8"?>'
        f'<searchRetrieveResponse xmlns="{namespace}"><version>1.1</version>'
        f"<numberOfRecords>{total}</numberOfRecords><records>{body}</records>"
        f"</searchRetrieveResponse>"
    ).encode()


def marc21(control, *fields, namespace=MARC, prefix=""):
    p = f"{prefix}:" if prefix else ""
    xmlns = f'xmlns:{prefix}="{namespace}"' if prefix else f'xmlns="{namespace}"'
    parts = [f"<{p}leader>00000nam a2200000 c 4500</{p}leader>"]
    parts += [
        f'<{p}controlfield tag="{tag}">{value}</{p}controlfield>'
        for tag, value in control.items()
    ]
    for tag, ind1, ind2, subfields in fields:
        subs = "".join(
            f'<{p}subfield code="{code}">{value}</{p}subfield>'
            for code, value in subfields
        )
        parts.append(
            f'<{p}datafield tag="{tag}" ind1="{ind1}" ind2="{ind2}">{subs}</{p}datafield>'
        )
    return f'<{p}record type="Bibliographic" {xmlns}>{"".join(parts)}</{p}record>'


DNB_RECORD = marc21(
    {
        "001": "1234567890",
        "005": "20240102120000.0",
        "008": "240102s2005    gw |||||||||||||| ||ger c",
    },
    ("016", "7", " ", [("2", "DE-101"), ("a", "1234567890")]),
    ("020", " ", " ", [("a", "978-3-16-148410-0"), ("c", "Gb. : EUR 20.00")]),
    ("035", " ", " ", [("a", "(OCoLC)ocm00012345")]),
    ("041", " ", " ", [("a", "ger"), ("h", "eng")]),
    ("100", "1", " ", [("a", "Austen, Jane"), ("d", "1775-1817"), ("4", "aut")]),
    (
        "245",
        "1",
        "0",
        [("a", "Stolz und Vorurteil :"), ("b", "Roman /"), ("c", "Jane Austen.")],
    ),
    ("250", " ", " ", [("a", "2. Aufl.")]),
    ("264", " ", "1", [("a", "München :"), ("b", "Beispielverlag,"), ("c", "[2005]")]),
    ("300", " ", " ", [("a", "350 Seiten ;"), ("c", "21 cm")]),
    ("490", "1", " ", [("a", "Klassiker ;"), ("v", "12")]),
    ("520", " ", " ", [("a", "Ein Roman über Elizabeth Bennet.")]),
    ("689", "0", "0", [("a", "England")]),
    ("700", "1", " ", [("a", "Schmidt, J."), ("4", "trl")]),
    ("700", "1", " ", [("a", "Austen, Jane"), ("t", "Emma")]),
)


def test_dnb_search_reads_marc21_claims_identifiers_and_paging():
    from liuxin_provider_library_catalogues.provider import DNBProvider

    p = DNBProvider("dnb", {})
    calls = respond(p, [sru(3, DNB_RECORD)])
    page = ProviderRegistry([p]).search("dnb", "Pride  Prejudice", limit=1)
    sent = params(calls[0])
    assert sent["query"] == 'woe="Pride" and woe="Prejudice"'
    assert (sent["version"], sent["recordSchema"]) == ("1.1", "MARC21-xml")
    assert (sent["startRecord"], sent["maximumRecords"]) == ("1", "1")
    assert page.next_cursor is not None
    record = page.items[0]
    assert record.ref == ProviderRecordRef("dnb", "record", "1234567890")
    assert record.revision == "20240102120000.0"
    assert record.source_uri == "https://d-nb.info/1234567890"
    values = [(c.field, c.value) for c in record.claims]
    assert ("title", "Stolz und Vorurteil") in values
    assert ("subtitle", "Roman") in values
    assert ("author", "Austen, Jane") in values
    assert ("translator", "Schmidt, J.") in values
    assert ("publisher", "Beispielverlag") in values
    assert ("publication-place", "München") in values
    assert ("publication-date", PartialDate(2005)) in values
    assert ("page-count", 350) in values
    assert ("language", "ger") in values
    assert ("series", "Klassiker") in values and ("series_index", 12.0) in values
    assert ("subject", "England") in values
    assert ("edition", "2. Aufl.") in values
    # A name-title added entry names another work, not a contributor.
    assert [v for f, v in values if f == "author"] == ["Austen, Jane"]
    assert set(record.identifiers) == {
        ExternalIdentifier("dnb", "1234567890"),
        ExternalIdentifier("isbn", "9783161484100"),
        ExternalIdentifier("oclc", "12345"),
    }


def test_dnb_get_record_and_lookup_check_identity():
    from liuxin_provider_library_catalogues.provider import DNBProvider

    p = DNBProvider("dnb", {})
    calls = respond(p, [sru(1, DNB_RECORD), sru(1, DNB_RECORD), sru(0)])
    record = p.get_record(ProviderRecordRef("dnb", "record", "1234567890"))
    assert params(calls[0])["query"] == 'idn="1234567890"'
    found = p.lookup(ExternalIdentifier("isbn", "978-3-16-148410-0"))
    assert params(calls[1])["query"] == 'num="9783161484100"'
    assert found.items[0] == record
    with pytest.raises(ProviderRecordNotFound):
        p.get_record(ProviderRecordRef("dnb", "record", "1234567891"))
    assert p.lookup(ExternalIdentifier("isbn", "not-an-isbn")).items == ()
    assert len(calls) == 3
    with pytest.raises(ProviderUnsupported):
        p.lookup(ExternalIdentifier("doi", "10.1000/1"))
    with pytest.raises(ProviderUnsupported):
        ProviderRegistry([p]).assets(record.ref)


BNF_RECORD = marc21(
    {
        "001": "FRBNF123456780000003",
        "003": "http://catalogue.bnf.fr/ark:/12148/cb12345678x",
        "005": "20230405",
    },
    ("010", " ", " ", [("a", "2-07-036373-2"), ("b", "br.")]),
    ("100", " ", " ", [("a", "20230405d1995    m  y0frey50      ba")]),
    ("101", "0", " ", [("a", "fre")]),
    ("200", "1", " ", [("a", "L'étranger"), ("e", "roman"), ("f", "Albert Camus")]),
    ("214", " ", "0", [("a", "Paris"), ("c", "Gallimard"), ("d", "1995")]),
    ("215", " ", " ", [("a", "1 vol. (185 p.)")]),
    ("225", "|", " ", [("a", "Folio"), ("v", "2")]),
    ("330", " ", " ", [("a", "Meursault, un homme ordinaire.")]),
    ("606", " ", " ", [("a", "Absurde (philosophie)")]),
    ("700", " ", "|", [("a", "Camus"), ("b", "Albert"), ("4", "070")]),
    ("702", " ", "|", [("a", "Gilbert"), ("b", "Stuart"), ("4", "730")]),
    namespace=MXC,
    prefix="mxc",
)


def test_bnf_unimarc_claims_ark_identity_and_queries():
    from liuxin_provider_library_catalogues.provider import BnFProvider

    p = BnFProvider("bnf", {})
    calls = respond(p, [sru(1, BNF_RECORD), sru(1, BNF_RECORD), sru(1, BNF_RECORD)])
    record = p.search("étranger camus").items[0]
    sent = params(calls[0])
    assert sent["query"] == 'bib.anywhere all "étranger camus"'
    assert (sent["version"], sent["recordSchema"]) == ("1.2", "unimarcXchange")
    assert record.ref == ProviderRecordRef("bnf", "record", "cb12345678x")
    assert record.source_uri == "https://catalogue.bnf.fr/ark:/12148/cb12345678x"
    values = [(c.field, c.value) for c in record.claims]
    for expected in (
        ("title", "L'étranger"),
        ("subtitle", "roman"),
        ("author", "Camus, Albert"),
        ("translator", "Gilbert, Stuart"),
        ("publisher", "Gallimard"),
        ("publication-date", PartialDate(1995)),
        ("page-count", 185),
        ("language", "fre"),
        ("series", "Folio"),
        ("description", "Meursault, un homme ordinaire"),
    ):
        assert expected in values
    assert ExternalIdentifier("isbn", "2070363732") in record.identifiers
    assert p.get_record(record.ref) == record
    assert params(calls[1])["query"] == 'bib.persistentid all "ark:/12148/cb12345678x"'
    p.lookup(ExternalIdentifier("isbn", "978-2-07-036373-2"))
    assert params(calls[2])["query"] == 'bib.fuzzyIsbn any "9782070363732"'


LOC_RECORD = marc21(
    {
        "001": "12345",
        "005": "20250701000000.0",
        "008": "030101s2003    nyu" + " " * 17 + "eng  ",
    },
    ("010", " ", " ", [("a", "  2003556443")]),
    ("100", "1", " ", [("a", "Austen, Jane,"), ("d", "1775-1817.")]),
    ("245", "1", "0", [("a", "Pride and prejudice /"), ("c", "Jane Austen.")]),
    ("260", " ", " ", [("a", "New York :"), ("b", "Example Press,"), ("c", "c2003.")]),
    ("300", " ", " ", [("a", "xii, 432 p. ;"), ("c", "18 cm.")]),
)


def test_loc_catalogue_normalises_lccn_and_uses_bath_indexes():
    from liuxin_provider_library_catalogues.provider import LoCCatalogueProvider

    p = LoCCatalogueProvider("lc", {})
    calls = respond(p, [sru(1, LOC_RECORD), sru(1, LOC_RECORD), sru(1, LOC_RECORD)])
    record = p.search("pride prejudice", limit=200).items[0]
    sent = params(calls[0])
    assert sent["query"] == 'cql.anywhere="pride" and cql.anywhere="prejudice"'
    assert sent["maximumRecords"] == "50" and sent["recordSchema"] == "marcxml"
    assert record.ref == ProviderRecordRef("lc", "record", "2003556443")
    values = [(c.field, c.value) for c in record.claims]
    assert ("title", "Pride and prejudice") in values
    assert ("author", "Austen, Jane") in values
    assert ("publication-date", PartialDate(2003)) in values
    assert ("page-count", 432) in values
    assert ("language", "eng") in values
    assert record.identifiers[0] == ExternalIdentifier("lccn", "2003556443")
    p.lookup(ExternalIdentifier("lccn", "2003-556443"))
    assert params(calls[1])["query"] == 'bath.lccn="2003556443"'
    p.lookup(ExternalIdentifier("issn", "1234567X"))
    assert params(calls[2])["query"] == 'bath.issn="1234-567X"'


def test_sru_refusals_and_hostile_documents():
    from liuxin_provider_library_catalogues.provider import DNBProvider

    p = DNBProvider("dnb", {})
    diagnostic = (
        f'<searchRetrieveResponse xmlns="{SRU11}"><numberOfRecords>0</numberOfRecords>'
        '<diagnostics><diagnostic xmlns="http://www.loc.gov/zing/srw/diagnostic/">'
        "<uri>info:srw/diagnostic/1/10</uri></diagnostic></diagnostics>"
        "</searchRetrieveResponse>"
    ).encode()
    entity = b'<!DOCTYPE x [<!ENTITY a "b">]><searchRetrieveResponse/>'
    respond(p, [diagnostic, entity, b"<not-xml", b"<other/>"])
    for _ in range(4):
        with pytest.raises(ProviderUnavailable):
            p.search("anything")


def test_cql_literals_are_escaped_and_bounded():
    from liuxin_provider_library_catalogues.provider import DNBProvider

    p = DNBProvider("dnb", {})
    calls = respond(p, [sru(0)])
    p.search('a"b c\\d ' + " ".join(f"w{i}" for i in range(20)))
    query = params(calls[0])["query"]
    assert query.startswith('woe="a\\"b" and woe="c\\\\d"')
    assert query.count(" and ") == 7


@pytest.mark.parametrize(
    "cls,kind,good",
    [
        ("DNBProvider", "record", "1234567890"),
        ("BnFProvider", "record", "cb12345678x"),
        ("LoCCatalogueProvider", "record", "2003556443"),
    ],
)
def test_catalogue_invalid_identity_never_performs_io(cls, kind, good):
    from liuxin_provider_library_catalogues import provider

    p = getattr(provider, cls)("source", {})
    calls = respond(p, [])
    for identity in ("../other", "https://attacker.test/x", 'a" or x="y', "a\\b"):
        with pytest.raises(ProviderRecordNotFound):
            p.get_record(ProviderRecordRef("source", kind, identity))
    with pytest.raises(ProviderRecordNotFound):
        p.get_record(ProviderRecordRef("source", "work", good))
    assert calls == []
