"""Artist vectors: behavioral (co-listening), content (tags), and fused.

Behavioral default: gensim skip-gram with negative sampling (SGNS) over the
artist sequences of sessions. The alternative is shifted positive PMI over
artist co-occurrence, factorized by SVD, which is the matrix-factorization
form of SGNS (Levy and Goldberg 2014). With the L1 shift of log 5 it zeroed
the most played artists, so the alternative now defaults to no shift (k = 1).

All SVDs here are dense and exact (numpy LAPACK): the matrices are a few
hundred rows, and it keeps the result free of iterative-solver randomness.
"""

from __future__ import annotations

import math
import zlib
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from tastemap.sessions import collapse_repeats


@dataclass(frozen=True)
class Embedding:
    ids: list[str]  # vocabulary, by plays (desc) then id
    behavior: np.ndarray  # (n, behavior_dim), rows L2-normalized or zero
    content: np.ndarray  # (n, content_dim), rows L2-normalized or zero
    fused: np.ndarray  # (n, behavior_dim + content_dim)
    has_behavior: np.ndarray  # bool (n,)
    has_content: np.ndarray  # bool (n,); True for imputed vectors too
    behavior_method: str
    # "tags", "recording_tags", "imputed", or "none", per artist
    content_source: list[str] = field(default_factory=list)

    @property
    def untagged(self) -> np.ndarray:
        """Artists with no tags from any source (imputed or none)."""
        return np.array([src in ("imputed", "none") for src in self.content_source], dtype=bool)

    def index(self) -> dict[str, int]:
        return {artist_id: i for i, artist_id in enumerate(self.ids)}


# -- helpers -------------------------------------------------------------------


def build_vocabulary(plays: dict[str, int], min_artist_plays: int) -> list[str]:
    kept = [artist for artist, count in plays.items() if count >= min_artist_plays]
    return sorted(kept, key=lambda artist: (-plays[artist], artist))


