"""A pinned local catalogue with optional, explicit streaming from a mirror."""

import json
import math
import sqlite3
import threading
from collections.abc import Callable, Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from LiuXin_alpha.providers.api import (
    BaseProvider,
    ExternalAssetDescriptor,
    ExternalIdentifier,
    ExternalLocation,
    MetadataClaim,
    Operation,
    ProviderAssetNotFound,
    ProviderAssetRef,
    ProviderAssetStream,
    ProviderCapabilities,
    ProviderCursor,
    ProviderCursorError,
    ProviderDescription,
    ProviderPage,
    ProviderRecordNotFound,
    ProviderRecordRef,
    ProviderUnavailable,
    SourceRecord,
)
from LiuXin_alpha.providers.api.models import page_size, text
from LiuXin_alpha.providers.http import HttpByteReader
from LiuXin_alpha.providers.paging import check_cursor, request_scope

from .catalogue import CATALOGUE_FORMAT, SCHEMA_VERSION, CatalogueAsset, CatalogueRecord
from .transport import asset_url, mirror_root, open_response


class GutenbergProvider(BaseProvider):
    """Keep one SQLite snapshot open; serialize local reads and close explicitly.

    Search is a literal, Unicode-casefolded substring over metadata text, not SQL
    or a query language. Numeric Gutenberg IDs are ebook records, not inferred
    canonical Works. Recompose after catalogue refresh to see the new snapshot.
    """

    def __init__(
        self,
        provider_id: str,
        catalogue: Path,
        *,
        main_mirror: str | None = None,
        generated_mirror: str | None = None,
        timeout: float = 30.0,
    ) -> None:
        self._main = mirror_root(main_mirror)
        self._generated = mirror_root(generated_mirror)
        if isinstance(timeout, bool) or not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("timeout must be positive and finite.")
        self._timeout = timeout
        self._lock = threading.RLock()
        self._connection = sqlite3.connect(
            Path(catalogue).resolve().as_uri() + "?mode=ro",
            uri=True,
            check_same_thread=False,
        )
        try:
            self._connection.execute("PRAGMA query_only=ON")
            metadata = dict(self._connection.execute("SELECT key, value FROM metadata"))
            if (
                metadata.get("format") != CATALOGUE_FORMAT
                or metadata.get("schema") != SCHEMA_VERSION
            ):
                raise ValueError("Unsupported Gutenberg catalogue schema; rebuild it.")
            self._description = ProviderDescription(
                provider_id,
                "gutenberg",
                "Project Gutenberg",
                ProviderCapabilities(
                    lookup=True,
                    search=True,
                    enumerate_records=True,
                    assets=True,
                    remote=bool(self._main or self._generated),
                    open_asset=bool(self._main or self._generated),
                ),
                metadata["snapshot"],
            )
        except BaseException:
            self._connection.close()
            raise

    @property
    def description(self) -> ProviderDescription:
        """Describe this configured instance without I/O."""
        return self._description

    def close(self) -> None:
        """Release the pinned catalogue; finish open asset contexts first."""
        with self._lock:
            self._connection.close()

    def _rows(
        self, sql: str, parameters: tuple[object, ...] = ()
    ) -> list[tuple[Any, ...]]:
        with self._lock:
            return self._connection.execute(sql, parameters).fetchall()

    def _record(self, payload: str) -> SourceRecord:
        record: CatalogueRecord = json.loads(payload)
        ref = ProviderRecordRef(
            self.description.provider_id, "ebook", str(record["id"])
        )
        uri = f"https://www.gutenberg.org/ebooks/{ref.external_id}"
        return SourceRecord(
            ref,
            tuple(
                MetadataClaim(field, value, source_uri=uri)
                for field, value in record["claims"]
            ),
            (ExternalIdentifier("gutenberg", ref.external_id),),
            revision=record["revision"],
            source_uri=uri,
        )

    def _asset(self, book: int, payload: str) -> ExternalAssetDescriptor:
        data: CatalogueAsset = json.loads(payload)
        return ExternalAssetDescriptor(
            ProviderAssetRef(self.description.provider_id, data["uri"]),
            ProviderRecordRef(self.description.provider_id, "ebook", str(book)),
            size_bytes=data["size"],
            locations=(ExternalLocation(urlsplit(data["uri"]).scheme, data["uri"]),),
            suggested_filename=urlsplit(data["uri"]).path.rsplit("/", 1)[-1],
            media_type=data["media_type"],
        )

    def get_record(self, ref: ProviderRecordRef) -> SourceRecord:
        """Retrieve exactly one source ebook; numeric identity spelling is canonical."""
        if (
            ref.provider_id != self.description.provider_id
            or ref.kind != "ebook"
            or not ref.external_id.isascii()
            or not ref.external_id.isdecimal()
            or len(ref.external_id) > 12
            or str(int(ref.external_id)) != ref.external_id
        ):
            raise ProviderRecordNotFound("Unknown Gutenberg ebook identity.")
        rows = self._rows(
            "SELECT payload FROM records WHERE id=?", (int(ref.external_id),)
        )
        if not rows:
            raise ProviderRecordNotFound("Ebook is absent from this catalogue.")
        return self._record(rows[0][0])

    def _page[T: SourceRecord | ExternalAssetDescriptor](
        self,
        operation: Operation,
        scope: str,
        cursor: ProviderCursor | None,
        limit: int,
        condition: str = "1",
        parameters: tuple[object, ...] = (),
        *,
        decode: Callable[[tuple[Any, ...]], T],
        assets: bool = False,
    ) -> ProviderPage[T]:
        page_size(limit)
        snapshot = self.description.snapshot_id
        assert snapshot is not None
        check_cursor(
            cursor,
            provider_id=self.description.provider_id,
            operation=operation,
            scope=scope,
            snapshot_id=snapshot,
        )
        table = "assets" if assets else "records"
        after = "" if assets else 0
        if cursor is not None:
            if assets:
                after = cursor.token
            else:
                if (
                    not cursor.token.isascii()
                    or not cursor.token.isdecimal()
                    or len(cursor.token) > 12
                    or str(int(cursor.token)) != cursor.token
                ):
                    raise ProviderCursorError("Invalid Gutenberg continuation key.")
                after = int(cursor.token)
            if not self._rows(
                f"SELECT 1 FROM {table} WHERE ({condition}) AND id=?",
                (*parameters, after),
            ):
                raise ProviderCursorError(
                    "Continuation key is absent from this request."
                )
        columns = "id, book, payload" if assets else "id, payload"
        rows = self._rows(
            f"SELECT {columns} FROM {table} WHERE ({condition}) AND id>? ORDER BY id LIMIT ?",
            (*parameters, after, limit + 1),
        )
        more = len(rows) > limit
        rows = rows[:limit]
        items = tuple(decode(row) for row in rows)
        next_cursor = (
            ProviderCursor(
                self.description.provider_id,
                snapshot,
                operation,
                scope,
                str(rows[-1][0]),
            )
            if more
            else None
        )
        return ProviderPage(
            self.description.provider_id,
            items,
            "more" if more else "complete",
            snapshot,
            next_cursor,
        )

    def search(
        self, query: str, *, cursor: ProviderCursor | None = None, limit: int = 100
    ) -> ProviderPage[SourceRecord]:
        """Search literal metadata text; SQL metacharacters have no special meaning."""
        text(query, "query")
        return self._page(
            "search",
            request_scope(query),
            cursor,
            limit,
            "instr(search, ?) > 0",
            (query.casefold(),),
            decode=lambda row: self._record(row[1]),
        )

    def lookup(
        self,
        identifier: ExternalIdentifier,
        *,
        cursor: ProviderCursor | None = None,
        limit: int = 100,
    ) -> ProviderPage[SourceRecord]:
        """Match the Gutenberg identifier namespace exactly."""
        value = identifier.value
        valid = (
            identifier.namespace == "gutenberg"
            and value.isascii()
            and value.isdecimal()
            and len(value) <= 12
            and str(int(value)) == value
        )
        return self._page(
            "lookup",
            request_scope(identifier.namespace, value),
            cursor,
            limit,
            "id=?" if valid else "0",
            (int(value),) if valid else (),
            decode=lambda row: self._record(row[1]),
        )

    def enumerate_records(
        self, *, cursor: ProviderCursor | None = None, limit: int = 100
    ) -> ProviderPage[SourceRecord]:
        """Traverse ebooks by numeric Gutenberg ID within this pinned snapshot."""
        return self._page(
            "enumerate_records",
            request_scope(),
            cursor,
            limit,
            decode=lambda row: self._record(row[1]),
        )

    def assets(
        self,
        ref: ProviderRecordRef,
        *,
        cursor: ProviderCursor | None = None,
        limit: int = 100,
    ) -> ProviderPage[ExternalAssetDescriptor]:
        """Advertise all formats; only configured mirror mappings can be opened."""
        self.get_record(ref)
        return self._page(
            "assets",
            request_scope(ref.kind, ref.external_id),
            cursor,
            limit,
            "book=?",
            (int(ref.external_id),),
            assets=True,
            decode=lambda row: self._asset(row[1], row[2]),
        )

    @contextmanager
    def open_asset(self, ref: ProviderAssetRef) -> Generator[ProviderAssetStream]:
        """Open a known asset and close the response even if the caller stops early."""
        rows = self._rows(
            "SELECT book, payload FROM assets WHERE id=?", (ref.external_id,)
        )
        if ref.provider_id != self.description.provider_id or not rows:
            raise ProviderAssetNotFound("Asset is absent from this catalogue.")
        book, payload = rows[0]
        asset = self._asset(book, payload)
        url = asset_url(ref.external_id, book, self._main, self._generated)
        root = (
            self._main if self._main and url.startswith(self._main) else self._generated
        )
        assert root is not None
        response = open_response(url, root, self._timeout)
        try:
            length = response.headers.get("Content-Length")
            if length is not None and asset.size_bytes is not None:
                if not length.isdecimal() or int(length) != asset.size_bytes:
                    raise ProviderUnavailable(
                        "Mirror file size differs from this catalogue snapshot."
                    )
            yield ProviderAssetStream(asset, HttpByteReader(response))
        finally:
            response.close()
