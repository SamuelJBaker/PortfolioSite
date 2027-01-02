import json
import zipfile
from datetime import UTC, datetime
from pathlib import Path

from tastemap import ingest_listenbrainz as lb
from tastemap import ingest_spotify as sp
from tastemap.config import load_config
from tastemap.merge import (
    SOURCE_MERGED,
    drop_before,
    merge_listens,
    normalize_name,
    read_table,
    write_table,
)
from tastemap.models import Listen

FIXTURES = Path(__file__).parent / "fixtures"


def raw_listen(ts, track="Song", artist="Artist", msid="m1", mapping=True):
    meta = {"track_name": track, "artist_name": artist, "release_name": "Album"}
    if mapping:
        meta["mbid_mapping"] = {"recording_mbid": "rec-1", "artist_mbids": ["art-1", "art-2"]}
    return {"listened_at": ts, "inserted_at": 1, "recording_msid": msid, "track_metadata": meta}


# -- ListenBrainz ---------------------------------------------------------------


def test_listen_from_json_reads_the_verified_fields():
    listen = lb.listen_from_json(raw_listen(1700000000))
    assert listen == Listen(
        listened_at=1700000000,
        track_name="Song",
        artist_name="Artist",
        release_name="Album",
        recording_mbid="rec-1",
        artist_mbids=("art-1", "art-2"),
        source="listenbrainz",
    )
    assert listen.ms_played is None and listen.skipped is None and listen.shuffle is None


def test_listen_without_mapping_keeps_null_mbids():
    listen = lb.listen_from_json(raw_listen(1700000000, mapping=False))
    assert listen.recording_mbid is None and listen.artist_mbids == ()


def test_unusable_listens_are_dropped():
    assert lb.listen_from_json({"listened_at": 1, "track_metadata": {"track_name": "x"}}) is None
    assert lb.listen_from_json({"track_metadata": {"track_name": "x", "artist_name": "y"}}) is None


def test_export_archive_floats_and_page_overlap(tmp_path):
    cfg = load_config(env={})
    cfg = type(cfg)(**{**cfg.__dict__, "root": tmp_path})
    base = tmp_path / "data" / "listenbrainz"
    (base / "pages").mkdir(parents=True)
    with zipfile.ZipFile(base / "export.zip", "w") as archive:
        archive.writestr("user.json", "{}")
        archive.writestr("feedback.jsonl", json.dumps({"listened_at": 5}) + "\n")
        first = raw_listen(100, msid="a") | {"listened_at": 100.0}  # export writes floats
        archive.writestr("listens/2026/1.jsonl", json.dumps(first) + "\n")
        archive.writestr("listens/2026/12.jsonl", json.dumps(raw_listen(200, msid="b")) + "\n")
    page = [raw_listen(200, msid="b"), raw_listen(300, msid="c")]
    (base / "pages" / "after_000000000200.jsonl").write_text(
        "".join(json.dumps(item) + "\n" for item in page)
    )
    listens = lb.load_listens(cfg)
    assert [row.listened_at for row in listens] == [100, 200, 300]
    assert all(isinstance(row.listened_at, int) for row in listens)


def test_choose_export_prefers_completed_unexpired_full_history():
    now = datetime(2026, 12, 29, tzinfo=UTC)
    exports = [
        {
            "export_id": 4,
            "status": "waiting",
            "start_time": None,
            "end_time": None,
            "available_until": None,
        },
        {
            "export_id": 3,
            "status": "completed",
            "start_time": 5,
            "end_time": None,
            "available_until": "2027-01-28T00:00:00+00:00",
        },
        {
            "export_id": 2,
            "status": "completed",
            "start_time": None,
            "end_time": None,
            "available_until": "2026-12-01T00:00:00+00:00",
        },
        {
            "export_id": 1,
            "status": "completed",
            "start_time": None,
            "end_time": None,
            "available_until": "2027-01-28T00:00:00+00:00",
        },
    ]
    assert lb.choose_export(exports, now)["export_id"] == 1
    assert lb.choose_export(exports[:3], now)["export_id"] == 4
    assert lb.choose_export([{**exports[0], "status": "failed"}], now) is None


