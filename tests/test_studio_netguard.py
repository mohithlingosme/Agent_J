"""MB2-02: SSRF-safe URL guard — adversarial URL cases, redirects, caps."""

from __future__ import annotations

import pytest

from lexbrief.studio import netguard

PUBLIC = {"example.org": ["93.184.216.34"], "feeds.example.org": ["2606:2800:220:1:248:1893:25c8:1946"]}


def resolver(host, port):
    if host in PUBLIC:
        return PUBLIC[host]
    if host == "mixed.example":
        return ["93.184.216.34", "10.0.0.5"]
    raise OSError("no such host")


class FakeResponse:
    def __init__(self, status=200, headers=None, chunks=(), encoding="utf-8"):
        self.status_code = status
        self.headers = headers or {"content-type": "text/plain"}
        self.encoding = encoding
        self._chunks = list(chunks)
        self.closed = False

    def iter_content(self, chunk_size=1024):
        for chunk in self._chunks:
            yield chunk

    def close(self):
        self.closed = True


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requested = []

    def get(self, url, **kwargs):
        self.requested.append((url, kwargs))
        return self.responses.pop(0)


@pytest.mark.parametrize(
    "url",
    [
        "ftp://example.org/feed",
        "file:///C:/Windows/win.ini",
        "javascript:alert(1)",
        "gopher://example.org/",
        "http://user:pass@example.org/feed",
        "http://example.org:8080/feed",
        "http://example.org:22/",
        "http://localhost/",
        "http://LOCALHOST./",
        "http://api.internal/",
        "http://printer.local/",
        "http://127.0.0.1/",
        "http://127.0.0.1:8790/admin",
        "http://10.0.0.1/",
        "http://172.16.0.1/",
        "http://192.168.1.1/",
        "http://169.254.169.254/latest/meta-data/",
        "http://100.64.0.1/",
        "http://0.0.0.0/",
        "http://[::1]/",
        "http://[::ffff:127.0.0.1]/",
        "http://[fe80::1]/",
        "http://metadata.google.internal/computeMetadata/v1/",
        "",
        "not a url",
        "http://" + "a" * 2100,
    ],
)
def test_unsafe_urls_are_refused(url):
    with pytest.raises(netguard.UnsafeUrlError):
        netguard.check_url(url, resolver=resolver)


def test_public_urls_pass_and_are_normalised():
    assert netguard.check_url("HTTPS://Example.org/feed#section", resolver=resolver) == "https://example.org/feed"
    assert netguard.check_url("https://feeds.example.org/rss", resolver=resolver) == "https://feeds.example.org/rss"
    assert netguard.check_url("http://example.org", resolver=resolver) == "http://example.org/"


def test_hostname_resolving_to_private_or_mixed_addresses_is_refused():
    with pytest.raises(netguard.UnsafeUrlError) as info:
        netguard.check_url("https://mixed.example/feed", resolver=resolver)
    assert "private" in info.value.reason
    with pytest.raises(netguard.UnsafeUrlError) as info:
        netguard.check_url("https://unknown.example/feed", resolver=resolver)
    assert "resolved" in info.value.reason


def test_syntax_only_check_skips_dns_but_keeps_host_rules():
    assert netguard.check_url("https://example.org/feed", resolve=False) == "https://example.org/feed"
    with pytest.raises(netguard.UnsafeUrlError):
        netguard.check_url("http://localhost/feed", resolve=False)
    with pytest.raises(netguard.UnsafeUrlError):
        netguard.check_url("http://192.168.0.10/feed", resolve=False)


def test_fetch_follows_public_redirect_and_returns_text():
    session = FakeSession(
        [
            FakeResponse(301, {"Location": "/new-feed", "content-type": "text/html"}),
            FakeResponse(200, {"content-type": "application/rss+xml; charset=utf-8"}, [b"<rss>hi</rss>"]),
        ]
    )
    result = netguard.fetch("https://example.org/feed", resolver=resolver, session=session)
    assert result["url"] == "https://example.org/new-feed"
    assert result["status_code"] == 200
    assert result["text"] == "<rss>hi</rss>"
    assert result["truncated"] is False
    assert session.requested[0][1]["allow_redirects"] is False


def test_fetch_refuses_redirect_to_private_address():
    session = FakeSession([FakeResponse(302, {"Location": "http://169.254.169.254/latest/meta-data/"})])
    with pytest.raises(netguard.UnsafeUrlError):
        netguard.fetch("https://example.org/feed", resolver=resolver, session=session)


def test_fetch_caps_redirects():
    session = FakeSession([FakeResponse(301, {"Location": "/again"}) for _ in range(5)])
    with pytest.raises(netguard.UnsafeUrlError) as info:
        netguard.fetch("https://example.org/feed", resolver=resolver, session=session, max_redirects=2)
    assert "redirect" in info.value.reason


def test_fetch_caps_size_and_refuses_binary():
    session = FakeSession([FakeResponse(200, {"content-type": "text/plain"}, [b"a" * 60, b"b" * 60])])
    result = netguard.fetch("https://example.org/big", resolver=resolver, session=session, max_bytes=100)
    assert result["truncated"] is True
    assert len(result["text"]) == 100
    session = FakeSession([FakeResponse(200, {"content-type": "application/pdf"}, [b"%PDF"])])
    with pytest.raises(netguard.UnsafeUrlError) as info:
        netguard.fetch("https://example.org/file.pdf", resolver=resolver, session=session)
    assert "not text" in info.value.reason
