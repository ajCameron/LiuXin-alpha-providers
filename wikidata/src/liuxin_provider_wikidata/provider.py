"""Wikidata entities and selected bibliographic assertions, retaining languages."""

import json
import re
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlencode

from LiuXin_alpha.providers.api import (
    ExternalAssetDescriptor,
    ExternalIdentifier,
    MetadataClaim,
    PartialDate,
    ProviderRecordNotFound,
    ProviderRecordRef,
    RecordRelation,
    SourceRecord,
)
from LiuXin_alpha.providers.http import HttpClient
from LiuXin_alpha.providers.json_values import mapping, natural, sequence, string
from LiuXin_alpha.providers.remote import RemoteProvider

IDENTIFIERS = {
    "isbn": ("P212", "P957"),
    "doi": ("P356",),
    "openlibrary": ("P648",),
    "internet-archive": ("P724",),
    "gutenberg": ("P2034",),
}
RELATIONS = {
    "P50": "author",
    "P123": "publisher",
    "P629": "edition-of",
    "P577": "publication-date",
    "P1476": "title",
    "P407": "language",
}


class Provider(RemoteProvider):
    def __init__(self, provider_id: str, options: Mapping[str, object]) -> None:
        self.base = str(options.get("base_url", "https://www.wikidata.org/w/api.php"))
        self.sparql = str(
            options.get("sparql_url", "https://query.wikidata.org/sparql")
        )
        self.language = str(options.get("language", "en"))
        if not re.fullmatch(r"[a-zA-Z-]{2,20}", self.language):
            raise ValueError("Invalid Wikidata language.")
        super().__init__(
            provider_id, "wikidata", HttpClient((self.base, self.sparql)), files=False
        )

    def _ref(self, identity: Any) -> ProviderRecordRef:
        if not isinstance(identity, str) or not re.fullmatch(r"Q[1-9][0-9]*", identity):
            raise ProviderRecordNotFound("Invalid Wikidata entity identity.")
        return ProviderRecordRef(self.description.provider_id, "entity", identity)

    def load(
        self, kind: str, external_id: str
    ) -> tuple[SourceRecord, tuple[ExternalAssetDescriptor, ...]]:
        expected = self._ref(external_id)
        if kind != "entity":
            raise ProviderRecordNotFound("Invalid Wikidata entity kind.")
        result = self.client.json(
            self.base
            + "?"
            + urlencode(
                {
                    "action": "wbgetentities",
                    "ids": external_id,
                    "format": "json",
                    "props": "labels|descriptions|aliases|claims|info",
                }
            )
        )
        data = mapping(mapping(result.get("entities", {})).get(external_id, {}))
        if data.get("id") != external_id or "missing" in data:
            raise ProviderRecordNotFound("Wikidata entity is unavailable.")
        fields, ids, relations = [], [ExternalIdentifier("wikidata", external_id)], []
        for key, field in (
            ("labels", "label"),
            ("descriptions", "description"),
            ("aliases", "alias"),
        ):
            for lang, entries in mapping(data.get(key, {})).items():
                for entry in entries if isinstance(entries, list) else [entries]:
                    fields.append(
                        MetadataClaim(
                            field, string(mapping(entry)["value"]), language=lang
                        )
                    )
        for prop, statements in mapping(data.get("claims", {})).items():
            if not re.fullmatch(r"P[1-9][0-9]*", prop):
                continue
            for statement in sequence(statements):
                statement = mapping(statement)
                # Full assertion preserves rank, qualifiers, uncertainty and references.
                fields.append(
                    MetadataClaim(
                        "wikidata." + prop.lower(),
                        json.dumps(statement, sort_keys=True),
                    )
                )
                if statement.get("rank") == "deprecated":
                    continue
                snak = mapping(statement.get("mainsnak", {}))
                if snak.get("snaktype") != "value":
                    continue
                value = mapping(snak.get("datavalue", {})).get("value")
                for namespace, properties in IDENTIFIERS.items():
                    if prop in properties and isinstance(value, str) and value:
                        ids.append(ExternalIdentifier(namespace, value))
                if prop in RELATIONS and isinstance(value, dict):
                    if value.get("entity-type") == "item":
                        relations.append(
                            RecordRelation(RELATIONS[prop], self._ref(value["id"]))
                        )
                    elif "text" in value:
                        fields.append(
                            MetadataClaim(
                                RELATIONS[prop],
                                string(value["text"]),
                                language=value.get("language"),
                            )
                        )
                    elif (
                        prop == "P577"
                        and value.get("calendarmodel", "").endswith("/Q1985727")
                        and not value.get("before")
                        and not value.get("after")
                    ):
                        match = re.fullmatch(
                            r"\+([0-9]{4})-([0-9]{2})-([0-9]{2})T00:00:00Z",
                            str(value.get("time")),
                        )
                        precision = value.get("precision")
                        if match and type(precision) is int and 9 <= precision <= 11:
                            try:
                                fields.append(
                                    MetadataClaim(
                                        "publication-date",
                                        PartialDate(
                                            *[int(x) for x in match.groups()][
                                                : precision - 8
                                            ]
                                        ),
                                    )
                                )
                            except ValueError:
                                pass  # Raw assertion above retains unsupported dates.
        return SourceRecord(
            expected,
            tuple(fields),
            tuple(ids),
            tuple(relations),
            str(natural(data["lastrevid"])) if "lastrevid" in data else None,
            "https://www.wikidata.org/wiki/" + external_id,
        ), ()

    def search_page(
        self, query: str, offset: int, limit: int
    ) -> tuple[tuple[SourceRecord, ...], int | None]:
        data = self.client.json(
            self.base
            + "?"
            + urlencode(
                {
                    "action": "wbsearchentities",
                    "search": query,
                    "language": self.language,
                    "type": "item",
                    "limit": min(limit, 50),
                    "continue": offset,
                    "format": "json",
                }
            )
        )
        items = []
        for entry in sequence(data.get("search", [])):
            entry = mapping(entry)
            ref = self._ref(entry.get("id"))
            display = mapping(entry.get("display", {}))
            fields = tuple(
                MetadataClaim(
                    field,
                    string(entry[key]),
                    language=mapping(display.get(key, {})).get("language"),
                )
                for key, field in (("label", "label"), ("description", "description"))
                if entry.get(key)
            )
            items.append(
                SourceRecord(
                    ref, fields, (ExternalIdentifier("wikidata", ref.external_id),)
                )
            )
        return tuple(items), natural(
            data["search-continue"]
        ) if "search-continue" in data else None

    def lookup_page(
        self, identifier: ExternalIdentifier, offset: int, limit: int
    ) -> tuple[tuple[SourceRecord, ...], int | None]:
        if identifier.namespace == "wikidata":
            return (
                (self.load("entity", identifier.value)[0],) if not offset else ()
            ), None
        properties = IDENTIFIERS.get(identifier.namespace)
        if properties is None:
            return super().lookup_page(identifier, offset, limit)
        # Property names come from a fixed whitelist; values use JSON string
        # escaping, which is also valid for these SPARQL string literals.
        value = identifier.value
        if identifier.namespace == "doi":
            value = value.upper()
        literal = json.dumps(value, ensure_ascii=True)
        predicate = "|".join("wdt:" + prop for prop in properties)
        query = f"SELECT DISTINCT ?item WHERE {{ ?item {predicate} {literal} }} ORDER BY ?item LIMIT {min(limit, 100) + 1} OFFSET {offset}"
        result = self.client.json(
            self.sparql + "?" + urlencode({"query": query, "format": "json"})
        )
        rows = sequence(mapping(result.get("results", {})).get("bindings", []))
        items = []
        for row in rows[: min(limit, 100)]:
            url = string(mapping(mapping(row)["item"])["value"])
            if not url.startswith(
                "http://www.wikidata.org/entity/"
            ) and not url.startswith("https://www.wikidata.org/entity/"):
                raise ProviderRecordNotFound("Unexpected Wikidata entity URI.")
            ref = self._ref(url.rsplit("/", 1)[-1])
            items.append(
                SourceRecord(
                    ref, identifiers=(ExternalIdentifier("wikidata", ref.external_id),)
                )
            )
        return tuple(items), offset + len(items) if len(rows) > len(items) else None