class FakeClient:
    """Serves listens the way the API does for min_ts: oldest `count` above it."""

    def __init__(self, timestamps):
        self.timestamps = sorted(timestamps)
        self.calls = []

    def request_json(self, method, url, *, params=None, **_):
        self.calls.append(params)
        above = [ts for ts in self.timestamps if ts > params["min_ts"]][: params["count"]]
        listens = [raw_listen(ts, msid=f"m{ts}") for ts in reversed(above)]
        return {"payload": {"count": len(listens), "listens": listens}}


def test_incremental_pages_forward_until_empty(tmp_path):
    cfg = load_config(env={})
    cfg.listenbrainz.page_size = 2
    cfg = type(cfg)(**{**cfg.__dict__, "root": tmp_path})
    client = FakeClient([10, 20, 30, 40, 50])
    added = lb.fetch_incremental(cfg, client, newest=20)
    assert added == 3
    assert [call["min_ts"] for call in client.calls] == [20, 40, 50]
    pages = list(lb.iter_pages(tmp_path / "data" / "listenbrainz" / "pages"))
    assert sorted(item["listened_at"] for item in pages) == [30, 40, 50]


def test_token_comes_from_env_and_is_required(tmp_path):
    cfg = load_config(env={})
    cfg = type(cfg)(**{**cfg.__dict__, "root": tmp_path / "a" / "b"})
    assert lb.read_token(cfg, env={"LISTENBRAINZ_USER_TOKEN": " abc "}) == "abc"
    try:
        lb.read_token(cfg, env={})
    except RuntimeError as exc:
        assert "LISTENBRAINZ_USER_TOKEN" in str(exc)
    else:
        raise AssertionError("expected a missing-token error")


# -- Spotify ------------------------------------------------------------------


def test_spotify_parser_on_synthetic_fixture():
    history = sp.load_history(FIXTURES / "spotify", min_ms_played=30000)
    assert len(history.streams) == 4  # everything is kept for skip statistics
    assert [row.track_name for row in history.listens] == ["Alpha Song", "Beta Song"]

    alpha = history.listens[0]
    ended = int(datetime(2026, 3, 1, 12, 3, 20, tzinfo=UTC).timestamp())
    assert alpha.listened_at == ended - 200  # start of play = ts - ms_played
    assert alpha.source == "spotify"
    assert (alpha.artist_name, alpha.release_name) == ("Band One", "First Album")
    assert (alpha.ms_played, alpha.skipped, alpha.shuffle) == (200000, False, False)
    assert (alpha.reason_start, alpha.reason_end) == ("clickrow", "trackdone")
    assert alpha.recording_mbid is None and alpha.artist_mbids == ()

    beta = history.listens[1]
    assert beta.ms_played == 30000 and beta.skipped is None and beta.shuffle is True

    stats = sp.skip_stats(history, 30000)
    assert stats == {
        "streams": 4,
        "track_streams": 3,
        "non_track_streams": 1,
        "listens": 2,
        "short_streams": 1,
        "skipped_flag": 1,
        "short_share": 0.3333,
    }


def test_spotify_start_prefers_offline_timestamp():
    row = {"ts": "2026-03-01T12:10:00Z", "ms_played": 200000}
    ended = int(datetime(2026, 3, 1, 12, 10, tzinfo=UTC).timestamp())
    assert sp.stream_from_json(row).started_at == ended - 200
    # Paused for a while: the play began well before ts - ms_played.
    paused = sp.stream_from_json(row | {"offline_timestamp": ended - 500})
    assert paused.started_at == ended - 500 and paused.ended_at == ended
    # Milliseconds are accepted; 0, null and a start later than the play
    # time allows fall back to ts - ms_played.
    assert sp.stream_from_json(row | {"offline_timestamp": (ended - 500) * 1000}).started_at == (
        ended - 500
    )
    for junk in (0, None, "x", True, ended - 100):
        assert sp.stream_from_json(row | {"offline_timestamp": junk}).started_at == ended - 200


def test_spotify_missing_directory_is_empty(tmp_path):
    history = sp.load_history(tmp_path / "nope", 30000)
    assert history.streams == [] and history.listens == []


