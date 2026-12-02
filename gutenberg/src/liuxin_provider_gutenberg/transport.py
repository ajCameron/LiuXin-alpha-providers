"""Map known Gutenberg file identities onto explicitly configured mirrors."""

import re
from http.client import HTTPMessage, HTTPResponse
from typing import IO, cast
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from LiuXin_alpha.providers.api import (
    ProviderAssetNotFound,
    ProviderUnavailable,
    ProviderUnsupported,
)

# Gutenberg's generated-format aliases. Unknown aliases are advertised but never
# guessed or followed through the human-facing main website.
GENERATED = {
    "epub3.images": "pg{id}-images-3.epub",
    "epub.images": "pg{id}-images.epub",
    "epub.noimages": "pg{id}.epub",
    "kindle.images": "pg{id}-images.mobi",
    "kindle.noimages": "pg{id}.mobi",
    "txt.utf-8": "pg{id}.txt",
    "html.images": "pg{id}-images.html",
    "html.noimages": "pg{id}.html",
}


def mirror_root(value: str | None) -> str | None:
    """Validate an operator-selected HTTP(S) collection root, without a probe."""
    if value is None:
        return None
    parsed = urlsplit(value)
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or any(ord(c) < 33 for c in value)
    ):
        raise ValueError(
            "Mirror root must be an HTTP(S) URL without credentials, query or fragment."
        )
    if parsed.hostname.lower().rstrip(".") in (
        "gutenberg.org",
        "www.gutenberg.org",
        "dev.gutenberg.org",
    ):
        raise ValueError("Use a Gutenberg mirror, not the human-facing main website.")
    return value.rstrip("/") + "/"


def asset_url(uri: str, book_id: int, main: str | None, generated: str | None) -> str:
    """Resolve a known catalogue URI inside one configured collection root.

    ``main`` points to the digit-tree collection root; ``generated`` points to
    the directory containing numbered ebook folders (usually cache/epub/).
    Source URIs never choose a destination host or supply URL credentials.
    """
    source = urlsplit(uri)
    if (
        source.scheme not in ("http", "https")
        or source.netloc not in ("www.gutenberg.org", "gutenberg.org")
        or source.query
        or source.fragment
    ):
        raise ProviderUnsupported("Asset has no supported Gutenberg mirror mapping.")
    path = source.path
    decoded = unquote(path)
    if (
        "\\" in decoded
        or any(p in (".", "..") for p in decoded.split("/"))
        or any(ord(c) < 32 for c in decoded)
        or "%" in decoded
    ):
        raise ProviderUnsupported("Asset has an unsafe source path.")
    base: str | None = None
    relative: str | None = None
    if path.startswith(f"/files/{book_id}/"):
        base = main
        digits = "/".join(str(book_id)[:-1]) or "0"
        relative = f"{digits}/{book_id}/" + path.split("/", 3)[3]
    else:
        for prefix in ("/cache/epub/", "/cache/generated/"):
            if path.startswith(f"{prefix}{book_id}/"):
                base, relative = generated, path[len(prefix) :]
                break
        alias = re.fullmatch(rf"/ebooks/{book_id}\.([a-z0-9.-]+)", path)
        if alias and alias[1] in GENERATED:
            base = generated
            relative = f"{book_id}/" + GENERATED[alias[1]].format(id=book_id)
    if not base or not relative:
        raise ProviderUnsupported(
            "Configure the appropriate mirror collection for this asset format."
        )
    return base + relative


class _MirrorRedirects(HTTPRedirectHandler):
    """Keep redirects on the configured mirror origin and collection prefix."""

    def __init__(self, root: str) -> None:
        self.root = urlsplit(root)

    def redirect_request(
        self,
        req: Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: HTTPMessage,
        newurl: str,
    ) -> Request | None:
        target = urlsplit(urljoin(req.full_url, newurl))
        decoded = unquote(target.path)
        if (
            (target.scheme, target.netloc) != (self.root.scheme, self.root.netloc)
            or not target.path.startswith(self.root.path)
            or target.query
            or target.fragment
            or "\\" in decoded
            or "%" in decoded
            or any(part in (".", "..") for part in decoded.split("/"))
        ):
            raise ProviderUnavailable(
                "Mirror redirected outside its configured collection."
            )
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def open_response(url: str, root: str, timeout: float) -> HTTPResponse:
    """Open one identity-encoded response; no retries or unrelated source probing."""
    request = Request(
        url,
        headers={
            "User-Agent": "liuxin-provider-gutenberg/0.1.0",
            "Accept-Encoding": "identity",
        },
    )
    try:
        response = build_opener(_MirrorRedirects(root)).open(request, timeout=timeout)
    except HTTPError as exc:
        exc.close()
        if exc.code in (404, 410):
            raise ProviderAssetNotFound(
                "Asset is absent from the configured mirror."
            ) from exc
        raise ProviderUnavailable("Mirror could not serve this asset.") from exc
    except (URLError, OSError, ValueError) as exc:
        raise ProviderUnavailable("Mirror connection failed.") from exc
    if (
        response.status != 200
        or response.headers.get("Content-Encoding", "identity") != "identity"
    ):
        response.close()
        raise ProviderUnavailable("Mirror returned an unexpected representation.")
    return cast(HTTPResponse, response)