def l2_normalize_rows(matrix: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    safe = np.where(norms > 0, norms, 1.0)
    return np.where(norms > 0, matrix / safe, 0.0)


def _fix_signs(u: np.ndarray) -> np.ndarray:
    """Make the largest-magnitude entry of each column positive, so the SVD
    basis does not depend on LAPACK's arbitrary sign choice."""
    if u.size == 0:
        return u
    pivots = np.argmax(np.abs(u), axis=0)
    signs = np.sign(u[pivots, np.arange(u.shape[1])])
    signs[signs == 0] = 1.0
    return u * signs


def svd_reduce(matrix: np.ndarray, dim: int, power: float) -> np.ndarray:
    """Top-`dim` left singular vectors scaled by singular values ** power.

    Output always has `dim` columns; missing ranks are zero-padded.
    """
    n = matrix.shape[0]
    out = np.zeros((n, dim), dtype=np.float64)
    if n == 0 or matrix.shape[1] == 0 or not np.any(matrix):
        return out
    u, s, _vt = np.linalg.svd(matrix, full_matrices=False)
    keep = min(dim, int(np.sum(s > 1e-10)))
    out[:, :keep] = _fix_signs(u[:, :keep]) * (s[:keep] ** power)
    # An all-zero input row is exactly zero in theory but comes back as
    # ~1e-17 noise, which L2 normalization would blow up into a fake vector.
    out[~np.any(matrix != 0, axis=1)] = 0.0
    return out


# -- behavioral ----------------------------------------------------------------


def vocab_sequences(sequences: Sequence[Sequence[str]], vocab: Sequence[str]) -> list[list[str]]:
    """Drop out-of-vocabulary artists, then collapse repeats again."""
    known = set(vocab)
    filtered = (collapse_repeats([a for a in seq if a in known]) for seq in sequences)
    return [seq for seq in filtered if len(seq) >= 2]


def cooccurrence(
    sequences: Sequence[Sequence[str]], vocab: Sequence[str], window: int
) -> np.ndarray:
    """Symmetric counts of artist pairs at most `window` steps apart."""
    index = {artist: i for i, artist in enumerate(vocab)}
    counts = np.zeros((len(vocab), len(vocab)), dtype=np.float64)
    for seq in sequences:
        ids = [index[a] for a in seq]
        for i, left in enumerate(ids):
            for right in ids[i + 1 : i + 1 + window]:
                if left != right:
                    counts[left, right] += 1.0
                    counts[right, left] += 1.0
    return counts


def sppmi(counts: np.ndarray, k: float) -> np.ndarray:
    """max(PMI - log k, 0) with PMI = log(#(w,c) * D / (#w * #c))."""
    total = counts.sum()
    if total == 0:
        return np.zeros_like(counts)
    rows = counts.sum(axis=1, keepdims=True)
    cols = counts.sum(axis=0, keepdims=True)
    with np.errstate(divide="ignore", invalid="ignore"):
        pmi = np.log(counts * total / (rows * cols))
    pmi[~np.isfinite(pmi)] = -np.inf
    return np.maximum(pmi - math.log(k), 0.0)


def behavior_sppmi(
    sequences: Sequence[Sequence[str]], vocab: Sequence[str], window: int, k: float, dim: int
) -> np.ndarray:
    matrix = sppmi(cooccurrence(sequences, vocab, window), k)
    return svd_reduce(matrix, dim, power=0.5)


def stable_hash(text: str) -> int:
    """gensim seeds each word vector from hashfxn(word + seed). Python's
    builtin hash is salted per process (PYTHONHASHSEED), so use CRC32."""
    return zlib.crc32(text.encode("utf-8"))


def behavior_sgns(
    sequences: Sequence[Sequence[str]],
    vocab: Sequence[str],
    window: int,
    dim: int,
    negative: int,
    epochs: int,
    seed: int,
) -> np.ndarray:
    """gensim skip-gram with negative sampling, reproducible across processes:
    one worker, a fixed seed, a non-salted hash function, and a vocabulary
    built from counts in sorted id order (so frequency ties break by id, not
    by the order artists first appear)."""
    from gensim.models import Word2Vec

    sentences = [list(seq) for seq in sequences]
    counts = Counter(artist for seq in sentences for artist in seq)
    out = np.zeros((len(vocab), dim), dtype=np.float64)
    if not counts:
        return out
    model = Word2Vec(
        sg=1,
        negative=negative,
        window=window,
        vector_size=dim,
        workers=1,
        seed=seed,
        min_count=1,
        sorted_vocab=1,
        hashfxn=stable_hash,
    )
    model.build_vocab_from_freq({artist: counts[artist] for artist in sorted(counts)})
    model.train(sentences, total_examples=len(sentences), epochs=epochs)
    for i, artist in enumerate(vocab):
        if artist in model.wv:
            out[i] = model.wv[artist]
    return out


# -- content -------------------------------------------------------------------


def tfidf(tag_counts: Sequence[dict[str, float]]) -> tuple[np.ndarray, list[str]]:
    """Rows: artists. tf = tag count, idf = ln((1 + n) / (1 + df)) + 1, rows
    L2-normalized (the scikit-learn smooth-idf convention)."""
    tags = sorted({tag for row in tag_counts for tag in row})
    column = {tag: j for j, tag in enumerate(tags)}
    matrix = np.zeros((len(tag_counts), len(tags)), dtype=np.float64)
    for i, row in enumerate(tag_counts):
        for tag, count in row.items():
            matrix[i, column[tag]] = float(count)
    df = np.count_nonzero(matrix, axis=0)
    idf = np.log((1.0 + len(tag_counts)) / (1.0 + df)) + 1.0
    return l2_normalize_rows(matrix * idf), tags


def content_vectors(tag_counts: Sequence[dict[str, float]], dim: int) -> np.ndarray:
    matrix, _tags = tfidf(tag_counts)
    return svd_reduce(matrix, dim, power=1.0)


def impute_content(
    behavior: np.ndarray, content: np.ndarray, tagged: np.ndarray, k: int
) -> tuple[np.ndarray, np.ndarray]:
    """Give untagged artists a content vector borrowed from their behavioral
    neighbors.

    For each row that is not `tagged`: take its k nearest rows by behavior
    cosine among tagged rows that have both vectors, weight each by
    max(cosine, 0), and use the weighted mean of their content vectors,
    L2-normalized. If every weight is zero (or the artist has no behavior
    vector) the block stays zero. Returns (content, imputed mask). Only
    vectors are produced here; no tag text is ever attached to the artist.
    """
    out = content.copy()
    imputed = np.zeros(len(content), dtype=bool)
    unit = l2_normalize_rows(behavior)
    donors = [
        j for j in range(len(content)) if tagged[j] and np.any(content[j]) and np.any(unit[j])
    ]
    if k <= 0 or not donors:
        return out, imputed
    donor_unit = unit[donors]
    for i in range(len(content)):
        if tagged[i] or not np.any(unit[i]):
            continue
        scores = donor_unit @ unit[i]
        order = sorted(range(len(donors)), key=lambda d: (-scores[d], donors[d]))[:k]
        weights = np.array([max(float(scores[d]), 0.0) for d in order])
        if weights.sum() <= 0:
            continue
        mean = (weights[:, None] * content[[donors[d] for d in order]]).sum(axis=0)
        norm = float(np.linalg.norm(mean))
        if norm > 0:
            out[i] = mean / norm
            imputed[i] = True
    return out, imputed


# -- fusion --------------------------------------------------------------------


def fuse(behavior: np.ndarray, content: np.ndarray, alpha: float) -> np.ndarray:
    """z = concat(sqrt(alpha) * b, sqrt(1 - alpha) * c) on L2-normalized blocks,
    so cosine(z1, z2) = alpha * cos_b + (1 - alpha) * cos_c when both exist."""
    return np.hstack(
        [
            math.sqrt(alpha) * l2_normalize_rows(behavior),
            math.sqrt(1.0 - alpha) * l2_normalize_rows(content),
        ]
    )


def build_embedding(
    sequences: Sequence[Sequence[str]],
    plays: dict[str, int],
    artist_tags: dict[str, dict[str, float]],
    *,
    min_artist_plays: int,
    window: int,
    sppmi_k: float,
    behavior_dim: int,
    content_dim: int,
    alpha: float,
    method: str = "sgns",
    sgns_negative: int = 5,
    sgns_epochs: int = 50,
    seed: int = 0,
    impute_k: int = 0,
    tag_sources: dict[str, str | None] | None = None,
) -> Embedding:
    """tag_sources maps artist id to the enrichment's tag_source ("artist",
    "recordings", or None). impute_k = 0 turns imputation off."""
    vocab = build_vocabulary(plays, min_artist_plays)
    seqs = vocab_sequences(sequences, vocab)
    if method == "sppmi":
        raw_behavior = behavior_sppmi(seqs, vocab, window, sppmi_k, behavior_dim)
    elif method == "sgns":
        raw_behavior = behavior_sgns(
            seqs, vocab, window, behavior_dim, sgns_negative, sgns_epochs, seed
        )
    else:
        raise ValueError(f"unknown behavior method: {method}")
    raw_content = content_vectors([artist_tags.get(a, {}) for a in vocab], content_dim)

    behavior = l2_normalize_rows(raw_behavior)
    content = l2_normalize_rows(raw_content)
    tagged = np.any(content != 0, axis=1)
    content, imputed = impute_content(behavior, content, tagged, impute_k)

    sources = []
    for i, artist in enumerate(vocab):
        if tagged[i]:
            origin = (tag_sources or {}).get(artist)
            sources.append("recording_tags" if origin == "recordings" else "tags")
        else:
            sources.append("imputed" if imputed[i] else "none")
    return Embedding(
        ids=vocab,
        behavior=behavior,
        content=content,
        fused=fuse(behavior, content, alpha),
        has_behavior=np.any(behavior != 0, axis=1),
        has_content=np.any(content != 0, axis=1),
        behavior_method=method,
        content_source=sources,
    )


def untagged_neighbor_share(emb: Embedding, count: int, space: str = "fused") -> dict[str, Any]:
    """How strongly untagged artists huddle together in the fused space.

    For each untagged artist with a vector in `space` ("fused", "behavior",
    or "content"): the fraction of its `count` nearest neighbors there that
    are untagged too. If tags played no part the
    mean would sit near the share of untagged artists in the vocabulary; a
    much higher mean means "has no tags" is acting as a feature.
    """
    untagged = emb.untagged
    matrix = getattr(emb, space)
    present = np.any(matrix != 0, axis=1)
    fractions = []
    for i in np.flatnonzero(untagged & present):
        near = nearest(matrix, present, int(i), count)
        if near:
            fractions.append(sum(1 for j, _score in near if untagged[j]) / len(near))
    n = len(emb.ids)
    return {
        "vocabulary": n,
        "untagged": int(untagged.sum()),
        "untagged_share_of_vocabulary": float(untagged.sum() / n) if n else 0.0,
        "untagged_with_vector": len(fractions),
        "mean_untagged_share_of_neighbors": float(np.mean(fractions)) if fractions else None,
        "neighbors": count,
    }


# -- sanity table --------------------------------------------------------------


def nearest(
    matrix: np.ndarray, present: np.ndarray, row: int, count: int
) -> list[tuple[int, float]]:
    """Top `count` rows by cosine to `row`, among rows where present is True."""
    if not present[row]:
        return []
    unit = l2_normalize_rows(matrix)
    scores = unit @ unit[row]
    order = sorted(
        (i for i in range(len(scores)) if i != row and present[i]),
        key=lambda i: (-scores[i], i),
    )
    return [(i, float(scores[i])) for i in order[:count]]


def neighbor_table(
    emb: Embedding, names: dict[str, str], plays: dict[str, int], top: int, count: int
) -> list[dict[str, Any]]:
    """For the `top` most played artists: neighbors under each space."""
    both = emb.has_behavior | emb.has_content
    spaces = {
        "behavior": (emb.behavior, emb.has_behavior),
        "content": (emb.content, emb.has_content),
        "fused": (emb.fused, both),
    }
    rows = []
    for i, artist in enumerate(emb.ids[:top]):
        row: dict[str, Any] = {
            "id": artist,
            "name": names[artist],
            "plays": plays[artist],
            "has_behavior": bool(emb.has_behavior[i]),
            "has_content": bool(emb.has_content[i]),
            "content_source": emb.content_source[i] if emb.content_source else None,
        }
        for label, (matrix, present) in spaces.items():
            row[label] = [
                {"name": names[emb.ids[j]], "cosine": round(score, 4)}
                for j, score in nearest(matrix, present, i, count)
            ]
        rows.append(row)
    return rows


def neighbor_markdown(rows: list[dict[str, Any]]) -> str:
    lines = [
        "| # | Artist (plays) | Content | Behavior only | Fused |",
        "|---|---|---|---|---|",
    ]
    for n, row in enumerate(rows, start=1):
        cells = []
        for label in ("behavior", "fused"):
            names = ", ".join(item["name"].replace("|", "/") for item in row[label])
            cells.append(names or "(no vector)")
        source = row.get("content_source") or ("tags" if row["has_content"] else "none")
        lines.append(
            f"| {n} | {row['name']} ({row['plays']}) | {source} | " + " | ".join(cells) + " |"
        )
    return "\n".join(lines) + "\n"


def tag_weights(tags: list[dict[str, Any]]) -> dict[str, float]:
    return {tag["tag"]: float(tag["count"]) for tag in tags}


def play_counts(artist_ids: Sequence[str]) -> dict[str, int]:
    return dict(Counter(artist_ids))
