import math
from datetime import datetime
from zoneinfo import ZoneInfo

import numpy as np
import pytest

from tastemap import profile
from tastemap.models import Listen
from tastemap.sessions import split_sessions

NY = ZoneInfo("America/New_York")
DAY = 86400
BASE = int(datetime(2026, 3, 10, 12, 0, tzinfo=NY).timestamp())  # a Tuesday noon


def features_for(rows, **overrides):
    """rows: (seconds after BASE, artist, track, release)."""
    listens = [Listen(BASE + off, track, artist, release) for off, artist, track, release in rows]
    artist_ids = [row[1] for row in rows]
    sessions = split_sessions([listen.listened_at for listen in listens], 30)
    options = dict(
        timezone="America/New_York", discovery_lookback_days=30, replay_lookback_days=7,
        long_session_min_tracks=10, night_start_hour=22, night_end_hour=4,
    )  # fmt: skip
    options.update(overrides)
    return profile.listen_features(listens, artist_ids, sessions, **options)


# -- breadth -------------------------------------------------------------------


def test_breadth_uniform_is_one_and_single_artist_is_zero():
    assert profile.breadth({"a": 5, "b": 5, "c": 5, "d": 5}) == pytest.approx(1.0)
    assert profile.breadth({"a": 9}) == 0.0
    assert profile.breadth({}) == 0.0


def test_breadth_hand_computed():
    # shares 0.5, 0.25, 0.25: H = 1.5 ln 2, N = 3
    assert profile.breadth({"a": 2, "b": 1, "c": 1}) == pytest.approx(
        1.5 * math.log(2) / math.log(3)
    )


# -- eclecticism ---------------------------------------------------------------


def test_eclecticism_hand_computed():
    vectors = {"a": np.array([1.0, 0.0]), "b": np.array([0.0, 1.0])}
    # equal weights: centroid (0.5, 0.5), every cosine = 1 / sqrt(2)
    value, skipped = profile.eclecticism({"a": 1.0, "b": 1.0, "ghost": 3.0}, vectors)
    assert value == pytest.approx(1 - 1 / math.sqrt(2)) and skipped == 3.0
    # weights 3:1: centroid (0.75, 0.25); cosines 0.75 / n and 0.25 / n, n = sqrt(0.625)
    norm = math.sqrt(0.625)
    value, _ = profile.eclecticism({"a": 3.0, "b": 1.0}, vectors)
    assert value == pytest.approx(1 - (3 * 0.75 / norm + 1 * 0.25 / norm) / 4)


def test_eclecticism_edges():
    same = {"a": np.array([2.0, 0.0]), "b": np.array([5.0, 0.0])}
    assert profile.eclecticism({"a": 1, "b": 1}, same)[0] == pytest.approx(0.0)
    opposite = {"a": np.array([1.0, 0.0]), "b": np.array([-1.0, 0.0])}
    assert profile.eclecticism({"a": 1, "b": 1}, opposite)[0] == 1.0  # zero centroid, clamped
    assert profile.eclecticism({"ghost": 2}, same) == (0.0, 2)


# -- per-listen flags ------------------------------------------------------------


def test_discovery_needs_a_first_listen_past_the_burn_in_and_within_30_days():
    f = features_for(
        [
            (0, "old", "t1", "r"),  # first listen of the history: inside the burn-in
            (10 * DAY, "early", "t2", "r"),  # first heard on day 10: inside the burn-in
            (30 * DAY, "edge", "t3", "r"),  # first heard exactly at the end of the burn-in
            (35 * DAY, "early", "t4", "r"),  # 25 days after its first listen, but that was burn-in
            (40 * DAY, "new", "t5", "r"),  # first listen counts
            (60 * DAY, "edge", "t6", "r"),  # exactly 30 days after its first listen
            (60 * DAY + 1, "edge", "t7", "r"),  # past the window
            (70 * DAY + 1, "new", "t8", "r"),  # past the window
        ]
    )
    assert f.discovery.tolist() == [False, False, True, False, True, True, False, False]


def test_replay_looks_back_7_days_per_track():
    f = features_for(
        [
            (0, "a", "Song", "r"),
            (1 * DAY, "a", "song ", "r"),  # same track after normalization
            (8 * DAY, "a", "Song", "r"),  # exactly 7 days after the last play
            (15 * DAY + 1, "a", "Song", "r"),  # 7 days + 1 s: not a replay
            (15 * DAY + 2, "b", "Song", "r"),  # same title, other artist
        ]
    )
    assert f.replay.tolist() == [False, True, True, False, False]


def test_binge_and_album_mode_need_the_same_session():
    f = features_for(
        [
            (0, "a", "t1", "Album X"),
            (200, "a", "t2", "album x"),  # same artist, same release
            (400, "a", "t3", "Album Y"),  # same artist, other release
            (600, "b", "t4", "Album Y"),  # other artist, same release name
            (600 + 31 * 60, "b", "t5", "Album Y"),  # new session: no predecessor
            (600 + 32 * 60, "b", "t6", None),  # no release name
        ]
    )
    assert f.artist_binge.tolist() == [False, True, True, False, False, True]
    assert f.album_mode.tolist() == [False, True, False, True, False, False]


