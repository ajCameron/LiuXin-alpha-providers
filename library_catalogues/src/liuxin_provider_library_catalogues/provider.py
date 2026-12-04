"""National library catalogues over SRU: DNB, BnF and the Library of Congress.

Each catalogue is a separately configured source with one record kind,
``record``, identified by the catalogue's own stable number: the DNB IDN, the
BnF ARK name, or the Library of Congress LCCN. Search sends every word as a
separate condition; lookup accepts ISBNs, ISSNs and the catalogue's own number.
These sources describe editions and have no files to acquire.
"""

import re
import xml.etree.ElementTree as ET
from collections.abc import Callable, Mapping
from urllib.parse import urlencode

from LiuXin_alpha.providers.api import (
    ExternalAssetDescriptor,
    ExternalIdentifier,
    MetadataClaim,
    ProviderRecordNotFound,
    ProviderRecordRef,
    ProviderUnsupported,
    SourceRecord,
)
from LiuXin_alpha.providers.http import HttpClient
from LiuXin_alpha.providers.json_values import revision
from LiuXin_alpha.providers.remote import RemoteProvider

from . import marc, sru

type Mapper = Callable[
    [marc.Record], tuple[list[MetadataClaim], list[ExternalIdentifier]]
]


class CatalogueProvider(RemoteProvider):
    """One SRU catalogue; subclasses name its queries, identity and record format."""

    kind: str
    default_url: str
    version: str
    schema: str
    page_limit: int
    namespace: str
    identity_pattern: str
    mapper: Mapper

    def __init__(self, provider_id: str, options: Mapping[str, object]) -> None:
        self.url = str(options.get("base_url", self.default_url))
        super().__init__(provider_id, self.kind, HttpClient((self.url,)), files=False)

    def identity(self, record: marc.Record) -> str | None:
        """Return the record's stable number, or None when it has none."""
        raise NotImplementedError

    def identity_query(self, external_id: str) -> str:
        """CQL selecting the record with ``external_id``."""
        raise NotImplementedError

    def search_query(self, text: str) -> str:
        """CQL requiring every word of ``text``."""
        raise NotImplementedError

    def identifier_query(self, identifier: ExternalIdentifier) -> str | None:
        """CQL for an ISBN or ISSN; None when the value is malformed."""
        raise NotImplementedError

    def source_uri(self, external_id: str) -> str:
        """The catalogue's public page for a record."""
        raise NotImplementedError

    def normalise(self, value: str) -> str:
        """Canonical form of a looked-up catalogue number."""
        return value.strip()

    def _ref(self, external_id: str) -> ProviderRecordRef:
        if not re.fullmatch(self.identity_pattern, external_id):
            raise ProviderRecordNotFound("Invalid catalogue record identity.")
        return ProviderRecordRef(self.description.provider_id, "record", external_id)

    def _query(
        self, query: str, offset: int, count: int
    ) -> tuple[int, list[ET.Element]]:
        url = (
            self.url
            + "?"
            + urlencode(
                {
                    "version": self.version,
                    "operation": "searchRetrieve",
                    "query": query,
                    "recordSchema": self.schema,
                    "startRecord": offset + 1,
                    "maximumRecords": count,
                }
            )
        )
        return sru.parse(self.client.read(url))

    def _record(self, element: ET.Element) -> SourceRecord | None:
        record = marc.Record(element)
        external_id = self.identity(record)
        if external_id is None or not re.fullmatch(self.identity_pattern, external_id):
            return None
        claims, ids = type(self).mapper(record)
        ids.insert(0, ExternalIdentifier(self.namespace, external_id))
        stamp = record.control.get("005", "").strip()
        return SourceRecord(
            self._ref(external_id),
            tuple(claims),
            tuple(dict.fromkeys(ids)),
            (),
            stamp or revision(ET.tostring(element).decode()),
            self.source_uri(external_id),
        )

    def load(
        self, kind: str, external_id: str
    ) -> tuple[SourceRecord, tuple[ExternalAssetDescriptor, ...]]:
        expected = self._ref(external_id)
        if kind != "record":
            raise ProviderRecordNotFound("Unsupported catalogue record kind.")
        _, elements = self._query(self.identity_query(external_id), 0, 2)
        for element in elements:
            record = self._record(element)
            if record is not None and record.ref == expected:
                return record, ()
        raise ProviderRecordNotFound("Catalogue record is unavailable.")

    def _page(
        self, query: str, offset: int, limit: int
    ) -> tuple[tuple[SourceRecord, ...], int | None]:
        total, elements = self._query(query, offset, min(limit, self.page_limit))
        items = tuple(
            record for record in map(self._record, elements) if record is not None
        )
        after = offset + len(elements)
        return items, after if elements and after < total else None

    def search_page(
        self, query: str, offset: int, limit: int
    ) -> tuple[tuple[SourceRecord, ...], int | None]:
        return self._page(self.search_query(query), offset, limit)

    def lookup_page(
        self, identifier: ExternalIdentifier, offset: int, limit: int
    ) -> tuple[tuple[SourceRecord, ...], int | None]:
        if identifier.namespace == self.namespace:
            if offset:
                return (), None
            try:
                return (self.load("record", self.normalise(identifier.value))[0],), None
            except ProviderRecordNotFound:
                return (), None
        if identifier.namespace not in ("isbn", "issn"):
            raise ProviderUnsupported("Identifier namespace is not supported.")
        query = self.identifier_query(identifier)
        if query is None:
            return (), None
        return self._page(query, offset, limit)


