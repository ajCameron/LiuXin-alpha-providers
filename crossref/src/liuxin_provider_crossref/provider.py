"""Crossref works by DOI, ISBN or ISSN, and bibliographic search.

One record kind, ``work``, is identified by its lower-cased DOI. Basic
bibliographic metadata is factual and free to reuse; abstracts stay under their
publisher's or authors' copyright and are kept as ``description`` claims only.
An optional contact address joins Crossref's polite pool; none is defaulted,
and without one requests use the public pool.
"""

import html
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
from LiuXin_alpha.providers.json_values import mapping, natural, revision, sequence
from LiuXin_alpha.providers.remote import RemoteProvider, claims

DOI = re.compile(r"10\.[0-9]{4,9}/[\x21-\x7e]{1,300}")
DOI_PREFIX = re.compile(r"(?i)^(?:https?://(?:dx\.)?doi\.org/|doi:)")
ISBN = re.compile(r"[0-9]{9}[0-9X]|97[89][0-9]{10}")
ISSN = re.compile(r"[0-9]{4}-?[0-9]{3}[0-9X]")
MAILTO = re.compile(r"[^@\s]{1,64}@[^@\s]{1,188}\.[^@\s]{1,63}")
# Crossref answers at most 10,000 rows+offset for a /works query.
WINDOW = 10000
PAGE = 100
# Value fields: claim field -> Crossref key (strings or lists of strings).
VALUES = (
    ("title", "title"),
    ("subtitle", "subtitle"),
    ("original-title", "original-title"),
    ("container-title", "container-title"),
    ("publisher", "publisher"),
    ("type", "type"),
    ("language", "language"),
    ("edition", "edition-number"),
    ("volume", "volume"),
    ("issue", "issue"),
    ("pages", "page"),
    ("subject", "subject"),
)
# Contributor list -> name claim field.
ROLES = (
    ("author", "author"),
    ("editor", "editor"),
    ("translator", "translator"),
    ("chair", "contributor"),
)
CONTRIBUTOR_KEYS = ("given", "family", "name", "suffix", "sequence")
# Crossref fields that change without any deposit; excluded from revisions.
VOLATILE = ("indexed", "is-referenced-by-count", "score")
TAGS = re.compile(r"<[^>]{0,500}>")


def normalize_doi(value: Any) -> str | None:
    """Return a lower-cased bare DOI, or None when the value is not one."""
    if not isinstance(value, str):
        return None
    doi = DOI_PREFIX.sub("", value.strip()).lower()
    return doi if DOI.fullmatch(doi) else None


def _date(value: Any) -> PartialDate | None:
    """Read a Crossref ``date-parts`` date, keeping only known precision."""
    if not isinstance(value, dict):
        return None
    parts = value.get("date-parts")
    if not isinstance(parts, list) or not parts or not isinstance(parts[0], list):
        return None
    numbers = []
    for part in parts[0][:3]:
        if type(part) is not int:
            break
        numbers.append(part)
    try:
        return PartialDate(*numbers) if numbers else None
    except ValueError:
        return None


def _abstract(value: Any) -> str | None:
    """Plain text from a JATS abstract fragment."""
    if not isinstance(value, str):
        return None
    text = html.unescape(TAGS.sub(" ", value))
    text = " ".join(text.split())
    return text or None


