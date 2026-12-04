"""HathiTrust catalogue records by identifier, with each volume's rights.

The Bibliographic API answers identifier lookups only, so this source has no
search. One record kind, ``record``, is the nine-digit catalogue record number.
Each volume (``htid``) stays a JSON claim with its rights code and US rights
statement; volumes are read online at HathiTrust and are not offered as files.
"""

import json
import re
from collections.abc import Mapping
from dataclasses import replace
from typing import Any
from urllib.parse import quote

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
from LiuXin_alpha.providers.json_values import (
    date_claim,
    mapping,
    revision,
    sequence,
)
from LiuXin_alpha.providers.remote import RemoteProvider

IDENTITY = r"[0-9]{9}"
# Lookup namespace -> (API identifier type, accepted value).
LOOKUPS = {
    "hathitrust": ("recordnumber", re.compile(IDENTITY)),
    "isbn": ("isbn", re.compile(r"[0-9]{9}[0-9X]|97[89][0-9]{10}")),
    "issn": ("issn", re.compile(r"[0-9]{4}-?[0-9]{3}[0-9X]")),
    "oclc": ("oclc", re.compile(r"[1-9][0-9]{0,11}")),
    "lccn": ("lccn", re.compile(r"[a-z]{0,3}[0-9]{8,10}")),
}
ITEM_FIELDS = (
    "htid",
    "orig",
    "rightsCode",
    "usRightsString",
    "enumcron",
    "lastUpdate",
    "itemURL",
)


def _texts(value: Any) -> list[str]:
    """Non-blank strings from an optional list."""
    if value is None:
        return []
    return [v.strip() for v in sequence(value) if isinstance(v, str) and v.strip()]


class Provider(RemoteProvider):
    def __init__(self, provider_id: str, options: Mapping[str, object]) -> None:
        self.base = str(
            options.get("base_url", "https://catalog.hathitrust.org/api/volumes")
        ).rstrip("/")
        super().__init__(
            provider_id, "hathitrust", HttpClient((self.base,)), files=False
        )
        capabilities = replace(self._description.capabilities, search=False)
        self._description = replace(self._description, capabilities=capabilities)

    def _ref(self, identity: Any) -> ProviderRecordRef:
        if not isinstance(identity, str) or not re.fullmatch(IDENTITY, identity):
            raise ProviderRecordNotFound("Invalid HathiTrust record identity.")
        return ProviderRecordRef(self.description.provider_id, "record", identity)

    def _fetch(self, id_type: str, value: str) -> list[SourceRecord]:
        data = self.client.json(
            f"{self.base}/brief/{id_type}/{quote(value, safe='')}.json"
        )
        records = mapping(data.get("records", {}))
        items = [mapping(item) for item in sequence(data.get("items", []))]
        return [
            self._record(number, mapping(record), items)
            for number, record in records.items()
            if re.fullmatch(IDENTITY, number)
        ]

    def _record(
        self, number: str, data: dict[str, Any], items: list[dict[str, Any]]
    ) -> SourceRecord:
        volumes = [item for item in items if item.get("fromRecord") == number]
        fields = [MetadataClaim("title", text) for text in _texts(data.get("titles"))]
        fields += [
            date_claim("publication-date", text)
            for text in _texts(data.get("publishDates"))
        ]
        for volume in volumes:
            kept = {key: volume[key] for key in ITEM_FIELDS if key in volume}
            fields.append(
                MetadataClaim("hathitrust.item", json.dumps(kept, sort_keys=True))
            )
        for field, key in (
            ("rights", "usRightsString"),
            ("hathitrust.rights-code", "rightsCode"),
        ):
            values = [v.get(key) for v in volumes]
            fields += [
                MetadataClaim(field, value)
                for value in dict.fromkeys(values)
                if isinstance(value, str) and value
            ]
        ids = [ExternalIdentifier("hathitrust", number)]
        for namespace, key in (
            ("isbn", "isbns"),
            ("issn", "issns"),
            ("oclc", "oclcs"),
            ("lccn", "lccns"),
        ):
            ids += [ExternalIdentifier(namespace, v) for v in _texts(data.get(key))]
        url = data.get("recordURL")
        if not (
            isinstance(url, str)
            and url.startswith("https://catalog.hathitrust.org/Record/")
        ):
            url = f"https://catalog.hathitrust.org/Record/{number}"
        return SourceRecord(
            self._ref(number),
            tuple(fields),
            tuple(dict.fromkeys(ids)),
            (),
            revision({"record": data, "items": volumes}),
            url,
        )

    def load(
        self, kind: str, external_id: str
    ) -> tuple[SourceRecord, tuple[ExternalAssetDescriptor, ...]]:
        expected = self._ref(external_id)
        if kind != "record":
            raise ProviderRecordNotFound("Invalid HathiTrust record kind.")
        for record in self._fetch("recordnumber", external_id):
            if record.ref == expected:
                return record, ()
        raise ProviderRecordNotFound("HathiTrust record is unavailable.")

    def search_page(
        self, query: str, offset: int, limit: int
    ) -> tuple[tuple[SourceRecord, ...], int | None]:
        raise ProviderUnsupported("HathiTrust has no keyword search; use lookup.")

    def lookup_page(
        self, identifier: ExternalIdentifier, offset: int, limit: int
    ) -> tuple[tuple[SourceRecord, ...], int | None]:
        if identifier.namespace not in LOOKUPS:
            raise ProviderUnsupported("Identifier namespace is not supported.")
        id_type, pattern = LOOKUPS[identifier.namespace]
        value = identifier.value.strip().replace(" ", "")
        if identifier.namespace == "isbn":
            value = value.replace("-", "").upper()
        if not pattern.fullmatch(value):
            return (), None
        records = self._fetch(id_type, value)
        window = records[offset : offset + limit]
        after = offset + limit
        return tuple(window), after if after < len(records) else None
