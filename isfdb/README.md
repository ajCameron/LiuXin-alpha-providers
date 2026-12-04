# LiuXin ISFDB provider

An independent GPL-3.0-only distribution exposing the `isfdb` contribution in
`liuxin.providers`. Install in the same environment as a compatible LiuXin host:

```bash
python -m pip install ./isfdb
```

Reads the [ISFDB Web API](https://isfdb.org/wiki/index.php/Web_API), which
returns publication records by ISBN, by external identifier or by ISFDB
publication number. It has no search, so this source has none either. No account
or key is needed. Records have kind `publication` and are identified by the ISFDB
publication record number.

- **Lookup** accepts `isbn`, `isfdb` (publication number) and these external
  identifiers: `asin`, `audible-asin`, `bl`, `bnb`, `bnf`, `dnb`, `goodreads`,
  `lccn`, `oclc` and `openlibrary`.
- **Claims:** `title`, `author`, `cover-artist`, `transliterated-title`,
  `publisher`, `publisher-series`, `publisher-series-index`, `publication-date`
  (ISFDB's zero month or day becomes a less precise date; unknown, unpublished
  and forthcoming dates are dropped), `format` (ISFDB binding code, such as `pb`),
  `isfdb.type` (such as `NOVEL` or `ANTHOLOGY`), `price`, `catalog-number`,
  `extent` (pages as given, such as `vii+412`), `page-count` (when that is a
  plain number), `note` and `webpage`.
- **Identifiers:** `isfdb`, `isbn` and each external identifier ISFDB holds.
  Known types use the namespaces above; others use the ISFDB type name in lower
  case, such as `fantlab` or `noosfere`.

ISFDB data is licensed CC BY 4.0. Cover images are licensed separately, image by
image, so no covers are offered. The API returns no title, series or award data.

The XML element names are read as documented and sampled on the ISFDB wiki;
the opt-in live probe checks them against the service.

```python
from pathlib import Path
from LiuXin_alpha.plugins.provider_sources import ProviderSources

sources = ProviderSources(Path("/srv/liuxin/provider-state"))
sources.configure("isfdb", "isfdb", {})
with sources.open("isfdb") as provider:
    print(provider.description)
```

Deterministic tests are in [the repository tests](../tests/providers/test_isfdb.py);
the opt-in live probe accepts `isfdb` and looks up the ISBN from ISFDB's API
documentation.
