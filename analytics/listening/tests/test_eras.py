from datetime import datetime
from zoneinfo import ZoneInfo

import numpy as np
import pytest

from tastemap import eras

NY = ZoneInfo("America/New_York")


def ts(year, month, day, hour=12):
    return int(datetime(year, month, day, hour, tzinfo=NY).timestamp())


def test_month_key_uses_the_config_timezone():
    # 2026-03-01 03:30 UTC is still February 28 in New York.
    utc = int(datetime(2026, 3, 1, 3, 30, tzinfo=ZoneInfo("UTC")).timestamp())
    assert eras.month_key(utc, NY) == "2026-02"
    assert eras.month_key(utc, ZoneInfo("UTC")) == "2026-03"


def test_small_months_merge_into_the_next():
    stamps = (
        [ts(2026, 1, 5)] * 2  # short: merges forward
        + [ts(2026, 2, 5)] * 3  # jan + feb = 5 >= 4
        + [ts(2026, 3, 5)] * 4
        + [ts(2026, 5, 5)] * 1  # short, then june short too
        + [ts(2026, 6, 5)] * 2  # may + june = 3: still short, no next month
    )
    windows = eras.monthly_windows(stamps, "America/New_York", min_listens=4)
    assert [w.months for w in windows] == [
        ("2026-01", "2026-02"),
        ("2026-03", "2026-05", "2026-06"),  # trailing remainder joins the previous window
    ]
    assert [len(w.rows) for w in windows] == [5, 7]
    assert windows[0].start == "2026-01-01" and windows[0].end == "2026-02-28"
    assert windows[1].end == "2026-06-30"


def test_single_short_window_survives():
    windows = eras.monthly_windows([ts(2026, 1, 5)], "America/New_York", min_listens=60)
    assert len(windows) == 1 and windows[0].months == ("2026-01",)


def test_top_tag_vector_is_l1_normalized_top_n():
    tags = {"a": 5.0, "b": 3.0, "c": 2.0, "d": 1.0}
    assert eras.top_tag_vector(tags, 2) == {"a": 5 / 8, "b": 3 / 8}
    assert eras.top_tag_vector({}, 10) == {}


def test_tag_distribution_weights_by_listens():
    vectors = {"x": {"rock": 1.0}, "y": {"rock": 0.5, "pop": 0.5}}
    artist_ids = ["x", "y", "y", "untagged"]
    dist = eras.tag_distribution([0, 1, 2, 3], artist_ids, vectors)
    assert dist == {"rock": pytest.approx(2 / 3), "pop": pytest.approx(1 / 3)}


def test_jsd_base_2_hand_cases():
    assert eras.jsd({"a": 1.0}, {"a": 1.0}) == 0.0
    assert eras.jsd({"a": 1.0}, {"b": 1.0}) == pytest.approx(1.0)  # disjoint: 1 bit
    # p = (1, 0), q = (0.5, 0.5): m = (0.75, 0.25)
    expected = 0.5 * np.log2(1 / 0.75) + 0.5 * (0.5 * np.log2(0.5 / 0.75) + 0.5 * np.log2(2))
    assert eras.jsd({"a": 1.0}, {"a": 0.5, "b": 0.5}) == pytest.approx(expected)
    assert eras.jsd({}, {"a": 1.0}) is None


def test_change_points_find_one_clear_shift():
    rng = np.random.default_rng(1)
    first = np.tile([0.8, 0.2, 0.0], (5, 1)) + rng.normal(0, 0.01, (5, 3))
    second = np.tile([0.1, 0.2, 0.7], (4, 1)) + rng.normal(0, 0.01, (4, 3))
    ends, penalty = eras.change_points(np.vstack([first, second]), 8, 2, 12)
    assert ends == [5, 9] and penalty is not None


def test_change_points_respect_max_eras_and_min_span():
    rng = np.random.default_rng(2)
    blocks = [np.tile(rng.random(4), (3, 1)) + rng.normal(0, 0.005, (3, 4)) for _ in range(5)]
    ends, _ = eras.change_points(np.vstack(blocks), 8, 2, 3)
    assert 2 <= len(ends) <= 3
    assert np.diff([0, *ends]).min() >= 2 and ends[-1] == 15


def test_flat_or_tiny_series_is_one_era():
    assert eras.change_points(np.ones((6, 3)), 8, 2, 12) == ([6], None)
    assert eras.change_points(np.eye(3), 8, 2, 12) == ([3], None)


