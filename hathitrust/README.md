# LiuXin HathiTrust provider

An independent GPL-3.0-only distribution exposing the `hathitrust` contribution in
`liuxin.providers`. Install in the same environment as a compatible LiuXin host:

```bash
python -m pip install ./hathitrust
```

Reads the HathiTrust Bibliographic API, which answers identifier lookups for small
numbers of items; it is not a search service, so this source has no search.
No account or key is needed. Records have kind `record` and are identified by the
nine-digit catalogue record number.

- **Lookup** accepts `isbn`, `issn`, `oclc`, `lccn` and `hathitrust` (record number).
- **Claims:** `title`, `publication-date`, `rights` (each distinct US rights
  statement, such as "Full view"), `hathitrust.rights-code` (such as `pd` or `ic`)
  and one `hathitrust.item` JSON claim per volume, with its `htid`, contributing
  library, rights and link.
- **Identifiers:** `hathitrust`, plus the record's ISBNs, ISSNs, OCLC numbers and LCCNs.

Volumes are read online at HathiTrust; none is offered as a file. HathiTrust's
separate Data API, which served content, was retired in July 2024.

```python
from pathlib import Path
from LiuXin_alpha.plugins.provider_sources import ProviderSources

sources = ProviderSources(Path("/srv/liuxin/provider-state"))
sources.configure("ht", "hathitrust", {})
with sources.open("ht") as provider:
    print(provider.description)
```

Deterministic tests are in
[the repository tests](../tests/providers/test_loc_names_and_hathitrust.py); the
opt-in live probe accepts `hathitrust` and looks up one OCLC number.
