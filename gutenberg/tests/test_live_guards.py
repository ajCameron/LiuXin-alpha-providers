"""Offline regressions for the live test's gates and resource limits."""

import io

import pytest
from live_probe import LimitedReader, RequestBudget, settings


@pytest.mark.parametrize("flag", ["", "0", "false", "no", "enabled", "2"])
def test_live_flag_must_be_explicit(flag):
    # Even malformed mirror configuration is ignored until the network opt-in.
    assert (
        settings(
            {
                "LIUXIN_RUN_LIVE_PROVIDER_TESTS": flag,
                "LIUXIN_LIVE_GUTENBERG_GENERATED_MIRROR": "not a URL",
            }
        )
        is None
    )


def test_opted_in_missing_mirror_is_an_error():
    with pytest.raises(ValueError, match="MIRROR"):
        settings({"LIUXIN_RUN_LIVE_PROVIDER_TESTS": "1"})


@pytest.mark.parametrize(
    "mirror",
    [
        "https://www.gutenberg.org/cache/epub/",
        "https://user:secret@mirror.invalid/",
        "file:///tmp/",
    ],
)
def test_live_configuration_rejects_unsafe_roots(mirror):
    with pytest.raises(ValueError):
        settings(
            {
                "LIUXIN_RUN_LIVE_PROVIDER_TESTS": "1",
                "LIUXIN_LIVE_GUTENBERG_GENERATED_MIRROR": mirror,
            }
        )


@pytest.mark.parametrize("book", ["0", "01342", "../1342", "1342?x=y", "١٣٤٢"])
def test_live_configuration_rejects_noncanonical_ids(book):
    with pytest.raises(ValueError, match="ID"):
        settings(
            {
                "LIUXIN_RUN_LIVE_PROVIDER_TESTS": "1",
                "LIUXIN_LIVE_GUTENBERG_GENERATED_MIRROR": "https://mirror.invalid/generated/",
                "LIUXIN_LIVE_GUTENBERG_BOOK_ID": book,
            }
        )


def test_live_settings_normalize_explicit_configuration():
    assert settings(
        {
            "LIUXIN_RUN_LIVE_PROVIDER_TESTS": " YES ",
            "LIUXIN_LIVE_GUTENBERG_GENERATED_MIRROR": "https://mirror.invalid/generated",
        }
    ) == ("https://mirror.invalid/generated/", "1")


def test_request_budget_refuses_redirects_retries_and_extra_requests():
    budget = RequestBudget()
    budget.remaining.add("https://mirror.invalid/one.rdf")
    request = ("https://mirror.invalid/one.rdf", None, {}, "GET")
    budget("urllib.Request", request)
    for denied in (request, ("https://other.invalid/file", None, {}, "GET")):
        with pytest.raises(RuntimeError, match="unbudgeted"):
            budget("urllib.Request", denied)
    budget.remaining.add("https://mirror.invalid/book.txt")
    budget("urllib.Request", ("https://mirror.invalid/book.txt", None, {}, "GET"))
    budget.remaining.add("https://mirror.invalid/third")
    with pytest.raises(RuntimeError, match="unbudgeted"):
        budget("urllib.Request", ("https://mirror.invalid/third", None, {}, "GET"))
    assert budget.requests == 2


@pytest.mark.parametrize(
    "data,method", [(b"body", "GET"), (None, "POST"), (None, "HEAD")]
)
def test_request_budget_refuses_other_methods_and_bodies(data, method):
    budget = RequestBudget()
    budget.remaining.add("https://mirror.invalid/one.rdf")
    with pytest.raises(RuntimeError):
        budget("urllib.Request", ("https://mirror.invalid/one.rdf", data, {}, method))
    assert budget.requests == 0


def test_size_cap_bounds_reads_even_without_content_length():
    stream = io.BytesIO(b"x" * 100)
    reader = LimitedReader(stream, 10)
    assert reader.read(8) == b"x" * 8
    with pytest.raises(ValueError, match="budget"):
        reader.read(1024 * 1024)
    assert stream.tell() == 11
    with pytest.raises(ValueError):
        reader.read(1)
    assert stream.tell() == 11


def test_size_cap_allows_exact_size_and_eof():
    reader = LimitedReader(io.BytesIO(b"abc"), 3)
    assert reader.read(100) == b"abc"
    assert reader.read(100) == b""
