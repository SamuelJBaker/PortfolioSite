"""Eight behavioral axes, each in [0, 1], for any weighted set of listens.

"Share" always means the weighted share of the listens in the window. Axes
that look backward (discovery, replay) and session facts (binge, album mode,
session length) are computed once over the full history, so listens before a
window still count as context for it.

Burn-in: at the start of the history every artist looks new and no track can
have been played before, so discovery only counts listens at or after
first_listen + discovery_lookback_days, and replay only those at or after
first_listen + replay_lookback_days, in numerator and denominator alike. A
profile with fewer than min_eligible_listens eligible listens for one of
these axes reports null for it. An artist whose first listen falls inside the
discovery burn-in is never a discovery, whenever it is played.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np

from tastemap.merge import normalize_name
from tastemap.models import Listen

DAY = 86400

AXES: list[dict[str, str]] = [
    {
        "key": "breadth",
        "label": "Breadth",
        "description": "How evenly listening is spread across artists.",
    },
    {
        "key": "eclecticism",
        "label": "Eclecticism",
        "description": "How far apart the artists are in sound and listening context.",
    },
    {
        "key": "discovery",
        "label": "Discovery",
        "description": "Share of listens to artists first heard in the previous 30 days.",
    },
    {
        "key": "replay",
        "label": "Replay",
        "description": "Share of listens to a track already played in the previous 7 days.",
    },
    {
        "key": "artist_binge",
        "label": "Artist binge",
        "description": "Share of listens that follow another track by the same artist.",
    },
    {
        "key": "album_mode",
        "label": "Album mode",
        "description": "Share of listens that follow another track from the same release.",
    },
    {
        "key": "long_session",
        "label": "Long sessions",
        "description": "Share of listens inside sessions of at least 10 tracks.",
    },
    {
        "key": "night_share",
        "label": "Night share",
        "description": "Share of listens between 22:00 and 04:00 local time.",
    },
]
AXIS_KEYS = [axis["key"] for axis in AXES]
SHARE_AXES = AXIS_KEYS[2:]


@dataclass(frozen=True)
class Features:
    """Per-listen facts over the full, time-ordered history."""

    timestamps: np.ndarray  # int64
    artist_ids: list[str]
    discovery: np.ndarray  # bool
    replay: np.ndarray
    artist_binge: np.ndarray
    album_mode: np.ndarray
    long_session: np.ndarray
    night_share: np.ndarray
    discovery_eligible: np.ndarray  # past the burn-in for discovery
    replay_eligible: np.ndarray  # past the burn-in for replay


def is_night(ts: int, tz: ZoneInfo, start_hour: int, end_hour: int) -> bool:
    """True in [start_hour, 24) or [0, end_hour), local time."""
    hour = datetime.fromtimestamp(ts, UTC).astimezone(tz).hour
    if start_hour <= end_hour:
        return start_hour <= hour < end_hour
    return hour >= start_hour or hour < end_hour


def listen_features(
    listens: Sequence[Listen],
    artist_ids: Sequence[str],
    session_ids: Sequence[int],
    *,
    timezone: str,
    discovery_lookback_days: float,
    replay_lookback_days: float,
    long_session_min_tracks: int,
    night_start_hour: int,
    night_end_hour: int,
) -> Features:
    n = len(listens)
    tz = ZoneInfo(timezone)
    flags = {
        name: np.zeros(n, dtype=bool)
        for name in ("discovery", "replay", "artist_binge", "album_mode", "long", "night")
    }
    session_size: dict[int, int] = {}
    for session in session_ids:
        session_size[session] = session_size.get(session, 0) + 1

    first_heard: dict[str, int] = {}
    last_played: dict[tuple[str, str], int] = {}
    history_start = min((listen.listened_at for listen in listens), default=0)
    for i, listen in enumerate(listens):
        ts, artist = listen.listened_at, artist_ids[i]
        # discovery: the artist's first listen was at most the lookback ago
        # (the first listen itself counts) AND that first listen is itself
        # past the burn-in. An artist first seen inside the burn-in may be an
        # old favourite whose earlier plays predate the history, so it never
        # counts as a discovery.
        first = first_heard.setdefault(artist, ts)
        flags["discovery"][i] = (
            first >= history_start + discovery_lookback_days * DAY
            and ts - first <= discovery_lookback_days * DAY
        )
        # replay: the same track was played within the lookback.
        track = (artist, normalize_name(listen.track_name))
        previous = last_played.get(track)
        flags["replay"][i] = previous is not None and ts - previous <= replay_lookback_days * DAY
        last_played[track] = ts
        # previous listen of the same session
        if i > 0 and session_ids[i - 1] == session_ids[i]:
            before = listens[i - 1]
            flags["artist_binge"][i] = artist_ids[i - 1] == artist
            flags["album_mode"][i] = (
                bool(listen.release_name)
                and bool(before.release_name)
                and normalize_name(listen.release_name) == normalize_name(before.release_name)
            )
        flags["long"][i] = session_size[session_ids[i]] >= long_session_min_tracks
        flags["night"][i] = is_night(ts, tz, night_start_hour, night_end_hour)

    timestamps = np.array([listen.listened_at for listen in listens], dtype=np.int64)
    start = int(timestamps.min()) if n else 0
    return Features(
        timestamps=timestamps,
        discovery_eligible=timestamps >= start + discovery_lookback_days * DAY,
        replay_eligible=timestamps >= start + replay_lookback_days * DAY,
        artist_ids=list(artist_ids),
        discovery=flags["discovery"],
        replay=flags["replay"],
        artist_binge=flags["artist_binge"],
        album_mode=flags["album_mode"],
        long_session=flags["long"],
        night_share=flags["night"],
    )


def recency_weights(timestamps: np.ndarray, half_life_days: float) -> tuple[np.ndarray, int]:
    """w_i = 2 ** (-(t_ref - t_i) / half_life); t_ref is the newest listen."""
    t_ref = int(timestamps.max())
    return np.power(2.0, -(t_ref - timestamps) / (half_life_days * DAY)), t_ref


def breadth(artist_weights: dict[str, float]) -> float:
    """H / ln(N) over artist shares; 0 when fewer than two artists."""
    total = sum(artist_weights.values())
    shares = [w / total for w in artist_weights.values() if w > 0]
    if len(shares) < 2:
        return 0.0
    entropy = -sum(share * math.log(share) for share in shares)
    return min(1.0, max(0.0, entropy / math.log(len(shares))))


def eclecticism(
    artist_weights: dict[str, float], vectors: dict[str, np.ndarray]
) -> tuple[float, float]:
    """1 - weighted mean cosine(z_artist, weighted centroid), clamped to [0, 1].

    Returns (value, weight skipped because the artist has no vector).
    """
    used = [(vectors[a], w) for a, w in artist_weights.items() if a in vectors and w > 0]
    skipped = sum(w for a, w in artist_weights.items() if a not in vectors)
    if not used:
        return 0.0, skipped
    total = sum(w for _z, w in used)
    centroid = sum(z * w for z, w in used) / total
    c_norm = float(np.linalg.norm(centroid))
    if c_norm == 0:
        return 1.0, skipped
    mean_cos = sum(w * float(z @ centroid) / (float(np.linalg.norm(z)) * c_norm) for z, w in used)
    return min(1.0, max(0.0, 1.0 - mean_cos / total)), skipped


BURN_IN_AXES = {"discovery": "discovery_eligible", "replay": "replay_eligible"}


def compute_profile(
    features: Features,
    rows: Sequence[int] | np.ndarray,
    weights: np.ndarray | None,
    vectors: dict[str, np.ndarray],
    min_eligible_listens: int = 0,
) -> dict[str, Any]:
    """Axis values for the listens in `rows`, weighted by `weights[rows]`.

    discovery and replay use only the rows past their burn-in and are None
    when fewer than min_eligible_listens such rows exist.
    """
    rows = np.asarray(rows, dtype=np.int64)
    w = np.ones(len(rows)) if weights is None else np.asarray(weights, dtype=np.float64)[rows]
    total = float(w.sum())
    if len(rows) == 0 or total <= 0:
        return {
            "n_listens": 0,
            "weight": 0.0,
            "values": {
                key: (None if key in BURN_IN_AXES and min_eligible_listens > 0 else 0.0)
                for key in AXIS_KEYS
            },
            "eligible_listens": dict.fromkeys(BURN_IN_AXES, 0),
            "no_vector_listens": 0,
            "no_vector_share": 0.0,
        }

    artist_weights: dict[str, float] = {}
    for row, weight in zip(rows.tolist(), w.tolist(), strict=True):
        artist = features.artist_ids[row]
        artist_weights[artist] = artist_weights.get(artist, 0.0) + weight

    values: dict[str, float | None] = {"breadth": breadth(artist_weights)}
    values["eclecticism"], skipped = eclecticism(artist_weights, vectors)
    eligible_counts: dict[str, int] = {}
    for key in SHARE_AXES:
        flags = getattr(features, key)[rows]
        if key in BURN_IN_AXES:
            eligible = getattr(features, BURN_IN_AXES[key])[rows]
            count = int(eligible.sum())
            eligible_counts[key] = count
            weight = float(w[eligible].sum())
            if count < max(min_eligible_listens, 1) or weight <= 0:
                values[key] = None
            else:
                values[key] = float(w[eligible & flags].sum() / weight)
        else:
            values[key] = float(w[flags].sum() / total)
    no_vector = sum(1 for row in rows.tolist() if features.artist_ids[row] not in vectors)
    return {
        "n_listens": len(rows),
        "weight": total,
        "values": values,
        "eligible_listens": eligible_counts,
        "no_vector_listens": no_vector,
        "no_vector_share": skipped / total,
    }


def axis_correlation(
    profiles: Sequence[dict[str, float | None]],
) -> dict[str, dict[str, float | None]]:
    """Pairwise Pearson r of the axes across profiles, using for each pair
    the profiles where both axes are non-null. None when fewer than three
    such profiles remain or an axis is constant over them."""
    out: dict[str, dict[str, float | None]] = {}
    for a in AXIS_KEYS:
        out[a] = {}
        for b in AXIS_KEYS:
            pairs = [(p[a], p[b]) for p in profiles if p[a] is not None and p[b] is not None]
            value: float | None = None
            if len(pairs) >= 3:
                x = np.array([pair[0] for pair in pairs], dtype=np.float64)
                y = np.array([pair[1] for pair in pairs], dtype=np.float64)
                if x.std() > 1e-12 and y.std() > 1e-12:
                    value = float(np.corrcoef(x, y)[0, 1])
            out[a][b] = value
    return out


def display_range(values: Sequence[float | None]) -> tuple[float, float]:
    """Axis range for the polar chart, from the non-null values of one axis.

    Pad the span by 15 percent on each side; widen to at least 0.10 around the
    midpoint; clamp to [0, 1]; round outward to 2 decimals. [0, 1] when there
    is nothing to go on.
    """
    known = [float(v) for v in values if v is not None]
    if not known:
        return 0.0, 1.0
    low, high = min(known), max(known)
    pad = 0.15 * (high - low)
    low, high = low - pad, high + pad
    if high - low < 0.10:
        middle = (low + high) / 2.0
        low, high = middle - 0.05, middle + 0.05
    low, high = max(0.0, low), min(1.0, high)
    # The epsilon keeps values that are already on a 0.01 step in place.
    return math.floor(low * 100 + 1e-9) / 100, math.ceil(high * 100 - 1e-9) / 100


def window_median(profiles: Sequence[dict[str, float | None]]) -> dict[str, float | None]:
    """Per-axis median over the non-null values of the monthly windows: the
    "typical month". Months are comparable with one another; year-long
    profiles are not (breadth is H / ln N and shrinks as a window grows)."""
    out: dict[str, float | None] = {}
    for key in AXIS_KEYS:
        known = [float(p[key]) for p in profiles if p[key] is not None]
        out[key] = float(np.median(known)) if known else None
    return out