def test_calendar_year_fallback():
    windows = [
        eras.Window(("2025-11",), (0,)),
        eras.Window(("2025-12", "2026-01"), (1,)),
        eras.Window(("2026-02",), (2,)),
    ]
    assert eras.calendar_year_eras(windows) == [2, 3]


def test_build_eras_end_to_end():
    stamps, artists = [], []
    for month in range(1, 7):
        for day in range(1, 11):
            stamps.append(ts(2026, month, day))
            artists.append("rocker" if month <= 3 else "popper")
    tags = {"rocker": {"rock": 2.0}, "popper": {"pop": 1.0}}
    names = {"rocker": "Rocker", "popper": "Popper"}
    out = eras.build_eras(
        stamps, artists, tags, names, timezone="America/New_York", min_window_listens=5,
        top_tags_per_artist=10, svd_dim=8, min_era_windows=2, max_eras=12,
    )  # fmt: skip
    assert out["method"] == "pelt"
    assert [e["label"] for e in out["eras"]] == ["2026-01 to 2026-03", "2026-04 to 2026-06"]
    first = out["eras"][0]
    assert first["id"] == "era-01" and first["n_listens"] == 30
    assert (first["start"], first["end"]) == ("2026-01-01", "2026-03-31")
    assert first["top_artists"] == [{"id": "rocker", "name": "Rocker", "plays": 30}]
    assert first["top_tags"] == ["rock"] and first["artist_plays"] == {"rocker": 30}
    jsds = [point["jsd_tags"] for point in out["drift"]]
    assert jsds[0] is None and jsds[3] == pytest.approx(1.0) and jsds[1] == 0.0
    by_artist = [point["jsd_artists"] for point in out["drift"]]
    assert by_artist[0] is None and by_artist[3] == pytest.approx(1.0) and by_artist[1] == 0.0

    info = out["window_info"]
    assert [w["id"] for w in info] == [f"2026-0{m}" for m in range(1, 7)]
    assert [w["era_id"] for w in info] == ["era-01"] * 3 + ["era-02"] * 3
    assert info[3]["start"] == "2026-04-01" and info[3]["end"] == "2026-04-30"
    assert info[3]["n_listens"] == 10 and info[3]["artist_plays"] == {"popper": 10}
    assert info[3]["top_tags"] == ["pop"]
    # Listens run from the 1st to the 10th of each month: January is whole at
    # its start (first listen on its first day); June stops short of its end.
    assert [w["partial"] for w in info] == [False] * 5 + [True]
    # An era's plays are the sum of its windows'.
    assert (
        sum(w["artist_plays"].get("rocker", 0) for w in info[:3]) == first["artist_plays"]["rocker"]
    )


def test_artist_drift_sees_what_tag_drift_cannot():
    # Two artists with identical tags: swapping one for the other moves the
    # artist-level series and leaves the tag-level one at zero.
    stamps, artists = [], []
    for month, who in ((1, "x"), (2, "x"), (3, "y"), (4, "y")):
        for day in range(1, 11):
            stamps.append(ts(2026, month, day))
            artists.append(who)
    tags = {"x": {"rock": 1.0}, "y": {"rock": 1.0}}
    out = eras.build_eras(
        stamps, artists, tags, {"x": "X", "y": "Y"}, timezone="America/New_York",
        min_window_listens=5, top_tags_per_artist=10, svd_dim=8, min_era_windows=2, max_eras=12,
    )  # fmt: skip
    assert [p["jsd_tags"] for p in out["drift"]] == [None, 0.0, 0.0, 0.0]
    assert [p["jsd_artists"] for p in out["drift"]] == [None, 0.0, pytest.approx(1.0), 0.0]


def test_artist_distribution_is_play_share():
    dist = eras.artist_distribution([0, 1, 2, 3], ["a", "a", "a", "b"])
    assert dist == {"a": 0.75, "b": 0.25}
    assert eras.artist_distribution([], []) == {}


def test_partial_flags_first_and_last_month():
    stamps = [ts(2026, 1, 20), ts(2026, 2, 1), ts(2026, 2, 28), ts(2026, 3, 31)]
    out = eras.build_eras(
        stamps, ["a"] * 4, {"a": {"rock": 1.0}}, {"a": "A"}, timezone="America/New_York",
        min_window_listens=1, top_tags_per_artist=10, svd_dim=8, min_era_windows=2, max_eras=12,
    )  # fmt: skip
    # January starts before the first listen; March runs to its last day.
    assert [(w["id"], w["partial"]) for w in out["window_info"]] == [
        ("2026-01", True), ("2026-02", False), ("2026-03", False),
    ]  # fmt: skip
