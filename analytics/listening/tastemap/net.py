"""Polite HTTP client: host allowlist, rate limiting, and an on-disk cache.

Every network call of the pipeline goes through Client. Credentials are passed
per call as a header and never reach the cache key, the cache body, or a log.
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

ALLOWED_HOSTS = frozenset({"api.listenbrainz.org", "labs.api.listenbrainz.org", "musicbrainz.org"})
MAX_ATTEMPTS = 5
TIMEOUT_SECONDS = 60.0
NON_JSON_ATTEMPTS = 4
NON_JSON_BACKOFF_SECONDS = 30.0


class NetworkError(RuntimeError):
    pass


def cache_key(method: str, url: str, params: dict[str, Any] | None, body: Any) -> str:
    blob = json.dumps(
        {"method": method, "url": url, "params": params or {}, "body": body},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


class Client:
    def __init__(
        self,
        user_agent: str,
        cache_dir: Path,
        min_interval: dict[str, float] | None = None,
        default_interval: float = 1.0,
    ) -> None:
        self._http = httpx.Client(
            headers={"User-Agent": user_agent, "Accept": "application/json"},
            timeout=TIMEOUT_SECONDS,
            follow_redirects=False,
        )
        self._cache_dir = cache_dir
        self._min_interval = min_interval or {}
        self._default_interval = default_interval
        self._next_allowed: dict[str, float] = {}
        self.requests_made = 0
        self.cache_hits = 0

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> Client:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # -- rate limiting -----------------------------------------------------

    def _host(self, url: str) -> str:
        parts = urlsplit(url)
        host = parts.hostname or ""
        if parts.scheme != "https" or host not in ALLOWED_HOSTS:
            raise NetworkError(f"host not on the allowlist: {url}")
        return host

    def _wait_turn(self, host: str) -> None:
        delay = self._next_allowed.get(host, 0.0) - time.monotonic()
        if delay > 0:
            time.sleep(delay)

    def _note_response(self, host: str, response: httpx.Response) -> None:
        interval = self._min_interval.get(host, self._default_interval)
        wait = interval
        remaining = response.headers.get("X-RateLimit-Remaining")
        if remaining is not None and remaining.isdigit() and int(remaining) == 0:
            wait = max(wait, _reset_in(response))
        self._next_allowed[host] = time.monotonic() + wait

    def _send(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        host = self._host(url)
        for attempt in range(1, MAX_ATTEMPTS + 1):
            self._wait_turn(host)
            try:
                response = self._http.request(method, url, **kwargs)
            except httpx.TransportError as exc:
                self._next_allowed[host] = time.monotonic() + min(60.0, 2.0**attempt)
                if attempt == MAX_ATTEMPTS:
                    raise NetworkError(f"{method} {url}: {type(exc).__name__}") from exc
                continue
            self.requests_made += 1
            self._note_response(host, response)
            if response.status_code == 429:
                self._next_allowed[host] = time.monotonic() + max(1.0, _reset_in(response))
                continue
            if response.status_code >= 500:
                self._next_allowed[host] = time.monotonic() + min(60.0, 2.0**attempt)
                continue
            return response
        raise NetworkError(f"{method} {url}: gave up after {MAX_ATTEMPTS} attempts")

    # -- public API --------------------------------------------------------

    def request_json(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        body: Any = None,
        headers: dict[str, str] | None = None,
        cache: bool = True,
    ) -> Any:
        """Return the decoded JSON body. Cached responses are never refetched."""
        path = self._cache_dir / f"{cache_key(method, url, params, body)}.json"
        if cache and path.exists():
            self.cache_hits += 1
            return json.loads(path.read_text(encoding="utf-8"))["body"]

        kwargs: dict[str, Any] = {"params": params, "headers": headers}
        if body is not None:
            kwargs["json"] = body
        decoded = self._fetch_json(method, url, kwargs)
        if cache:
            path.parent.mkdir(parents=True, exist_ok=True)
            record = {"method": method, "url": url, "params": params or {}, "body": decoded}
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(record, sort_keys=True), encoding="utf-8")
            tmp.replace(path)
        return decoded

    def _fetch_json(self, method: str, url: str, kwargs: dict[str, Any]) -> Any:
        """One JSON response. The gateway sometimes answers 200 with an HTML
        "Verifying your browser" page instead of the API; that is a request to
        slow down, so wait and retry a few times, then fail. Never cached."""
        host = self._host(url)
        for attempt in range(1, NON_JSON_ATTEMPTS + 1):
            response = self._send(method, url, **kwargs)
            if response.status_code != 200:
                raise NetworkError(f"{method} {url}: HTTP {response.status_code}")
            if "json" in response.headers.get("Content-Type", ""):
                return response.json()
            wait = NON_JSON_BACKOFF_SECONDS * attempt
            print(f"net: {host} answered with a non-JSON page; waiting {wait:.0f}s")
            self._next_allowed[host] = time.monotonic() + wait
        raise NetworkError(
            f"{method} {url}: non-JSON response {NON_JSON_ATTEMPTS} times; "
            "the host is challenging this client. Try again later."
        )

    def download(self, url: str, dest: Path, headers: dict[str, str] | None = None) -> int:
        """Stream a response body to dest. Returns the byte count."""
        host = self._host(url)
        self._wait_turn(host)
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(dest.name + ".part")
        written = 0
        with self._http.stream("GET", url, headers=headers, timeout=600.0) as response:
            self.requests_made += 1
            self._note_response(host, response)
            if response.status_code != 200:
                raise NetworkError(f"GET {url}: HTTP {response.status_code}")
            with tmp.open("wb") as fh:
                for chunk in response.iter_bytes():
                    fh.write(chunk)
                    written += len(chunk)
        tmp.replace(dest)
        return written


def _reset_in(response: httpx.Response) -> float:
    for name in ("X-RateLimit-Reset-In", "Retry-After"):
        value = response.headers.get(name)
        if value is not None:
            try:
                return max(0.0, float(value))
            except ValueError:
                continue
    return 5.0
