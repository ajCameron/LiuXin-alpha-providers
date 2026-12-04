"""MARC 21 and UNIMARC records read as source claims; nothing is normalised away.

Records arrive as MARC 21 slim XML (DNB, Library of Congress) or marcxchange
UNIMARC (BnF). Elements are matched by local name, so either namespace works.
Values keep the catalogue's text; only ISBD punctuation that separates fields
(" /", " :", a closing full stop) is trimmed. Unrecognised fields are ignored.
"""

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass

from LiuXin_alpha.providers.api import (
    ExternalIdentifier,
    MetadataClaim,
    PartialDate,
)

from .sru import local

# MARC relator codes to claim fields; anything else is a plain contributor.
MARC21_ROLES = {
    "aut": "author",
    "trl": "translator",
    "edt": "editor",
    "ill": "illustrator",
}
# UNIMARC relator codes (field 7XX $4).
UNIMARC_ROLES = {
    "070": "author",
    "730": "translator",
    "340": "editor",
    "440": "illustrator",
}
_TRAILING = re.compile(r"\s*[/:;,=+]\s*$")
_YEAR = re.compile(r"(?<![0-9])([12][0-9]{3})(?![0-9])")
_PAGES = re.compile(r"(?<![0-9])([0-9]{1,5})\s*(?:p\b|pp\b|pages\b|S\.|Seiten\b)")


@dataclass(frozen=True, slots=True)
class Field:
    """One data field: tag, indicators and ordered subfields."""

    tag: str
    ind1: str
    ind2: str
    subfields: tuple[tuple[str, str], ...]

    def first(self, code: str) -> str | None:
        """Return the first non-blank subfield with ``code``."""
        return next((v for c, v in self.subfields if c == code and v.strip()), None)

    def every(self, code: str) -> list[str]:
        """Return every non-blank subfield with ``code``, in order."""
        return [v for c, v in self.subfields if c == code and v.strip()]


class Record:
    """Read one MARC record's control and data fields."""

    def __init__(self, element: ET.Element) -> None:
        self.control: dict[str, str] = {}
        self.fields: list[Field] = []
        for child in element:
            name = local(child.tag)
            tag = child.get("tag", "")
            if name == "controlfield" and tag not in self.control:
                self.control[tag] = child.text or ""
            elif name == "datafield":
                self.fields.append(
                    Field(
                        tag,
                        child.get("ind1", " "),
                        child.get("ind2", " "),
                        tuple(
                            (sub.get("code", ""), sub.text or "")
                            for sub in child
                            if local(sub.tag) == "subfield"
                        ),
                    )
                )

    def tagged(self, *tags: str) -> list[Field]:
        """Return data fields with any of ``tags``, in record order."""
        return [field for field in self.fields if field.tag in tags]

    def first(self, tag: str, code: str) -> str | None:
        """Return the first ``code`` subfield of the first field tagged ``tag``."""
        for field in self.tagged(tag):
            value = field.first(code)
            if value is not None:
                return value
        return None


def clean(value: str, *, stop: bool = True) -> str:
    """Trim whitespace and the ISBD punctuation that ends a MARC subfield.

    A closing full stop is removed unless it follows a capital letter, which
    keeps initials such as "Smith, J.". Pass ``stop=False`` where a closing
    full stop usually ends an abbreviation, as in edition statements.
    """
    text = " ".join(value.split())
    text = _TRAILING.sub("", text)
    if stop and text.endswith(".") and not re.search(r"(?:^|\s)[A-Z]\.$", text):
        text = text[:-1].rstrip()
    return text


def year_claim(field: str, value: str | None) -> list[MetadataClaim]:
    """Claim the first four-digit year in a date statement, or nothing."""
    if value is None:
        return []
    match = _YEAR.search(value)
    return [MetadataClaim(field, PartialDate(int(match[1])))] if match else []


def page_count(extent: str) -> int | None:
    """Read a page count from an extent statement such as "xii, 350 p."."""
    match = _PAGES.search(extent)
    return int(match[1]) if match else None


