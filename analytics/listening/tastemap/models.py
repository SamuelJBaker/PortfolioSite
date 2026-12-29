"""Source-agnostic listen record."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any

SOURCE_LISTENBRAINZ = "listenbrainz"
SOURCE_SPOTIFY = "spotify"


_SPOTIFY_TRACK = re.compile(r"(?:^|[/:])track[/:]([A-Za-z0-9]{22})(?:$|[?#/])")
_BARE_ID = re.compile(r"^[A-Za-z0-9]{22}$")


def normalize_spotify_id(value: object) -> str | None:
    """Bare 22-character track id from a URL (open.spotify.com/track/<id>,
    with or without a locale segment or query), a URI (spotify:track:<id>), or
    an id. None for anything else, including episodes."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if _BARE_ID.match(text):
        return text
    found = _SPOTIFY_TRACK.search(text)
    return found.group(1) if found else None


@dataclass(frozen=True)
class Listen:
    """One play. listened_at is the start of the play in UTC seconds.

    ms_played, skipped, reason_start, reason_end, and shuffle only exist in
    Spotify extended history and stay None for ListenBrainz rows. spotify_id,
    isrc, and duration_ms come from whichever source has them.
    """

    listened_at: int
    track_name: str
    artist_name: str
    release_name: str | None = None
    recording_mbid: str | None = None
    artist_mbids: tuple[str, ...] = field(default_factory=tuple)
    source: str = SOURCE_LISTENBRAINZ
    ms_played: int | None = None
    skipped: bool | None = None
    reason_start: str | None = None
    reason_end: str | None = None
    shuffle: bool | None = None
    spotify_id: str | None = None  # bare track id, never a URL or URI
    isrc: str | None = None
    duration_ms: int | None = None

    def to_dict(self) -> dict[str, Any]:
        row = asdict(self)
        row["artist_mbids"] = list(self.artist_mbids)
        return row
