"""Library of Congress name authorities (LCNAF) from id.loc.gov; public domain.

One record kind, ``name``, identified by the authority's LCCN token such as
``n79032879``. Search uses the suggest2 keyword service; a record is read from
the authority's expanded JSON-LD. Claims keep the authorised form, its variants,
the name type and the dates of the real-world entity. Links to Wikidata, VIAF
and ISNI become identifiers; a deprecated authority points to its replacement.
"""

import json
import re
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlencode

from LiuXin_alpha.providers.api import (
    ExternalAssetDescriptor,
    ExternalIdentifier,
    MetadataClaim,
    ProviderRecordNotFound,
    ProviderRecordRef,
    ProviderUnavailable,
    RecordRelation,
    SourceRecord,
)
from LiuXin_alpha.providers.http import HttpClient
from LiuXin_alpha.providers.json_values import (
    date_claim,
    mapping,
    natural,
    revision,
    sequence,
)
from LiuXin_alpha.providers.remote import RemoteProvider

MADS = "http://www.loc.gov/mads/rdf/v1#"
RDFS_LABEL = "http://www.w3.org/2000/01/rdf-schema#label"
SKOS = "http://www.w3.org/2004/02/skos/core#"
IDENTITY = r"n[a-z]{0,2}[0-9]{6,10}"
EXTERNAL = (
    ("wikidata", re.compile(r"https?://www\.wikidata\.org/entity/(Q[1-9][0-9]*)")),
    ("viaf", re.compile(r"https?://viaf\.org/viaf/([1-9][0-9]*)")),
    ("isni", re.compile(r"https?://isni\.org/isni/([0-9]{15}[0-9X])")),
)
MAX_QUERY = 200
PAGE_LIMIT = 250


def _literals(node: Mapping[str, Any], prop: str) -> list[tuple[str, str | None]]:
    """Text values of ``prop`` with their language tags."""
    found: list[tuple[str, str | None]] = []
    for value in node.get(prop, []) if isinstance(node.get(prop), list) else []:
        if isinstance(value, dict) and isinstance(value.get("@value"), str):
            text = value["@value"].strip()
            language = value.get("@language")
            if text:
                found.append((text, language if isinstance(language, str) else None))
    return found


def _links(node: Mapping[str, Any], prop: str) -> list[str]:
    """Node identifiers referenced by ``prop``."""
    values = node.get(prop)
    return [
        value["@id"]
        for value in (values if isinstance(values, list) else [])
        if isinstance(value, dict) and isinstance(value.get("@id"), str)
    ]


