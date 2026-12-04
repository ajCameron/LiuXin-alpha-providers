"""ISFDB publication records by ISBN, external identifier or record number.

The ISFDB Web API answers publication lookups only, so this source has no
search. One record kind, ``publication``, is the ISFDB publication record
number. Responses are XML; documents declaring a DOCTYPE or entities are
refused before parsing, and elements are read by name wherever they appear.
ISFDB data is CC BY 4.0, but cover images are licensed separately per image,
so covers are not offered.
"""

import re
import xml.etree.ElementTree as ET
from collections.abc import Mapping
from dataclasses import replace
from urllib.parse import quote

from LiuXin_alpha.providers.api import (
    ExternalAssetDescriptor,
    ExternalIdentifier,
    MetadataClaim,
    PartialDate,
    ProviderAssetNotFound,
    ProviderRecordNotFound,
    ProviderRecordRef,
    ProviderUnavailable,
    ProviderUnsupported,
    SourceRecord,
)
from LiuXin_alpha.providers.http import HttpClient
from LiuXin_alpha.providers.json_values import revision
from LiuXin_alpha.providers.remote import RemoteProvider

IDENTITY = re.compile(r"[1-9][0-9]{0,9}")
ISBN = re.compile(r"[0-9]{9}[0-9X]|97[89][0-9]{10}")
# Printable external identifier values, without spaces or separators.
EXTERNAL_VALUE = re.compile(r"[0-9A-Za-z][0-9A-Za-z._:/-]{0,63}")
# LiuXin identifier namespace -> ISFDB external identifier type.
EXTERNAL = {
    "asin": "ASIN",
    "audible-asin": "Audible-ASIN",
    "bl": "BL",
    "bnb": "BNB",
    "bnf": "BNF",
    "dnb": "DNB",
    "goodreads": "Goodreads",
    "lccn": "LCCN",
    "oclc": "OCLC/WorldCat",
    "openlibrary": "Open Library",
}
NAMESPACES = {name.casefold(): namespace for namespace, name in EXTERNAL.items()}
# Single-valued publication elements -> claim field.
TEXT_FIELDS = (
    ("Title", "title"),
    ("Publisher", "publisher"),
    ("PubSeries", "publisher-series"),
    ("PubSeriesNum", "publisher-series-index"),
    ("Binding", "format"),
    ("Type", "isfdb.type"),
    ("Price", "price"),
    ("Catalog", "catalog-number"),
    ("Note", "note"),
)
# Wrapper element -> (item element, claim field).
LIST_FIELDS = (
    ("Authors", "Author", "author"),
    ("CoverArtists", "Artist", "cover-artist"),
    ("TransTitles", "TransTitle", "transliterated-title"),
    ("Webpages", "Webpage", "webpage"),
)
# ISFDB records unknown, unpublished and forthcoming dates with these years.
NO_DATE = {"0000", "8888", "9999"}


def _text(element: ET.Element | None) -> str | None:
    """Return an element's stripped text, or None when absent or blank."""
    if element is None or element.text is None:
        return None
    value = element.text.strip()
    return value or None


def _date(value: str) -> MetadataClaim | None:
    """ISFDB dates are YYYY-MM-DD with zero for unknown parts."""
    match = re.fullmatch(r"([0-9]{4})-([0-9]{2})-([0-9]{2})", value)
    if match is None:
        return MetadataClaim("publication-date", value)
    year, month, day = match.groups()
    if year in NO_DATE:
        return None
    parts = [int(year)]
    if month != "00":
        parts.append(int(month))
        if day != "00":
            parts.append(int(day))
    try:
        return MetadataClaim("publication-date", PartialDate(*parts))
    except ValueError:
        return MetadataClaim("publication-date", value)


def _namespace(name: str) -> str | None:
    """Map an ISFDB external identifier type to a LiuXin namespace token."""
    known = NAMESPACES.get(name.casefold())
    if known is not None:
        return known
    token = re.sub(r"[^a-z0-9.]+", "-", name.casefold()).strip("-.")
    return token if re.fullmatch(r"[a-z0-9][a-z0-9_.-]*", token) else None


def parse(raw: bytes) -> list[ET.Element]:
    """Return every publication element in a lookup response."""
    upper = raw.upper()
    if b"<!DOCTYPE" in upper or b"<!ENTITY" in upper:
        raise ProviderUnavailable("ISFDB response declares a document type.")
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        raise ProviderUnavailable("ISFDB returned malformed XML.") from None
    return list(root.iter("Publication"))


