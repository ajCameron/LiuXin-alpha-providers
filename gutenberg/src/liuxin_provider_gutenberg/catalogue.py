"""Build an atomic, source-owned SQLite snapshot from Gutenberg's RDF tar export.

No archive members are extracted. Metadata is foreign evidence, never a canonical
LiuXin catalogue. Keep snapshots immutable; refresh by building and replacing the
file, then recompose providers. Failed refreshes leave the old snapshot intact.
"""

import hashlib
import json
import os
import re
import sqlite3
import tarfile
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import TypedDict
from xml.etree import ElementTree as ET

NS = {
    "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
    "dct": "http://purl.org/dc/terms/",
    "pg": "http://www.gutenberg.org/2009/pgterms/",
}
RDF_ABOUT = "{" + NS["rdf"] + "}about"
MAX_RDF_BYTES = 4 * 1024 * 1024
SCHEMA_VERSION = "1"
CATALOGUE_FORMAT = "liuxin-provider-gutenberg"


class CatalogueAsset(TypedDict):
    """The source catalogue's file assertion, persisted as JSON."""

    uri: str
    size: int | None
    media_type: str | None


class CatalogueRecord(TypedDict):
    """One parsed ebook with repeated claims and advertised representations."""

    id: int
    claims: list[tuple[str, str]]
    files: list[CatalogueAsset]
    revision: str


def parse_record(data: bytes) -> CatalogueRecord:
    """Normalize documented RDF predicates while retaining roles and provenance.

    Gutenberg release dates are explicitly named, not print publication dates.
    No digest is inferred from an ETag or source URL. Empty/deleted catalogues and
    malformed RDF fail an import rather than publishing a partial new snapshot.
    """
    if (
        len(data) > MAX_RDF_BYTES
        or b"<!DOCTYPE" in data.upper()
        or b"<!ENTITY" in data.upper()
    ):
        raise ValueError("Unsupported or oversized RDF document.")
    root = ET.fromstring(data)
    ebooks = root.findall("pg:ebook", NS)
    if len(ebooks) != 1:
        raise ValueError("Expected exactly one Gutenberg ebook per RDF document.")
    ebook = ebooks[0]
    match = re.fullmatch(
        r"(?:https?://(?:www\.)?gutenberg\.org/)?ebooks/([1-9][0-9]*)",
        ebook.get(RDF_ABOUT, ""),
    )
    if match is None or len(match[1]) > 12:
        raise ValueError("Invalid Gutenberg ebook identity.")
    book_id = int(match[1])
    claims: list[tuple[str, str]] = []
    for tag, field in (
        ("title", "title"),
        ("alternative", "alternative_title"),
        ("description", "description"),
        ("rights", "rights"),
        ("issued", "gutenberg_release_date"),
        ("publisher", "publisher"),
        ("language", "language"),
        ("subject", "subject"),
        ("type", "type"),
    ):
        for element in ebook.findall(f"dct:{tag}", NS):
            value = element.find(".//rdf:value", NS)
            text = (value.text if value is not None else element.text) or ""
            if text.strip():
                claims.append((field, text.strip()))
    for element in ebook:
        if element.tag == "{" + NS["dct"] + "}creator":
            role = "author"
        elif element.tag.startswith("{http://id.loc.gov/vocabulary/relators/}"):
            role = "contributor." + element.tag.split("}")[1]
        else:
            continue
        for name in element.findall(".//pg:name", NS):
            if name.text:
                claims.append((role, name.text.strip()))
    for element in ebook.findall("pg:bookshelf//rdf:value", NS):
        if element.text:
            claims.append(("bookshelf", element.text.strip()))
    files: list[CatalogueAsset] = []
    for element in ebook.findall("dct:hasFormat/pg:file", NS):
        uri = element.get(RDF_ABOUT)
        if not uri:
            raise ValueError("Source format is missing its identity.")
        extent = element.findtext("dct:extent", default="", namespaces=NS)
        size = int(extent) if extent else None
        if size is not None and size < 0:
            raise ValueError("Negative source file size.")
        formats = [
            v.text for v in element.findall("dct:format//rdf:value", NS) if v.text
        ]
        files.append(
            {"uri": uri, "size": size, "media_type": formats[0] if formats else None}
        )
    return {
        "id": book_id,
        "claims": claims,
        "files": files,
        "revision": hashlib.sha256(data).hexdigest(),
    }


def build_catalogue(
    archive: Path, destination: Path, *, check: Callable[[], None] = lambda: None
) -> int:
    """Stream a local RDF tar archive into a new snapshot and atomically publish it.

    The caller downloads the official export explicitly. Memory is bounded by one
    RDF member; symlinks are ignored and member paths are never used as disk paths.
    SQLite rows use Gutenberg numeric IDs and original asset URIs as stable keys.
    """
    destination = Path(destination)
    if destination.exists() or destination.is_symlink():
        if destination.is_symlink() or not destination.is_file():
            raise ValueError("Catalogue destination must be a regular snapshot file.")
        existing = sqlite3.connect(
            destination.resolve().as_uri() + "?mode=ro", uri=True
        )
        try:
            marker = existing.execute(
                "SELECT value FROM metadata WHERE key='format'"
            ).fetchone()
            if marker != (CATALOGUE_FORMAT,):
                raise ValueError(
                    "Refusing to replace a file that is not a Gutenberg snapshot."
                )
        finally:
            existing.close()
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(
        prefix=".gutenberg-", suffix=".sqlite", dir=destination.parent
    )
    os.close(fd)
    count = 0
    digest = hashlib.sha256()
    try:
        connection = sqlite3.connect(temporary)
        try:
            connection.executescript("""
                CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE records (id INTEGER PRIMARY KEY, payload TEXT NOT NULL, search TEXT NOT NULL);
                CREATE TABLE assets (id TEXT PRIMARY KEY, book INTEGER NOT NULL, payload TEXT NOT NULL);
                CREATE INDEX assets_book ON assets(book, id);
            """)
            with tarfile.open(archive, "r|*") as source:
                # Python's stream flag also disables accumulation of member
                # headers; r|* alone only makes payload access sequential.
                source.stream = True
                for member in source:
                    check()
                    if not member.isfile() or not member.name.endswith(".rdf"):
                        continue
                    if not 0 < member.size <= MAX_RDF_BYTES:
                        raise ValueError("Oversized RDF archive member.")
                    stream = source.extractfile(member)
                    assert stream is not None
                    with stream:
                        raw = stream.read(MAX_RDF_BYTES + 1)
                    record = parse_record(raw)
                    payload = json.dumps(record, ensure_ascii=False, sort_keys=True)
                    digest.update(payload.encode("utf-8") + b"\n")
                    search = "\n".join(
                        value for _, value in record["claims"]
                    ).casefold()
                    connection.execute(
                        "INSERT INTO records VALUES (?, ?, ?)",
                        (record["id"], payload, search),
                    )
                    for asset in record["files"]:
                        connection.execute(
                            "INSERT INTO assets VALUES (?, ?, ?)",
                            (asset["uri"], record["id"], json.dumps(asset)),
                        )
                    count += 1
            if not count:
                raise ValueError("RDF archive contained no records.")
            connection.executemany(
                "INSERT INTO metadata VALUES (?, ?)",
                (
                    ("format", CATALOGUE_FORMAT),
                    ("schema", SCHEMA_VERSION),
                    ("snapshot", digest.hexdigest()),
                ),
            )
            connection.commit()
        finally:
            connection.close()
        os.replace(temporary, destination)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return count
