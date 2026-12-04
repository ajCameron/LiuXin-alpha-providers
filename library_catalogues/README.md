# LiuXin national library catalogue providers

An independent GPL-3.0-only distribution exposing three contributions in
`liuxin.providers`, one per national library catalogue. Install in the same
environment as a compatible LiuXin host:

```bash
python -m pip install ./library_catalogues
```

| Contribution | Catalogue | Record format | Record identity (identifier namespace) | Data licence |
| --- | --- | --- | --- | --- |
| `dnb` | Deutsche Nationalbibliothek | MARC 21 | DNB IDN (`dnb`) | CC0 1.0 |
| `bnf` | Bibliothèque nationale de France | UNIMARC | ARK name, such as `cb12345678x` (`bnf`) | Licence Ouverte (credit the BnF) |
| `loc-catalogue` | Library of Congress | MARC 21 | LCCN (`lccn`) | Public domain |

All three speak SRU (Search/Retrieval via URL), need no account or key, and
describe editions: they have no files to acquire. Each record has kind `record`.

- **Search** sends every word of the query as its own condition, at most eight
  words. The Library of Congress returns at most 50 records a page; the others 100.
- **Lookup** accepts ISBNs, ISSNs and the catalogue's own number. Malformed
  values return no records without a request.
- **Claims** keep the catalogue's text: title, subtitle, statement of
  responsibility, authors and other contributors by relator code, publisher,
  place, year, edition, page count (or extent), language codes, series,
  description and subjects. ISBD punctuation between fields is trimmed.
- **Revision** is the record's last-change stamp (field 005) where present.

Configure each catalogue as its own source:

```python
from pathlib import Path
from LiuXin_alpha.plugins.provider_sources import ProviderSources

sources = ProviderSources(Path("/srv/liuxin/provider-state"))
sources.configure("dnb", "dnb", {"base_url": "https://services.dnb.de/sru/dnb"})
with sources.open("dnb") as provider:
    print(provider.description)
```

Installation and entry-point discovery do not open a source or access the network.
Responses declaring a DOCTYPE or entities are refused before XML parsing. The
Library of Congress moved its catalogue to FOLIO in July 2025 and supports fewer
search indexes since; these adapters use only `cql.anywhere`, `bath.isbn`,
`bath.issn` and `bath.lccn`, which its configuration guidelines still list.

Deterministic tests are in
[the repository tests](../tests/providers/test_library_catalogues.py); the opt-in
live probe accepts `dnb`, `bnf` and `loc_catalogue`.
