"""Passive specifications; each factory owns one configured catalogue."""

from collections.abc import Callable, Generator, Mapping
from contextlib import AbstractContextManager, contextmanager

from LiuXin_alpha.plugins.provider_host import ProviderPlugin
from LiuXin_alpha.providers.api import ProviderAPI

from .provider import BnFProvider, CatalogueProvider, DNBProvider, LoCCatalogueProvider


def _factory(
    cls: type[CatalogueProvider],
) -> Callable[[str, Mapping[str, object]], AbstractContextManager[ProviderAPI]]:
    @contextmanager
    def open_provider(
        provider_id: str, options: Mapping[str, object]
    ) -> Generator[ProviderAPI]:
        yield cls(provider_id, options)

    return open_provider


dnb = ProviderPlugin("dnb", _factory(DNBProvider))
bnf = ProviderPlugin("bnf", _factory(BnFProvider))
loc_catalogue = ProviderPlugin("loc-catalogue", _factory(LoCCatalogueProvider))
