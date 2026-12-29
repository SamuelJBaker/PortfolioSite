import math

import numpy as np
import pytest

from tastemap import embed, sessions


def test_split_sessions_gap_must_exceed_threshold():
    minute = 60
    ts = [0, 10 * minute, 40 * minute, 70 * minute + 1, 71 * minute]
    #      first  +10      +30 (same)   +30m1s (new)     same
    assert sessions.split_sessions(ts, 30) == [0, 0, 0, 1, 1]
    assert sessions.split_sessions([], 30) == []
    assert sessions.split_sessions([5], 30) == [0]
    with pytest.raises(ValueError):
        sessions.split_sessions([10, 5], 30)


def test_artist_sequences_collapse_consecutive_repeats_per_session():
    artists = ["a", "a", "b", "a", "a", "c", "c"]
    session_ids = [0, 0, 0, 0, 1, 1, 1]
    assert sessions.artist_sequences(artists, session_ids) == [["a", "b", "a"], ["a", "c"]]
    assert sessions.session_sizes(session_ids) == [4, 4, 4, 4, 3, 3, 3]


def test_vocabulary_threshold_and_order():
    plays = {"x": 3, "y": 10, "z": 2, "w": 3}
    assert embed.build_vocabulary(plays, 3) == ["y", "w", "x"]


def test_vocab_sequences_drop_unknown_then_collapse():
    seqs = [["a", "rare", "a", "b"], ["rare", "b"], ["a", "b", "a"]]
    assert embed.vocab_sequences(seqs, ["a", "b"]) == [["a", "b"], ["a", "b", "a"]]


def test_cooccurrence_window():
    vocab = ["a", "b", "c", "d"]
    counts = embed.cooccurrence([["a", "b", "c", "d"]], vocab, window=2)
    expected = np.array(
        [
            [0, 1, 1, 0],  # a: b (1 step), c (2 steps); d is 3 steps away
            [1, 0, 1, 1],
            [1, 1, 0, 1],
            [0, 1, 1, 0],
        ],
        dtype=float,
    )
    assert np.array_equal(counts, expected)


def test_sppmi_hand_computed():
    counts = np.array([[0, 4, 0], [4, 0, 1], [0, 1, 0]], dtype=float)
    # D = 10; rows = [4, 5, 1]
    out = embed.sppmi(counts, k=1)
    assert out[0, 1] == pytest.approx(math.log(4 * 10 / (4 * 5)))  # ln 2
    assert out[1, 2] == pytest.approx(math.log(1 * 10 / (5 * 1)))  # ln 2
    assert out[0, 2] == 0.0 and out[0, 0] == 0.0
    shifted = embed.sppmi(counts, k=2)
    assert shifted[0, 1] == pytest.approx(0.0) and np.all(shifted >= 0)
    assert np.array_equal(embed.sppmi(np.zeros((2, 2)), 5), np.zeros((2, 2)))


def test_tfidf_hand_computed():
    matrix, tags = embed.tfidf([{"rock": 2, "pop": 1}, {"rock": 1}, {}])
    assert tags == ["pop", "rock"]
    idf_pop = math.log(4 / 2) + 1
    idf_rock = math.log(4 / 3) + 1
    row = np.array([1 * idf_pop, 2 * idf_rock])
    assert matrix[0] == pytest.approx(row / np.linalg.norm(row))
    assert matrix[1] == pytest.approx([0.0, 1.0])
    assert np.array_equal(matrix[2], [0.0, 0.0])


def test_svd_reduce_keeps_zero_rows_exactly_zero_and_pads():
    rng = np.random.default_rng(0)
    matrix = rng.random((6, 4))
    matrix[2] = 0.0
    out = embed.svd_reduce(matrix, dim=8, power=1.0)
    assert out.shape == (6, 8)
    assert np.array_equal(out[2], np.zeros(8))
    assert np.array_equal(out[:, 4:], np.zeros((6, 4)))
    # Full-rank reduction preserves the row Gram matrix (U S S U^T = M M^T).
    assert out @ out.T == pytest.approx(matrix @ matrix.T)


