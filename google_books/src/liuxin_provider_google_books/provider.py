"""Public Google Books volumes and direct public assets, with an API key."""

import re
from collections.abc import Mapping
from typing import Any
from urllib.parse import quote, urlencode, urlsplit

from LiuXin_alpha.providers.api import (
    ExternalAssetDescriptor,
    ExternalIdentifier,
    MetadataClaim,
    ProviderRecordNotFound,
    ProviderRecordRef,
    ProviderUnavailable,
    SourceRecord,
)
from LiuXin_alpha.providers.http import HttpClient, origin
from LiuXin_alpha.providers.json_values import (
    date_claim,
    mapping,
    natural,
    sequence,
    string,
)
from LiuXin_alpha.providers.remote import RemoteProvider, asset, claims


class Provider(RemoteProvider):
    def __init__(self, provider_id: str, options: Mapping[str, object]) -> None:
        self.base = str(
            options.get("base_url", "https://www.googleapis.com/books/v1")
        ).rstrip("/")
        self.key = options.get("api_key")
        if not isinstance(self.key, str) or not self.key:
            raise ProviderUnavailable("Google Books requires a configured API key.")
        origins = options.get(
            "asset_origins",
            ["https://books.google.com", "https://books.googleusercontent.com"],
        )
        if not isinstance(origins, (list, tuple)) or not all(
            isinstance(x, str) for x in origins
        ):
            raise ValueError("asset_origins must be a sequence of origins.")
        self.asset_origins = frozenset(origin(x) for x in origins)
        super().__init__(provider_id, "google-books", HttpClient((self.base, *origins)))

    def _url(self, path: str, **params: object) -> str:
        return self.base + path + "?" + urlencode({**params, "key": self.key})

    def _parse(
        self, data: dict[str, Any]
    ) -> tuple[SourceRecord, tuple[ExternalAssetDescriptor, ...]]:
        identity = string(data.get("id"))
        if not re.fullmatch(r"[A-Za-z0-9_-]+", identity):
            raise ProviderRecordNotFound("Invalid Google volume identity.")
        ref = ProviderRecordRef(self.description.provider_id, "volume", identity)
        info = mapping(data.get("volumeInfo", {}))
        fields: list[MetadataClaim] = []
        for field, name in (
            ("title", "title"),
            ("subtitle", "subtitle"),
            ("author", "authors"),
            ("publisher", "publisher"),
            ("description", "description"),
            ("language", "language"),
            ("subject", "categories"),
            ("page-count", "pageCount"),
        ):
            fields.extend(claims(field, info.get(name)))
        if info.get("publishedDate"):
            fields.append(date_claim("publication-date", string(info["publishedDate"])))
        ids = [ExternalIdentifier("google-books", identity)]
        for item in sequence(info.get("industryIdentifiers", [])):
            item = mapping(item)
            if item.get("type") in ("ISBN_10", "ISBN_13", "ISSN"):
                ids.append(
                    ExternalIdentifier(
                        "issn" if item["type"] == "ISSN" else "isbn",
                        string(item["identifier"]),
                    )
                )
        record = SourceRecord(
            ref,
            tuple(fields),
            tuple(ids),
            revision=data.get("etag"),
            source_uri=f"https://books.google.com/books?id={quote(identity)}",
        )
        assets = []

        def add(key: str, url: object, role: str, mime: str | None = None) -> None:
            # Only explicitly configured HTTPS asset origins; no credentials in asset URLs.
            if isinstance(url, str):
                if url.startswith("http://books.google.com/"):
                    url = "https://" + url[len("http://") :]
                if (
                    origin(url) in self.asset_origins
                    and "key=" not in urlsplit(url).query
                ):
                    assets.append(asset(ref, key, url, media_type=mime, role=role))

        images = mapping(info.get("imageLinks", {}))
        for key, url in images.items():
            add("cover:" + key, url, "cover")
        access = mapping(data.get("accessInfo", {}))
        if access.get("publicDomain") is True:
            for fmt, mime in (
                ("epub", "application/epub+zip"),
                ("pdf", "application/pdf"),
            ):
                available = mapping(access.get(fmt, {}))
                if available.get("isAvailable") is True:
                    add(fmt, available.get("downloadLink"), "publication", mime)
        return record, tuple(assets)

    def load(
        self, kind: str, external_id: str
    ) -> tuple[SourceRecord, tuple[ExternalAssetDescriptor, ...]]:
        if kind != "volume" or not re.fullmatch(r"[A-Za-z0-9_-]+", external_id):
            raise ProviderRecordNotFound("Invalid Google volume identity.")
        result = self._parse(self.client.json(self._url("/volumes/" + external_id)))
        if result[0].ref.external_id != external_id:
            raise ProviderRecordNotFound("Source returned another volume.")
        return result

    def search_page(
        self, query: str, offset: int, limit: int
    ) -> tuple[tuple[SourceRecord, ...], int | None]:
        count = min(limit, 40)
        data = self.client.json(
            self._url("/volumes", q=query, startIndex=offset, maxResults=count)
        )
        items = tuple(
            self._parse(mapping(x))[0] for x in sequence(data.get("items", []))
        )
        total = natural(data.get("totalItems", 0))
        return items, offset + len(items) if items and offset + len(
            items
        ) < total else None

    def lookup_page(
        self, identifier: ExternalIdentifier, offset: int, limit: int
    ) -> tuple[tuple[SourceRecord, ...], int | None]:
        if identifier.namespace == "google-books":
            return (
                (self.load("volume", identifier.value)[0],) if not offset else ()
            ), None
        if identifier.namespace in ("isbn", "issn"):
            value = identifier.value.replace("-", "").replace(" ", "")
            if not re.fullmatch(r"[0-9Xx]+", value):
                return (), None
            return self.search_page(identifier.namespace + ":" + value, offset, limit)
        return super().lookup_page(identifier, offset, limit)
