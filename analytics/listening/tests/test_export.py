import hashlib
import json
import re

import pytest

from tastemap import export, pipeline, profile

from .conftest import make_project


def test_round_floats_and_canonical_bytes():
    doc = {"b": [0.123456, -0.00001, 1], "a": {"z": 2.5, "y": None, "x": True}}
    assert export.round_floats(doc, 4) == {
        "b": [0.1235, 0.0, 1],
        "a": {"z": 2.5, "y": None, "x": True},
    }
    text = export.canonical_json(doc, 4)
    assert text == b'{"a":{"x":true,"y":null,"z":2.5},"b":[0.1235,0.0,1]}\n'
    with pytest.raises(export.ExportError):
        export.round_floats({"bad": float("nan")}, 4)


def test_non_ascii_names_are_escaped():
    assert export.canonical_json({"name": "Sigur R" + chr(0xF3) + "s"}, 4) == (
        b'{"name":"Sigur R\\u00f3s"}\n'
    )


def test_example_file_validates():
    export.validate(json.loads(export.EXAMPLE_PATH.read_text(encoding="utf-8")))


def test_validation_fails_loudly():
    doc = json.loads(export.EXAMPLE_PATH.read_text(encoding="utf-8"))
    doc["eras"][0]["values"]["breadth"] = 1.5
    del doc["meta"]["seed"]
    doc["artists"][0]["surprise"] = 1
    with pytest.raises(export.ExportError) as caught:
        export.validate(doc)
    message = str(caught.value)
    assert "3 errors" in message and "breadth" in message and "seed" in message


def test_build_output_matches_the_contract(synthetic_cfg):
    results = pipeline.build(synthetic_cfg)
    path = synthetic_cfg.out_dir / "taste.v1.json"
    doc = json.loads(path.read_bytes())
    export.validate(doc)

    assert doc["meta"]["schema_version"] == 1
    assert doc["meta"]["seed"] == synthetic_cfg.seed
    assert doc["meta"]["config_hash"] == synthetic_cfg.config_hash
    assert doc["meta"]["listen_count"] == len(results["data"].listens)
    assert doc["meta"]["sources"] == ["listenbrainz"]
    assert [axis["key"] for axis in doc["axes"]] == profile.AXIS_KEYS
    assert set(doc["profiles"]["all_time"]["values"]) == set(profile.AXIS_KEYS)

    ids = [artist["id"] for artist in doc["artists"]]
    assert len(ids) == len(set(ids)) and len(ids) <= synthetic_cfg.project.max_map_artists
    plays = [artist["plays"] for artist in doc["artists"]]
    assert plays == sorted(plays, reverse=True)
    assert all(len(artist["top_tags"]) <= 3 for artist in doc["artists"])
    cluster_ids = {cluster["id"] for cluster in doc["clusters"]}
    assert {a["cluster"] for a in doc["artists"]} == cluster_ids  # no -1 after attachment
    for cluster in doc["clusters"]:
        members = [a for a in doc["artists"] if a["cluster"] == cluster["id"]]
        assert cluster["size"] == len(members)
        assert cluster["core_size"] == sum(1 for a in members if a["core"])
    assert all(
        a["content_source"] in ("tags", "recording_tags", "imputed", "none") for a in doc["artists"]
    )
    assert all(a["top_tags"] == [] for a in doc["artists"] if a["content_source"] == "imputed")
    assert sum(era["n_listens"] for era in doc["eras"]) == doc["meta"]["listen_count"]
    for era in doc["eras"]:
        assert sum(era["artist_plays"].values()) == era["n_listens"]
    assert doc["profiles"]["recent"]["t_ref"] == doc["meta"]["last_listen"]
    assert doc["drift"]["windows"][0]["jsd"] is None
    # No wall-clock or float noise: every float has at most 4 decimals.
    text = path.read_text(encoding="ascii")
    assert text.endswith("\n") and text.count("\n") == 1
    assert not re.search(r"\d\.\d{5,}", text)
    report = results["export"]
    assert report["bytes"] == len(text) and not report["over_target"]


def test_two_builds_are_byte_identical(tmp_path):
    hashes = []
    for name in ("one", "two"):
        cfg = make_project(tmp_path / name)
        pipeline.build(cfg)
        hashes.append(hashlib.sha256((cfg.out_dir / "taste.v1.json").read_bytes()).hexdigest())
    assert hashes[0] == hashes[1]
    # Rebuilding in place is stable too.
    pipeline.build(cfg)
    assert hashlib.sha256((cfg.out_dir / "taste.v1.json").read_bytes()).hexdigest() == hashes[0]


def test_seed_is_recorded_and_only_moves_what_depends_on_it(tmp_path):
    cfg = make_project(tmp_path / "a")
    pipeline.build(cfg)
    first = json.loads((cfg.out_dir / "taste.v1.json").read_bytes())
    other = make_project(tmp_path / "b")
    other = type(other)(**{**other.__dict__, "seed": other.seed + 1})
    pipeline.build(other)
    second = json.loads((other.out_dir / "taste.v1.json").read_bytes())
    assert second["meta"]["seed"] == first["meta"]["seed"] + 1
    # SGNS vectors are seeded, so the map and eclecticism move...
    assert [a["x"] for a in first["artists"]] != [a["x"] for a in second["artists"]]
    # ...while every axis that does not use vectors stays put.
    for key in profile.AXIS_KEYS:
        if key != "eclecticism":
            assert (
                first["profiles"]["all_time"]["values"][key]
                == second["profiles"]["all_time"]["values"][key]
            )


def test_oversized_export_trims_artist_plays_to_the_map(synthetic_cfg):
    synthetic_cfg.export.max_bytes = 2000
    synthetic_cfg.embed.min_artist_plays = 25  # leaves rarely played artists off the map
    results = pipeline.build(synthetic_cfg)
    report = results["export"]
    assert report["artist_plays_trimmed_to_map"] and report["bytes"] < report["bytes_untrimmed"]
    assert report["over_target"]  # still reported honestly when trimming is not enough
    doc = json.loads((synthetic_cfg.out_dir / "taste.v1.json").read_bytes())
    on_map = {artist["id"] for artist in doc["artists"]}
    assert all(set(era["artist_plays"]) <= on_map for era in doc["eras"])


def test_comparison_run_does_not_overwrite_the_artifact(synthetic_cfg):
    assert synthetic_cfg.embed.behavior_method == "sgns"
    pipeline.build(synthetic_cfg)
    path = synthetic_cfg.out_dir / "taste.v1.json"
    before = path.read_bytes()
    results = pipeline.build(synthetic_cfg, "sppmi")
    assert "export" not in results and path.read_bytes() == before
    assert (synthetic_cfg.out_dir / "neighbors.sppmi.md").exists()
    assert (synthetic_cfg.out_dir / "profiles_report.sppmi.json").exists()


def test_schema_accepts_null_axis_values_only_as_null():
    doc = json.loads(export.EXAMPLE_PATH.read_text(encoding="utf-8"))
    doc["eras"][0]["values"]["discovery"] = None
    doc["profiles"]["all_time"]["values"]["replay"] = None
    export.validate(doc)
    assert b'"discovery":null' in export.canonical_json(doc, 4)
    doc["eras"][0]["values"]["discovery"] = "n/a"
    with pytest.raises(export.ExportError):
        export.validate(doc)
    del doc["eras"][0]["values"]["discovery"]  # null is allowed, absence is not
    with pytest.raises(export.ExportError):
        export.validate(doc)