# -- merge ----------------------------------------------------------------------


def lb_row(ts, track="Alpha Song", artist="Band One"):
    return Listen(ts, track, artist, "First Album", "rec-1", ("art-1",), "listenbrainz")


def sp_row(start, track="Alpha Song", artist="Band One", ms=200000):
    return Listen(
        start,
        track,
        artist,
        "First Album",
        source="spotify",
        ms_played=ms,
        skipped=False,
        reason_start="clickrow",
        reason_end="trackdone",
        shuffle=True,
    )


def test_normalize_name():
    assert normalize_name("  The  BAND" + chr(0xA0) + "One ") == "the band one"
    assert normalize_name("Stra" + chr(0xDF) + "e") == "strasse"


def test_merge_matches_within_tolerance_and_keeps_spotify_fields():
    merged = merge_listens([lb_row(1000)], [sp_row(1120, track="alpha  song")], 120)
    assert len(merged) == 1
    row = merged[0]
    assert row.source == SOURCE_MERGED
    assert (row.listened_at, row.recording_mbid, row.artist_mbids) == (1000, "rec-1", ("art-1",))
    assert (row.ms_played, row.shuffle, row.reason_end) == (200000, True, "trackdone")


def test_merge_keeps_both_outside_tolerance_or_on_name_mismatch():
    assert len(merge_listens([lb_row(1000)], [sp_row(1121)], 120)) == 2
    assert len(merge_listens([lb_row(1000)], [sp_row(1000, track="Other")], 120)) == 2
    assert len(merge_listens([lb_row(1000)], [sp_row(1000, artist="Other")], 120)) == 2


def test_merge_is_one_to_one_and_prefers_the_closest():
    merged = merge_listens([lb_row(1000), lb_row(1100)], [sp_row(1090)], 120)
    assert [(r.listened_at, r.source) for r in merged] == [
        (1000, "listenbrainz"),
        (1100, SOURCE_MERGED),
    ]
    # Two streams near one listen: only the closest merges, the other stays.
    merged = merge_listens([lb_row(1000)], [sp_row(1010), sp_row(1050)], 120)
    assert sorted(r.source for r in merged) == [SOURCE_MERGED, "spotify"]


def test_table_round_trip(tmp_path):
    rows = merge_listens([lb_row(1000), lb_row(5000, track="Solo")], [sp_row(1010)], 120)
    path = tmp_path / "out" / "listens.sqlite"
    write_table(path, rows)
    assert read_table(path) == rows


# -- spotify_id, isrc, duration_ms (L1.1) ----------------------------------------

ID_A = "5zf1HUu72H8SnFgvoGdJLQ"
ID_B = "0svqVl7FSyjewup47iNOGz"


def test_normalize_spotify_id_from_url_uri_or_id():
    from tastemap.models import normalize_spotify_id

    assert normalize_spotify_id(f"https://open.spotify.com/track/{ID_A}") == ID_A
    assert normalize_spotify_id(f"https://open.spotify.com/intl-de/track/{ID_A}?si=abc") == ID_A
    assert normalize_spotify_id(f"spotify:track:{ID_A}") == ID_A
    assert normalize_spotify_id(f" {ID_A} ") == ID_A
    assert normalize_spotify_id("spotify:episode:" + ID_A) is None
    assert normalize_spotify_id("https://open.spotify.com/album/" + ID_A) is None
    assert normalize_spotify_id("") is None and normalize_spotify_id(None) is None


def test_listenbrainz_additional_info_fields():
    raw = raw_listen(1700000000)
    raw["track_metadata"]["additional_info"] = {
        "spotify_id": f"https://open.spotify.com/track/{ID_A}",
        "isrc": "nl-4nl-21-03971",
        "duration_ms": 195840,
    }
    listen = lb.listen_from_json(raw)
    assert (listen.spotify_id, listen.isrc, listen.duration_ms) == (ID_A, "NL4NL2103971", 195840)
    plain = lb.listen_from_json(raw_listen(1700000000))
    assert (plain.spotify_id, plain.isrc, plain.duration_ms) == (None, None, None)
    raw["track_metadata"]["additional_info"] = {"duration_ms": "long", "isrc": " "}
    odd = lb.listen_from_json(raw)
    assert (odd.isrc, odd.duration_ms) == (None, None)