def _standard_number(identifier: ExternalIdentifier) -> str | None:
    """Normalise an ISBN or ISSN lookup value; None when malformed."""
    if identifier.namespace == "isbn":
        return marc.isbn(identifier.value)
    return marc.issn(identifier.value)


class DNBProvider(CatalogueProvider):
    """Deutsche Nationalbibliothek catalogue, MARC 21; data under CC0 1.0."""

    kind = "dnb"
    default_url = "https://services.dnb.de/sru/dnb"
    version = "1.1"
    schema = "MARC21-xml"
    page_limit = 100
    namespace = "dnb"
    identity_pattern = r"[0-9]{8,11}[0-9X]"
    mapper = staticmethod(marc.marc21_claims)

    def identity(self, record: marc.Record) -> str | None:
        return record.control.get("001", "").strip() or None

    def identity_query(self, external_id: str) -> str:
        return f"idn={sru.literal(external_id)}"

    def search_query(self, text: str) -> str:
        return sru.every_word("woe", text)

    def identifier_query(self, identifier: ExternalIdentifier) -> str | None:
        number = _standard_number(identifier)
        return None if number is None else f"num={sru.literal(number)}"

    def source_uri(self, external_id: str) -> str:
        return f"https://d-nb.info/{external_id}"


class BnFProvider(CatalogueProvider):
    """Bibliothèque nationale de France catalogue, UNIMARC; Licence Ouverte."""

    kind = "bnf"
    default_url = "https://catalogue.bnf.fr/api/SRU"
    version = "1.2"
    schema = "unimarcXchange"
    page_limit = 100
    namespace = "bnf"
    identity_pattern = r"cb[0-9]{8,9}[0-9bcdfghjkmnpqrstvwxz]"
    mapper = staticmethod(marc.unimarc_claims)

    def identity(self, record: marc.Record) -> str | None:
        candidates = [record.control.get("003", "")]
        candidates += [v for f in record.tagged("033") for v in f.every("a")]
        for value in candidates:
            match = re.search(r"ark:/12148/(cb[0-9a-z]+)", value)
            if match:
                return match[1]
        return None

    def identity_query(self, external_id: str) -> str:
        return f"bib.persistentid all {sru.literal('ark:/12148/' + external_id)}"

    def search_query(self, text: str) -> str:
        return f"bib.anywhere all {sru.literal(' '.join(sru.words(text)))}"

    def identifier_query(self, identifier: ExternalIdentifier) -> str | None:
        number = _standard_number(identifier)
        if number is None:
            return None
        index = (
            "bib.fuzzyIsbn any" if identifier.namespace == "isbn" else "bib.issn all"
        )
        return f"{index} {sru.literal(number)}"

    def source_uri(self, external_id: str) -> str:
        return f"https://catalogue.bnf.fr/ark:/12148/{external_id}"


class LoCCatalogueProvider(CatalogueProvider):
    """Library of Congress catalogue, MARC 21; records identified by LCCN."""

    kind = "loc-catalogue"
    default_url = "https://lx2.loc.gov/sru/lcdb"
    version = "1.1"
    schema = "marcxml"
    page_limit = 50
    namespace = "lccn"
    identity_pattern = r"[a-z]{0,3}[0-9]{8,10}"
    mapper = staticmethod(marc.marc21_claims)

    def identity(self, record: marc.Record) -> str | None:
        value = record.first("010", "a")
        return None if value is None else marc.lccn(value)

    def identity_query(self, external_id: str) -> str:
        return f"bath.lccn={sru.literal(external_id)}"

    def search_query(self, text: str) -> str:
        return sru.every_word("cql.anywhere", text)

    def identifier_query(self, identifier: ExternalIdentifier) -> str | None:
        number = _standard_number(identifier)
        if number is None:
            return None
        index = "bath.isbn" if identifier.namespace == "isbn" else "bath.issn"
        return f"{index}={sru.literal(number)}"

    def source_uri(self, external_id: str) -> str:
        return f"https://lccn.loc.gov/{external_id}"

    def normalise(self, value: str) -> str:
        return marc.lccn(value) or value.strip()
