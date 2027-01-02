"""Parse Spotify extended streaming history JSON files.

Each file is a JSON array of stream objects. `ts` is the UTC time the stream
ENDED. `offline_timestamp` (Unix seconds; present from late 2022) is the time
the play BEGAN. Where it is missing the start is taken as ts - ms_played,
which is too late for any play that was paused.

Checked against the real export of December 2026: on 83 percent of streams
offline_timestamp is within 5 s of ts - ms_played, on the rest it is earlier,
and where ListenBrainz logged the same play at a different time than
ts - ms_played, its timestamp agrees with offline_timestamp.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from tastemap.models import SOURCE_SPOTIFY, Listen, normalize_spotify_id


@dataclass(frozen=True)
class SpotifyStream:
    """One row of the export, kept whether or not it counts as a listen."""

    ended_at: int
    ms_played: int
    track_name: str | None
    artist_name: str | None
    release_name: str | None
    spotify_track_uri: str | None
    reason_start: str | None
    reason_end: str | None
    shuffle: bool | None
    skipped: bool | None
    offline: bool | None
    incognito_mode: bool | None
    offline_timestamp: int | None = None  # Unix seconds; when the play began

    @property
    def started_at(self) -> int:
        played_back = self.ended_at - self.ms_played // 1000
        if self.offline_timestamp is None:
            return played_back
        # Never later than the play time allows (a handful of rows are).
        return min(self.offline_timestamp, played_back)

    def is_listen(self, min_ms_played: int) -> bool:
        return (
            bool(self.track_name) and bool(self.artist_name) and (self.ms_played >= min_ms_played)
        )

    def to_listen(self) -> Listen:
        assert self.track_name and self.artist_name
        return Listen(
            listened_at=self.started_at,
            track_name=self.track_name,
            artist_name=self.artist_name,
            release_name=self.release_name,
            source=SOURCE_SPOTIFY,
            ms_played=self.ms_played,
            skipped=self.skipped,
            reason_start=self.reason_start,
            reason_end=self.reason_end,
            shuffle=self.shuffle,
            spotify_id=normalize_spotify_id(self.spotify_track_uri),
        )


@dataclass(frozen=True)
class SpotifyHistory:
    streams: list[SpotifyStream]  # every row, for skip statistics
    listens: list[Listen]  # named tracks played at least min_ms_played


def _parse_ts(value: str) -> int:
    return int(datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC).timestamp())


def _text(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _flag(value: Any) -> bool | None:
    return value if isinstance(value, bool) else None


def _start(value: Any) -> int | None:
    """offline_timestamp in Unix seconds; 0, null and junk are None."""
    if isinstance(value, bool) or not isinstance(value, int | float) or value <= 0:
        return None
    # A few rows of 2017 and 2018 carry milliseconds.
    return int(value / 1000) if value > 100_000_000_000 else int(value)


def stream_from_json(obj: dict[str, Any]) -> SpotifyStream:
    return SpotifyStream(
        ended_at=_parse_ts(obj["ts"]),
        ms_played=int(obj.get("ms_played") or 0),
        track_name=_text(obj.get("master_metadata_track_name")),
        artist_name=_text(obj.get("master_metadata_album_artist_name")),
        release_name=_text(obj.get("master_metadata_album_album_name")),
        spotify_track_uri=_text(obj.get("spotify_track_uri")),
        reason_start=_text(obj.get("reason_start")),
        reason_end=_text(obj.get("reason_end")),
        shuffle=_flag(obj.get("shuffle")),
        skipped=_flag(obj.get("skipped")),
        offline=_flag(obj.get("offline")),
        incognito_mode=_flag(obj.get("incognito_mode")),
        offline_timestamp=_start(obj.get("offline_timestamp")),
    )


def parse_files(paths: list[Path], min_ms_played: int) -> SpotifyHistory:
    streams: list[SpotifyStream] = []
    for path in sorted(paths):
        rows = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(rows, list):
            raise ValueError(f"{path}: expected a JSON array of streams")
        streams.extend(stream_from_json(row) for row in rows)
    streams.sort(key=lambda s: (s.ended_at, s.track_name or "", s.artist_name or ""))
    listens = [s.to_listen() for s in streams if s.is_listen(min_ms_played)]
    return SpotifyHistory(streams=streams, listens=listens)


def load_history(spotify_dir: Path, min_ms_played: int) -> SpotifyHistory:
    """Read every *.json under data/spotify/. Empty history if none exist."""
    paths = sorted(spotify_dir.glob("*.json")) if spotify_dir.is_dir() else []
    return parse_files(paths, min_ms_played)


def skip_stats(history: SpotifyHistory, min_ms_played: int) -> dict[str, Any]:
    tracks = [s for s in history.streams if s.track_name]
    short = sum(1 for s in tracks if s.ms_played < min_ms_played)
    flagged = sum(1 for s in tracks if s.skipped)
    return {
        "streams": len(history.streams),
        "track_streams": len(tracks),
        "non_track_streams": len(history.streams) - len(tracks),
        "listens": len(history.listens),
        "short_streams": short,
        "skipped_flag": flagged,
        "short_share": round(short / len(tracks), 4) if tracks else None,
    }