def isbn(value: str) -> str | None:
    """Return an ISBN's digits (and check X) when it has a valid length."""
    head = value.strip().split(" ")[0].replace("-", "").upper()
    if re.fullmatch(r"[0-9]{9}[0-9X]|97[89][0-9]{10}", head):
        return head
    return None


def issn(value: str) -> str | None:
    """Return an ISSN in its hyphenated form when it is well formed."""
    head = value.strip().split(" ")[0].upper()
    match = re.fullmatch(r"([0-9]{4})-?([0-9]{3}[0-9X])", head)
    return f"{match[1]}-{match[2]}" if match else None


def lccn(value: str) -> str | None:
    """Normalise an LCCN: drop spaces, expand a hyphenated serial to six digits."""
    text = value.strip().split("/")[0].replace(" ", "").lower()
    if "-" in text:
        prefix, _, serial = text.partition("-")
        text = prefix + serial.zfill(6)
    return text if re.fullmatch(r"[a-z]{0,3}[0-9]{8,10}", text) else None


def _claim(field: str, value: str | None, *, stop: bool = True) -> list[MetadataClaim]:
    """Claim a cleaned subfield value, skipping absent or blank ones."""
    if value is None:
        return []
    text = clean(value, stop=stop)
    return [MetadataClaim(field, text)] if text else []


def _extent(extent: str) -> MetadataClaim:
    """Claim a page count when the extent states one, else the extent text."""
    pages = page_count(extent)
    if pages is not None:
        return MetadataClaim("page-count", pages)
    return MetadataClaim("extent", clean(extent))


def _role(codes: list[str], terms: list[str], roles: dict[str, str]) -> str:
    """Pick the first known role from relator codes, then from relator terms."""
    for code in codes:
        if code.strip().lower() in roles:
            return roles[code.strip().lower()]
    for term in terms:
        if clean(term).lower() in ("author", "verfasser", "verfasserin", "auteur"):
            return "author"
    return "contributor"


def marc21_claims(
    record: Record,
) -> tuple[list[MetadataClaim], list[ExternalIdentifier]]:
    """Claims and identifiers from a MARC 21 bibliographic record."""
    claims: list[MetadataClaim] = []
    for field in record.tagged("245")[:1]:
        title = " ".join(
            clean(v) for c, v in field.subfields if c in "anp" and clean(v)
        )
        if title:
            claims.append(MetadataClaim("title", title))
        claims += _claim("subtitle", field.first("b"))
        claims += _claim("statement-of-responsibility", field.first("c"))
    for field in record.tagged("100", "700"):
        name = field.first("a")
        if name is None or field.first("t") is not None:
            continue  # A name-title entry names another work, not a person.
        role = (
            "author"
            if field.tag == "100" and not field.every("4") and not field.every("e")
            else _role(field.every("4"), field.every("e"), MARC21_ROLES)
        )
        claims += _claim(role, name)
    for field in record.tagged("110", "710"):
        claims += _claim(
            "corporate-author" if field.tag == "110" else "contributor",
            field.first("a"),
        )
    claims += _claim("edition", record.first("250", "a"), stop=False)
    imprint = [f for f in record.tagged("264") if f.ind2 == "1"] or record.tagged("260")
    for field in imprint[:1]:
        claims += _claim("publisher", field.first("b"))
        claims += _claim("publication-place", field.first("a"))
        claims += year_claim("publication-date", field.first("c"))
    if not any(c.field == "publication-date" for c in claims):
        claims += year_claim("publication-date", record.control.get("008", "")[7:11])
    if (extent := record.first("300", "a")) is not None:
        claims.append(_extent(extent))
    languages = [v for f in record.tagged("041") for v in f.every("a")]
    if not languages and len(record.control.get("008", "")) >= 38:
        languages = [record.control["008"][35:38]]
    claims += [
        MetadataClaim("language", code.strip().lower())
        for code in languages
        if re.fullmatch(r"[a-zA-Z]{3}", code.strip())
    ]
    for field in record.tagged("490", "830"):
        claims += _claim("series", field.first("a"))
        number = field.first("v")
        if number is not None and re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", clean(number)):
            claims.append(MetadataClaim("series_index", float(clean(number))))
    claims += _claim("description", record.first("520", "a"))
    for field in record.tagged("600", "610", "650", "651", "689"):
        claims += _claim("subject", field.first("a"))
    return claims, _marc21_identifiers(record)