class Provider(RemoteProvider):
    def __init__(self, provider_id: str, options: Mapping[str, object]) -> None:
        self.base = str(options.get("base_url", "https://id.loc.gov")).rstrip("/")
        self.rdftype = options.get("rdftype")
        if self.rdftype is not None and not (
            isinstance(self.rdftype, str)
            and re.fullmatch(r"[A-Za-z]{1,40}", self.rdftype)
        ):
            raise ValueError("Invalid MADS/RDF type filter.")
        super().__init__(
            provider_id, "loc-names", HttpClient((self.base,)), files=False
        )

    def _ref(self, identity: Any) -> ProviderRecordRef:
        if not isinstance(identity, str) or not re.fullmatch(IDENTITY, identity):
            raise ProviderRecordNotFound("Invalid name authority identity.")
        return ProviderRecordRef(self.description.provider_id, "name", identity)

    def _token(self, uri: Any) -> str | None:
        """The authority token of a names URI, or None for any other URI."""
        if not isinstance(uri, str):
            return None
        match = re.fullmatch(
            r"https?://id\.loc\.gov/authorities/names/(" + IDENTITY + r")", uri
        )
        return match[1] if match else None

    def _page_uri(self, identity: str) -> str:
        return f"{self.base}/authorities/names/{identity}.html"

    def load(
        self, kind: str, external_id: str
    ) -> tuple[SourceRecord, tuple[ExternalAssetDescriptor, ...]]:
        expected = self._ref(external_id)
        if kind != "name":
            raise ProviderRecordNotFound("Invalid name authority kind.")
        raw = self.client.read(f"{self.base}/authorities/names/{external_id}.json")
        try:
            data = json.loads(raw)
        except ValueError, UnicodeError, RecursionError:
            raise ProviderUnavailable(
                "Source returned malformed JSON metadata."
            ) from None
        nodes: dict[str, Mapping[str, Any]] = {}
        for node in sequence(data):
            if isinstance(node, dict) and isinstance(node.get("@id"), str):
                nodes.setdefault(node["@id"], node)
        main = next(
            (node for key, node in nodes.items() if self._token(key) == external_id),
            None,
        )
        if main is None:
            raise ProviderRecordNotFound("Name authority is unavailable.")
        fields: list[MetadataClaim] = [
            MetadataClaim("name", text, language=language)
            for text, language in _literals(main, MADS + "authoritativeLabel")
        ]
        for variant in _links(main, MADS + "hasVariant"):
            fields += [
                MetadataClaim("alias", text, language=language)
                for text, language in _literals(
                    nodes.get(variant, {}), MADS + "variantLabel"
                )
            ]
        types = main.get("@type") if isinstance(main.get("@type"), list) else []
        fields += [
            MetadataClaim("loc.type", item.removeprefix(MADS))
            for item in types
            if isinstance(item, str)
            and item.startswith(MADS)
            and item != MADS + "Authority"
        ]
        for rwo in _links(main, MADS + "identifiesRWO")[:1]:
            fields += self._dates(nodes, nodes.get(rwo, {}))
        ids = [ExternalIdentifier("lcnaf", external_id)]
        for prop in (
            MADS + "hasExactExternalAuthority",
            MADS + "hasCloseExternalAuthority",
            SKOS + "exactMatch",
            SKOS + "closeMatch",
        ):
            for link in _links(main, prop):
                for namespace, pattern in EXTERNAL:
                    if match := pattern.fullmatch(link):
                        ids.append(ExternalIdentifier(namespace, match[1]))
        relations = [
            RecordRelation("replaced-by", self._ref(token))
            for link in _links(main, MADS + "useInstead")
            if (token := self._token(link)) is not None and token != external_id
        ]
        record = SourceRecord(
            expected,
            tuple(fields),
            tuple(dict.fromkeys(ids)),
            tuple(relations),
            revision(data),
            self._page_uri(external_id),
        )
        return record, ()

    def _dates(
        self, nodes: Mapping[str, Mapping[str, Any]], rwo: Mapping[str, Any]
    ) -> list[MetadataClaim]:
        """Birth and death dates, given inline or as a labelled node."""
        found: list[MetadataClaim] = []
        for prop, field in (("birthDate", "birth-date"), ("deathDate", "death-date")):
            texts = [text for text, _ in _literals(rwo, MADS + prop)]
            for link in _links(rwo, MADS + prop):
                texts += [
                    text for text, _ in _literals(nodes.get(link, {}), RDFS_LABEL)
                ]
            found += [date_claim(field, text) for text in texts[:1]]
        return found

    def search_page(
        self, query: str, offset: int, limit: int
    ) -> tuple[tuple[SourceRecord, ...], int | None]:
        parameters: dict[str, object] = {
            "q": query[:MAX_QUERY],
            "searchtype": "keyword",
            "count": min(limit, PAGE_LIMIT),
            # suggest2 counts results from one.
            "offset": offset + 1,
        }
        if self.rdftype is not None:
            parameters["rdftype"] = self.rdftype
        data = self.client.json(
            f"{self.base}/authorities/names/suggest2/?" + urlencode(parameters)
        )
        hits = sequence(data.get("hits", []))
        items: list[SourceRecord] = []
        for hit in hits:
            row = mapping(hit)
            token = self._token(row.get("uri"))
            label = row.get("aLabel")
            if token is None or not isinstance(label, str) or not label.strip():
                continue
            items.append(
                SourceRecord(
                    self._ref(token),
                    (MetadataClaim("name", label.strip()),),
                    (ExternalIdentifier("lcnaf", token),),
                    source_uri=self._page_uri(token),
                )
            )
        total = natural(data.get("count", 0))
        after = offset + len(hits)
        return tuple(items), after if hits and after < total else None

    def lookup_page(
        self, identifier: ExternalIdentifier, offset: int, limit: int
    ) -> tuple[tuple[SourceRecord, ...], int | None]:
        if identifier.namespace != "lcnaf":
            return super().lookup_page(identifier, offset, limit)
        token = identifier.value.strip().replace(" ", "").lower()
        if offset or not re.fullmatch(IDENTITY, token):
            return (), None
        try:
            return (self.load("name", token)[0],), None
        except ProviderRecordNotFound:
            return (), None
