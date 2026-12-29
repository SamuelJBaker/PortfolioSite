"""Fetch ListenBrainz history and parse it into Listen rows.

Initial load: one full-history export (ZIP) through the export API, as the
ListenBrainz docs require for whole histories. Refresh: bounded forward pages
from the listens endpoint with min_ts set to the newest cached listen.

On-disk layout under data/listenbrainz/:
    export.zip            the downloaded archive
    export_state.json     the export object last seen (id, status, ...)
    pages/*.jsonl         incremental pages, one listen per line
    fetch_report.json     counts versus the listen-count endpoint
"""

from __future__ import annotations

import json
import os
import random
import re
import time
import zipfile
from collections.abc import Iterable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from tastemap.config import TOKEN_ENV, Config
from tastemap.models import SOURCE_LISTENBRAINZ, Listen, normalize_spotify_id
from tastemap.net import Client, NetworkError

API_ROOT = "https://api.listenbrainz.org"
LISTEN_FILE = re.compile(r"^listens/\d{4}/\d{1,2}\.jsonl$")


# -- parsing -----------------------------------------------------------------


def listen_from_json(obj: dict[str, Any]) -> Listen | None:
    """Convert one ListenBrainz listen object. Returns None if unusable."""
    meta = obj.get("track_metadata") or {}
    listened_at = obj.get("listened_at")
    track = (meta.get("track_name") or "").strip()
    artist = (meta.get("artist_name") or "").strip()
    if not isinstance(listened_at, int) or not track or not artist:
        return None
    mapping = meta.get("mbid_mapping") or {}
    info = meta.get("additional_info") or {}
    release = (meta.get("release_name") or "").strip() or None
    return Listen(
        listened_at=listened_at,
        track_name=track,
        artist_name=artist,
        release_name=release,
        recording_mbid=mapping.get("recording_mbid") or None,
        artist_mbids=tuple(mapping.get("artist_mbids") or ()),
        source=SOURCE_LISTENBRAINZ,
        spotify_id=normalize_spotify_id(info.get("spotify_id")),
        isrc=_isrc(info.get("isrc")),
        duration_ms=_positive_int(info.get("duration_ms")),
    )