def test_spotify_rows_carry_the_bare_track_id():
    history = sp.load_history(FIXTURES / "spotify", min_ms_played=30000)
    assert history.listens[0].spotify_id == "0000000000000000000001"
    assert history.listens[0].isrc is None and history.listens[0].duration_ms is None


def with_id(listen, spotify_id):
    from dataclasses import replace

    return replace(listen, spotify_id=spotify_id)


def test_id_rule_window_runs_from_start_minus_tolerance_to_end_plus_tolerance():
    # Stream: start 1000, 200 s played, so it ends at 1200. Window [880, 1320].
    stream = with_id(sp_row(1000, track="Renamed Title", ms=200000), ID_A)
    for at, merged_count in ((880, 1), (1320, 1), (1150, 1), (879, 2), (1321, 2)):
        merged = merge_listens([with_id(lb_row(at), ID_A)], [stream], 120)
        assert len(merged) == merged_count, at
    row = merge_listens([with_id(lb_row(1300), ID_A)], [stream], 120)[0]
    assert row.source == SOURCE_MERGED and row.listened_at == 1300 and row.spotify_id == ID_A
    assert row.track_name == "Alpha Song" and row.ms_played == 200000


def test_rows_with_different_ids_never_merge_by_name():
    merged = merge_listens([with_id(lb_row(1000), ID_A)], [with_id(sp_row(1000), ID_B)], 120)
    assert sorted(r.source for r in merged) == ["listenbrainz", "spotify"]


def test_name_rule_applies_only_when_a_side_has_no_id():
    # ListenBrainz row has no id (a Last.fm import): the name rule still works
    # and the merged row inherits the stream's id.
    merged = merge_listens([lb_row(1000)], [with_id(sp_row(1100), ID_A)], 120)
    assert len(merged) == 1 and merged[0].spotify_id == ID_A
    # A listen stamped at the end of the play (stream 800 to 1000) matches too,
    # but not one past the end plus the tolerance.
    assert len(merge_listens([lb_row(1000)], [with_id(sp_row(800), ID_A)], 120)) == 1
    assert len(merge_listens([lb_row(1121)], [with_id(sp_row(800), ID_A)], 120)) == 2


def test_back_to_back_repeats_pair_up_whichever_end_is_stamped():
    streams = [sp_row(1000), sp_row(1200)]  # 200 s each, played twice in a row
    for stamps in ((1000, 1200), (1200, 1400)):  # stamped at starts, then at ends
        merged = merge_listens([lb_row(at) for at in stamps], streams, 120)
        assert [row.source for row in merged] == [SOURCE_MERGED, SOURCE_MERGED], stamps


def test_id_match_beats_a_closer_name_match():
    listens = [lb_row(1000), with_id(lb_row(1090, track="Alt Title"), ID_A)]
    merged = merge_listens(listens, [with_id(sp_row(1005), ID_A)], 120)
    by_time = {row.listened_at: row.source for row in merged}
    assert by_time == {1000: "listenbrainz", 1090: SOURCE_MERGED}


def test_table_round_trip_keeps_the_new_fields(tmp_path):
    from dataclasses import replace

    from tastemap.merge import field_coverage

    rows = [replace(lb_row(1000), spotify_id=ID_A, isrc="USSM12403842", duration_ms=241290),
            lb_row(2000)]  # fmt: skip
    path = tmp_path / "listens.sqlite"
    write_table(path, rows)
    assert read_table(path) == rows
    report = field_coverage(rows)
    assert report["listens"] == 2
    assert report["spotify_id"] == {"count": 1, "pct": 50.0}
    assert report["duration_ms"] == {"count": 1, "pct": 50.0}


def test_drop_before_keeps_the_boundary_and_none_keeps_all():
    rows = [lb_row(99), sp_row(100), lb_row(101)]
    assert [row.listened_at for row in drop_before(rows, 100)] == [100, 101]
    assert drop_before(rows, None) == rows
