# LiuXin Internet Archive provider

An independent GPL-3.0-only distribution exposing the `internet-archive` contribution in
`liuxin.providers`. Install in the same environment as a compatible LiuXin host:

```bash
python -m pip install ./internet_archive
```

Text-item search, item/ISBN lookup and public original/derived file advertisements. Known private and access-restricted items are excluded from file access. Size and digest metadata remain unverified source assertions until acquisition checks the bytes.

Configure it through the application-owned source registry:

```python
from pathlib import Path
from LiuXin_alpha.plugins.provider_sources import ProviderSources

sources = ProviderSources(Path("/srv/liuxin/provider-state"))
sources.configure("my-source", "internet-archive", {})
with sources.open("my-source") as provider:
    print(provider.description)
```

Installation and entry-point discovery do not open a source or access the network.
Credential values belong in environment variables referenced by configuration;
never place them in job arguments. Source state belongs outside the source tree.

See [standard providers and recovery](https://github.com/ajCameron/LiuXin-alpha/blob/c791c540feb77a48b07a8dc67165df4b6cefa00c/dev-docs/providers/standard-providers.md)
for Core commands, capability boundaries, configuration pinning, source fidelity,
licensing and bounded live gates. Deterministic adapter tests are in
[the repository tests](../tests/providers); wheel installation is checked independently from source imports.
No public package-index release is implied by this source package.
