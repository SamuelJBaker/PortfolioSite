"""Merge listens across sources and write the normalized table.

Dedupe rules (UNVALIDATED until a real Spotify export arrives). A ListenBrainz
listen and a Spotify stream are the same play when:

1. id rule, when both rows carry a Spotify track id: the ids are equal and
   lb.listened_at lies in [stream start - tolerance, stream end + tolerance],
   where start = ts - ms_played and end = ts;
2. name rule, only when either row has no id: normalized artist and track
   match and abs(lb.listened_at - stream start) <= tolerance.

Two rows that both have ids and whose ids differ never merge. The merged row
keeps the ListenBrainz identity (timestamp, names, MBIDs) and takes the
Spotify-only fields.
"""

from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
from collections import defaultdict
from dataclasses import replace
from pathlib import Path

from tastemap.models import Listen

SOURCE_MERGED = "listenbrainz+spotify"
_SPACES = re.compile(r"\s+")

COLUMNS = (
    "listened_at",
    "track_name",
    "artist_name",
    "release_name",
    "recording_mbid",
    "artist_mbids",
    "source",
    "ms_played",
    "skipped",
    "reason_start",
    "reason_end",
    "shuffle",
    "spotify_id",
    "isrc",
    "duration_ms",
)


def normalize_name(text: str) -> str:
    """NFKC, casefold, collapse whitespace. Deliberately conservative."""
    return _SPACES.sub(" ", unicodedata.normalize("NFKC", text).casefold()).strip()


def _key(listen: Listen) -> tuple[str, str]:
    return (normalize_name(listen.artist_name), normalize_name(listen.track_name))


def sort_key(listen: Listen) -> tuple:
    return (listen.listened_at, listen.artist_name, listen.track_name, listen.source)


def _stream_end(stream: Listen) -> int:
    return stream.listened_at + (stream.ms_played or 0) // 1000


def merge_listens(
    listenbrainz: list[Listen], spotify: list[Listen], tolerance_seconds: int
) -> list[Listen]:
    """One-to-one matching: id matches before name matches, closest first."""
    by_id: dict[str, list[int]] = defaultdict(list)
    by_key: dict[tuple[str, str], list[int]] = defaultdict(list)
    for index, listen in enumerate(listenbrainz):
        if listen.spotify_id:
            by_id[listen.spotify_id].append(index)
        by_key[_key(listen)].append(index)

    # (rule rank, gap, spotify index, lb index); rank 0 = id rule, 1 = name rule
    candidates: list[tuple[int, int, int, int]] = []
    for s_index, stream in enumerate(spotify):
        if stream.spotify_id:
            low = stream.listened_at - tolerance_seconds
            high = _stream_end(stream) + tolerance_seconds
            for l_index in by_id.get(stream.spotify_id, ()):
                at = listenbrainz[l_index].listened_at
                if low <= at <= high:
                    candidates.append((0, abs(at - stream.listened_at), s_index, l_index))
        for l_index in by_key.get(_key(stream), ()):
            other = listenbrainz[l_index]
            if stream.spotify_id and other.spotify_id:
                continue  # both have ids: only the id rule may match them
            gap = abs(other.listened_at - stream.listened_at)
            if gap <= tolerance_seconds:
                candidates.append((1, gap, s_index, l_index))
    candidates.sort()

    lb_taken: dict[int, int] = {}
    sp_taken: set[int] = set()
    for _rank, _gap, s_index, l_index in candidates:
        if s_index in sp_taken or l_index in lb_taken:
            continue
        sp_taken.add(s_index)
        lb_taken[l_index] = s_index

    merged: list[Listen] = []
    for l_index, listen in enumerate(listenbrainz):
        if l_index in lb_taken:
            stream = spotify[lb_taken[l_index]]
            listen = replace(
                listen,
                source=SOURCE_MERGED,
                ms_played=stream.ms_played,
                skipped=stream.skipped,
                reason_start=stream.reason_start,
                reason_end=stream.reason_end,
                shuffle=stream.shuffle,
                spotify_id=listen.spotify_id or stream.spotify_id,
            )
        merged.append(listen)
    merged.extend(stream for s_index, stream in enumerate(spotify) if s_index not in sp_taken)
    merged.sort(key=sort_key)
    return merged


# -- normalized table (SQLite) -------------------------------------------------

_SCHEMA = """
CREATE TABLE listens (
    listened_at    INTEGER NOT NULL,
    track_name     TEXT NOT NULL,
    artist_name    TEXT NOT NULL,
    release_name   TEXT,
    recording_mbid TEXT,
    artist_mbids   TEXT NOT NULL,
    source         TEXT NOT NULL,
    ms_played      INTEGER,
    skipped        INTEGER,
    reason_start   TEXT,
    reason_end     TEXT,
    shuffle        INTEGER,
    spotify_id     TEXT,
    isrc           TEXT,
    duration_ms    INTEGER
);
CREATE INDEX idx_listens_time ON listens (listened_at);
"""


def _to_row(listen: Listen) -> tuple:
    def flag(value: bool | None) -> int | None:
        return None if value is None else int(value)

    return (
        listen.listened_at,
        listen.track_name,
        listen.artist_name,
        listen.release_name,
        listen.recording_mbid,
        json.dumps(list(listen.artist_mbids)),
        listen.source,
        listen.ms_played,
        flag(listen.skipped),
        listen.reason_start,
        listen.reason_end,
        flag(listen.shuffle),
        listen.spotify_id,
        listen.isrc,
        listen.duration_ms,
    )


def _from_row(row: tuple) -> Listen:
    def flag(value: int | None) -> bool | None:
        return None if value is None else bool(value)

    return Listen(
        listened_at=row[0],
        track_name=row[1],
        artist_name=row[2],
        release_name=row[3],
        recording_mbid=row[4],
        artist_mbids=tuple(json.loads(row[5])),
        source=row[6],
        ms_played=row[7],
        skipped=flag(row[8]),
        reason_start=row[9],
        reason_end=row[10],
        shuffle=flag(row[11]),
        spotify_id=row[12],
        isrc=row[13],
        duration_ms=row[14],
    )


def write_table(path: Path, listens: list[Listen]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.unlink(missing_ok=True)
    conn = sqlite3.connect(tmp)
    try:
        conn.executescript(_SCHEMA)
        placeholders = ", ".join("?" for _ in COLUMNS)
        conn.executemany(
            f"INSERT INTO listens ({', '.join(COLUMNS)}) VALUES ({placeholders})",
            [_to_row(listen) for listen in sorted(listens, key=sort_key)],
        )
        conn.commit()
    finally:
        conn.close()
    tmp.replace(path)


def read_table(path: Path) -> list[Listen]:
    if not path.exists():
        raise FileNotFoundError(f"{path} is missing; run the fetch stage first")
    conn = sqlite3.connect(path)
    try:
        rows = conn.execute(f"SELECT {', '.join(COLUMNS)} FROM listens").fetchall()
    finally:
        conn.close()
    listens = [_from_row(row) for row in rows]
    listens.sort(key=sort_key)
    return listens


def field_coverage(listens: list[Listen]) -> dict[str, object]:
    """Share of listens carrying each optional identifier."""
    total = len(listens)
    report: dict[str, object] = {"listens": total}
    for name in ("spotify_id", "isrc", "duration_ms", "recording_mbid"):
        have = sum(1 for listen in listens if getattr(listen, name) is not None)
        report[name] = {"count": have, "pct": round(100.0 * have / total, 2) if total else 0.0}
    return report
