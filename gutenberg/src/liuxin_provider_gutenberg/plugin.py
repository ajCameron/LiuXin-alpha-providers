"""Shared wheel/ZIP contribution; factories own all configured source lifetimes."""

from collections.abc import Callable, Generator, Mapping
from contextlib import contextmanager
from pathlib import Path

from LiuXin_alpha.plugins.preferences import CapturedPluginPreferences
from LiuXin_alpha.plugins.provider_host import ProviderPlugin
from LiuXin_alpha.providers.api import ProviderAPI

from .provider import GutenbergProvider


@contextmanager
def open_provider(
    provider_id: str, options: Mapping[str, object]
) -> Generator[ProviderAPI]:
    """Validate explicit settings, open one local snapshot and close it on exit."""
    unknown = options.keys() - {
        "catalogue",
        "main_mirror",
        "generated_mirror",
        "timeout",
        "rdf_archive",
    }
    if unknown:
        raise ValueError("Unknown Gutenberg provider options.")
    catalogue = options.get("catalogue")
    if not isinstance(catalogue, str) or not catalogue:
        raise ValueError("catalogue must be a local SQLite snapshot path.")
    main = options.get("main_mirror")
    generated = options.get("generated_mirror")
    if not (main is None or isinstance(main, str)) or not (
        generated is None or isinstance(generated, str)
    ):
        raise ValueError("Mirror options must be URLs.")
    timeout = options.get("timeout", 30.0)
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
        raise ValueError("timeout must be a number of seconds.")
    provider = GutenbergProvider(
        provider_id,
        Path(catalogue),
        main_mirror=main,
        generated_mirror=generated,
        timeout=float(timeout),
    )
    try:
        yield provider
    finally:
        provider.close()


def refresh(
    provider_id: str,
    options: Mapping[str, object],
    destination: Path,
    check: Callable[[], None] = lambda: None,
) -> str:
    """Import an explicitly configured local RDF export, without downloading it."""
    from .catalogue import build_catalogue

    archive = options.get("rdf_archive")
    if not isinstance(archive, str) or not archive:
        raise ValueError("Refresh requires a configured local rdf_archive.")
    build_catalogue(Path(archive), destination, check=check)
    with open_provider(
        provider_id, {**options, "catalogue": str(destination)}
    ) as provider:
        assert provider.description.snapshot_id is not None
        return provider.description.snapshot_id


@contextmanager
def open_with_preferences(
    provider_id: str,
    options: Mapping[str, object],
    preferences: CapturedPluginPreferences,
) -> Generator[ProviderAPI]:
    """Use the injected Core/captured view; no global preference imports or file writes."""
    # Runtime options include the resolved snapshot path; settings remain scoped
    # to this instance/profile, including when a queued job opens it much later.
    effective = {**options, "timeout": preferences.get("timeout", 30.0)}
    with open_provider(provider_id, effective) as provider:
        yield provider


def refresh_with_preferences(
    provider_id: str,
    options: Mapping[str, object],
    destination: Path,
    check: Callable[[], None],
    preferences: CapturedPluginPreferences,
) -> str:
    """Refresh with the same admitted settings context as ordinary source reads."""
    return refresh(
        provider_id,
        {**options, "timeout": preferences.get("timeout", 30.0)},
        destination,
        check,
    )


plugin = ProviderPlugin(
    "gutenberg",
    open_provider,
    api_version=1,
    refresh=refresh,
    context_factory=open_with_preferences,
    context_refresh=refresh_with_preferences,
)
