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
    cluster: list[int]  # per artist; never -1 once noise is attached
    core: list[bool]  # True if HDBSCAN itself put the artist in its cluster
    affinity: list[float]  # mean cosine to the nearest core artists
    clusters: list[dict[str, Any]]  # id, label, top_tags, size, core_size, cx, cy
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


def run_hdbscan(
    vectors: np.ndarray, min_cluster_size: int, min_samples: int | None = None
) -> list[int]:
    """Cluster in the fused space (not on the 2D points). Labels are
    renumbered by size (largest is 0); noise stays -1."""
    if len(vectors) < max(2, min_cluster_size):
        return [NOISE] * len(vectors)
    raw = HDBSCAN(
        min_cluster_size=min_cluster_size, min_samples=min_samples, metric="cosine", copy=True
    ).fit_predict(vectors)
    return renumber_by_size([int(label) for label in raw])


def cluster_grid(
    vectors: np.ndarray, sizes: Sequence[int], samples: Sequence[int]
) -> list[dict[str, int]]:
    """Cluster and noise counts for every (min_cluster_size, min_samples)."""
    grid = []
    for size in sizes:
        for sample in samples:
            labels = run_hdbscan(vectors, size, sample)
            grid.append(
                {
                    "min_cluster_size": size,
                    "min_samples": sample,
                    "clusters": len(set(labels) - {NOISE}),
                    "noise": sum(1 for label in labels if label == NOISE),
                }
            )
    return grid


def rank_settings(
    grid: Sequence[dict[str, int]], low: int = 5, high: int = 8
) -> list[dict[str, Any]]:
    """Grid rows, best first: settings with `low` to `high` clusters come
    first, most clusters first; ties go to the fewest noise points, then the
    larger min_cluster_size, then the smaller min_samples. Out-of-range
    settings follow, closest to the range first (same tie-breaks)."""

    def distance(row: dict[str, int]) -> int:
        return max(low - row["clusters"], row["clusters"] - high, 0)

    ranked = sorted(
        grid,
        key=lambda r: (
            distance(r),
            -r["clusters"] if distance(r) == 0 else 0,
            r["noise"],
            -r["min_cluster_size"],
            r["min_samples"],
        ),
    )
    return [{**row, "in_range": distance(row) == 0} for row in ranked]


def has_duplicate_labels(clusters: Sequence[dict[str, Any]]) -> bool:
    """True if two clusters carry the same tag label (same tags, same order)."""
    labels = [tuple(cluster["top_tags"]) for cluster in clusters if cluster["top_tags"]]
    return len(labels) != len(set(labels))


def choose_setting(
    grid: Sequence[dict[str, int]],
    duplicate_labels: Any = None,
    low: int = 5,
    high: int = 8,
) -> dict[str, Any]:
    """The first ranked setting whose clusters all have distinct labels.

    duplicate_labels(row) -> bool is asked for each candidate in rank order;
    None means "never". If every candidate has duplicates, the top-ranked one
    is returned with duplicate_labels True.
    """
    ranked = rank_settings(grid, low, high)
    for row in ranked:
        if duplicate_labels is None or not duplicate_labels(row):
            return {**row, "duplicate_labels": False}
    return {**ranked[0], "duplicate_labels": True}


def attach_noise(
    vectors: np.ndarray, labels: Sequence[int], attach_k: int
) -> tuple[list[int], list[bool], list[float]]:
    """Give every noise point a cluster.

    For each artist, take its attach_k nearest CORE artists (other than
    itself) by cosine. A noise artist joins the cluster with the largest sum
    of max(cosine, 0) among them (ties: the smaller cluster id; if every
    weight is zero, the cluster of the single nearest). affinity is the mean
    cosine to those neighbors, for core and attached artists alike.

    If HDBSCAN found no cluster at all there is nothing to attach to: everyone
    lands in one cluster 0 with core False, and affinity is taken over the
    nearest artists of any kind.
    """
    n = len(labels)
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    unit = np.divide(vectors, norms, out=np.zeros_like(vectors, dtype=np.float64), where=norms > 0)
    core = [label != NOISE for label in labels]
    pool = [i for i in range(n) if core[i]] or list(range(n))
    any_core = any(core)

    out_labels: list[int] = []
    affinity: list[float] = []
    for i in range(n):
        others = [j for j in pool if j != i]
        scores = unit[others] @ unit[i] if others else np.zeros(0)
        order = sorted(range(len(others)), key=lambda d: (-scores[d], others[d]))[:attach_k]
        affinity.append(float(np.mean(scores[order])) if order else 0.0)
        if not any_core:
            out_labels.append(0)
        elif core[i]:
            out_labels.append(labels[i])
        else:
            votes: dict[int, float] = {}
            for d in order:
                cluster = labels[others[d]]
                votes[cluster] = votes.get(cluster, 0.0) + max(float(scores[d]), 0.0)
            if votes and max(votes.values()) > 0:
                out_labels.append(min(votes, key=lambda c: (-votes[c], c)))
            else:
                out_labels.append(labels[others[order[0]]])
    return out_labels, core, affinity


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
    core: Sequence[bool],
    xy: np.ndarray,
    artist_tags: Sequence[dict[str, float]],
    label_tags: int,
) -> list[dict[str, Any]]:
    """Labels and centroids come from core members; a cluster without any
    core member (only possible when HDBSCAN found nothing) uses all of them.
    artist_tags must hold real tags only: imputed artists pass {}."""
    has_core = {label for label, is_core in zip(cluster, core, strict=True) if is_core}
    voting = [
        label if (is_core or label not in has_core) else NOISE
        for label, is_core in zip(cluster, core, strict=True)
    ]
    scores = cluster_tag_scores(voting, artist_tags)
    out = []
    for label in sorted(set(cluster) - {NOISE}):
        rows = [i for i, value in enumerate(cluster) if value == label]
        anchor = [i for i in rows if voting[i] == label]
        top = [tag for tag, _score in scores.get(label, [])[:label_tags]]
        out.append(
            {
                "id": label,
                # Only tags, never an invented name; untagged clusters say so.
                "label": " / ".join(top) if top else "untagged",
                "top_tags": top,
                "size": len(rows),
                "core_size": sum(1 for i in rows if core[i]),
                "cx": float(xy[anchor, 0].mean()),
                "cy": float(xy[anchor, 1].mean()),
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
    min_samples: int | None = None,
    attach_k: int = 5,
    label_tags: int,
    seed: int,
    xy: np.ndarray | None = None,
) -> Projection:
    """xy: reuse an existing layout (the t-SNE does not depend on the cluster
    settings, so candidates in the grid can share one)."""
    keep, skipped = select_map_artists(ids, fused, plays, max_map_artists)
    map_ids = [ids[i] for i in keep]
    vectors = fused[keep]
    if xy is None:
        xy = run_tsne(vectors, max_perplexity, seed)
    raw = run_hdbscan(vectors, min_cluster_size, min_samples)
    cluster, core, affinity = attach_noise(vectors, raw, attach_k)
    artist_tags = [tags_by_artist.get(artist, {}) for artist in map_ids]
    return Projection(
        ids=map_ids,
        xy=xy,
        cluster=cluster,
        core=core,
        affinity=affinity,
        clusters=describe_clusters(cluster, core, xy, artist_tags, label_tags),
        skipped=skipped,
    )