def test_long_session_uses_the_whole_session():
    rows = [(i * 60, "a", f"t{i}", "r") for i in range(10)]  # one 10-track session
    rows += [(5 * 3600 + i * 60, "a", f"u{i}", "r") for i in range(9)]  # one 9-track session
    f = features_for(rows)
    assert f.long_session.tolist() == [True] * 10 + [False] * 9


def test_night_is_22_to_04_local():
    def at(hour, minute=0):
        return int(datetime(2026, 3, 11, hour, minute, tzinfo=NY).timestamp()) - BASE

    f = features_for(
        [
            (at(3, 59), "a", "t1", "r"),
            (at(4, 0), "a", "t2", "r"),
            (at(21, 59), "a", "t3", "r"),
            (at(22, 0), "a", "t4", "r"),
            (at(23, 30), "a", "t5", "r"),
        ]
    )
    assert f.night_share.tolist() == [True, False, False, True, True]
    assert profile.is_night(BASE, NY, 9, 17)  # non-wrapping range, noon


# -- profiles ------------------------------------------------------------------


def test_compute_profile_window_shares_use_earlier_history():
    f = features_for(
        [
            (0, "a", "s", "r1"),
            (100, "a", "s", "r1"),
            (40 * DAY, "a", "s2", "r1"),
            (40 * DAY + 100, "b", "s3", "r2"),
        ]
    )
    vectors = {"a": np.array([1.0, 0.0])}
    out = profile.compute_profile(f, [2, 3], None, vectors)
    assert out["n_listens"] == 2
    values = out["values"]
    # "a" was first heard 40 days before the window; "b" is new.
    assert values["discovery"] == 0.5
    assert values["replay"] == 0.0 and values["artist_binge"] == 0.0
    assert values["breadth"] == pytest.approx(1.0)
    assert out["no_vector_listens"] == 1 and out["no_vector_share"] == 0.5
    assert set(values) == set(profile.AXIS_KEYS)
    assert all(0.0 <= v <= 1.0 for v in values.values())


def test_weighted_shares_and_recency_weights():
    f = features_for([(0, "a", "s", "r"), (90 * DAY, "b", "t", "r"), (180 * DAY, "b", "t", "r")])
    weights, t_ref = profile.recency_weights(f.timestamps, half_life_days=90)
    assert t_ref == BASE + 180 * DAY
    assert weights.tolist() == pytest.approx([0.25, 0.5, 1.0])
    out = profile.compute_profile(f, range(3), weights, {})
    assert out["weight"] == pytest.approx(1.75)
    # discovery flags: [False, True, False]; the first listen is inside the
    # 30-day burn-in and drops out of both sides -> 0.5 / (0.5 + 1.0)
    assert out["values"]["discovery"] == pytest.approx(0.5 / 1.5)
    assert out["eligible_listens"] == {"discovery": 2, "replay": 2}
    # artist weights a = 0.25, b = 1.5
    shares = [0.25 / 1.75, 1.5 / 1.75]
    expected = -sum(s * math.log(s) for s in shares) / math.log(2)
    assert out["values"]["breadth"] == pytest.approx(expected)


def test_empty_profile_is_all_zero():
    f = features_for([(0, "a", "s", "r")])
    out = profile.compute_profile(f, [], None, {})
    assert out["n_listens"] == 0 and set(out["values"].values()) == {0.0}


def test_axis_correlation():
    keys = profile.AXIS_KEYS
    rows = [dict.fromkeys(keys, 0.1), dict.fromkeys(keys, 0.2), dict.fromkeys(keys, 0.4)]
    for i, row in enumerate(rows):
        row["replay"] = 0.9 - 0.1 * i * i  # falls while the rest rise
        row["night_share"] = 0.5  # constant
    corr = profile.axis_correlation(rows)
    assert corr["breadth"]["discovery"] == pytest.approx(1.0)
    assert corr["breadth"]["replay"] < -0.9
    assert corr["breadth"]["night_share"] is None
    assert profile.axis_correlation(rows[:2])["breadth"]["discovery"] is None


def test_axes_metadata():
    assert profile.AXIS_KEYS == [
        "breadth", "eclecticism", "discovery", "replay",
        "artist_binge", "album_mode", "long_session", "night_share",
    ]  # fmt: skip
    for axis in profile.AXES:
        assert axis["label"] and axis["description"].endswith(".")
        assert axis["description"].count(".") == 1  # one sentence


# -- burn-in and the null rule (L1.1) -------------------------------------------


def test_burn_in_masks_are_anchored_on_the_first_listen():
    f = features_for(
        [
            (0, "a", "s", "r"),
            (7 * DAY - 1, "a", "s", "r"),
            (7 * DAY, "a", "s", "r"),  # replay burn-in ends here (inclusive)
            (30 * DAY - 1, "a", "s", "r"),
            (30 * DAY, "a", "s", "r"),  # discovery burn-in ends here (inclusive)
        ]
    )
    assert f.replay_eligible.tolist() == [False, False, True, True, True]
    assert f.discovery_eligible.tolist() == [False, False, False, False, True]


