"""Small original RDF fixtures; no copied ebook content or network dependency."""

import io
import tarfile
from xml.sax.saxutils import escape

import pytest

from liuxin_provider_gutenberg.catalogue import build_catalogue


def rdf(book_id=1342, title="An Example: Café & Tea", size=6, uri=None):
    uri = uri or f"https://www.gutenberg.org/cache/epub/{book_id}/pg{book_id}.txt"
    return f'''<?xml version="1.0" encoding="utf-8"?>
<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
 xmlns:dcterms="http://purl.org/dc/terms/" xmlns:pgterms="http://www.gutenberg.org/2009/pgterms/"
 xmlns:marcrel="http://id.loc.gov/vocabulary/relators/">
 <pgterms:ebook rdf:about="ebooks/{book_id}">
  <dcterms:title>{escape(title)}</dcterms:title>
  <dcterms:creator><pgterms:agent><pgterms:name>Example, Alice</pgterms:name></pgterms:agent></dcterms:creator>
  <marcrel:trl><pgterms:agent><pgterms:name>Translator, Bob</pgterms:name></pgterms:agent></marcrel:trl>
  <dcterms:language><rdf:Description><rdf:value>en</rdf:value></rdf:Description></dcterms:language>
  <dcterms:subject><rdf:Description><rdf:value>Libraries</rdf:value></rdf:Description></dcterms:subject>
  <dcterms:issued>2020-01-02</dcterms:issued>
  <dcterms:rights>Fixture rights assertion</dcterms:rights>
  <dcterms:hasFormat><pgterms:file rdf:about="{escape(uri)}">
   <dcterms:extent>{size}</dcterms:extent>
   <dcterms:format><rdf:Description><rdf:value>text/plain; charset=utf-8</rdf:value></rdf:Description></dcterms:format>
  </pgterms:file></dcterms:hasFormat>
 </pgterms:ebook>
</rdf:RDF>'''.encode()


def make_archive(path, documents):
    with tarfile.open(path, "w:bz2") as archive:
        for index, data in enumerate(documents):
            info = tarfile.TarInfo(f"cache/epub/{index}/pg{index}.rdf")
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    return path


@pytest.fixture
def catalogue(tmp_path):
    archive = make_archive(tmp_path / "rdf.tar.bz2", [rdf(i) for i in (1, 2, 10, 1342)])
    destination = tmp_path / "catalogue.sqlite"
    assert build_catalogue(archive, destination) == 4
    return destination
