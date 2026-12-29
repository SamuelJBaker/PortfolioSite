"""Listening eras: monthly windows, tag drift, and change points."""

from __future__ import annotations

import calendar
import math
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
import ruptures

from tastemap.embed import svd_reduce

Tags = dict[str, float]


@dataclass(frozen=True)
class Window:
    months: tuple[str, ...]  # "YYYY-MM", consecutive calendar months, local time
    rows: tuple[int, ...]  # listen indexes

    @property
    def start(self) -> str:
        return f"{self.months[0]}-01"

    @property
    def end(self) -> str:
        year, month = (int(part) for part in self.months[-1].split("-"))
        return f"{self.months[-1]}-{calendar.monthrange(year, month)[1]:02d}"


def month_key(ts: int, tz: ZoneInfo) -> str:
    return datetime.fromtimestamp(ts, UTC).astimezone(tz).strftime("%Y-%m")


def monthly_windows(timestamps: Sequence[int], timezone: str, min_listens: int) -> list[Window]:
    """Calendar months in `timezone`. A month with fewer than min_listens is
    merged into the next month (repeatedly); a short final month has no next
    month and joins the previous window instead."""
    tz = ZoneInfo(timezone)
    by_month: dict[str, list[int]] = {}
    for row, ts in enumerate(timestamps):
        by_month.setdefault(month_key(ts, tz), []).append(row)

    windows: list[Window] = []
    months: list[str] = []
    rows: list[int] = []
    for month in sorted(by_month):
        months.append(month)
        rows.extend(by_month[month])
        if len(rows) >= min_listens:
            windows.append(Window(tuple(months), tuple(rows)))
            months, rows = [], []
    if rows:
        if windows:
            last = windows.pop()
            windows.append(Window(last.months + tuple(months), last.rows + tuple(rows)))
        else:
            windows.append(Window(tuple(months), tuple(rows)))
    return windows


def top_tag_vector(tags: Tags, top: int) -> Tags:
    """The artist's `top` heaviest tags, L1-normalized."""
    best = sorted(tags.items(), key=lambda item: (-item[1], item[0]))[:top]
    total = sum(weight for _tag, weight in best)
    return {tag: weight / total for tag, weight in best} if total > 0 else {}


def tag_distribution(
    rows: Sequence[int], artist_ids: Sequence[str], vectors: dict[str, Tags]
) -> Tags:
    """p_t: each listen adds its artist's vector; normalized to sum 1.
    Listens of untagged artists add nothing."""
    mass: dict[str, float] = {}
    for row in rows:
        for tag, weight in vectors.get(artist_ids[row], {}).items():
            mass[tag] = mass.get(tag, 0.0) + weight
    total = sum(mass.values())
    return {tag: weight / total for tag, weight in mass.items()} if total > 0 else {}


def jsd(p: Tags, q: Tags) -> float | None:
    """Jensen-Shannon divergence, base 2, in [0, 1]. None if either is empty."""
    if not p or not q:
        return None
    total = 0.0
    for tag in set(p) | set(q):
        a, b = p.get(tag, 0.0), q.get(tag, 0.0)
        mid = (a + b) / 2.0
        if a > 0:
            total += 0.5 * a * math.log2(a / mid)
        if b > 0:
            total += 0.5 * b * math.log2(b / mid)
    return max(0.0, total)


def artist_distribution(rows: Sequence[int], artist_ids: Sequence[str]) -> Tags:
    """Play shares over all artists heard in the window."""
    counts = Counter(artist_ids[row] for row in rows)
    total = sum(counts.values())
    return {artist: count / total for artist, count in counts.items()} if total else {}


def drift_series(
    windows: Sequence[Window],
    tag_distributions: Sequence[Tags],
    artist_distributions: Sequence[Tags],
) -> list[dict[str, Any]]:
    """JSD to the previous window, at tag level and at artist level. The
    first window has no predecessor."""
    series = []
    for i, window in enumerate(windows):
        series.append(
            {
                "start": window.start,
                "jsd_tags": jsd(tag_distributions[i], tag_distributions[i - 1]) if i else None,
                "jsd_artists": (
                    jsd(artist_distributions[i], artist_distributions[i - 1]) if i else None
                ),
            }
        )
    return series


def window_matrix(distributions: Sequence[Tags]) -> np.ndarray:
    tags = sorted({tag for dist in distributions for tag in dist})
    column = {tag: j for j, tag in enumerate(tags)}
    matrix = np.zeros((len(distributions), len(tags)), dtype=np.float64)
    for i, dist in enumerate(distributions):
        for tag, weight in dist.items():
            matrix[i, column[tag]] = weight
    return matrix


