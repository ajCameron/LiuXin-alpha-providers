"""Explicit, read-only calibre snapshots. No calibre runtime code is imported."""

import json
import os
import tempfile
from collections.abc import Callable, Iterator, Mapping
from dataclasses import asdict
from pathlib import Path
from typing import Any

from LiuXin_alpha.metadata.providers.files import (
    MetadataStream,
    file_asset,
    file_revision,
    metadata_claims,
    open_confined,
    open_files,
)
from LiuXin_alpha.plugins.provider_host import ProviderPlugin
from LiuXin_alpha.providers.api import (
    ExternalAssetDescriptor,
    MetadataClaim,
    ProviderRecordRef,
    ProviderUnavailable,
    RecordRelation,
    SourceRecord,
)
from LiuXin_alpha.providers.index import build_index
from LiuXin_alpha.providers.json_values import mapping, revision


def _quiescent(root: Path) -> None:
    for name in ("metadata.db-wal", "metadata.db-journal"):
        path = root / name
        if path.is_symlink() or (path.exists() and path.stat().st_size):
            raise ProviderUnavailable(
                "Close calibre and checkpoint/export the library before refreshing; an active journal was found."
            )


def refresh(
    provider_id: str,
    options: Mapping[str, object],
    destination: Path,
    check: Callable[[], None] = lambda: None,
) -> str:
    """Copy a quiescent database outside its library, then build an atomic index."""
    from LiuXin_alpha.utils.calibre_compat.calibre_database_emulation import (
        CalibreDB,
        CalibreLibraryPaths,
        CalibreReader,
        CalibreVersionPolicy,
    )

    root = Path(str(options["root"])).resolve(strict=True)
    if destination.resolve().is_relative_to(root):
        raise ValueError("Provider state must be outside the calibre library.")
    mode = options.get("mode", "database")
    if mode == "opf":
        return _build_opf(provider_id, root, destination, check)
    if mode != "database":
        raise ValueError("calibre mode must be database or opf.")
    _quiescent(root)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix=".calibre-source-", dir=destination.parent
    ) as temporary:
        copied = Path(temporary) / "metadata.db"
        with (
            open_confined(root, "metadata.db") as original,
            copied.open("wb") as output,
        ):
            before = file_revision(os.fstat(original.fileno()))
            while chunk := original.read(1024 * 1024):
                check()
                output.write(chunk)
            if before != file_revision(os.fstat(original.fileno())):
                raise ProviderUnavailable("calibre database changed while copying.")
        _quiescent(root)
        db = CalibreDB(CalibreLibraryPaths(root, copied))
        schema = db.schema_info(
            best_effort=False,
            version_policy=CalibreVersionPolicy(
                allow_newer_user_version=False, allow_application_id_mismatch=False
            ),
        )
        reader = CalibreReader(db)
        definitions = reader.custom_columns(best_effort=False)
        definition_refs = {
            d.label: ProviderRecordRef(provider_id, "custom-column", str(d.num))
            for d in definitions
        }

        def records() -> Iterator[
            tuple[SourceRecord, tuple[ExternalAssetDescriptor, ...]]
        ]:
            for definition in definitions:
                check()
                ref = definition_refs[definition.label]
                payload = asdict(definition)
                yield (
                    SourceRecord(
                        ref,
                        (
                            MetadataClaim(
                                "definition", json.dumps(payload, sort_keys=True)
                            ),
                            MetadataClaim("label", definition.label),
                            MetadataClaim("datatype", definition.datatype),
                        ),
                        revision=revision(payload),
                    ),
                    (),
                )
            conn = db.connect()
            try:
                # One streaming cursor preserves fields not projected by the compatibility reader.
                raw_rows = iter(conn.execute("SELECT * FROM books ORDER BY id"))
                raw = next(raw_rows, None)
                tables = {
                    row[0]
                    for row in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'"
                    )
                }
                publishers: Iterator[Any] = (
                    iter(
                        conn.execute(
                            "SELECT l.book,p.name FROM books_publishers_link l JOIN publishers p ON p.id=l.publisher ORDER BY l.book,p.name"
                        )
                    )
                    if {"books_publishers_link", "publishers"} <= tables
                    else iter(())
                )
                publisher = next(publishers, None)
                for book in reader.iter_book_payloads(
                    batch_size=250,
                    filesystem_reconcile=False,
                    strict_paths=True,
                    best_effort=False,
                ):
                    check()
                    ref = ProviderRecordRef(
                        provider_id, "book", str(book.calibre_book_id)
                    )
                    base_fields, identifiers = metadata_claims(
                        book.to_dict(), "calibre:book/" + ref.external_id
                    )
                    fields = list(base_fields)
                    relations = []
                    while (
                        publisher is not None
                        and int(publisher[0]) < book.calibre_book_id
                    ):
                        publisher = next(publishers, None)
                    while (
                        publisher is not None
                        and int(publisher[0]) == book.calibre_book_id
                    ):
                        fields.append(MetadataClaim("publisher", str(publisher[1])))
                        publisher = next(publishers, None)
                    while raw is not None and int(raw["id"]) < book.calibre_book_id:
                        raw = next(raw_rows, None)
                    if raw is not None and int(raw["id"]) == book.calibre_book_id:
                        fields.append(
                            MetadataClaim(
                                "calibre.book-row",
                                json.dumps(dict(raw), sort_keys=True),
                            )
                        )
                    if book.comments_html is not None:
                        fields.append(MetadataClaim("description", book.comments_html))
                    if book.series is not None:
                        fields.append(
                            MetadataClaim(
                                "calibre.series",
                                json.dumps(book.series.to_dict(), sort_keys=True),
                            )
                        )
                    for label, value in book.custom_values.items():
                        # Labels and arbitrary custom JSON remain foreign data;
                        # they are never turned into native schema definitions.
                        key = label.removeprefix("#")
                        if key in definition_refs:
                            relations.append(
                                RecordRelation("custom-column", definition_refs[key])
                            )
                            field = "calibre.custom." + definition_refs[key].external_id
                            values = (
                                value if isinstance(value, (list, tuple)) else [value]
                            )
                            for item in values:
                                if type(item) in (str, int, float, bool):
                                    fields.append(MetadataClaim(field, item))
                        fields.append(
                            MetadataClaim(
                                "calibre.custom-value",
                                json.dumps(
                                    {"label": label, "value": value},
                                    sort_keys=True,
                                    default=str,
                                ),
                            )
                        )
                    assets = []
                    candidates = [(f.file_path, "publication") for f in book.formats]
                    if book.cover_path:
                        candidates.append((book.cover_path, "cover"))
                    for path, role in candidates:
                        relative = path.relative_to(root).as_posix()
                        if not path.exists():
                            fields.append(
                                MetadataClaim("calibre.missing-file", relative)
                            )
                            continue
                        assets.append(file_asset(root, path, ref, role))
                    source_revision = revision(
                        [before, book.to_dict(), [a.revision for a in assets]]
                    )
                    yield (
                        SourceRecord(
                            ref,
                            tuple(fields),
                            identifiers,
                            tuple(relations),
                            source_revision,
                            "calibre:book/" + ref.external_id,
                        ),
                        tuple(assets),
                    )
            finally:
                conn.close()
            _quiescent(root)
            with open_confined(root, "metadata.db") as original:
                if before != file_revision(os.fstat(original.fileno())):
                    raise ProviderUnavailable(
                        "calibre database changed during snapshot construction."
                    )

        return build_index(
            destination,
            records(),
            kind="calibre",
            metadata={
                "root": str(root),
                "mode": "database",
                "user_version": str(schema.user_version),
            },
        )


