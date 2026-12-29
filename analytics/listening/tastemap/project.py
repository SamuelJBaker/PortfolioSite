"""2D map: t-SNE of the fused vectors, HDBSCAN clusters, tag labels."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
from sklearn.cluster import HDBSCAN
from sklearn.manifold import TSNE

NOISE = -1


@dataclass(frozen=True)
class Projection:
    ids: list[str]  # artists on the map, by plays (desc) then id
    xy: np.ndarray  # (n, 2) in [-1, 1]
    cluster: list[int]  # per artist; -1 is noise
    clusters: list[dict[str, Any]]  # id, label, top_tags, size, cx, cy
    skipped: list[str]  # in vocabulary but without any vector


def select_map_artists(
    ids: Sequence[str], fused: np.ndarray, plays: dict[str, int], max_artists: int
) -> tuple[list[int], list[str]]:
    """Row indexes of the artists to draw, capped by plays. Artists whose
    fused vector is all zero (no behavior and no tags) cannot be placed."""
    has_vector = np.any(fused != 0, axis=1)
    order = sorted(range(len(ids)), key=lambda i: (-plays[ids[i]], ids[i]))
    skipped = [ids[i] for i in order if not has_vector[i]]
    keep = [i for i in order if has_vector[i]][:max_artists]
    return keep, skipped


def tsne_perplexity(n: int, max_perplexity: float) -> float:
    return min(float(max_perplexity), (n - 1) / 3.0)


def scale_to_unit_box(points: np.ndarray) -> np.ndarray:
    """Center the bounding box and scale both axes by the same factor so the
    longer side spans [-1, 1]. Aspect ratio is preserved."""
    if len(points) == 0:
        return points.astype(np.float64)
    low, high = points.min(axis=0), points.max(axis=0)
    half = float(np.max(high - low)) / 2.0
    centered = points - (low + high) / 2.0
    return centered / half if half > 0 else centered


def run_tsne(vectors: np.ndarray, max_perplexity: float, seed: int) -> np.ndarray:
    n = len(vectors)
    if n < 5:
        raise ValueError(f"t-SNE needs at least 5 artists with vectors; got {n}")
    model = TSNE(
        n_components=2,
        metric="cosine",
        init="pca",
        perplexity=tsne_perplexity(n, max_perplexity),
        random_state=seed,
        learning_rate="auto",
        n_jobs=1,
    )
    return scale_to_unit_box(model.fit_transform(vectors).astype(np.float64))


def run_hdbscan(vectors: np.ndarray, min_cluster_size: int) -> list[int]:
    """Cluster in the fused space (not on the 2D points). Labels are
    renumbered by size (largest is 0); noise stays -1."""
    if len(vectors) < max(2, min_cluster_size):
        return [NOISE] * len(vectors)
    raw = HDBSCAN(min_cluster_size=min_cluster_size, metric="cosine", copy=True).fit_predict(
        vectors
    )
    return renumber_by_size([int(label) for label in raw])


def renumber_by_size(labels: Sequence[int]) -> list[int]:
    members: dict[int, list[int]] = {}
    for row, label in enumerate(labels):
        if label != NOISE:
            members.setdefault(label, []).append(row)
    order = sorted(members, key=lambda label: (-len(members[label]), members[label][0]))
    mapping = {old: new for new, old in enumerate(order)}
    return [mapping.get(label, NOISE) for label in labels]


def cluster_tag_scores(
    cluster: Sequence[int], artist_tags: Sequence[dict[str, float]]
) -> dict[int, list[tuple[str, float]]]:
    """TF-IDF of each cluster against all artists on the map.

    tf(cluster, tag) = mean over the cluster's artists of the artist's
    L1-normalized tag weight. idf(tag) = ln((1 + N) / (1 + df)) + 1 with df the
    number of map artists carrying the tag. Sorted best first.
    """
    n = len(artist_tags)
    df: dict[str, int] = {}
    for tags in artist_tags:
        for tag in tags:
            df[tag] = df.get(tag, 0) + 1
    sums: dict[int, dict[str, float]] = {}
    sizes: dict[int, int] = {}
    for label, tags in zip(cluster, artist_tags, strict=True):
        if label == NOISE:
            continue
        sizes[label] = sizes.get(label, 0) + 1
        total = sum(tags.values())
        bucket = sums.setdefault(label, {})
        for tag, weight in tags.items():
            bucket[tag] = bucket.get(tag, 0.0) + weight / total
    scores: dict[int, list[tuple[str, float]]] = {}
    for label, bucket in sums.items():
        scored = [
            (tag, (weight / sizes[label]) * (math.log((1 + n) / (1 + df[tag])) + 1.0))
            for tag, weight in bucket.items()
        ]
        scores[label] = sorted(scored, key=lambda item: (-item[1], item[0]))
    return scores


def describe_clusters(
    cluster: Sequence[int],
    xy: np.ndarray,
    artist_tags: Sequence[dict[str, float]],
    label_tags: int,
) -> list[dict[str, Any]]:
    scores = cluster_tag_scores(cluster, artist_tags)
    out = []
    for label in sorted(set(cluster) - {NOISE}):
        rows = [i for i, value in enumerate(cluster) if value == label]
        top = [tag for tag, _score in scores.get(label, [])[:label_tags]]
        out.append(
            {
                "id": label,
                # Only tags, never an invented name; untagged clusters say so.
                "label": " / ".join(top) if top else "untagged",
                "top_tags": top,
                "size": len(rows),
                "cx": float(xy[rows, 0].mean()),
                "cy": float(xy[rows, 1].mean()),
            }
        )
    return out


def build_projection(
    ids: Sequence[str],
    fused: np.ndarray,
    plays: dict[str, int],
    tags_by_artist: dict[str, dict[str, float]],
    *,
    max_map_artists: int,
    max_perplexity: float,
    min_cluster_size: int,
    label_tags: int,
    seed: int,
) -> Projection:
    keep, skipped = select_map_artists(ids, fused, plays, max_map_artists)
    map_ids = [ids[i] for i in keep]
    vectors = fused[keep]
    xy = run_tsne(vectors, max_perplexity, seed)
    cluster = run_hdbscan(vectors, min_cluster_size)
    artist_tags = [tags_by_artist.get(artist, {}) for artist in map_ids]
    return Projection(
        ids=map_ids,
        xy=xy,
        cluster=cluster,
        clusters=describe_clusters(cluster, xy, artist_tags, label_tags),
        skipped=skipped,
    )
