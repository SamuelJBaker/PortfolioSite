import math

import numpy as np
import pytest

from tastemap import project


def test_perplexity_rule():
    assert project.tsne_perplexity(307, 30) == 30
    assert project.tsne_perplexity(31, 30) == 10
    assert project.tsne_perplexity(10, 30) == pytest.approx(3.0)


def test_scale_preserves_aspect_ratio():
    points = np.array([[0.0, 10.0], [4.0, 10.0], [2.0, 11.0]])
    out = project.scale_to_unit_box(points)
    assert out[:, 0].min() == -1.0 and out[:, 0].max() == 1.0
    assert out[:, 1].min() == -0.25 and out[:, 1].max() == 0.25  # 1:4 range kept
    assert np.array_equal(project.scale_to_unit_box(np.array([[3.0, 3.0]])), [[0.0, 0.0]])


def test_select_map_artists_caps_by_plays_and_skips_zero_vectors():
    ids = ["a", "b", "c", "d"]
    fused = np.array([[1.0, 0.0], [0.0, 0.0], [0.0, 1.0], [1.0, 1.0]])
    plays = {"a": 5, "b": 50, "c": 7, "d": 7}
    keep, skipped = project.select_map_artists(ids, fused, plays, max_artists=2)
    assert [ids[i] for i in keep] == ["c", "d"]
    assert skipped == ["b"]


def test_renumber_by_size_keeps_noise():
    assert project.renumber_by_size([5, 5, -1, 2, 2, 2, 9]) == [1, 1, -1, 0, 0, 0, 2]


def test_cluster_tag_scores_hand_computed():
    cluster = [0, 0, 1, -1]
    tags = [{"rock": 3.0, "pop": 1.0}, {"rock": 1.0}, {"pop": 2.0}, {"jazz": 1.0}]
    scores = project.cluster_tag_scores(cluster, tags)
    idf_rock = math.log(5 / 3) + 1  # 2 of 4 artists carry rock
    idf_pop = math.log(5 / 3) + 1
    assert scores[0][0][0] == "rock"
    assert scores[0][0][1] == pytest.approx(((0.75 + 1.0) / 2) * idf_rock)
    assert scores[0][1] == ("pop", pytest.approx((0.25 / 2) * idf_pop))
    assert scores[1] == [("pop", pytest.approx(1.0 * idf_pop))]
    assert -1 not in scores


def test_describe_clusters_uses_only_tags():
    cluster = [0, 0, 1, -1]
    xy = np.array([[0.0, 0.0], [1.0, 1.0], [-1.0, 0.5], [0.3, 0.3]])
    tags = [{"rock": 1.0}, {"rock": 1.0, "indie": 1.0}, {}, {"jazz": 1.0}]
    out = project.describe_clusters(cluster, xy, tags, label_tags=3)
    assert out[0] == {
        "id": 0, "label": "rock / indie", "top_tags": ["rock", "indie"], "size": 2,
        "cx": 0.5, "cy": 0.5,
    }  # fmt: skip
    assert out[1]["label"] == "untagged" and out[1]["top_tags"] == []


def _blobs():
    rng = np.random.default_rng(3)
    centers = np.eye(6)[:3] * 5
    vectors = np.vstack([c + rng.normal(0, 0.15, (20, 6)) for c in centers])
    ids = [f"a{i:02d}" for i in range(60)]
    plays = {artist: 100 - i for i, artist in enumerate(ids)}
    tags = {a: {("rock", "pop", "jazz")[i // 20]: 1.0} for i, a in enumerate(ids)}
    return ids, vectors, plays, tags


def test_build_projection_on_three_blobs_is_deterministic():
    ids, vectors, plays, tags = _blobs()
    kwargs = dict(max_map_artists=600, max_perplexity=30, min_cluster_size=8, label_tags=3, seed=11)
    first = project.build_projection(ids, vectors, plays, tags, **kwargs)
    second = project.build_projection(ids, vectors, plays, tags, **kwargs)
    assert np.array_equal(first.xy, second.xy) and first.cluster == second.cluster
    assert first.ids == ids and first.skipped == []
    assert np.abs(first.xy).max() == pytest.approx(1.0)
    assert len(first.clusters) == 3
    assert sorted(c["label"] for c in first.clusters) == ["jazz", "pop", "rock"]
    for start in (0, 20, 40):
        assert len(set(first.cluster[start : start + 20])) == 1
