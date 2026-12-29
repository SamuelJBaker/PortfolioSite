"""Source-agnostic listen record."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

SOURCE_LISTENBRAINZ = "listenbrainz"
SOURCE_SPOTIFY = "spotify"


@dataclass(frozen=True)
class Listen:
    """One play. listened_at is the start of the play in UTC seconds.

    The optional fields only exist in Spotify extended history and stay None
    for ListenBrainz rows.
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

    def to_dict(self) -> dict[str, Any]:
        row = asdict(self)
        row["artist_mbids"] = list(self.artist_mbids)
        return row
