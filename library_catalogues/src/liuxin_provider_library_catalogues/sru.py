"""SRU searchRetrieve responses and CQL literals; XML never leaves this module."""

import xml.etree.ElementTree as ET

from LiuXin_alpha.providers.api import ProviderUnavailable
from LiuXin_alpha.providers.json_values import natural

# Bound user text sent to a catalogue: words per query and characters per word.
MAX_TERMS = 8
MAX_TERM_LENGTH = 100


def local(tag: str) -> str:
    """Return an element's name without its namespace."""
    return tag.rpartition("}")[2]


def children(element: ET.Element, name: str) -> list[ET.Element]:
    """Return direct children with the given local name, in document order."""
    return [child for child in element if local(child.tag) == name]


def parse(raw: bytes) -> tuple[int, list[ET.Element]]:
    """Read the hit count and each record's payload element from a response.

    Namespaces differ between SRU 1.1, 1.2 and 2.0 servers, so elements are
    matched by local name. Documents declaring a DOCTYPE or entities are refused
    before parsing. A diagnostic means the catalogue refused the request.
    """
    upper = raw.upper()
    if b"<!DOCTYPE" in upper or b"<!ENTITY" in upper:
        raise ProviderUnavailable("Catalogue response declares a document type.")
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        raise ProviderUnavailable("Catalogue returned malformed XML.") from None
    if local(root.tag) != "searchRetrieveResponse":
        raise ProviderUnavailable("Catalogue returned an unexpected response.")
    for diagnostics in children(root, "diagnostics"):
        if len(diagnostics):
            raise ProviderUnavailable("Catalogue refused the search.")
    counts = children(root, "numberOfRecords")
    if len(counts) != 1:
        raise ProviderUnavailable("Catalogue response has no record count.")
    total = natural((counts[0].text or "").strip())
    payloads: list[ET.Element] = []
    for records in children(root, "records"):
        for record in children(records, "record"):
            for data in children(record, "recordData"):
                for payload in data:
                    if local(payload.tag) == "collection":
                        payloads.extend(children(payload, "record"))
                    else:
                        payloads.append(payload)
    return total, payloads


def literal(value: str) -> str:
    """Quote one CQL search term, escaping backslashes and quotes."""
    cleaned = "".join(c for c in value if c.isprintable())[:MAX_TERM_LENGTH]
    return '"' + cleaned.replace("\\", "\\\\").replace('"', '\\"') + '"'


def words(text: str) -> list[str]:
    """Split free text into a bounded list of search terms."""
    terms = [term for term in text.split() if term.strip()][:MAX_TERMS]
    if not terms:
        raise ProviderUnavailable("Catalogue search needs at least one word.")
    return terms


def every_word(index: str, text: str) -> str:
    """Require each word in ``index``; per-word equality works on every server."""
    return " and ".join(f"{index}={literal(term)}" for term in words(text))
