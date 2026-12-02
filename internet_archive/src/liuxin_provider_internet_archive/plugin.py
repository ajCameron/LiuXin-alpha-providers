"""Passive specification; selected factories own their source context."""

from collections.abc import Generator, Mapping
from contextlib import contextmanager

from LiuXin_alpha.plugins.provider_host import ProviderPlugin
from LiuXin_alpha.providers.api import ProviderAPI

from .provider import Provider


@contextmanager
def open_provider(
    provider_id: str, options: Mapping[str, object]
) -> Generator[ProviderAPI]:
    yield Provider(provider_id, options)


plugin = ProviderPlugin("internet-archive", open_provider)
