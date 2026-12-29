"""Synthetic listening history for end-to-end tests. No network, no real data."""

from __future__ import annotations

import random
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from tastemap import enrich, merge, pipeline
from tastemap.config import load_config
from tastemap.models import Listen

GENRES = {
    "rock": ["rock", "indie rock", "garage rock"],
    "pop": ["pop", "synth pop", "dance pop"],
    "jazz": ["jazz", "bebop", "cool jazz"],
    "folk": ["folk", "indie folk", "americana"],
}


def synthetic_listens(artists_per_genre: int = 8, months: int = 6, seed: int = 0):
    """Sessions stay inside one genre; the favourite genre shifts halfway."""
    rng = random.Random(seed)
    tz = ZoneInfo("America/New_York")
    genres = list(GENRES)
    listens: list[Listen] = []
    metadata: dict[str, dict] = {}
    for genre in genres:
        for a in range(artists_per_genre):
            mbid = f"mbid-{genre}-{a:02d}"
            tags = [
                {"tag": tag, "count": 3 - i, "genre_mbid": f"g-{tag}"}
                for i, tag in enumerate(GENRES[genre])
            ]
            # One artist per genre has no tags at all.
            metadata[mbid] = {
                "found": True,
                "name": f"{genre.title()} {a}",
                "tags": tags if a else [],
            }
    for month in range(1, months + 1):
        favourite = genres[:2] if month <= months // 2 else genres[2:]
        for day in range(1, 27, 2):
            for hour in (9, 23):
                genre = rng.choice(favourite if rng.random() < 0.8 else genres)
                ts = int(datetime(2026, month, day, hour, tzinfo=tz).timestamp())
                for _ in range(rng.randint(4, 14)):
                    a = min(int(rng.expovariate(0.5)), artists_per_genre - 1)
                    mbid = f"mbid-{genre}-{a:02d}"
                    track = f"track {rng.randint(1, 6)}"
                    listens.append(
                        Listen(ts, track, metadata[mbid]["name"], f"album {rng.randint(1, 2)}",
                               f"rec-{mbid}-{track}", (mbid,), "listenbrainz")
                    )  # fmt: skip
                    ts += rng.randint(150, 260)
    # A few unmapped listens: one resolves by name, one stays a name slug.
    last = listens[-1].listened_at
    listens.append(Listen(last + 200, "track 1", "rock 0", "album 1"))
    listens.extend(Listen(last + 400 + i * 200, "x", "Mystery Act", None) for i in range(3))
    return listens, metadata


def make_project(root, **listen_options):
    """Write out/listens.sqlite and out/enrichment.json under root; return cfg."""
    cfg = load_config(env={})
    cfg = type(cfg)(**{**cfg.__dict__, "root": root})
    cfg.project.min_cluster_size = 4
    cfg.eras.min_window_listens = 20
    listens, metadata = synthetic_listens(**listen_options)
    merge.write_table(pipeline.table_path(cfg), listens)
    enrichment = enrich.build_enrichment(listens, metadata, cfg.enrich.min_tag_count)
    enrich._write_json(enrich.enrichment_path(cfg), enrichment)
    return cfg


@pytest.fixture
def synthetic_cfg(tmp_path):
    return make_project(tmp_path)
