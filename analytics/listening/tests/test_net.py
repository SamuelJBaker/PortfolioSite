import httpx
import pytest

from tastemap import net


def make_client(tmp_path, handler, monkeypatch):
    monkeypatch.setattr(net.time, "sleep", lambda seconds: None)
    client = net.Client("tastemap-test/0 ( https://example.invalid )", tmp_path / "cache")
    client._http = httpx.Client(
        transport=httpx.MockTransport(handler), headers=client._http.headers
    )
    return client


def test_only_allowlisted_https_hosts(tmp_path, monkeypatch):
    client = make_client(tmp_path, lambda request: httpx.Response(200, json={}), monkeypatch)
    for url in ("https://example.com/x", "http://api.listenbrainz.org/1/x"):
        with pytest.raises(net.NetworkError):
            client.request_json("GET", url)
    assert client.requests_made == 0


def test_cache_prevents_refetch_and_never_stores_credentials(tmp_path, monkeypatch):
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"ok": True})

    client = make_client(tmp_path, handler, monkeypatch)
    url = "https://api.listenbrainz.org/1/thing"
    headers = {"Authorization": "Token super-secret"}
    assert client.request_json("GET", url, params={"a": 1}, headers=headers) == {"ok": True}
    assert client.request_json("GET", url, params={"a": 1}, headers=headers) == {"ok": True}
    assert len(seen) == 1 and client.cache_hits == 1
    assert seen[0].headers["User-Agent"].startswith("tastemap-test/0")
    stored = "".join(path.read_text() for path in (tmp_path / "cache").iterdir())
    assert "super-secret" not in stored and "Authorization" not in stored
    client.request_json("GET", url, params={"a": 2})
    assert len(seen) == 2


def test_rate_limit_and_challenge_pages_are_waited_out(tmp_path, monkeypatch):
    waits = []
    replies = iter(
        [
            httpx.Response(429, headers={"X-RateLimit-Reset-In": "7"}),
            httpx.Response(200, html="<title>Verifying your browser</title>"),
            httpx.Response(200, json={"done": 1}),
        ]
    )
    client = make_client(tmp_path, lambda request: next(replies), monkeypatch)
    monkeypatch.setattr(net.time, "sleep", waits.append)
    assert client.request_json("GET", "https://api.listenbrainz.org/1/x") == {"done": 1}
    assert any(6 < wait <= 7 for wait in waits)  # honored X-RateLimit-Reset-In
    assert any(wait > 25 for wait in waits)  # backed off after the HTML page
    assert len(list((tmp_path / "cache").iterdir())) == 1  # only the JSON was cached


def test_persistent_challenge_fails_loudly(tmp_path, monkeypatch):
    client = make_client(
        tmp_path, lambda request: httpx.Response(200, html="<html></html>"), monkeypatch
    )
    with pytest.raises(net.NetworkError, match="non-JSON"):
        client.request_json("GET", "https://api.listenbrainz.org/1/x")
    assert not (tmp_path / "cache").exists()
