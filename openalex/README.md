# LiuXin OpenAlex provider

An independent GPL-3.0-only distribution exposing the `openalex` contribution in
`liuxin.providers`. Install in the same environment as a compatible LiuXin host:

```bash
python -m pip install ./openalex
```

Reads works from the [OpenAlex API](https://developers.openalex.org/), an open
index of scholarly works whose data is CC0. Records have kind `work` and are
identified by the OpenAlex work ID, such as `W2741809807`.

- **Search** uses OpenAlex's full-text `search`. Basic paging reaches the first
  10,000 results of a query.
- **Lookup** accepts `openalex`, `doi`, `pmid`, `pmcid` and `mag`. OpenAlex
  holds no ISBN index.
- **Claims:** `title`, `publication-date`, `language`, `type`, `author`, one
  `openalex.authorship` JSON claim per author (with OpenAlex author ID, ORCID
  and position), `container-title`, `publisher`, `volume`, `issue`, `pages`,
  `description` (the abstract, rebuilt from OpenAlex's inverted index),
  `subject` (keywords), `openalex.oa-status` and `openalex.oa-url`.
- **Identifiers:** `openalex`, `doi`, `pmid`, `pmcid` and `mag`.
- A work OpenAlex has merged into another comes back with a `replaced-by`
  relation to the surviving work.

Abstracts remain their publishers' or authors' text. Open-access copies are
recorded as `openalex.oa-url` claims, not offered as files.

## API key

OpenAlex gives each free API key a daily usage allowance. Single-record lookups
are free; each search or list request draws on the allowance. Without a key, the
API still answers but the keyless allowance is small and meant for testing.

| Option | Default | Meaning |
| --- | --- | --- |
| `base_url` | `https://api.openalex.org` | API location |
| `api_key_env` | unset | Environment variable holding an OpenAlex API key |

The key is sent as the `api_key` query parameter and is kept out of records,
source links and error messages.

```python
from pathlib import Path
from LiuXin_alpha.plugins.provider_sources import ProviderSources

sources = ProviderSources(Path("/srv/liuxin/provider-state"))
sources.configure("oa", "openalex", {"api_key_env": "OPENALEX_API_KEY"})
with sources.open("oa") as provider:
    print(provider.description)
```

Deterministic tests are in
[the repository tests](../tests/providers/test_crossref_and_openalex.py); the
opt-in live probe accepts `openalex` and uses `LIUXIN_LIVE_OPENALEX_KEY` when it
is set.
