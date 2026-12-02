"""Internet Archive text items and their explicitly public original/derived files."""

import re
from collections.abc import Mapping
from dataclasses import replace
from urllib.parse import quote, urlencode

from LiuXin_alpha.providers.api import (
    ExternalAssetDescriptor,
    ExternalDigest,
    ExternalIdentifier,
    MetadataClaim,
    ProviderRecordNotFound,
    ProviderRecordRef,
    SourceRecord,
)
from LiuXin_alpha.providers.http import HttpClient, origin
from LiuXin_alpha.providers.json_values import (
    mapping,
    natural,
    revision,
    sequence,
    string,
)
from LiuXin_alpha.providers.remote import RemoteProvider, asset, claims


class Provider(RemoteProvider):
    def __init__(self, provider_id: str, options: Mapping[str, object]) -> None:
        self.base = str(options.get("base_url", "https://archive.org")).rstrip("/")
        super().__init__(provider_id, "internet-archive", HttpClient((self.base,)))

    def load(
        self, kind: str, external_id: str
    ) -> tuple[SourceRecord, tuple[ExternalAssetDescriptor, ...]]:
        if kind != "item" or not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9_.-]*", external_id
        ):
            raise ProviderRecordNotFound("Invalid Internet Archive item identity.")
        data = self.client.json(self.base + "/metadata/" + external_id)
        info = mapping(data.get("metadata", {}))
        if info.get("identifier") != external_id:
            raise ProviderRecordNotFound("Internet Archive item is unavailable.")
        ref = ProviderRecordRef(self.description.provider_id, "item", external_id)
        fields: list[MetadataClaim] = []
        for field, key in (
            ("title", "title"),
            ("author", "creator"),
            ("publisher", "publisher"),
            ("subject", "subject"),
            ("language", "language"),
            ("description", "description"),
            ("date", "date"),
            ("rights", "rights"),
            ("license", "licenseurl"),
        ):
            fields.extend(claims(field, info.get(key)))
        record = SourceRecord(
            ref,
            tuple(fields),
            (ExternalIdentifier("internet-archive", external_id),),
            revision=revision(data),
            source_uri=self.base + "/details/" + external_id,
        )
        assets = []
        restricted = (
            info.get("access-restricted-item") in (True, "true", "1")
            or data.get("is_dark") is True
            or data.get("is_restricted") is True
        )
        download_base = self.base + "/download/" + external_id
        # IA's metadata identifies its serving shard. Only the official shard
        # namespace is accepted; arbitrary source-supplied hosts are never used.
        shard = data.get("d1")
        directory = data.get("dir")
        if (
            origin(self.base) == "https://archive.org"
            and isinstance(shard, str)
            and re.fullmatch(r"ia[0-9]+\.(?:us|eu)\.archive\.org", shard)
            and isinstance(directory, str)
            and re.fullmatch(r"/[0-9]+/items/" + re.escape(external_id), directory)
        ):
            download_base = "https://" + shard + directory
            self.client.origins = self.client.origins | frozenset(
                (origin(download_base),)
            )
        if not restricted:
            for item in sequence(data.get("files", [])):
                item = mapping(item)
                name = string(item.get("name"))
                if item.get("private") in (True, "true", "1") or item.get(
                    "source"
                ) not in ("original", "derivative"):
                    continue
                if (
                    name.startswith("/")
                    or "\\" in name
                    or any(p in ("", ".", "..") for p in name.split("/"))
                ):
                    continue
                digests = tuple(
                    ExternalDigest(key, string(item[key]))
                    for key in ("md5", "sha1", "sha256", "crc32")
                    if item.get(key)
                )
                role = (
                    "cover"
                    if item.get("format") in ("JPEG", "JPEG Thumb", "PNG")
                    else "publication"
                )
                descriptor = asset(
                    ref,
                    name,
                    download_base + "/" + quote(name, safe="/"),
                    role=role,
                    size=natural(item["size"])
                    if item.get("size") is not None
                    else None,
                    filename=name.rsplit("/", 1)[-1],
                    revision=revision(item),
                )
                assets.append(
                    replace(descriptor, digests=digests, roles=(role, item["source"]))
                )
        return record, tuple(assets)

    def search_page(
        self, query: str, offset: int, limit: int
    ) -> tuple[tuple[SourceRecord, ...], int | None]:
        # Keep transport pages fixed so callers can change their public page
        # size without changing the meaning of an offset continuation.
        block, within = divmod(offset, 100)
        params = urlencode(
            {
                "q": f"mediatype:texts AND ({query})",
                "output": "json",
                "rows": 100,
                "page": block + 1,
                "sort[]": "identifier asc",
                "fl[]": "identifier,title,creator",
            }
        )
        result = mapping(
            self.client.json(self.base + "/advancedsearch.php?" + params).get(
                "response", {}
            )
        )
        items = []
        for row in sequence(result.get("docs", []))[within : within + min(limit, 100)]:
            row = mapping(row)
            identity = string(row.get("identifier"))
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", identity):
                raise ProviderRecordNotFound(
                    "Invalid Internet Archive search identity."
                )
            ref = ProviderRecordRef(self.description.provider_id, "item", identity)
            items.append(
                SourceRecord(
                    ref,
                    claims("title", row.get("title"))
                    + claims("author", row.get("creator")),
                    (ExternalIdentifier("internet-archive", identity),),
                )
            )
        total = natural(result.get("numFound", 0))
        return tuple(items), offset + len(items) if items and offset + len(
            items
        ) < total else None

    def lookup_page(
        self, identifier: ExternalIdentifier, offset: int, limit: int
    ) -> tuple[tuple[SourceRecord, ...], int | None]:
        if identifier.namespace == "internet-archive":
            return (
                (self.load("item", identifier.value)[0],) if not offset else ()
            ), None
        if identifier.namespace == "isbn":
            value = identifier.value.replace("-", "").replace(" ", "")
            if not re.fullmatch(r"[0-9Xx]+", value):
                return (), None
            return self.search_page('isbn:"' + value + '"', offset, limit)
        return super().lookup_page(identifier, offset, limit)
