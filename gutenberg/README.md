# Gutenberg Provider for LiuXin

An independently packaged example of metadata browsing and explicit source file
access. This package has its own metadata, tests and licence in the independent
LiuXin-alpha-providers repository. It is not bundled in the LiuXin wheel.
Requires Python 3.14+ and the LiuXin host containing Provider API v1 and the
`plugins.provider_host` package-discovery hook (see the tested host revision in [the repository README](../README.md)).

## Install

Use the same Python environment as LiuXin:

```sh
python -m pip install ./gutenberg
# Or install a built liuxin_provider_gutenberg-0.1.0 wheel.
```

The `liuxin.providers` entry point exposes a passive factory. Installing the
package does not open a source or start network traffic. Applications explicitly
select `ProviderConfiguration("gutenberg", "my-gutenberg", options)` and keep
`open_provider_plugins(...)` open until Core has shut down. The host's
`installed_provider_plugins()` lists installed package names and versions without
loading their code. Updating/removing a package uses the environment's package
manager; recompose or restart the application after changing installations.

An alternative ZIP uses exactly the same factory and source:

```sh
python gutenberg/build_zip.py /tmp/gutenberg-provider.zip
```

Install it with LiuXin's existing application plugin installer. Include
`enabled_zip_provider_plugins()` in host composition's `zip_plugins` argument.
Avoid enabling both wheel and ZIP contributions named `gutenberg`: ambiguity is
an error, not an installation precedence rule. The standalone `liuxin-gutenberg`
command is provided by the Python package; the ZIP contributes to the host only.

## Build and browse a catalogue

