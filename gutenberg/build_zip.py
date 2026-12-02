"""Build the optional legacy ZIP wrapper from the same independent package code."""

import argparse
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

WRAPPER = '''"""Optional LiuXin ZIP adapter for the Gutenberg Python package."""
from LiuXin_alpha.plugins.base import Plugin
from .liuxin_provider_gutenberg.plugin import plugin

class GutenbergPlugin(Plugin):
    name = "Gutenberg Provider"
    description = "Foreign Gutenberg metadata and selected file access"
    version = (0, 1, 0)
    supported_platforms = ["windows", "osx", "linux"]

    def provider_plugins(self):
        return (plugin,)
'''


def build_zip(destination: Path) -> None:
    """Package source and attribution without vendoring the LiuXin host namespace."""
    root = Path(__file__).parent
    with ZipFile(destination, "w", ZIP_DEFLATED) as archive:
        archive.writestr("__init__.py", WRAPPER)
        archive.writestr("plugin-import-name-gutenberg_provider.txt", "")
        for path in sorted((root / "src").rglob("*")):
            if path.is_file() and (path.suffix == ".py" or path.name == "py.typed"):
                archive.write(path, str(path.relative_to(root / "src")))
        for name in ("LICENSE", "README.md"):
            archive.write(root / name, name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    build_zip(parser.parse_args().destination)