def _isrc(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip().upper().replace("-", "")
    return None


def _positive_int(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return int(value) if value > 0 else None


def _normalize_raw(obj: dict[str, Any]) -> dict[str, Any]:
    """The export writes listened_at as a float (1768950405.0); the API as an int."""
    ts = obj.get("listened_at")
    if isinstance(ts, float) and ts.is_integer():
        obj["listened_at"] = int(ts)
    return obj


def _raw_key(obj: dict[str, Any]) -> tuple[Any, ...]:
    meta = obj.get("track_metadata") or {}
    msid = obj.get("recording_msid")
    if msid:
        return (obj.get("listened_at"), msid)
    return (obj.get("listened_at"), meta.get("track_name"), meta.get("artist_name"))


def iter_export(zip_path: Path) -> Iterator[dict[str, Any]]:
    with zipfile.ZipFile(zip_path) as archive:
        for name in sorted(archive.namelist()):
            if not LISTEN_FILE.match(name):
                continue
            with archive.open(name) as fh:
                for line in fh:
                    if line.strip():
                        yield _normalize_raw(json.loads(line))


def iter_pages(pages_dir: Path) -> Iterator[dict[str, Any]]:
    if not pages_dir.is_dir():
        return
    for path in sorted(pages_dir.glob("*.jsonl")):
        with path.open(encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    yield _normalize_raw(json.loads(line))


def dedupe_raw(objects: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop repeats of the same (listened_at, recording_msid); later wins.

    Pages come after the export, so a re-fetched listen carries the fresher
    mbid_mapping.
    """
    seen: dict[tuple[Any, ...], dict[str, Any]] = {}
    for obj in objects:
        seen[_raw_key(obj)] = obj
    return list(seen.values())


def raw_dir(cfg: Config) -> Path:
    return cfg.data_dir / "listenbrainz"


def load_raw(cfg: Config) -> list[dict[str, Any]]:
    base = raw_dir(cfg)
    zip_path = base / "export.zip"
    export = iter_export(zip_path) if zip_path.exists() else iter(())
    return dedupe_raw([*export, *iter_pages(base / "pages")])


def load_listens(cfg: Config) -> list[Listen]:
    listens = [listen for obj in load_raw(cfg) if (listen := listen_from_json(obj))]
    listens.sort(key=lambda row: (row.listened_at, row.artist_name, row.track_name))
    return listens


# -- fetching ----------------------------------------------------------------


def read_token(cfg: Config, env: dict[str, str] | None = None) -> str:
    """User token from the environment, else from the repo's .dev.vars."""
    env = os.environ if env is None else env
    token = env.get(TOKEN_ENV, "").strip()
    if token:
        return token
    dev_vars = cfg.root.parent.parent / ".dev.vars"
    if dev_vars.is_file():
        for line in dev_vars.read_text(encoding="utf-8").splitlines():
            name, _, value = line.partition("=")
            if name.strip() == TOKEN_ENV and value.strip():
                return value.strip().strip("\"'")
    raise RuntimeError(
        f"{TOKEN_ENV} is not set. The export API needs a ListenBrainz user token "
        "(https://listenbrainz.org/settings/). Set it in the environment or in "
        "the repo's gitignored .dev.vars."
    )


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Token {token}"}


def _unexpired(export: dict[str, Any], now: datetime) -> bool:
    until = export.get("available_until")
    return until is None or datetime.fromisoformat(until) > now


def choose_export(exports: list[dict[str, Any]], now: datetime) -> dict[str, Any] | None:
    """Pick a reusable full-history export: completed first, else pending."""
    full = [e for e in exports if e.get("start_time") is None and e.get("end_time") is None]
    for wanted in (("completed",), ("waiting", "in_progress")):
        for export in full:  # newest first, as returned
            if export.get("status") in wanted and _unexpired(export, now):
                return export
    return None


def ensure_export(cfg: Config, client: Client, token: str, sleep=time.sleep) -> dict[str, Any]:
    """Find or queue a full export and wait until it completes."""
    state_path = raw_dir(cfg) / "export_state.json"
    listed = client.request_json(
        "GET", f"{API_ROOT}/1/export/list", headers=_auth(token), cache=False
    )
    export = choose_export(listed, datetime.now(UTC))
    if export is None:
        export = client.request_json(
            "POST", f"{API_ROOT}/1/export/", headers=_auth(token), cache=False
        )
        print(f"fetch: queued export {export['export_id']}")
    _write_json(state_path, export)

    delay = float(cfg.listenbrainz.export_poll_initial)
    jitter = random.Random()  # timing only; never feeds the data
    while export["status"] != "completed":
        if export["status"] == "failed":
            raise NetworkError(f"export {export['export_id']} failed: {export.get('progress')}")
        wait = delay + jitter.uniform(0, delay * 0.2)
        print(f"fetch: export {export['export_id']} is {export['status']}; waiting {wait:.0f}s")
        sleep(wait)
        delay = min(float(cfg.listenbrainz.export_poll_max), delay * 1.5)
        export = client.request_json(
            "GET",
            f"{API_ROOT}/1/export/{export['export_id']}",
            headers=_auth(token),
            cache=False,
        )
        _write_json(state_path, export)
    return export


def fetch_incremental(cfg: Config, client: Client, newest: int) -> int:
    """Page forward from the newest cached listen. Returns listens written.

    With min_ts the API returns the oldest `count` listens above min_ts, in
    descending order (checked live 2026-12-29), so advancing min_ts to the
    newest listen of each page walks forward without gaps.
    """
    pages_dir = raw_dir(cfg) / "pages"
    url = f"{API_ROOT}/1/user/{cfg.listenbrainz.user}/listens"
    total = 0
    while True:
        payload = client.request_json(
            "GET",
            url,
            params={"min_ts": newest, "count": cfg.listenbrainz.page_size},
            cache=False,
        )["payload"]
        listens = payload.get("listens") or []
        if not listens:
            return total
        page_newest = max(item["listened_at"] for item in listens)
        pages_dir.mkdir(parents=True, exist_ok=True)
        path = pages_dir / f"after_{newest:012d}.jsonl"
        with path.open("w", encoding="utf-8") as fh:
            for item in sorted(listens, key=lambda it: it["listened_at"]):
                fh.write(json.dumps(item, sort_keys=True) + "\n")
        total += len(listens)
        if page_newest <= newest:
            return total
        newest = page_newest


def fetch(cfg: Config, client: Client | None = None) -> dict[str, Any]:
    """Bring the raw cache up to date and report counts."""
    base = raw_dir(cfg)
    base.mkdir(parents=True, exist_ok=True)
    zip_path = base / "export.zip"
    owns_client = client is None
    if client is None:
        client = Client(
            cfg.listenbrainz.user_agent,
            cfg.data_dir / "cache" / "http",
            min_interval={"api.listenbrainz.org": cfg.listenbrainz.min_interval_listenbrainz},
        )
    try:
        if not zip_path.exists():
            token = read_token(cfg)
            export = ensure_export(cfg, client, token)
            size = client.download(
                f"{API_ROOT}/1/export/{export['export_id']}/download",
                zip_path,
                headers=_auth(token),
            )
            print(f"fetch: downloaded export {export['export_id']} ({size} bytes)")
        else:
            print("fetch: export.zip already cached; not requesting a new export")

        raw = load_raw(cfg)
        newest = max((obj["listened_at"] for obj in raw), default=0)
        added = fetch_incremental(cfg, client, newest) if raw else 0
        raw = load_raw(cfg)

        remote = client.request_json(
            "GET", f"{API_ROOT}/1/user/{cfg.listenbrainz.user}/listen-count", cache=False
        )["payload"]["count"]
    finally:
        if owns_client:
            client.close()

    parsed = [listen for obj in raw if (listen := listen_from_json(obj))]
    report = {
        "user": cfg.listenbrainz.user,
        "raw_listens": len(raw),
        "usable_listens": len(parsed),
        "incremental_added": added,
        "listen_count_endpoint": remote,
        "difference": len(raw) - remote,
        "with_artist_mbid": sum(1 for listen in parsed if listen.artist_mbids),
        "first_listen": min((obj["listened_at"] for obj in raw), default=None),
        "last_listen": max((obj["listened_at"] for obj in raw), default=None),
    }
    _write_json(base / "fetch_report.json", report)
    print(
        f"fetch: {report['raw_listens']} listens cached; listen-count says {remote} "
        f"(difference {report['difference']:+d}); {added} new since last fetch"
    )
    return report


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
