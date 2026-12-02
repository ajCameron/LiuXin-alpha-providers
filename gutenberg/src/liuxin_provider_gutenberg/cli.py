"""Explicit catalogue build, offline browsing and selected-file acquisition."""

import argparse
import hashlib
import json
from contextlib import ExitStack
from dataclasses import asdict
from pathlib import Path

from LiuXin_alpha.plugins.provider_host import (
    ProviderConfiguration,
    open_provider_plugins,
)
from LiuXin_alpha.providers.api import ProviderAssetRef, ProviderRecordRef
from LiuXin_alpha.providers.registry import ProviderRegistry

from .catalogue import build_catalogue


def fetch(
    registry: ProviderRegistry, ref: ProviderAssetRef, destination: Path
) -> dict[str, object]:
    """Stream into a staged Store write; never overwrite an existing destination.

    This small local example has no automatic retry, resume or canonical Catalog
    promotion. It returns observed SHA-256/size and source identity for the caller.
    A production acquisition job should persist those receipts and its job state.
    """
    from LiuXin_alpha.storage.stores.filesystem import FilesystemStore

    store = FilesystemStore(destination.parent)
    digest = hashlib.sha256()
    size = 0
    try:
        store.startup()
        with ExitStack() as reading:
            source = reading.enter_context(registry.open_asset(ref))
            with store.begin_write(
                store.location(destination.name), expected_size=source.asset.size_bytes
            ) as session:
                while chunk := source.reader.read(1024 * 1024):
                    digest.update(chunk)
                    size += len(chunk)
                    remaining = chunk
                    while remaining:
                        accepted = session.write(remaining)
                        if not 0 < accepted <= len(remaining):
                            raise RuntimeError(
                                "Destination made invalid write progress."
                            )
                        remaining = remaining[accepted:]
                # Source cleanup must succeed before publishing the destination.
                reading.close()
                session.commit()
    finally:
        store.close()
    return {
        "source": asdict(ref),
        "destination": str(destination),
        "size_bytes": size,
        "sha256": digest.hexdigest(),
    }


def main(argv: list[str] | None = None) -> int:
    """Run the standalone package command; installing alone opens no sources."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    build = commands.add_parser(
        "build-catalogue", help="Import a downloaded RDF tar archive"
    )
    build.add_argument("archive", type=Path)
    build.add_argument("destination", type=Path)
    for name in ("search", "assets", "fetch"):
        command = commands.add_parser(name)
        command.add_argument("--catalogue", required=True)
        command.add_argument("--provider-id", default="gutenberg-local")
        command.add_argument("--main-mirror")
        command.add_argument("--generated-mirror")
        command.add_argument(
            "value",
            help={
                "search": "Literal search text",
                "assets": "Gutenberg ebook ID",
                "fetch": "Asset ID from assets output",
            }[name],
        )
        if name == "fetch":
            command.add_argument("destination", type=Path)
        else:
            command.add_argument("--limit", type=int, default=20)
    args = parser.parse_args(argv)
    if args.command == "build-catalogue":
        print(json.dumps({"records": build_catalogue(args.archive, args.destination)}))
        return 0
    config = ProviderConfiguration(
        "gutenberg",
        args.provider_id,
        {
            "catalogue": args.catalogue,
            "main_mirror": args.main_mirror,
            "generated_mirror": args.generated_mirror,
        },
    )
    with open_provider_plugins([config]) as providers:
        registry = ProviderRegistry(providers)
        if args.command == "search":
            result = asdict(
                registry.search(args.provider_id, args.value, limit=args.limit)
            )
        elif args.command == "assets":
            result = asdict(
                registry.assets(
                    ProviderRecordRef(args.provider_id, "ebook", args.value),
                    limit=args.limit,
                )
            )
        else:
            result = fetch(
                registry,
                ProviderAssetRef(args.provider_id, args.value),
                args.destination,
            )
        print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
