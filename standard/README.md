# LiuXin standard provider bundle

`liuxin-providers-standard` is a metadata-only metapackage. It installs the host
(with native local-file and OPDS adapters), plus independently packaged Gutenberg,
Open Library, Google Books, Internet Archive, Wikidata, read-only calibre, Library
of Congress name authority, national library catalogue (DNB, BnF, Library of
Congress), HathiTrust, ISFDB, Crossref and OpenAlex providers. Installation registers entry points; opening sources is explicit.

Build the host wheel from the sibling LiuXin checkout and each plugin wheel
from this repository, then install the bundle from that wheel directory:

```bash
python -m pip install --find-links dist liuxin-providers-standard
```

No provider credentials or source library paths are bundled. The host does not
activate installed sources automatically. See the
[configuration and recovery guide](https://github.com/ajCameron/LiuXin-alpha/blob/c791c540feb77a48b07a8dc67165df4b6cefa00c/dev-docs/providers/standard-providers.md)
for composition, source lifetimes, acquisition jobs and live-test gates. Individual
service packages can be installed instead of this bundle.
