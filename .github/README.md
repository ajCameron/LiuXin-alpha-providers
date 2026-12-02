# Provider CI

Adapted from LiuXin-alpha's `.github/workflows/tests-on-push.yml`,
`trufflehog.yml` and `spdx.yml`. The host's database, cache, format-conversion
and live-storage lanes stay in the host repository.

Pushes, pull requests and manual runs build all seven wheels and run this
repository's tests against the installed packages. The installed-bundle test is
enabled explicitly and launches Python with isolated imports. Public provider
probes stay disabled; local loopback HTTP fixtures still run. Wheels and JUnit
results are retained for seven days, without publishing packages to an index.

The host is checked out at `LIUXIN_HOST_REF` in `tests-on-push.yml`, currently
`c791c540feb77a48b07a8dc67165df4b6cefa00c`, and built as a wheel. This keeps the
host contract reproducible and avoids depending on a developer checkout or an
older package-index build. Update that pin deliberately when adopting host API
changes. No credentials are needed to read the public host repository.

The quality job checks Ruff formatting, lint and Python syntax using LiuXin's
Python 3.14 / Ruff 0.16.5 toolchain. `Tests Passed` requires both test jobs to
succeed, including on pushes. TruffleHog is a separate push/PR/manual check.
Workflows use read-only repository permissions and do not persist checkout tokens.

The inherited REUSE SPDX audit remains manually dispatched. Imported files do
not yet have complete per-file REUSE metadata, so this is an audit rather than
a passing merge check. The inherited workflow attribution and BSD-2-Clause
licence are retained; provider packages remain GPL-3.0-only.

For local checks, install the host and providers as described in the root README,
then run:

```sh
python -m pip install -r requirements-ci.txt
ruff format --config ruff.toml --check .
ruff check --config ruff.toml .
LIUXIN_PROVIDER_INSTALLED_PYTHON="$(command -v python)" python -m pytest -q
```