def test_fused_cosine_is_the_alpha_blend():
    b = np.array([[1.0, 0.0], [0.6, 0.8], [0.0, 0.0]])
    c = np.array([[0.0, 2.0], [0.0, 5.0], [3.0, 0.0]])
    alpha = 0.3
    z = embed.fuse(b, c, alpha)
    assert float(z[0] @ z[1]) == pytest.approx(alpha * 0.6 + (1 - alpha) * 1.0)
    assert np.linalg.norm(z[0]) == pytest.approx(1.0)
    # Missing behavior block: zeros there, content still weighted.
    assert np.array_equal(z[2][:2], [0.0, 0.0])
    assert np.linalg.norm(z[2]) == pytest.approx(math.sqrt(1 - alpha))


def _toy():
    seqs = [["a", "b", "c"], ["a", "b"], ["c", "d"], ["d", "c", "a"], ["e", "e2"]] * 3
    plays = {"a": 9, "b": 6, "c": 9, "d": 6, "e": 3, "e2": 1}
    tags = {"a": {"rock": 2}, "b": {"rock": 1, "pop": 1}, "c": {"pop": 3}, "e": {"jazz": 1}}
    return seqs, plays, tags


def _build(method="sppmi", seed=7):
    seqs, plays, tags = _toy()
    return embed.build_embedding(
        seqs, plays, tags, min_artist_plays=3, window=5, sppmi_k=1, behavior_dim=4,
        content_dim=4, alpha=0.5, method=method, sgns_epochs=5, seed=seed,
    )  # fmt: skip


def test_build_embedding_flags_missing_blocks():
    emb = _build()
    assert emb.ids == ["a", "c", "b", "d", "e"]
    index = emb.index()
    assert emb.fused.shape == (5, 8)
    assert not emb.has_content[index["d"]] and emb.has_content[index["a"]]
    # "e" only ever sits next to out-of-vocabulary "e2": no behavior vector.
    assert not emb.has_behavior[index["e"]] and emb.has_behavior[index["a"]]
    assert np.array_equal(emb.fused[index["d"]][4:], np.zeros(4))
    assert np.array_equal(emb.fused[index["e"]][:4], np.zeros(4))
    again = _build()
    assert np.array_equal(emb.fused, again.fused)


def test_neighbor_table_skips_artists_without_a_vector():
    emb = _build()
    names = {a: a.upper() for a in emb.ids}
    plays = _toy()[1]
    rows = embed.neighbor_table(emb, names, plays, top=5, count=2)
    by_name = {row["name"]: row for row in rows}
    assert by_name["E"]["behavior"] == [] and by_name["D"]["content"] == []
    assert len(by_name["A"]["fused"]) == 2
    assert "E" not in {item["name"] for item in by_name["A"]["behavior"]}
    text = embed.neighbor_markdown(rows)
    assert "(no vector)" in text and text.count("\n") == 7


def test_sgns_is_seeded():
    first, second = _build("sgns"), _build("sgns")
    assert np.array_equal(first.behavior, second.behavior)
    assert first.has_behavior.tolist() == [True, True, True, True, False]
    assert not np.array_equal(first.behavior, _build("sgns", seed=8).behavior)


def test_stable_hash_is_crc32_not_the_salted_builtin():
    assert embed.stable_hash("abc") == 891568578


_CHILD = """
import hashlib, sys, tempfile, pathlib
import numpy as np
from tests.conftest import make_project
from tastemap import pipeline
with tempfile.TemporaryDirectory() as tmp:
    cfg = make_project(pathlib.Path(tmp))
    results = pipeline.build(cfg)
    vectors = np.ascontiguousarray(results["embedding"].behavior)
    artifact = (cfg.out_dir / "taste.v1.json").read_bytes()
sys.stderr.write(hashlib.sha256(vectors.tobytes()).hexdigest() + " ")
sys.stderr.write(hashlib.sha256(artifact).hexdigest())
"""


def test_separate_processes_give_identical_vectors_and_artifact():
    """Two interpreters with different hash salts must agree byte for byte."""
    import os
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    digests = []
    for salt in ("1", "2", "random"):
        env = {**os.environ, "PYTHONHASHSEED": salt}
        done = subprocess.run(
            [sys.executable, "-c", _CHILD], cwd=root, env=env, capture_output=True, text=True
        )
        assert done.returncode == 0, done.stderr
        digests.append(done.stderr.strip().split()[-2:])
    assert digests[0] == digests[1] == digests[2]
    assert all(len(part) == 64 for part in digests[0])


