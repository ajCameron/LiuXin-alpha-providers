# LiuXin Library of Congress name authority provider

An independent GPL-3.0-only distribution exposing the `loc-names` contribution in
`liuxin.providers`. Install in the same environment as a compatible LiuXin host:

```bash
python -m pip install ./loc_names
```

Reads the Library of Congress Name Authority File (LCNAF) from the LC Linked Data
Service at id.loc.gov. The data is public domain; no account or key is needed.
Records have kind `name` and are identified by the authority token, such as
`n79032879`.

- **Search** uses the suggest2 keyword service, which matches authorised and
  variant labels. Set the optional `rdftype` option (for example
  `PersonalName`) to restrict results to one MADS/RDF type.
- **Lookup** accepts the `lcnaf` namespace.
- **Claims:** `name` (the authorised form), `alias` (each variant), `loc.type`
  (PersonalName, CorporateName, NameTitle, ...), and `birth-date` and
  `death-date` of the person or body.
- **Identifiers:** `lcnaf`, plus `wikidata`, `viaf` and `isni` where id.loc.gov
  links them.
- **Relations:** a deprecated authority has a `replaced-by` relation to the
  authority to use instead.

There are no files to acquire. Configure it through the application-owned source
registry, as for the other providers:

```python
from pathlib import Path
from LiuXin_alpha.plugins.provider_sources import ProviderSources

sources = ProviderSources(Path("/srv/liuxin/provider-state"))
sources.configure("lcnaf", "loc-names", {"base_url": "https://id.loc.gov"})
with sources.open("lcnaf") as provider:
    print(provider.description)
```

Deterministic tests are in
[the repository tests](../tests/providers/test_loc_names_and_hathitrust.py); the
opt-in live probe accepts `loc_names`.