def _build_opf(
    provider_id: str, root: Path, destination: Path, check: Callable[[], None]
) -> str:
    """Explicit OPF-only collections use relative sidecar identities, not invented DB IDs."""
    from LiuXin_alpha.metadata.file_sources import get_metadata
    from LiuXin_alpha.metadata.providers.files import DEFAULT_EXTENSIONS

    def records() -> Iterator[tuple[SourceRecord, tuple[ExternalAssetDescriptor, ...]]]:
        for directory, directories, names in os.walk(root, followlinks=False):
            check()
            directories[:] = sorted(
                d for d in directories if not (Path(directory) / d).is_symlink()
            )
            if "metadata.opf" not in names:
                continue
            path = Path(directory) / "metadata.opf"
            relative = path.relative_to(root).as_posix()
            ref = ProviderRecordRef(provider_id, "opf-book", relative)
            sidecar = file_asset(root, path, ref, "metadata")
            with open_confined(root, relative) as stream:
                data = get_metadata(MetadataStream(stream, path.name), force_type="opf")
                fields, ids = metadata_claims(
                    data,
                    "file:" + relative,
                )
                if file_revision(os.fstat(stream.fileno())) != sidecar.revision:
                    raise ProviderUnavailable("OPF changed during extraction.")
            assertions = list(fields)
            relations = []
            custom_reader = getattr(data, "get_all_user_metadata", None)
            custom = mapping(custom_reader(True)) if callable(custom_reader) else {}
            for label, definition in custom.items():
                foreign = json.loads(json.dumps(definition, default=str))
                definition_ref = ProviderRecordRef(
                    provider_id, "opf-custom-column", relative + ":" + label
                )
                definition_data = {
                    key: value
                    for key, value in foreign.items()
                    if key not in ("#value#", "#extra#")
                }
                yield (
                    SourceRecord(
                        definition_ref,
                        (
                            MetadataClaim(
                                "definition",
                                json.dumps(definition_data, sort_keys=True),
                            ),
                        ),
                        revision=revision(definition_data),
                    ),
                    (),
                )
                relations.append(RecordRelation("custom-column", definition_ref))
                assertions.append(
                    MetadataClaim(
                        "calibre.custom-value",
                        json.dumps(
                            {"label": label, "definition_and_value": foreign},
                            sort_keys=True,
                        ),
                    )
                )
            assets = [sidecar]
            for name in sorted(names):
                candidate = Path(directory) / name
                if name == "cover.jpg":
                    assets.append(file_asset(root, candidate, ref, "cover"))
                elif candidate.suffix.lower().lstrip(".") in DEFAULT_EXTENSIONS:
                    assets.append(file_asset(root, candidate, ref, "publication"))
            yield (
                SourceRecord(
                    ref,
                    tuple(assertions),
                    ids,
                    tuple(relations),
                    revision=revision([a.revision for a in assets]),
                ),
                tuple(assets),
            )

    return build_index(
        destination,
        records(),
        kind="calibre",
        metadata={"root": str(root), "mode": "opf"},
    )


plugin = ProviderPlugin("calibre", open_files, refresh=refresh)
