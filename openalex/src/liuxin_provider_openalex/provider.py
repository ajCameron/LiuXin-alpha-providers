"""OpenAlex works by OpenAlex ID, DOI, PubMed or MAG identifier, and search.

One record kind, ``work``, is the OpenAlex work ID (``W`` and digits). OpenAlex
data is CC0. Single-record lookups are free; list and search requests draw on
the daily allowance of the configured API key, or on the small keyless
allowance when no key is set. Abstracts arrive as an inverted index and are
rebuilt into ``description`` claims; they remain their publishers' or
authors' text.
"""

import json
import re
from collections.abc import Mapping
from typing import Any
from urllib.parse import quote, urlencode

from LiuXin_alpha.providers.api import (
    ExternalAssetDescriptor,
    ExternalIdentifier,
    MetadataClaim,
    PartialDate,
    ProviderAssetNotFound,
    ProviderRecordNotFound,
    ProviderRecordRef,
    ProviderUnsupported,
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
from LiuXin_alpha.providers.remote import RemoteProvider, claims

IDENTITY = re.compile(r"W[1-9][0-9]{0,11}")
ENTITY = "https://openalex.org/"
DOI = re.compile(r"10\.[0-9]{4,9}/[\x21-\x7e]{1,300}")
DOI_PREFIX = re.compile(r"(?i)^(?:https?://(?:dx\.)?doi\.org/|doi:)")
# Singleton lookups by external identifier: namespace -> (OpenAlex prefix, value).
LOOKUPS = {
    "pmid": ("pmid", re.compile(r"[1-9][0-9]{0,9}")),
    "pmcid": ("pmcid", re.compile(r"PMC[1-9][0-9]{0,9}")),
    "mag": ("mag", re.compile(r"[1-9][0-9]{0,14}")),
}
# Basic paging reaches at most 10,000 results per query.
WINDOW = 10000
PAGE = 100
# The largest abstract position accepted when rebuilding an inverted index.
MAX_WORDS = 20000


def normalize_doi(value: Any) -> str | None:
    """Return a lower-cased bare DOI, or None when the value is not one."""
    if not isinstance(value, str):
        return None
    doi = DOI_PREFIX.sub("", value.strip()).lower()
    return doi if DOI.fullmatch(doi) else None


def _short(value: Any) -> str | None:
    """Return the OpenAlex key from an entity URI such as .../W123 or .../A45."""
    if isinstance(value, str) and value.startswith(ENTITY):
        key = value[len(ENTITY) :]
        if re.fullmatch(r"[A-Z][1-9][0-9]{0,11}", key):
            return key
    return None


def _abstract(index: Any) -> str | None:
    """Rebuild abstract text from OpenAlex's word -> positions index."""
    if not isinstance(index, dict) or not index:
        return None
    words: dict[int, str] = {}
    for word, positions in index.items():
        if not isinstance(word, str) or not isinstance(positions, list):
            return None
        for position in positions:
            if type(position) is not int or not 0 <= position < MAX_WORDS:
                return None
            words[position] = word
    text = " ".join(words[i] for i in sorted(words))
    return text.strip() or None


def _digits(value: Any) -> str | None:
    """Trailing digits of a URL or bare value, as for PubMed and MAG IDs."""
    if type(value) is int and value > 0:
        return str(value)
    if isinstance(value, str):
        match = re.search(r"([1-9][0-9]{0,14})/?$", value.strip())
        return match[1] if match else None
    return None


class Provider(RemoteProvider):
    def __init__(self, provider_id: str, options: Mapping[str, object]) -> None:
        self.base = str(options.get("base_url", "https://api.openalex.org")).rstrip("/")
        key = options.get("api_key")
        if key is not None and not (isinstance(key, str) and key):
            raise ValueError("api_key must be a non-empty string when configured.")
        self.key = key
        super().__init__(provider_id, "openalex", HttpClient((self.base,)), files=False)

    def _url(self, path: str, **params: object) -> str:
        if self.key:
            params["api_key"] = self.key
        return self.base + path + ("?" + urlencode(params) if params else "")

    def _ref(self, identity: str) -> ProviderRecordRef:
        if not IDENTITY.fullmatch(identity):
            raise ProviderRecordNotFound("Invalid OpenAlex work identity.")
        return ProviderRecordRef(self.description.provider_id, "work", identity)

    def _record(self, data: dict[str, Any]) -> SourceRecord:
        identity = _short(data.get("id"))
        ref = self._ref(identity or "")
        fields: list[MetadataClaim] = []
        fields.extend(claims("title", data.get("display_name") or data.get("title")))
        date = data.get("publication_date")
        if isinstance(date, str) and date:
            fields.append(date_claim("publication-date", date))
        elif type(data.get("publication_year")) is int:
            try:
                year = PartialDate(data["publication_year"])
                fields.append(MetadataClaim("publication-date", year))
            except ValueError:
                pass
        fields.extend(claims("language", data.get("language")))
        fields.extend(claims("type", data.get("type")))
        for authorship in data.get("authorships") or ():
            if not isinstance(authorship, dict):
                continue
            author = authorship.get("author")
            author = author if isinstance(author, dict) else {}
            name = author.get("display_name") or authorship.get("raw_author_name")
            if not isinstance(name, str) or not name.strip():
                continue
            fields.append(MetadataClaim("author", name.strip()))
            kept: dict[str, str] = {"name": name.strip()}
            if (key := _short(author.get("id"))) is not None:
                kept["openalex"] = key
            orcid = author.get("orcid")
            if isinstance(orcid, str) and orcid.strip():
                kept["orcid"] = orcid.strip()
            for source, target in (
                ("author_position", "position"),
                ("raw_author_name", "raw_name"),
            ):
                value = authorship.get(source)
                if isinstance(value, str) and value.strip():
                    kept[target] = value.strip()
            fields.append(
                MetadataClaim("openalex.authorship", json.dumps(kept, sort_keys=True))
            )
        location = data.get("primary_location")
        source = location.get("source") if isinstance(location, dict) else None
        if isinstance(source, dict):
            fields.extend(claims("container-title", source.get("display_name")))
            fields.extend(claims("publisher", source.get("host_organization_name")))
        biblio = data.get("biblio")
        if isinstance(biblio, dict):
            fields.extend(claims("volume", biblio.get("volume")))
            fields.extend(claims("issue", biblio.get("issue")))
            first, last = biblio.get("first_page"), biblio.get("last_page")
            if isinstance(first, str) and first:
                pages = f"{first}-{last}" if isinstance(last, str) and last else first
                fields.append(MetadataClaim("pages", pages))
        abstract = _abstract(data.get("abstract_inverted_index"))
        if abstract is not None:
            fields.append(MetadataClaim("description", abstract))
        for keyword in data.get("keywords") or ():
            if isinstance(keyword, dict):
                fields.extend(claims("subject", keyword.get("display_name")))
        access = data.get("open_access")
        if isinstance(access, dict):
            fields.extend(claims("openalex.oa-status", access.get("oa_status")))
            fields.extend(claims("openalex.oa-url", access.get("oa_url")))
        ids = [ExternalIdentifier("openalex", ref.external_id)]
        known = data.get("ids") if isinstance(data.get("ids"), dict) else {}
        doi = normalize_doi(known.get("doi") or data.get("doi"))
        if doi is not None:
            ids.append(ExternalIdentifier("doi", doi))
        for namespace in ("pmid", "mag"):
            if (number := _digits(known.get(namespace))) is not None:
                ids.append(ExternalIdentifier(namespace, number))
        if (number := _digits(known.get("pmcid"))) is not None:
            ids.append(ExternalIdentifier("pmcid", "PMC" + number))
        updated = data.get("updated_date")
        return SourceRecord(
            ref,
            tuple(dict.fromkeys(fields)),
            tuple(dict.fromkeys(ids)),
            (),
            updated if isinstance(updated, str) and updated else revision(data),
            ENTITY + ref.external_id,
        )

    def _single(self, path: str) -> SourceRecord | None:
        try:
            return self._record(mapping(self.client.json(self._url(path))))
        except ProviderAssetNotFound:
            return None

    def load(
        self, kind: str, external_id: str
    ) -> tuple[SourceRecord, tuple[ExternalAssetDescriptor, ...]]:
        expected = self._ref(external_id)
        if kind != "work":
            raise ProviderRecordNotFound("Invalid OpenAlex record kind.")
        record = self._single("/works/" + external_id)
        if record is None:
            raise ProviderRecordNotFound("OpenAlex work is unavailable.")
        if record.ref != expected:
            # A merged work redirects to the work that replaced it.
            record = SourceRecord(
                expected,
                identifiers=(ExternalIdentifier("openalex", external_id),),
                relations=(RecordRelation("replaced-by", record.ref),),
                source_uri=ENTITY + external_id,
            )
        return record, ()

    def search_page(
        self, query: str, offset: int, limit: int
    ) -> tuple[tuple[SourceRecord, ...], int | None]:
        size = min(limit, PAGE)
        if offset >= WINDOW:
            return (), None
        data = self.client.json(
            self._url("/works", search=query, per_page=size, page=offset // size + 1)
        )
        results = sequence(data.get("results", []))[offset % size :]
        items = tuple(self._record(mapping(item)) for item in results)
        count = natural(mapping(data.get("meta", {})).get("count", 0))
        after = offset + len(items)
        return items, after if items and after < min(count, WINDOW) else None

    def lookup_page(
        self, identifier: ExternalIdentifier, offset: int, limit: int
    ) -> tuple[tuple[SourceRecord, ...], int | None]:
        value = identifier.value.strip()
        if identifier.namespace == "openalex":
            key = _short(value) or value.upper()
            if not IDENTITY.fullmatch(key) or offset:
                return (), None
            try:
                return (self.load("work", key)[0],), None
            except ProviderRecordNotFound:
                return (), None
        if identifier.namespace == "doi":
            doi = normalize_doi(value)
            path = None if doi is None else "/works/doi:" + quote(doi, safe="/")
        elif identifier.namespace in LOOKUPS:
            prefix, pattern = LOOKUPS[identifier.namespace]
            value = value.upper() if identifier.namespace == "pmcid" else value
            path = f"/works/{prefix}:{value}" if pattern.fullmatch(value) else None
        else:
            raise ProviderUnsupported("Identifier namespace is not supported.")
        record = None if path is None or offset else self._single(path)
        return ((record,) if record is not None else ()), None
