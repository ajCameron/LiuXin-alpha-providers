# LiuXin Crossref provider

An independent GPL-3.0-only distribution exposing the `crossref` contribution in
`liuxin.providers`. Install in the same environment as a compatible LiuXin host:

```bash
python -m pip install ./crossref
```

Reads the [Crossref REST API](https://www.crossref.org/documentation/retrieve-metadata/rest-api/)
for works with Crossref DOIs: books, chapters, journal articles, reports and
more. No account or key is needed. Records have kind `work` and are identified
by their DOI in lower case.

- **Search** uses Crossref's bibliographic query. Crossref serves at most 10,000
  results for one query, so paging stops there.
- **Lookup** accepts `doi` (bare, `doi:` or `https://doi.org/` forms), `isbn`
  and `issn`.
- **Claims:** `title`, `subtitle`, `original-title`, `container-title`,
  `publisher`, `type`, `language`, `edition`, `volume`, `issue`, `pages`,
  `subject`, `publication-date` (Crossref's issued date), `author`, `editor`,
  `translator`, `contributor`, one `crossref.contributor` JSON claim per person
  (with any ORCID), `description` (the abstract as plain text) and `license`.
- **Identifiers:** `doi`, `isbn` and `issn`.
- **Relations:** Crossref's DOI-to-DOI relations (such as `is-preprint-of`),
  plus `updates` and `updated-by` for corrections and retractions.

Basic bibliographic metadata is factual and free to reuse. Abstracts remain under
their publisher's or authors' copyright.

## Options

| Option | Default | Meaning |
| --- | --- | --- |
| `base_url` | `https://api.crossref.org` | API location |
| `mailto` | unset | Contact email for Crossref's polite pool |

Without `mailto`, requests use the public pool, which allows fewer requests per
second. Crossref uses a polite-pool address to contact you if your requests cause
problems. The address travels with every request, so set it only if you are
content for Crossref to see it; nothing is defaulted.

```python
from pathlib import Path
from LiuXin_alpha.plugins.provider_sources import ProviderSources

sources = ProviderSources(Path("/srv/liuxin/provider-state"))
sources.configure("cr", "crossref", {})
with sources.open("cr") as provider:
    print(provider.description)
```

Deterministic tests are in
[the repository tests](../tests/providers/test_crossref_and_openalex.py); the
opt-in live probe accepts `crossref` and runs one search on the public pool.