# -- content imputation (L1.1) ---------------------------------------------------


def test_impute_content_hand_case():
    # Behavior: artist 3 (untagged) sits at 60 degrees from artist 0, 90 from
    # artist 1, and opposite artist 2.
    behavior = np.array([[1.0, 0.0], [0.0, 1.0], [-1.0, 0.0], [0.5, np.sqrt(3) / 2]])
    behavior[3] = [0.6, 0.8]  # cos to a0 = 0.6, a1 = 0.8, a2 = -0.6
    content = np.array([[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0], [0.0, 0.0, 0.0]])
    tagged = np.array([True, True, True, False])
    out, imputed = embed.impute_content(behavior, content, tagged, k=3)
    # weights max(cos, 0) = 0.6, 0.8, 0 -> mean direction (0.6, 0.8, 0), norm 1
    assert out[3] == pytest.approx([0.6, 0.8, 0.0])
    assert imputed.tolist() == [False, False, False, True]
    assert np.array_equal(out[:3], content[:3])  # tagged rows are never touched

    # k = 1: only the nearest tagged neighbor (artist 1) contributes.
    out, _ = embed.impute_content(behavior, content, tagged, k=1)
    assert out[3] == pytest.approx([0.0, 1.0, 0.0])


def test_impute_content_leaves_zero_when_no_positive_neighbor():
    behavior = np.array([[1.0, 0.0], [-1.0, 0.0], [0.0, 0.0]])
    content = np.array([[1.0, 0.0], [0.0, 0.0], [0.0, 0.0]])
    tagged = np.array([True, False, False])
    out, imputed = embed.impute_content(behavior, content, tagged, k=10)
    assert np.array_equal(out, content)  # cosine -1 -> weight 0; no behavior -> skipped
    assert not imputed.any()
    out, imputed = embed.impute_content(behavior, content, tagged, k=0)
    assert not imputed.any()


def test_untagged_donors_are_never_used():
    behavior = np.array([[1.0, 0.0], [1.0, 0.0], [0.0, 1.0]])
    content = np.array([[0.0, 0.0], [0.0, 0.0], [0.0, 1.0]])
    tagged = np.array([False, False, True])
    out, imputed = embed.impute_content(behavior, content, tagged, k=10)
    # Rows 0 and 1 are identical in behavior but may only borrow from row 2,
    # which is orthogonal to them: nothing to borrow.
    assert not imputed.any() and np.array_equal(out, content)


def test_content_source_labels_and_alpha():
    seqs, plays, tags = _toy()
    emb = embed.build_embedding(
        seqs, plays, tags, min_artist_plays=3, window=5, sppmi_k=1, behavior_dim=4,
        content_dim=4, alpha=0.65, method="sppmi", impute_k=10,
        tag_sources={"a": "artist", "b": "recordings", "c": "artist", "e": "artist"},
    )  # fmt: skip
    source = dict(zip(emb.ids, emb.content_source, strict=True))
    assert source == {"a": "tags", "b": "recording_tags", "c": "tags", "d": "imputed", "e": "tags"}
    index = emb.index()
    assert emb.has_content[index["d"]] and emb.untagged.tolist() == [
        False,
        False,
        False,
        True,
        False,
    ]
    assert np.linalg.norm(emb.content[index["d"]]) == pytest.approx(1.0)
    # Fully populated rows have unit norm: alpha + (1 - alpha) = 1.
    assert np.linalg.norm(emb.fused[index["a"]]) == pytest.approx(1.0)
    assert np.linalg.norm(emb.fused[index["a"]][:4]) == pytest.approx(np.sqrt(0.65))

    share = embed.untagged_neighbor_share(emb, 2)
    assert share["untagged"] == 1 and share["vocabulary"] == 5
    assert share["untagged_share_of_vocabulary"] == pytest.approx(0.2)
    assert share["mean_untagged_share_of_neighbors"] == 0.0  # its neighbors are all tagged
