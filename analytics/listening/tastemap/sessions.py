"""Split a time-ordered listen stream into sessions."""

from __future__ import annotations

from collections.abc import Sequence


def split_sessions(timestamps: Sequence[int], gap_minutes: float) -> list[int]:
    """Session index for each listen. timestamps must be ascending.

    A new session starts when the gap to the previous listen EXCEEDS
    gap_minutes; a gap of exactly gap_minutes stays in the session.
    """
    gap_seconds = gap_minutes * 60
    ids: list[int] = []
    current = -1
    previous: int | None = None
    for ts in timestamps:
        if previous is not None and ts < previous:
            raise ValueError("timestamps must be sorted ascending")
        if previous is None or ts - previous > gap_seconds:
            current += 1
        ids.append(current)
        previous = ts
    return ids


def collapse_repeats(items: Sequence[str]) -> list[str]:
    out: list[str] = []
    for item in items:
        if not out or out[-1] != item:
            out.append(item)
    return out


def artist_sequences(artist_ids: Sequence[str], session_ids: Sequence[int]) -> list[list[str]]:
    """One artist sequence per session, consecutive repeats collapsed."""
    sequences: list[list[str]] = []
    last_session: int | None = None
    for artist, session in zip(artist_ids, session_ids, strict=True):
        if session != last_session:
            sequences.append([])
            last_session = session
        if not sequences[-1] or sequences[-1][-1] != artist:
            sequences[-1].append(artist)
    return sequences


def session_sizes(session_ids: Sequence[int]) -> list[int]:
    """Number of listens in the session of each listen."""
    counts: dict[int, int] = {}
    for session in session_ids:
        counts[session] = counts.get(session, 0) + 1
    return [counts[session] for session in session_ids]