def change_points(
    matrix: np.ndarray, svd_dim: int, min_era_windows: int, max_eras: int
) -> tuple[list[int], float | None]:
    """Era end indexes (exclusive; last equals n) from PELT with an l2 cost on
    the SVD-reduced, centered window vectors.

    PELT itself may return one-window segments. The penalty starts small and
    is raised by 25 percent a step until every era spans at least
    min_era_windows and there are at most max_eras. Returns (ends, penalty);
    ends is [n] (one era) when no penalty yields two or more valid eras.
    """
    n = len(matrix)
    if n < 2 * min_era_windows:
        return [n], None
    centered = matrix - matrix.mean(axis=0)
    signal = svd_reduce(centered, svd_dim, power=1.0)
    spread = float(np.sum((signal - signal.mean(axis=0)) ** 2))
    if spread <= 0:
        return [n], None
    algo = ruptures.Pelt(model="l2", min_size=1, jump=1).fit(signal)
    penalty = spread * 1e-4
    while penalty <= spread * 10:
        ends = [int(end) for end in algo.predict(pen=penalty)]
        sizes = np.diff([0, *ends])
        if len(ends) <= max_eras and sizes.min() >= min_era_windows:
            return ends, penalty
        if len(ends) == 1:
            break
        penalty *= 1.25
    return [n], None


def calendar_year_eras(windows: Sequence[Window]) -> list[int]:
    """Fallback: an era ends where the next window starts in another year."""
    ends = [
        i + 1
        for i in range(len(windows) - 1)
        if windows[i + 1].months[0][:4] != windows[i].months[0][:4]
    ]
    return [*ends, len(windows)]


def build_eras(
    timestamps: Sequence[int],
    artist_ids: Sequence[str],
    artist_tags: dict[str, Tags],
    names: dict[str, str],
    *,
    timezone: str,
    min_window_listens: int,
    top_tags_per_artist: int,
    svd_dim: int,
    min_era_windows: int,
    max_eras: int,
) -> dict[str, Any]:
    windows = monthly_windows(timestamps, timezone, min_window_listens)
    vectors = {
        artist: top_tag_vector(tags, top_tags_per_artist) for artist, tags in artist_tags.items()
    }
    distributions = [tag_distribution(w.rows, artist_ids, vectors) for w in windows]

    ends, penalty = change_points(window_matrix(distributions), svd_dim, min_era_windows, max_eras)
    method = "pelt"
    if len(ends) < 2:
        ends, penalty, method = calendar_year_eras(windows), None, "calendar_year"

    def summarize(rows: Sequence[int]) -> dict[str, Any]:
        plays = Counter(artist_ids[row] for row in rows)
        top_artists = sorted(plays.items(), key=lambda item: (-item[1], item[0]))[:5]
        dist = tag_distribution(rows, artist_ids, vectors)
        top_tags = sorted(dist.items(), key=lambda item: (-item[1], item[0]))[:5]
        return {
            "n_listens": len(rows),
            "rows": list(rows),
            "top_artists": [
                {"id": artist, "name": names[artist], "plays": count}
                for artist, count in top_artists
            ],
            "top_tags": [tag for tag, _weight in top_tags],
            "artist_plays": dict(plays),
        }

    eras = []
    era_of_window: list[str] = []
    start = 0
    for number, end in enumerate(ends, start=1):
        span = windows[start:end]
        era_id = f"era-{number:02d}"
        era_of_window.extend([era_id] * len(span))
        eras.append(
            {
                "id": era_id,
                "start": span[0].start,
                "end": span[-1].end,
                "label": f"{span[0].months[0]} to {span[-1].months[-1]}",
                "windows": [start, end],
                **summarize([row for window in span for row in window.rows]),
            }
        )
        start = end

    tz = ZoneInfo(timezone)

    def local_date(ts: int) -> str:
        return datetime.fromtimestamp(ts, UTC).astimezone(tz).strftime("%Y-%m-%d")

    first_day = local_date(min(timestamps)) if timestamps else ""
    last_day = local_date(max(timestamps)) if timestamps else ""
    window_info = [
        {
            "id": window.months[0],
            "start": window.start,
            "end": window.end,
            # The calendar span reaches before the first listen or past the
            # last one, so the window does not cover whole months of history.
            "partial": window.start < first_day or window.end > last_day,
            "era_id": era_of_window[i],
            **summarize(window.rows),
        }
        for i, window in enumerate(windows)
    ]
    artist_distributions = [artist_distribution(w.rows, artist_ids) for w in windows]
    return {
        "method": method,
        "penalty": penalty,
        "windows": windows,
        "window_info": window_info,
        "drift": drift_series(windows, distributions, artist_distributions),
        "eras": eras,
    }
