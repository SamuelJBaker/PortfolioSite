from tastemap import enrich
from tastemap.models import Listen

G = "genre-mbid"


def listen(ts, artist, mbids=(), rec=None, track="t"):
    return Listen(ts, track, artist, "rel", rec, tuple(mbids), "listenbrainz")


def test_normalize_tag():
    assert enrich.normalize_tag("  Hip-Hop ") == "hip hop"
    assert enrich.normalize_tag("Indie   ROCK") == "indie rock"
    assert enrich.normalize_tag("singer-songwriter") == "singer songwriter"


def test_normalize_tags_merges_sums_and_filters():
    entries = [
        {"tag": "Hip-Hop", "count": 1},
        {"tag": "hip hop", "count": 1, "genre_mbid": G},  # merges: count 2, genre
        {"tag": "seen live", "count": 1},  # no genre, count 1: dropped
        {"tag": "british", "count": 2},  # no genre, count 2: kept
        {"tag": "Trip-Hop", "count": 1, "genre_mbid": G},  # genre: kept at count 1
        {"tag": "  ", "count": 9},
    ]
    assert enrich.normalize_tags(entries, min_tag_count=2) == [
        {"tag": "hip hop", "count": 2, "genre": True},
        {"tag": "british", "count": 2, "genre": False},
        {"tag": "trip hop", "count": 1, "genre": True},
    ]


def test_two_weak_duplicates_reach_the_threshold_together():
    entries = [{"tag": "lo-fi", "count": 1}, {"tag": "lo fi", "count": 1}]
    assert enrich.normalize_tags(entries, 2) == [{"tag": "lo fi", "count": 2, "genre": False}]


def test_artist_identity_and_name_fallback():
    metadata = {
        "mb-a": {"found": True, "name": "Band A", "tags": [{"tag": "rock", "count": 3}]},
        "mb-b": {"found": True, "name": "Band B", "tags": []},
    }
    listens = [
        listen(1, "Band A", ["mb-a"]),
        listen(2, "Band A feat. Guest", ["mb-a", "mb-guest"]),  # lead artist wins
        listen(3, "band  a"),  # unmapped: exact normalized name match
        listen(4, "B-Band", ["mb-b"]),  # credited alias of a single-artist listen
        listen(5, "b-band"),
        listen(6, "Nobody Knows"),
    ]
    result = enrich.build_enrichment(listens, metadata, min_tag_count=2)
    assert enrich.artist_ids(listens, result) == [
        "mb-a",
        "mb-a",
        "mb-a",
        "mb-b",
        "mb-b",
        "name:nobody-knows",
    ]
    artists = result["artists"]
    assert artists["mb-a"]["plays"] == 3 and artists["mb-a"]["name"] == "Band A"
    assert artists["mb-a"]["tag_source"] == "artist"
    assert artists["name:nobody-knows"] == {
        "name": "Nobody Knows",
        "mbid": None,
        "plays": 1,
        "tags": [],
        "tag_source": None,
    }
    # "Band A feat. Guest" has two MBIDs, so it never becomes a name alias.
    assert "band a feat. guest" not in result["name_index"]


def test_ambiguous_name_goes_to_the_most_played():
    listens = [
        listen(1, "Twin", ["mb-x"]),
        listen(2, "Twin", ["mb-y"]),
        listen(3, "Twin", ["mb-y"]),
    ]
    assert enrich.build_name_index(listens, {})["twin"] == "mb-y"


def test_recording_tags_fill_in_only_for_untagged_artists():
    metadata = {
        "mb-a": {"found": True, "name": "Tagged", "tags": [{"tag": "rock", "count": 2}]},
        "mb-b": {"found": True, "name": "Untagged", "tags": []},
    }
    listens = [
        listen(1, "Tagged", ["mb-a"], rec="r0"),
        listen(2, "Untagged", ["mb-b"], rec="r1"),
        listen(3, "Untagged", ["mb-b"], rec="r2"),
        listen(4, "Untagged", ["mb-b"], rec="r2"),
    ]
    group = [{"tag": "Folk-Rock", "count": 2, "genre_mbid": G}]
    recording_tags = {
        "r0": {
            "release_group_mbid": "g0",
            "recording": [{"tag": "jazz", "count": 9}],
            "release_group": [],
        },
        # r1 and r2 share a release group: its tags count once.
        "r1": {
            "release_group_mbid": "g1",
            "recording": [{"tag": "sad", "count": 1}],
            "release_group": group,
        },
        "r2": {
            "release_group_mbid": "g1",
            "recording": [{"tag": "sad", "count": 1}],
            "release_group": group,
        },
    }
    artists = enrich.build_enrichment(listens, metadata, 2, recording_tags)["artists"]
    assert artists["mb-a"]["tags"] == [{"tag": "rock", "count": 2, "genre": False}]
    assert artists["mb-b"]["tag_source"] == "recordings"
    assert artists["mb-b"]["tags"] == [
        {"tag": "folk rock", "count": 2, "genre": True},
        {"tag": "sad", "count": 2, "genre": False},
    ]


def test_coverage_report():
    metadata = {"mb-a": {"found": True, "name": "A", "tags": [{"tag": "rock", "count": 2}]}}
    listens = [listen(1, "A", ["mb-a"]), listen(2, "a"), listen(3, "Zed"), listen(4, "Zed")]
    report = enrich.coverage_report(listens, enrich.build_enrichment(listens, metadata, 2))
    assert report["listens"] == 4 and report["artists"] == 2
    assert report["pct_listens_with_artist_mbid"] == 25.0
    assert report["pct_listens_with_artist_mbid_after_name_fallback"] == 50.0
    assert report["pct_artists_with_tag"] == 50.0
    assert report["pct_listens_with_tag"] == 50.0
    assert report["top_tags"] == [{"tag": "rock", "listens": 2, "artists": 1}]


class FakeClient:
    def __init__(self):
        self.calls = 0

    def request_json(self, method, url, *, params=None, **_):
        self.calls += 1
        wanted = params["artist_mbids"].split(",")
        return [
            {
                "artist_mbid": m,
                "name": m.upper(),
                "rels": {"x": "y"},
                "tag": {"artist": [{"artist_mbid": m, "tag": "rock", "count": 1, "genre_mbid": G}]},
            }
            for m in wanted
            if m != "gone"
        ]


def test_metadata_is_fetched_once_and_misses_are_remembered(tmp_path):
    from tastemap.config import load_config

    cfg = load_config(env={})
    cfg.listenbrainz.artist_batch_size = 2
    cfg = type(cfg)(**{**cfg.__dict__, "root": tmp_path})
    client = FakeClient()
    first = enrich.fetch_metadata(cfg, client, ["b", "a", "gone"])
    assert client.calls == 2
    assert first["a"] == {
        "found": True,
        "name": "A",
        "tags": [{"tag": "rock", "count": 1, "genre_mbid": G}],
    }
    assert first["gone"] == {"found": False, "name": None, "tags": []}
    enrich.fetch_metadata(cfg, client, ["a", "b", "gone"])
    assert client.calls == 2  # warm cache: no request at all