class Provider(RemoteProvider):
    def __init__(self, provider_id: str, options: Mapping[str, object]) -> None:
        self.base = str(
            options.get("base_url", "https://www.isfdb.org/cgi-bin/rest")
        ).rstrip("/")
        super().__init__(provider_id, "isfdb", HttpClient((self.base,)), files=False)
        capabilities = replace(self._description.capabilities, search=False)
        self._description = replace(self._description, capabilities=capabilities)

    def _ref(self, identity: str) -> ProviderRecordRef:
        if not IDENTITY.fullmatch(identity):
            raise ProviderRecordNotFound("Invalid ISFDB publication identity.")
        return ProviderRecordRef(self.description.provider_id, "publication", identity)

    def _fetch(self, script: str, argument: str) -> list[SourceRecord]:
        try:
            raw = self.client.read(f"{self.base}/{script}?{argument}")
        except ProviderAssetNotFound:
            return []
        records = []
        for publication in parse(raw):
            number = _text(publication.find("Record"))
            if number is not None and IDENTITY.fullmatch(number):
                records.append(self._record(number, publication))
        return records

    def _record(self, number: str, publication: ET.Element) -> SourceRecord:
        fields: list[MetadataClaim] = []
        for name, field in TEXT_FIELDS:
            value = _text(publication.find(name))
            if value is not None:
                fields.append(MetadataClaim(field, value))
        year = _text(publication.find("Year"))
        if year is not None and (claim := _date(year)) is not None:
            fields.append(claim)
        pages = _text(publication.find("Pages"))
        if pages is not None:
            fields.append(MetadataClaim("extent", pages))
            if pages.isascii() and pages.isdecimal() and 0 < int(pages) < 100000:
                fields.append(MetadataClaim("page-count", int(pages)))
        for wrapper, item, field in LIST_FIELDS:
            for parent in publication.findall(wrapper):
                for child in parent.findall(item):
                    value = _text(child)
                    if value is not None:
                        fields.append(MetadataClaim(field, value))
        ids = [ExternalIdentifier("isfdb", number)]
        isbn = (_text(publication.find("Isbn")) or "").replace("-", "").upper()
        if ISBN.fullmatch(isbn):
            ids.append(ExternalIdentifier("isbn", isbn))
        for wrapper in publication.findall("External_IDs"):
            for entry in wrapper:
                kind = _text(entry.find("IDtypeName"))
                value = _text(entry.find("IDvalue"))
                namespace = None if kind is None else _namespace(kind)
                if namespace is not None and value is not None:
                    ids.append(ExternalIdentifier(namespace, value))
        return SourceRecord(
            self._ref(number),
            tuple(dict.fromkeys(fields)),
            tuple(dict.fromkeys(ids)),
            (),
            revision(ET.tostring(publication, encoding="unicode")),
            f"https://www.isfdb.org/cgi-bin/pl.cgi?{number}",
        )

    def load(
        self, kind: str, external_id: str
    ) -> tuple[SourceRecord, tuple[ExternalAssetDescriptor, ...]]:
        expected = self._ref(external_id)
        if kind != "publication":
            raise ProviderRecordNotFound("Invalid ISFDB record kind.")
        for record in self._fetch("getpub_by_internal_ID.cgi", external_id):
            if record.ref == expected:
                return record, ()
        raise ProviderRecordNotFound("ISFDB publication is unavailable.")

    def search_page(
        self, query: str, offset: int, limit: int
    ) -> tuple[tuple[SourceRecord, ...], int | None]:
        raise ProviderUnsupported("The ISFDB Web API has no search; use lookup.")

    def lookup_page(
        self, identifier: ExternalIdentifier, offset: int, limit: int
    ) -> tuple[tuple[SourceRecord, ...], int | None]:
        value = identifier.value.strip()
        if identifier.namespace == "isfdb":
            if not IDENTITY.fullmatch(value):
                return (), None
            records = self._fetch("getpub_by_internal_ID.cgi", value)
        elif identifier.namespace == "isbn":
            value = value.replace("-", "").replace(" ", "").upper()
            if not ISBN.fullmatch(value):
                return (), None
            records = self._fetch("getpub.cgi", value)
        elif identifier.namespace in EXTERNAL:
            if not EXTERNAL_VALUE.fullmatch(value):
                return (), None
            kind = quote(EXTERNAL[identifier.namespace], safe="")
            records = self._fetch("getpub_by_ID.cgi", f"{kind}+{quote(value, safe='')}")
        else:
            raise ProviderUnsupported("Identifier namespace is not supported.")
        window = records[offset : offset + limit]
        after = offset + limit
        return tuple(window), after if after < len(records) else None
