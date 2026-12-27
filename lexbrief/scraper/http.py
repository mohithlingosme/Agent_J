"""Polite HTTP access for LexBrief scrapers.

One session per source run, a clear User-Agent, a minimum gap between requests,
bounded retries with backoff, and a hard response-size cap. The cap matters on the
8 GB target: a single judgment page can otherwise be hundreds of kilobytes, and an
accidental binary should not be loaded into memory at all.

Every request also passes :func:`lexbrief.policy.guard`, both before it is sent and
again against the final URL after redirects, so a publisher that redirects into a
metered host is refused rather than followed.
"""

from __future__ import annotations

import random
import re
import time
from dataclasses import dataclass, field
from typing import Callable

import requests

from lexbrief import policy

RETRY_STATUS = frozenset({429, 500, 502, 503, 504})
DEFAULT_MAX_BYTES = 5_000_000
DEFAULT_ACCEPT = (
    "text/html,application/xhtml+xml,application/xml;q=0.9,"
    "application/rss+xml;q=0.9,application/atom+xml;q=0.9,*/*;q=0.8"
)

_CHARSET_RE = re.compile(r"charset=([\w.-]+)", re.IGNORECASE)


class FetchError(RuntimeError):
    """A URL could not be fetched after the configured attempts."""

    def __init__(self, url: str, reason: str, *, status: int | None = None) -> None:
        self.url = url
        self.reason = reason
        self.status = status
        super().__init__(f"{url}: {reason}")


@dataclass
class Fetched:
    url: str
    status_code: int
    content: bytes
    headers: dict[str, str] = field(default_factory=dict)
    truncated: bool = False

    @property
    def content_type(self) -> str:
        return self.headers.get("content-type", "")

    @property
    def text(self) -> str:
        match = _CHARSET_RE.search(self.content_type)
        encoding = match.group(1) if match else "utf-8"
        try:
            return self.content.decode(encoding, errors="replace")
        except LookupError:
            return self.content.decode("utf-8", errors="replace")


class PoliteSession:
    """A small wrapper around ``requests.Session`` with delay and retry policy."""

    def __init__(
        self,
        *,
        user_agent: str,
        timeout: float = 30.0,
        delay: float = 1.5,
        retries: int = 3,
        max_bytes: int = DEFAULT_MAX_BYTES,
        sleep: Callable[[float], None] = time.sleep,
        session: requests.Session | None = None,
        capability: str = "news",
    ) -> None:
        self.user_agent = user_agent
        self.timeout = timeout
        self.delay = max(0.0, delay)
        self.retries = max(1, retries)
        self.max_bytes = max(1024, max_bytes)
        self.capability = capability
        self._sleep = sleep
        self._last_request = 0.0
        self._session = session or requests.Session()
        self._session.headers.update(
            {
                "User-Agent": user_agent,
                "Accept": DEFAULT_ACCEPT,
                "Accept-Language": "en-IN,en;q=0.9",
            }
        )

    def __enter__(self) -> "PoliteSession":
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        self.close()
        return False

    def close(self) -> None:
        self._session.close()

    def _wait(self) -> None:
        if self.delay <= 0 or self._last_request <= 0:
            return
        remaining = self.delay - (time.monotonic() - self._last_request)
        if remaining > 0:
            self._sleep(remaining)

    def get(
        self,
        url: str,
        *,
        accept: str | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> Fetched:
        """Fetch ``url``; retry transient failures; raise :class:`FetchError`.

        ``extra_headers`` lets a caller add conditional-request headers
        (``If-None-Match`` / ``If-Modified-Since``, spec §7.4) without changing the
        default request shape.
        """
        policy.guard(url, capability=self.capability, provider="scraper")
        last_reason = "unknown error"
        last_status: int | None = None

        for attempt in range(self.retries):
            self._wait()
            self._last_request = time.monotonic()
            headers: dict[str, str] = {}
            if accept:
                headers["Accept"] = accept
            if extra_headers:
                for key, value in extra_headers.items():
                    headers[str(key)] = str(value)
            request_headers = headers or None
            try:
                response = self._session.get(
                    url,
                    timeout=(min(10.0, self.timeout), self.timeout),
                    headers=request_headers,
                    stream=True,
                )
            except requests.RequestException as exc:
                last_reason = f"{type(exc).__name__}: {exc}"
                last_status = None
            else:
                try:
                    status = response.status_code
                    last_status = status
                    if status in RETRY_STATUS or status >= 500:
                        last_reason = f"HTTP {status}"
                        retry_after = response.headers.get("Retry-After", "")
                        if retry_after.isdigit():
                            self._sleep(min(30.0, float(retry_after)))
                    elif status >= 400:
                        raise FetchError(url, f"HTTP {status}", status=status)
                    else:
                        try:
                            return self._read(url, response)
                        except requests.RequestException as exc:
                            last_reason = f"stream failed: {type(exc).__name__}: {exc}"
                finally:
                    response.close()

            if attempt < self.retries - 1:
                backoff = min(30.0, (2 ** attempt) + random.uniform(0.0, 0.5))
                self._sleep(backoff)

        raise FetchError(url, last_reason, status=last_status)

    def _read(self, url: str, response: requests.Response) -> Fetched:
        chunks: list[bytes] = []
        total = 0
        truncated = False
        for chunk in response.iter_content(chunk_size=65536):
            if not chunk:
                continue
            total += len(chunk)
            if total > self.max_bytes:
                keep = self.max_bytes - (total - len(chunk))
                if keep > 0:
                    chunks.append(chunk[:keep])
                truncated = True
                break
            chunks.append(chunk)
        headers = {key.lower(): value for key, value in response.headers.items()}
        final_url = str(response.url or url)
        if final_url != url:
            # A redirect can leave the allow-list. Check the URL that was actually
            # read, not only the one that was requested.
            policy.guard(final_url, capability=self.capability, provider="scraper")
        return Fetched(
            url=final_url,
            status_code=response.status_code,
            content=b"".join(chunks),
            headers=headers,
            truncated=truncated,
        )

    def get_text(self, url: str, *, accept: str | None = None) -> str:
        return self.get(url, accept=accept).text

    def get_bytes(self, url: str, *, accept: str | None = None) -> bytes:
        return self.get(url, accept=accept).content
