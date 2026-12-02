"""Open Library work, edition and author assertions; no lending integration."""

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
    string,
)
from LiuXin_alpha.providers.remote import RemoteProvider, asset, claims


class Provider(RemoteProvider):
    def __init__(self, provider_id: str, options: Mapping[str, object]) -> None:
        self.base = str(options.get("base_url", "https://openlibrary.org")).rstrip("/")
        self.covers = str(
            options.get("covers_url", "https://covers.openlibrary.org")
        ).rstrip("/")
        super().__init__(
            provider_id, "openlibrary", HttpClient((self.base, self.covers))
        )

    def _ref(self, key: Any) -> ProviderRecordRef:
        match = re.fullmatch(r"/(works|books|authors)/(OL[0-9]+[WMA])", string(key))
        if (
            match is None
            or match[2][-1] != {"works": "W", "books": "M", "authors": "A"}[match[1]]
        ):
            raise ProviderRecordNotFound("Invalid Open Library identity.")
        return ProviderRecordRef(
            self.description.provider_id,
            {"works": "work", "books": "edition", "authors": "author"}[match[1]],
            match[2],
        )

    def _record(self, data: dict[str, Any]) -> SourceRecord:
        ref = self._ref(data.get("key"))
        fields: list[MetadataClaim] = []
        for field, source in (
            ("title", "title"),
            ("name", "name"),
            ("publisher", "publishers"),
            ("subject", "subjects"),
            ("page-count", "number_of_pages"),
        ):
            fields.extend(claims(field, data.get(source)))
        description = data.get("description")
        fields.extend(
            claims(
                "description",
                description.get("value")
                if isinstance(description, dict)
                else description,
            )
        )
        published = data.get("publish_date", data.get("first_publish_date"))
        if published:
            fields.append(date_claim("publication-date", string(published)))
        ids = [ExternalIdentifier("openlibrary", ref.external_id)]
        for field in ("isbn_10", "isbn_13"):
            ids.extend(
                ExternalIdentifier("isbn", string(x))
                for x in sequence(data.get(field, []))
            )
        relations = []
        for x in sequence(data.get("works", [])):
            # Work records can contain prose in this legacy field. Only edition
            # work references establish an edition-of relation.
            key = mapping(x).get("key") if isinstance(x, dict) else None
            if (
                ref.kind == "edition"
                and isinstance(key, str)
                and re.fullmatch(r"/works/OL[0-9]+W", key)
            ):
                relations.append(RecordRelation("edition-of", self._ref(key)))
            else:
                fields.append(
                    MetadataClaim(
                        "openlibrary.works",
                        x if isinstance(x, str) else json.dumps(x, sort_keys=True),
                    )
                )
        for x in sequence(data.get("authors", [])):
            item = mapping(x)
            relations.append(
                RecordRelation(
                    "author", self._ref(mapping(item.get("author", item))["key"])
                )
            )
        return SourceRecord(
            ref,
            tuple(fields),
            tuple(ids),
            tuple(relations),
            revision(data),
            self.base + string(data["key"]),
        )

    def load(
        self, kind: str, external_id: str
    ) -> tuple[SourceRecord, tuple[ExternalAssetDescriptor, ...]]:
        path = {"work": "works", "edition": "books", "author": "authors"}.get(kind)
        if path is None:
            raise ProviderRecordNotFound("Unsupported Open Library entity kind.")
        expected = self._ref(f"/{path}/{external_id}")
        data = self.client.json(f"{self.base}/{path}/{external_id}.json")
        record = self._record(data)
        if record.ref != expected:
            raise ProviderRecordNotFound("Source returned another Open Library entity.")
        images = []
        for cover in sequence(data.get("covers", [])):
            if type(cover) is int and cover > 0:
                images.append(
                    asset(
                        record.ref,
                        f"cover:{cover}",
                        f"{self.covers}/b/id/{cover}-L.jpg?default=false",
                        media_type="image/jpeg",
                        role="cover",
                        filename=f"{cover}.jpg",
                    )
                )
        return record, tuple(images)

    def search_page(
        self, query: str, offset: int, limit: int
    ) -> tuple[tuple[SourceRecord, ...], int | None]:
        count = min(limit, 100)
        params = urlencode(
            {
                "q": query,
                "offset": offset,
                "limit": count,
                "fields": "key,title,author_name,first_publish_year",
            }
        )
        data = self.client.json(self.base + "/search.json?" + params)
        items = []
        for item in sequence(data.get("docs", [])):
            row = mapping(item)
            # Search returns work summaries; every identity resolves through load.
            ref = self._ref(row.get("key"))
            fields = claims("title", row.get("title")) + claims(
                "author", row.get("author_name")
            )
            items.append(
                SourceRecord(
                    ref,
                    fields,
                    (ExternalIdentifier("openlibrary", ref.external_id),),
                    source_uri=self.base + row["key"],
                )
            )
        total = natural(data.get("numFound", data.get("num_found", 0)))
        return tuple(items), offset + len(items) if items and offset + len(
            items
        ) < total else None

    def lookup_page(
        self, identifier: ExternalIdentifier, offset: int, limit: int
    ) -> tuple[tuple[SourceRecord, ...], int | None]:
        if offset:
            return (), None
        if identifier.namespace == "openlibrary":
            suffix = identifier.value[-1:]
            kind = {"W": "work", "M": "edition", "A": "author"}.get(suffix, "invalid")
            return (self.load(kind, identifier.value)[0],), None
        if identifier.namespace == "isbn":
            value = identifier.value.replace("-", "").replace(" ", "")
            if not re.fullmatch(r"[0-9]{9}[0-9Xx]|[0-9]{13}", value):
                return (), None
            data = self.client.json(f"{self.base}/isbn/{value}.json")
            return (self._record(data),), None
        return super().lookup_page(identifier, offset, limit)
