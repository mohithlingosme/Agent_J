"""SSRF-safe URL guard for any user-supplied research source URL (MB2-02).

The existing scraper talks to a fixed registry of publishers. Once the owner can add
research sources, a URL is user input, so every fetch must pass through here:

* only ``http`` and ``https``; no credentials in the URL; no non-web port;
* the hostname is resolved and **every** returned address must be globally routable
  (loopback, private, link-local, multicast, reserved and CGNAT addresses are refused);
* redirects are followed manually (max 3) and each hop is re-checked, so a public URL
  cannot bounce the request to an internal address;
* the response is capped in bytes and time and must be a text-like content type.

Errors raise :class:`UnsafeUrlError` with a short reason, never an HTML body.
"""

from __future__ import annotations

import ipaddress
import socket
from typing import Callable, Iterable
from urllib.parse import urljoin, urlsplit, urlunsplit

import requests

SCHEMES = frozenset({"http", "https"})
ALLOWED_PORTS = frozenset({None, 80, 443})
TEXT_TYPES = (
    "text/",
    "application/xml",
    "application/rss+xml",
    "application/atom+xml",
    "application/json",
    "application/xhtml+xml",
)
BLOCKED_HOSTNAMES = frozenset({"localhost", "localhost.localdomain", "ip6-localhost"})
BLOCKED_SUFFIXES = (".localhost", ".local", ".internal", ".home.arpa", ".lan", ".localdomain")
MAX_REDIRECTS = 3
DEFAULT_MAX_BYTES = 1_000_000
DEFAULT_TIMEOUT = 5.0


class UnsafeUrlError(ValueError):
    """A URL failed the SSRF guard; ``reason`` is safe to show to the owner."""

    def __init__(self, url: str, reason: str) -> None:
        self.url = url
        self.reason = reason
        super().__init__(f"{reason}")


def _default_resolver(host: str, port: int) -> list[str]:
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return [str(info[4][0]) for info in infos]


def _address_allowed(raw: str) -> bool:
    try:
        addr = ipaddress.ip_address(raw.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    return bool(addr.is_global) and not (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
    )


def check_url(
    url: str,
    *,
    resolve: bool = True,
    resolver: Callable[[str, int], Iterable[str]] | None = None,
) -> str:
    """Return a normalised URL or raise :class:`UnsafeUrlError`.

    ``resolve=False`` performs the syntax checks only (used when storing a source that
    may be offline at configuration time); every fetch calls it with resolution on.
    """
    text = str(url or "").strip()
    if not text:
        raise UnsafeUrlError(text, "URL is empty")
    if len(text) > 2048:
        raise UnsafeUrlError(text[:80], "URL is longer than 2048 characters")
    try:
        parts = urlsplit(text)
    except ValueError:
        raise UnsafeUrlError(text[:80], "URL could not be parsed") from None
    if parts.scheme.lower() not in SCHEMES:
        raise UnsafeUrlError(text[:80], "only http and https URLs are allowed")
    if parts.username or parts.password:
        raise UnsafeUrlError(text[:80], "URLs with embedded credentials are refused")
    host = (parts.hostname or "").lower().rstrip(".")
    if not host:
        raise UnsafeUrlError(text[:80], "URL has no hostname")
    try:
        port = parts.port
    except ValueError:
        raise UnsafeUrlError(text[:80], "URL has an invalid port") from None
    if port not in ALLOWED_PORTS:
        raise UnsafeUrlError(text[:80], "only default web ports are allowed")
    if host in BLOCKED_HOSTNAMES or host.endswith(BLOCKED_SUFFIXES):
        raise UnsafeUrlError(text[:80], "local hostnames are not fetchable")
    # An IP literal can be checked directly; a hostname must resolve to global IPs.
    try:
        literal = ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        literal = None
    if literal is not None:
        if not _address_allowed(str(literal)):
            raise UnsafeUrlError(text[:80], "private, loopback or reserved addresses are refused")
    elif resolve:
        lookup = resolver or _default_resolver
        try:
            addresses = list(lookup(host, port or (443 if parts.scheme.lower() == "https" else 80)))
        except OSError:
            raise UnsafeUrlError(text[:80], "hostname could not be resolved") from None
        if not addresses:
            raise UnsafeUrlError(text[:80], "hostname resolved to no address")
        for address in addresses:
            if not _address_allowed(str(address)):
                raise UnsafeUrlError(
                    text[:80], "hostname resolves to a private, loopback or reserved address"
                )
    netloc = host if port is None else f"{host}:{port}"
    return urlunsplit((parts.scheme.lower(), netloc, parts.path or "/", parts.query, ""))


def _content_type_ok(content_type: str) -> bool:
    value = (content_type or "").split(";", 1)[0].strip().lower()
    if not value:
        return True
    return any(value.startswith(prefix) for prefix in TEXT_TYPES)


def fetch(
    url: str,
    *,
    resolver: Callable[[str, int], Iterable[str]] | None = None,
    session: requests.Session | None = None,
    max_bytes: int = DEFAULT_MAX_BYTES,
    timeout: float = DEFAULT_TIMEOUT,
    max_redirects: int = MAX_REDIRECTS,
    user_agent: str = "LexBriefStudio/1.0 (+local research fetch)",
) -> dict[str, object]:
    """Fetch a user-supplied URL under the SSRF guard. Returns a small result dict."""
    getter = session.get if session is not None else requests.get
    current = check_url(url, resolver=resolver)
    hops = 0
    while True:
        response = getter(
            current,
            timeout=timeout,
            allow_redirects=False,
            stream=True,
            headers={"User-Agent": user_agent, "Accept": "application/rss+xml, application/atom+xml, application/xml, text/html, text/plain"},
        )
        try:
            status = int(getattr(response, "status_code", 0))
            if status in (301, 302, 303, 307, 308):
                location = (getattr(response, "headers", {}) or {}).get("Location") or ""
                if not location:
                    raise UnsafeUrlError(current, "redirect response had no Location header")
                if hops >= max_redirects:
                    raise UnsafeUrlError(current, f"more than {max_redirects} redirects")
                hops += 1
                current = check_url(urljoin(current, location), resolver=resolver)
                continue
            headers = getattr(response, "headers", {}) or {}
            content_type = str(headers.get("content-type", "") or "")
            if not _content_type_ok(content_type):
                raise UnsafeUrlError(current, f"content type {content_type.split(';')[0]!r} is not text")
            chunks: list[bytes] = []
            total = 0
            truncated = False
            for chunk in response.iter_content(chunk_size=16384):
                if not chunk:
                    continue
                total += len(chunk)
                if total > max_bytes:
                    chunks.append(chunk[: max(0, len(chunk) - (total - max_bytes))])
                    truncated = True
                    break
                chunks.append(chunk)
            body = b"".join(chunks)
            encoding = getattr(response, "encoding", None) or "utf-8"
            try:
                text = body.decode(encoding, errors="replace")
            except LookupError:
                text = body.decode("utf-8", errors="replace")
            return {
                "url": current,
                "status_code": status,
                "content_type": content_type,
                "text": text,
                "truncated": truncated,
                "bytes": len(body),
            }
        finally:
            close = getattr(response, "close", None)
            if callable(close):
                close()