def test_burn_in_removes_listens_from_numerator_and_denominator():
    rows = [(i * 3600, "old", f"t{i}", "r") for i in range(4)]  # day 0: all in burn-in
    rows += [(40 * DAY + i * 3600, "old", f"u{i}", "r") for i in range(3)]  # not discovery
    rows += [(40 * DAY + 10 * 3600, "new", "n", "r")]  # discovery
    f = features_for(rows)
    out = profile.compute_profile(f, range(len(rows)), None, {})
    # Without burn-in this would be 5 of 8; with it, 1 of the 4 eligible.
    assert out["values"]["discovery"] == pytest.approx(0.25)
    assert out["eligible_listens"]["discovery"] == 4
    # "old" was first heard inside the burn-in, so it is never a discovery.
    assert f.discovery.tolist() == [False] * 7 + [True]


def test_axis_is_null_below_the_eligible_floor_and_other_axes_are_kept():
    rows = [(i * 600, "a", f"t{i}", "r") for i in range(200)]  # ~1.4 days: all burn-in
    rows += [(8 * DAY + i * 600, "a", f"t{i}", "r") for i in range(150)]  # replay-eligible
    f = features_for(rows)
    out = profile.compute_profile(f, range(len(rows)), None, {}, min_eligible_listens=150)
    assert out["values"]["discovery"] is None  # 0 eligible
    assert out["values"]["replay"] == pytest.approx(0.0)  # exactly 150 eligible: kept
    assert out["eligible_listens"] == {"discovery": 0, "replay": 150}
    assert out["values"]["long_session"] is not None and out["values"]["breadth"] == 0.0

    window = profile.compute_profile(f, range(200, 349), None, {}, min_eligible_listens=150)
    assert window["values"]["replay"] is None  # 149 eligible
    early = profile.compute_profile(f, range(200), None, {}, min_eligible_listens=150)
    assert early["values"]["discovery"] is None and early["values"]["replay"] is None


def test_empty_profile_with_a_floor_has_null_burn_in_axes():
    f = features_for([(0, "a", "s", "r")])
    out = profile.compute_profile(f, [], None, {}, min_eligible_listens=150)
    assert out["values"]["discovery"] is None and out["values"]["night_share"] == 0.0


def test_axis_correlation_skips_null_values_pairwise():
    keys = profile.AXIS_KEYS
    rows = []
    for i in range(4):
        row = dict.fromkeys(keys, 0.1 * (i + 1))
        rows.append(row)
    rows[0]["discovery"] = None  # leaves three usable profiles for discovery pairs
    corr = profile.axis_correlation(rows)
    assert corr["discovery"]["breadth"] == pytest.approx(1.0)
    rows[1]["discovery"] = None  # two left: undefined
    assert profile.axis_correlation(rows)["discovery"]["breadth"] is None
    assert profile.axis_correlation(rows)["breadth"]["replay"] == pytest.approx(1.0)


# -- display range (L1.1) --------------------------------------------------------


def test_display_range_pads_15_percent_and_rounds_outward():
    # span 0.20 -> pad 0.03 -> [0.37, 0.63]
    assert profile.display_range([0.40, 0.60, 0.50, None]) == (0.37, 0.63)
    # span 0.21 -> pad 0.0315 -> [0.3685, 0.6415] -> outward to 2 decimals
    assert profile.display_range([0.40, 0.61]) == (0.36, 0.65)


def test_display_range_minimum_span_is_centered():
    # span 0.02 -> padded [0.497, 0.523] is under 0.10 -> midpoint 0.51 +- 0.05
    assert profile.display_range([0.50, 0.52]) == (0.46, 0.56)
    assert profile.display_range([0.30]) == (0.25, 0.35)


def test_display_range_clamps_to_the_unit_interval():
    assert profile.display_range([0.0, 0.10]) == (0.0, 0.12)  # low pad would be negative
    assert profile.display_range([0.95, 1.0]) == (0.92, 1.0)
    # Minimum span near the edge is clamped, not shifted.
    assert profile.display_range([0.01]) == (0.0, 0.06)
    assert profile.display_range([0.0, 1.0]) == (0.0, 1.0)


def test_display_range_without_values():
    assert profile.display_range([]) == (0.0, 1.0)
    assert profile.display_range([None, None]) == (0.0, 1.0)


# -- window median (L2 step 1) ---------------------------------------------------


def test_window_median_is_per_axis_over_non_null_values():
    keys = profile.AXIS_KEYS
    rows = [dict.fromkeys(keys, v) for v in (0.1, 0.5, 0.2, 0.9)]
    rows[3]["discovery"] = None  # three values left: median is the middle one
    rows[0]["replay"] = rows[1]["replay"] = rows[2]["replay"] = rows[3]["replay"] = None
    median = profile.window_median(rows)
    assert median["breadth"] == pytest.approx(0.35)  # mean of the two middle values
    assert median["discovery"] == pytest.approx(0.2)
    assert median["replay"] is None
    assert set(median) == set(keys)
    assert profile.window_median([])["breadth"] is None
