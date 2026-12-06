import httpx
import pytest

from kibriefing.security import safe_http
from kibriefing.security.safe_http import FetchError, UnsafeURLError, resolve_public_ip, safe_get, validate_url


@pytest.mark.parametrize("url", [
    "file:///etc/passwd", "ftp://example.org/x", "gopher://example.org", "http://user:pw@example.org/",
    "http://example.org:8080/", "https://example.org:22/", "http:///nohost", "javascript:alert(1)",
    "http://localhost/", "http://intranet/", "http://wiki.hs.local/", "http://10.0.0.1/", "http://[::1]/",
])
def test_validate_url_rejects(url):
    with pytest.raises(UnsafeURLError):
        validate_url(url)


@pytest.mark.parametrize("host", [
    "127.0.0.1", "10.0.0.5", "192.168.1.1", "172.16.0.1", "169.254.169.254", "0.0.0.0", "::1",
    "::ffff:127.0.0.1", "fc00::1", "fe80::1", "100.64.0.1", "224.0.0.1",
])
def test_internal_ip_literals_rejected(host):
    with pytest.raises(UnsafeURLError):
        resolve_public_ip(host)


def test_hostname_resolving_to_internal_rejected(monkeypatch):
    monkeypatch.setattr(safe_http.socket, "getaddrinfo",
                        lambda *a, **k: [(2, 1, 6, "", ("93.184.216.34", 0)), (2, 1, 6, "", ("10.1.2.3", 0))])
    with pytest.raises(UnsafeURLError):
        resolve_public_ip("mixed.example.org")


def _public_dns(monkeypatch, mapping):
    def fake(host, *a, **k):
        return [(2, 1, 6, "", (mapping[host], 0))]
    monkeypatch.setattr(safe_http.socket, "getaddrinfo", fake)


def test_connection_pinned_to_checked_ip(monkeypatch):
    _public_dns(monkeypatch, {"news.example.org": "93.184.216.34"})
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["host"] = request.headers["host"]
        seen["sni"] = request.extensions.get("sni_hostname")
        return httpx.Response(200, content=b"<rss/>", headers={"content-type": "application/rss+xml"})

    result = safe_get("https://news.example.org/feed", user_agent="t", transport=httpx.MockTransport(handler))
    assert seen["url"].startswith("https://93.184.216.34/feed")
    assert seen["host"] == "news.example.org"
    assert seen["sni"] == "news.example.org"
    assert result.body == b"<rss/>"


def test_redirect_to_internal_blocked(monkeypatch):
    _public_dns(monkeypatch, {"news.example.org": "93.184.216.34"})

    def handler(request):
        return httpx.Response(302, headers={"location": "http://169.254.169.254/latest/meta-data/"})

    with pytest.raises(UnsafeURLError):
        safe_get("https://news.example.org/feed", user_agent="t", transport=httpx.MockTransport(handler))


def test_too_many_redirects(monkeypatch):
    _public_dns(monkeypatch, {"news.example.org": "93.184.216.34"})

    def handler(request):
        return httpx.Response(302, headers={"location": "https://news.example.org/again"})

    with pytest.raises(FetchError):
        safe_get("https://news.example.org/feed", user_agent="t", transport=httpx.MockTransport(handler))


def test_size_limit(monkeypatch):
    _public_dns(monkeypatch, {"news.example.org": "93.184.216.34"})

    def handler(request):
        return httpx.Response(200, content=b"x" * 5000)

    with pytest.raises(FetchError):
        safe_get("https://news.example.org/feed", user_agent="t", max_bytes=1000,
                 transport=httpx.MockTransport(handler))


def test_http_error_status(monkeypatch):
    _public_dns(monkeypatch, {"news.example.org": "93.184.216.34"})
    with pytest.raises(FetchError):
        safe_get("https://news.example.org/feed", user_agent="t",
                 transport=httpx.MockTransport(lambda r: httpx.Response(500)))