class Provider(RemoteProvider):
    def __init__(self, provider_id: str, options: Mapping[str, object]) -> None:
        self.base = str(options.get("base_url", "https://api.crossref.org")).rstrip("/")
        mailto = options.get("mailto")
        if mailto is not None and not (
            isinstance(mailto, str) and MAILTO.fullmatch(mailto)
        ):
            raise ValueError("mailto must be a single contact email address.")
        self.mailto = mailto
        super().__init__(provider_id, "crossref", HttpClient((self.base,)), files=False)

    def _url(self, path: str, **params: object) -> str:
        if self.mailto:
            params["mailto"] = self.mailto
        return self.base + path + ("?" + urlencode(params) if params else "")

    def _ref(self, doi: str) -> ProviderRecordRef:
        return ProviderRecordRef(self.description.provider_id, "work", doi)

    def _record(self, data: dict[str, Any]) -> SourceRecord:
        doi = normalize_doi(data.get("DOI"))
        if doi is None:
            raise ProviderRecordNotFound("Crossref returned an invalid DOI.")
        fields: list[MetadataClaim] = []
        for field, key in VALUES:
            fields.extend(claims(field, data.get(key)))
        issued = _date(data.get("issued")) or _date(data.get("published"))
        if issued is not None:
            fields.append(MetadataClaim("publication-date", issued))
        for key, field in ROLES:
            for person in data.get(key) or ():
                if not isinstance(person, dict):
                    continue
                kept = {
                    k: person[k]
                    for k in CONTRIBUTOR_KEYS
                    if isinstance(person.get(k), str) and person[k].strip()
                }
                name = kept.get("name") or " ".join(
                    kept[k] for k in ("given", "family") if k in kept
                )
                if not name:
                    continue
                fields.append(MetadataClaim(field, name))
                orcid = person.get("ORCID")
                if isinstance(orcid, str) and orcid.strip():
                    kept["orcid"] = orcid.strip()
                kept["role"] = key
                fields.append(
                    MetadataClaim(
                        "crossref.contributor", json.dumps(kept, sort_keys=True)
                    )
                )
        abstract = _abstract(data.get("abstract"))
        if abstract is not None:
            fields.append(MetadataClaim("description", abstract))
        for item in data.get("license") or ():
            if isinstance(item, dict):
                fields.extend(claims("license", item.get("URL")))
        ids = [ExternalIdentifier("doi", doi)]
        for value in data.get("ISBN") or ():
            number = value.replace("-", "").upper() if isinstance(value, str) else ""
            if ISBN.fullmatch(number):
                ids.append(ExternalIdentifier("isbn", number))
        for value in data.get("ISSN") or ():
            if isinstance(value, str) and ISSN.fullmatch(value.strip()):
                ids.append(ExternalIdentifier("issn", value.strip().upper()))
        relations: list[RecordRelation] = []
        related = data.get("relation")
        if isinstance(related, dict):
            for predicate, targets in related.items():
                if not re.fullmatch(r"[a-z][a-z-]{0,63}", str(predicate)):
                    continue
                for target in targets if isinstance(targets, list) else ():
                    if isinstance(target, dict) and target.get("id-type") == "doi":
                        other = normalize_doi(target.get("id"))
                        if other is not None and other != doi:
                            relations.append(
                                RecordRelation(predicate, self._ref(other))
                            )
        for key, predicate in (("update-to", "updates"), ("updated-by", "updated-by")):
            for target in data.get(key) or ():
                other = (
                    normalize_doi(target.get("DOI"))
                    if isinstance(target, dict)
                    else None
                )
                if other is not None and other != doi:
                    relations.append(RecordRelation(predicate, self._ref(other)))
        stable = {k: v for k, v in data.items() if k not in VOLATILE}
        return SourceRecord(
            self._ref(doi),
            tuple(dict.fromkeys(fields)),
            tuple(dict.fromkeys(ids)),
            tuple(dict.fromkeys(relations)),
            revision(stable),
            "https://doi.org/" + doi,
        )

    def _work(self, doi: str) -> SourceRecord | None:
        try:
            data = self.client.json(self._url("/works/" + quote(doi, safe="/")))
        except ProviderAssetNotFound:
            return None
        return self._record(mapping(data.get("message")))

    def _works(
        self, offset: int, limit: int, **params: object
    ) -> tuple[tuple[SourceRecord, ...], int | None]:
        rows = min(limit, PAGE, WINDOW - offset)
        if rows <= 0:
            return (), None
        data = self.client.json(self._url("/works", **params, rows=rows, offset=offset))
        message = mapping(data.get("message"))
        items = tuple(
            self._record(mapping(item)) for item in sequence(message.get("items", []))
        )
        end = min(natural(message.get("total-results", 0)), WINDOW)
        after = offset + len(items)
        return items, after if items and after < end else None

    def load(
        self, kind: str, external_id: str
    ) -> tuple[SourceRecord, tuple[ExternalAssetDescriptor, ...]]:
        doi = normalize_doi(external_id)
        if kind != "work" or doi is None or doi != external_id:
            raise ProviderRecordNotFound("Invalid Crossref work identity.")
        record = self._work(doi)
        if record is None:
            raise ProviderRecordNotFound("Crossref work is unavailable.")
        if record.ref.external_id != doi:
            raise ProviderRecordNotFound("Crossref returned another work.")
        return record, ()

    def search_page(
        self, query: str, offset: int, limit: int
    ) -> tuple[tuple[SourceRecord, ...], int | None]:
        return self._works(offset, limit, **{"query.bibliographic": query})

    def lookup_page(
        self, identifier: ExternalIdentifier, offset: int, limit: int
    ) -> tuple[tuple[SourceRecord, ...], int | None]:
        value = identifier.value.strip()
        if identifier.namespace == "doi":
            doi = normalize_doi(value)
            record = None if doi is None or offset else self._work(doi)
            return ((record,) if record is not None else ()), None
        if identifier.namespace == "isbn":
            value = value.replace("-", "").replace(" ", "").upper()
            if not ISBN.fullmatch(value):
                return (), None
        elif identifier.namespace == "issn":
            value = value.upper()
            if not ISSN.fullmatch(value):
                return (), None
        else:
            raise ProviderUnsupported("Identifier namespace is not supported.")
        return self._works(offset, limit, filter=f"{identifier.namespace}:{value}")
