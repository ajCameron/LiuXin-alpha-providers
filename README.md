# LiuXin Alpha providers

Permanent home for the independently installable LiuXin provider packages.
Each provider retains its own Python package, licence and entry points. Install
the packages in the same Python environment as the LiuXin host. Installation
registers contributions; opening a configured source is an explicit operation.

| Directory | Contribution |
| --- | --- |
| [gutenberg](gutenberg/README.md) | Project Gutenberg RDF catalogue, metadata and selected ebook files from configured mirrors |
| [openlibrary](openlibrary/README.md) | Open Library works, editions, authors, identifiers and covers |
| [google_books](google_books/README.md) | Google Books volumes, covers and advertised public-domain downloads |
| [internet_archive](internet_archive/README.md) | Internet Archive text-item metadata and public file advertisements |
| [wikidata](wikidata/README.md) | Wikidata bibliographic entities, identifiers and statements |
| [calibre](calibre/README.md) | Read-only calibre library snapshots and selected source files |
| [loc_names](loc_names/README.md) | Library of Congress name authorities (id.loc.gov): authorised and variant names, dates, cross-links |
| [library_catalogues](library_catalogues/README.md) | DNB, BnF and Library of Congress catalogues over SRU, as three contributions |
| [hathitrust](hathitrust/README.md) | HathiTrust catalogue records by identifier, with each volume's rights |
| [isfdb](isfdb/README.md) | ISFDB publication records by ISBN, external identifier or record number |
| [crossref](crossref/README.md) | Crossref works by DOI, ISBN or ISSN, and bibliographic search |
| [openalex](openalex/README.md) | OpenAlex scholarly works by OpenAlex ID, DOI or PubMed ID, and search |
| [standard](standard/README.md) | Metapackage installing all twelve provider packages and the LiuXin host |

The native local-file and OPDS adapters remain in LiuXin itself. This repository
does not contain the host, its public Provider API or its compatibility readers.

## Install for development

Python **3.14 or newer** is required. Use a virtual environment and a compatible
LiuXin checkout beside this repository. These packages were imported from and
checked against host revision [`c791c540`](https://github.com/ajCameron/LiuXin-alpha/blob/c791c540feb77a48b07a8dc67165df4b6cefa00c); that revision includes
Provider API v1, plugin descriptors and Core's scoped preferences API. The current
package version alone (`liuxin-alpha>=0.0.0`) does not distinguish older host builds.

From this repository's root:

```sh
python -m pip install -e ../LiuXin-alpha
python -m pip install -e './gutenberg[test]' -e ./openlibrary -e ./google_books -e ./internet_archive -e ./wikidata -e ./calibre -e ./loc_names -e ./library_catalogues -e ./hathitrust -e ./isfdb -e ./crossref -e ./openalex -e ./standard
python -m pytest -q
```

Each package can also be built independently, for example:

```sh
python -m pip wheel --no-deps --wheel-dir dist ./gutenberg
```

The optional Gutenberg ZIP builder remains at `gutenberg/build_zip.py`.
The [provider configuration and recovery guide](https://github.com/ajCameron/LiuXin-alpha/blob/c791c540feb77a48b07a8dc67165df4b6cefa00c/dev-docs/providers/standard-providers.md)
and [Core preferences contract](https://github.com/ajCameron/LiuXin-alpha/blob/c791c540feb77a48b07a8dc67165df4b6cefa00c/dev-docs/plugins/preferences-through-core.md)
live with the host. Each package's README explains its supported sources and options.

## Tests

The normal suite uses synthetic records and loopback HTTP servers. Public-network
probes remain gated by explicit environment switches; see the
[Gutenberg live-test instructions](gutenberg/README.md#opt-in-live-smoke-test) and
[service probe](tests/providers/test_live_services.py). No live service access is
needed for this relocation or its verification.

To check the built bundle, install the host wheel and all thirteen provider/bundle
wheels into a fresh environment, then point the test runner at its interpreter:

```sh
LIUXIN_PROVIDER_INSTALLED_PYTHON=/path/to/clean-environment/bin/python python -m pytest -q tests/providers/test_distributions.py
```

That probe runs with isolated Python imports, discovers all sixteen contributions
(twelve packages, one of which contributes three catalogues, plus the two host
adapters), opens seventeen configured instances and checks that discovery performs
no network requests. Core/job recovery and calibre
snapshot integration tests continue to live in the host repository.

## Origin and licence

Imported on 2026-12-02 from LiuXin's `external_plugins/` tree at the host revision
above, including the subsequent Gutenberg preferences integration. Runtime code,
package descriptors and licences are unchanged. README paths were updated and
shared adapter/installation/live-probe tests were carried over into `tests/providers`.
The original LiuXin copies are deliberately retained for now, at the user's request;
their eventual removal and host build/test changes are a separate step.

The packages are GPL-3.0-only; retain their [licence](LICENSE) and attribution.
The private provider handoff ZIP, build products, downloaded books, credentials and
local source catalogues are not included.

## Import verification — 2026-12-02

All seven wheels built offline. The six provider wheel payloads match these source
files, include their licences and contain no host package or private handoff.
The independent test suite passed 86 tests; two public-network probes stayed
gated. Ten loopback HTTP tests needed a rerun outside the socket-restricted
sandbox and then passed. Installed discovery/composition ran with isolated imports
in a fresh Python 3.14 environment using the host revision recorded above.

## Continuous integration

[GitHub Actions](.github/README.md) builds and tests the installed provider bundle
on Python 3.14, checks formatting/lint/syntax and scans for secrets. The host
revision is pinned explicitly; public-network tests remain gated. REUSE licence
audits are available by manual dispatch.
