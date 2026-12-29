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


def test_describe_clusters_labels_from_core_members_with_real_tags():
    cluster = [0, 0, 0, 1, 1]
    core = [True, True, False, True, False]
    xy = np.array([[0.0, 0.0], [1.0, 1.0], [9.0, 9.0], [-1.0, 0.5], [0.3, 0.3]])
    # Artist 2 is attached (not core): its tag must not reach the label.
    # Artist 3 is core but imputed, so it arrives with no tags.
    tags = [{"rock": 1.0}, {"rock": 1.0, "indie": 1.0}, {"polka": 5.0}, {}, {"jazz": 1.0}]
    out = project.describe_clusters(cluster, core, xy, tags, label_tags=3)
    assert out[0] == {
        "id": 0, "label": "rock / indie", "top_tags": ["rock", "indie"], "size": 3,
        "core_size": 2, "cx": 0.5, "cy": 0.5,
    }  # fmt: skip
    assert out[1]["label"] == "untagged" and out[1]["top_tags"] == []
    assert (out[1]["size"], out[1]["core_size"]) == (2, 1)
    assert (out[1]["cx"], out[1]["cy"]) == (-1.0, 0.5)


def test_attach_noise_similarity_weighted_vote():
    def at(degrees):
        return [np.cos(np.radians(degrees)), np.sin(np.radians(degrees))]

    # Cluster 0 core at 0, 10, 20 degrees; cluster 1 core at 90 and 100.
    # The noise point at 60 degrees has cosines 0.5, 0.643, 0.766 to cluster 0
    # and 0.866, 0.766 to cluster 1.
    vectors = np.array([at(0), at(10), at(20), at(90), at(100), at(60)])
    labels = [0, 0, 0, 1, 1, -1]
    # k = 3: nearest are 90 (0.866), 20 (0.766), 100 (0.766) -> cluster 1 wins 1.632 to 0.766
    out, core, affinity = project.attach_noise(vectors, labels, attach_k=3)
    assert out == [0, 0, 0, 1, 1, 1]
    assert core == [True, True, True, True, True, False]
    assert affinity[5] == pytest.approx((0.8660 + 0.7660 + 0.7660) / 3, abs=1e-3)
    # k = 5: cluster 0 sums 0.5 + 0.643 + 0.766 = 1.909 against 1.632 -> cluster 0
    out, _, affinity = project.attach_noise(vectors, labels, attach_k=5)
    assert out[5] == 0
    assert affinity[5] == pytest.approx((0.5 + 0.6428 + 0.7660 + 0.8660 + 0.7660) / 5, abs=1e-3)
    # Core artists keep their cluster; affinity excludes the artist itself.
    _, _, affinity = project.attach_noise(vectors, labels, attach_k=2)
    assert affinity[0] == pytest.approx((np.cos(np.radians(10)) + np.cos(np.radians(20))) / 2)


def test_attach_noise_falls_back_to_the_nearest_when_all_weights_are_zero():
    vectors = np.array([[1.0, 0.0], [1.0, 0.1], [-1.0, 0.0]])
    out, core, affinity = project.attach_noise(vectors, [0, 0, -1], attach_k=2)
    assert out == [0, 0, 0] and core == [True, True, False]
    assert affinity[2] < 0


def test_attach_noise_without_any_cluster_makes_one_non_core_cluster():
    vectors = np.array([[1.0, 0.0], [0.0, 1.0], [1.0, 1.0]])
    out, core, affinity = project.attach_noise(vectors, [-1, -1, -1], attach_k=5)
    assert out == [0, 0, 0] and core == [False, False, False]
    assert affinity[2] == pytest.approx(np.sqrt(0.5))


GRID = [
    {"min_cluster_size": 5, "min_samples": 1, "clusters": 12, "noise": 90},
    {"min_cluster_size": 8, "min_samples": 1, "clusters": 7, "noise": 120},
    {"min_cluster_size": 8, "min_samples": 2, "clusters": 7, "noise": 110},
    {"min_cluster_size": 12, "min_samples": 2, "clusters": 7, "noise": 110},
    {"min_cluster_size": 12, "min_samples": 1, "clusters": 7, "noise": 110},
    {"min_cluster_size": 12, "min_samples": 3, "clusters": 5, "noise": 50},
    {"min_cluster_size": 5, "min_samples": 3, "clusters": 3, "noise": 10},
]


def key(row):
    return (row["min_cluster_size"], row["min_samples"])


def test_rank_settings_prefers_most_clusters_in_range():
    ranked = project.rank_settings(GRID)
    # In range (5 to 8): 7 clusters beat 5 despite more noise. Among the 7s:
    # fewest noise, then larger min_cluster_size, then smaller min_samples.
    assert [key(r) for r in ranked[:5]] == [(12, 1), (12, 2), (8, 2), (8, 1), (12, 3)]
    assert all(r["in_range"] for r in ranked[:5])
    # Out of range: closest to the range first (3 is 2 away, 12 is 4 away).
    assert [key(r) for r in ranked[5:]] == [(5, 3), (5, 1)]
    assert not ranked[5]["in_range"]


def test_choose_setting_skips_candidates_with_duplicate_labels():
    assert key(project.choose_setting(GRID)) == (12, 1)
    chosen = project.choose_setting(GRID, lambda row: row["min_cluster_size"] == 12)
    assert key(chosen) == (8, 2) and chosen["duplicate_labels"] is False
    # Every candidate has duplicates: keep the top-ranked one and say so.
    chosen = project.choose_setting(GRID, lambda row: True)
    assert key(chosen) == (12, 1) and chosen["duplicate_labels"] is True


def test_has_duplicate_labels_compares_the_tag_triples():
    a = {"top_tags": ["indie rock", "rock", "pop"]}
    assert project.has_duplicate_labels([a, {"top_tags": ["indie rock", "rock", "pop"]}])
    assert not project.has_duplicate_labels([a, {"top_tags": ["rock", "indie rock", "pop"]}])
    # Untagged clusters carry no label and cannot collide.
    assert not project.has_duplicate_labels([{"top_tags": []}, {"top_tags": []}, a])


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
    assert all(first.core) and min(first.cluster) == 0
    assert all(c["size"] == c["core_size"] == 20 for c in first.clusters)
    assert min(first.affinity) > 0.9
    assert sorted(c["label"] for c in first.clusters) == ["jazz", "pop", "rock"]
    for start in (0, 20, 40):
        assert len(set(first.cluster[start : start + 20])) == 1
