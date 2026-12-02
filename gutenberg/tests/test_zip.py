"""Exercise the optional artifact through the actual existing ZIP loader."""

import runpy
import sys
from pathlib import Path

from LiuXin_alpha.plugins.provider_host import (
    ProviderConfiguration,
    open_provider_plugins,
)
from LiuXin_alpha.plugins.zipplugin import loader
from LiuXin_alpha.providers.registry import ProviderRegistry


def test_zip_loads_the_same_factory_without_installing_a_python_package(
    catalogue, tmp_path, monkeypatch
):
    from LiuXin_alpha.plugins import provider_host

    monkeypatch.setattr(provider_host.metadata, "entry_points", lambda **kw: [])
    package = Path(__file__).resolve().parents[1]
    build_zip = runpy.run_path(str(package / "build_zip.py"))["build_zip"]
    artifact = tmp_path / "gutenberg.zip"
    build_zip(artifact)
    try:
        plugin_class = loader.load(str(artifact))
        plugin = plugin_class(str(artifact))
        plugin.initialize()
        with open_provider_plugins(
            [
                ProviderConfiguration(
                    "gutenberg", "zip-pg", {"catalogue": str(catalogue)}
                )
            ],
            zip_plugins=[plugin],
        ) as providers:
            result = ProviderRegistry(providers).search("zip-pg", "café")
            assert len(result.items) == 4
            assert result.items[0].ref.provider_id == "zip-pg"
    finally:
        loader.loaded_plugins.pop("gutenberg_provider", None)
        for name in tuple(sys.modules):
            if name.startswith("calibre_plugins.gutenberg_provider"):
                del sys.modules[name]