def _marc21_identifiers(record: Record) -> list[ExternalIdentifier]:
    """ISBNs, ISSNs, LCCN, OCLC, DNB and DOI identifiers in a MARC 21 record."""
    ids: list[ExternalIdentifier] = []
    for value in (v for f in record.tagged("020") for v in f.every("a")):
        if (number := isbn(value)) is not None:
            ids.append(ExternalIdentifier("isbn", number))
    for value in (v for f in record.tagged("022") for v in f.every("a")):
        if (number := issn(value)) is not None:
            ids.append(ExternalIdentifier("issn", number))
    if (value := record.first("010", "a")) is not None and (number := lccn(value)):
        ids.append(ExternalIdentifier("lccn", number))
    for value in (v for f in record.tagged("035") for v in f.every("a")):
        match = re.fullmatch(r"\(OCoLC\)(?:ocm|ocn|on)?0*([0-9]+)", value.strip())
        if match:
            ids.append(ExternalIdentifier("oclc", match[1]))
    for field in record.tagged("016"):
        if field.first("2") == "DE-101" and (value := field.first("a")) is not None:
            ids.append(ExternalIdentifier("dnb", value.strip()))
    for field in record.tagged("024"):
        if field.ind1 == "7" and (field.first("2") or "").lower() == "doi":
            if (value := field.first("a")) is not None:
                ids.append(ExternalIdentifier("doi", value.strip()))
    return ids


def unimarc_claims(
    record: Record,
) -> tuple[list[MetadataClaim], list[ExternalIdentifier]]:
    """Claims and identifiers from a UNIMARC bibliographic record."""
    claims: list[MetadataClaim] = []
    for field in record.tagged("200")[:1]:
        claims += _claim("title", field.first("a"))
        claims += _claim("subtitle", field.first("e"))
        claims += _claim("statement-of-responsibility", field.first("f"))
    for field in record.tagged("700", "701", "702"):
        surname = field.first("a")
        if surname is None:
            continue
        forename = field.first("b")
        name = clean(surname) + (f", {clean(forename)}" if forename else "")
        codes = field.every("4")
        role = (
            "author"
            if field.tag in ("700", "701") and not codes
            else _role(codes, [], UNIMARC_ROLES)
        )
        claims.append(MetadataClaim(role, name))
    for field in record.tagged("710", "711", "712"):
        claims += _claim(
            "corporate-author" if field.tag != "712" else "contributor",
            field.first("a"),
        )
    claims += _claim("edition", record.first("205", "a"), stop=False)
    for field in (record.tagged("214") or record.tagged("210"))[:1]:
        claims += _claim("publisher", field.first("c"))
        claims += _claim("publication-place", field.first("a"))
        claims += year_claim("publication-date", field.first("d"))
    if not any(c.field == "publication-date" for c in claims):
        claims += year_claim("publication-date", (record.first("100", "a") or "")[9:13])
    if (extent := record.first("215", "a")) is not None:
        claims.append(_extent(extent))
    claims += [
        MetadataClaim("language", code.strip().lower())
        for field in record.tagged("101")
        for code in field.every("a")
        if re.fullmatch(r"[a-zA-Z]{3}", code.strip())
    ]
    for field in record.tagged("225"):
        claims += _claim("series", field.first("a"))
        number = field.first("v")
        if number is not None and re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", clean(number)):
            claims.append(MetadataClaim("series_index", float(clean(number))))
    claims += _claim("description", record.first("330", "a"))
    for field in record.tagged("600", "601", "606", "607"):
        claims += _claim("subject", field.first("a"))
    ids: list[ExternalIdentifier] = []
    for value in (v for f in record.tagged("010") for v in f.every("a")):
        if (number := isbn(value)) is not None:
            ids.append(ExternalIdentifier("isbn", number))
    for value in (v for f in record.tagged("011") for v in f.every("a")):
        if (number := issn(value)) is not None:
            ids.append(ExternalIdentifier("issn", number))
    return claims, ids