Download the official `rdf-files.tar.bz2` export linked from Gutenberg's
[offline catalogue page](https://www.gutenberg.org/ebooks/offline_catalogs.html).
Then explicitly build a local snapshot:

```sh
liuxin-gutenberg build-catalogue rdf-files.tar.bz2 gutenberg.sqlite
liuxin-gutenberg search --catalogue gutenberg.sqlite Austen
liuxin-gutenberg assets --catalogue gutenberg.sqlite 1342
```

Import streams one bounded RDF member at a time and publishes a new SQLite file
only after the whole import succeeds. Members are never extracted. Rebuilding
does not mutate an already opened source; close/reopen providers to use the new
snapshot. On systems that forbid replacing open files, close providers before
rebuilding, or publish to a new path and reconfigure. A bad/duplicate record fails
the build and retains the previous catalogue. Only a recognized Gutenberg snapshot
may be replaced; an unrelated destination file is rejected. This strict parser targets the
per-ebook RDF tar export, not arbitrary RDF or the CSV/MARC exports.

Search uses literal Unicode-casefolded substrings over source claims. It is a
SQLite text scan with bounded result materialization, not ranked full-text search.
ID lookup and numeric keyset enumeration are indexed. Pages bind source instance,
request and snapshot, and explicitly report completeness. The CLI prints one
bounded page, including continuation information; programmatic clients can follow
that cursor through ProviderRegistry or Core's `providers.*` queries.

Records use `kind="ebook"`, canonical decimal Gutenberg IDs and the `gutenberg`
identifier namespace. Claims retain titles, creators/contributor roles, language,
subjects, bookshelves and source rights assertions. Gutenberg's release date is
`gutenberg_release_date`, never an inferred print publication date. Source URLs
and RDF-content revisions remain foreign evidence. No Works are created.

## Read a selected file

Configure a mirror from Gutenberg's [mirror listing](https://www.gutenberg.org/MIRRORS.ALL).
The two collection roots have different layouts:

| Option | Root contents |
| --- | --- |
| `main_mirror` | Digit-tree directories such as `1/3/4/1342/` |
| `generated_mirror` | Numbered folders such as `1342/`, normally under `cache/epub/` |
| `catalogue` | Required local SQLite catalogue filename |
| `timeout` | Positive per-network-operation timeout in seconds; default 30 |

Both mirror options are optional. Omitting them advertises metadata and assets
without file-access capability. The package has no built-in mirror choice and
does not download from Gutenberg's human-facing main website. Gutenberg requests
that automated clients use its published exports and mirror mechanisms:
[robot access](https://www.gutenberg.org/policy/robot_access.html) and
[mirror layouts](https://www.gutenberg.org/help/mirroring.html).

```sh
# Set this to the selected mirror's generated collection root.
export PG_GENERATED_MIRROR='https://your-mirror.example/cache/epub/'
liuxin-gutenberg fetch --catalogue gutenberg.sqlite \
  --generated-mirror "$PG_GENERATED_MIRROR" \
  'https://www.gutenberg.org/ebooks/1342.epub3.images' pride-and-prejudice.epub
```

Use the exact asset ID returned by `assets`; the command above illustrates the
shape, not a guaranteed format in every catalogue. Known generated aliases map
to EPUB, MOBI, HTML and UTF-8 files. Concrete main/generated collection paths are
also supported. Unknown aliases remain advertised but raise `ProviderUnsupported`
when opened. Mirrors may carry only one collection, lag the catalogue or omit
formats. Missing/stale files fail explicitly; there is no fallback to the main
website, silent retry, decompression or conversion. HTTP redirects must remain
within the configured mirror origin and collection path.

The provider opens the remote stream. The CLI hands its bytes to a staged
FilesystemStore write and publishes only after EOF and size checks; existing files
are not overwritten. The JSON receipt reports observed SHA-256, size and source
identity. It is not a source-supplied digest or a canonical Asset/Replica record.
Source digests are not invented from URLs or ETags. This reference command has no
durable job journal, automatic recovery, range resume or Catalog promotion.
Full HTML resources may require a ZIP representation; a single HTML download does
not recursively acquire images. Keep ebook licence notices intact; rights claims
are source metadata, not a determination about the user's jurisdiction.

## Development and validation

The implementation is original GPL-3.0-only code. No calibre integration code or
private provider-handoff content is copied. Fixtures are small original RDF
documents and bytes, not bundled ebooks. The tests use a local HTTP server and
cover catalogue failure atomicity, identities, cursors, stream truncation, source
routing and staged publication. Ordinary runs use fixtures and loopback HTTP;
the public-mirror test is skipped unless explicitly enabled.

```sh
python -m pip install -e './gutenberg[test]'
python -m pytest gutenberg/tests
```

### Opt-in live smoke test

Install the host and this package in the test environment first: the live probe
uses actual `liuxin.providers` distribution discovery. Select a generated mirror
root that permits automated reads and serves per-ebook RDF and text files:

```sh
LIUXIN_RUN_LIVE_PROVIDER_TESTS=1 \
LIUXIN_LIVE_GUTENBERG_GENERATED_MIRROR="$PG_GENERATED_MIRROR" \
python -m pytest -q -s gutenberg/tests/test_live.py
```

The enable flag and mirror are both required. An opted-in run with missing or
invalid configuration fails; network refusal, stale metadata and timeouts also
fail, rather than becoming successful skips. No public mirror is selected by
default. `LIUXIN_LIVE_GUTENBERG_BOOK_ID` optionally selects a canonical numeric
ebook ID; the default is **1**, a small text. This is a manual smoke test, not a
scheduled CI job.

Each run permits exactly one RDF GET and one advertised generated-text GET.
A worker-local audit hook refuses extra urllib requests, including redirects and
retries. RDF is capped at 256 KiB and text at 2 MiB, each with at most one extra
byte to detect overflow. The mirror timeout is 15 seconds per network operation;
the parent kills the worker after 90 seconds, including DNS or slow-response
stalls. This audit hook bounds this trusted adapter's urllib traffic; it is not a
sandbox for arbitrary plugin code.

The probe imports the single record, checks lookup/search/enumeration/assets,
then uses ProviderRegistry and the example acquisition command to publish the
text through FilesystemStore. It checks the observed size, SHA-256 receipt and
Gutenberg text header. Downloads and the local catalogue stay in pytest's
temporary directory; no full export is downloaded and no canonical library is
modified. Guard tests and a local-server rehearsal exercise the same worker,
including refused redirects and failed publication after a stale-size response.

Earlier live attempts on 2026-11-28 received HTTP 503 from the main RDF endpoint
and a mirror timeout. See the [Provider validation notes](https://github.com/ajCameron/LiuXin-alpha/blob/c791c540feb77a48b07a8dc67165df4b6cefa00c/dev-docs/providers/README.md)
for subsequent results. A successful single-book probe does not establish
full-size official-corpus import coverage or compatibility with every mirror.

## Core preferences context

With the corresponding LiuXin host, this plugin supports the scoped preferences
context before factory initialization and during refresh. The installed descriptor
explicitly allows the shared `network_timeout` application setting; it supplies the
timeout default when present, and a named plugin profile can override it. Managed
workers retain the captured timeout, profile and configuration revision. Standalone
explicit options retain the 30-second default and cannot persist preference edits.
The example uses `plugins.preferences` contracts and does not import Core assembly
or a global application preference store.

## Test cleanup

Install the pinned `liuxin-testing` helper wheel (or the sibling LiuXin-testing
checkout with its `pytest` extra) into the test interpreter, then install
`requirements-testing.txt`. Both nested and repository-root pytest runs load its
cleanup plugin explicitly. Prefer `python -m liuxin_testing run -- python -m pytest`
for worker supervision as well as scratch ownership.
