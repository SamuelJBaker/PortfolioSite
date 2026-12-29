"""Static preview PNGs, drawn from out/taste.v1.json alone.

Reading only the exported JSON is deliberate: if a preview can be drawn from
it, the /listening page can be too.

Cluster hues are a fixed categorical order checked for adjacent-pair
color-vision separation on the site background; each cluster also gets its own
marker shape and a legend entry, so identity never rests on color alone.
Clusters past the eighth are drawn in the muted color. Artists that HDBSCAN
left out and that were attached afterwards (core = false) keep their cluster's
color and shape at reduced opacity with a thinner outline.
"""

from __future__ import annotations

import json
import math
import shutil
from datetime import date
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.lines import Line2D

from tastemap.config import Config

CLUSTER_COLORS = [
    "#3987e5",
    "#d95926",
    "#199e70",
    "#c98500",
    "#d55181",
    "#008300",
    "#9085e9",
    "#e66767",
]
CLUSTER_MARKERS = ["o", "s", "^", "D", "v", "P", "X", "h"]
PREVIEW_NAMES = ("tsne_map.png", "polar_windows.png", "drift.png")
RETIRED_NAMES = ("polar_eras.png",)


def _style(cfg: Config) -> Any:
    p = cfg.preview
    plt.rcParams.update(
        {
            "figure.facecolor": p.background,
            "axes.facecolor": p.background,
            "savefig.facecolor": p.background,
            "text.color": p.text,
            "axes.labelcolor": p.muted,
            "axes.edgecolor": p.lines,
            "xtick.color": p.muted,
            "ytick.color": p.muted,
            "grid.color": p.lines,
            "font.size": 9,
            "font.family": "DejaVu Sans",
        }
    )
    return p


def _cluster_style(cluster: int, muted: str) -> tuple[str, str]:
    if 0 <= cluster < len(CLUSTER_COLORS):
        return CLUSTER_COLORS[cluster], CLUSTER_MARKERS[cluster]
    return muted, "o"


def _place_labels(
    fig: Any, ax: Any, artists: list[dict[str, Any]], sizes: dict, color: str
) -> None:
    """Label most-played artists first; each label takes the first of eight
    positions around its point that does not cover an earlier label."""
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    placed: list[Any] = []
    for artist in artists:
        gap = math.sqrt(sizes[artist["id"]]) / 2 + 2
        diag = gap * 0.75
        options = [
            (0, gap, "center", "bottom"),
            (0, -gap, "center", "top"),
            (gap, 0, "left", "center"),
            (-gap, 0, "right", "center"),
            (diag, diag, "left", "bottom"),
            (-diag, diag, "right", "bottom"),
            (diag, -diag, "left", "top"),
            (-diag, -diag, "right", "top"),
        ]
        best, best_overlap = None, None
        for dx, dy, ha, va in options:
            text = ax.annotate(
                artist["name"], (artist["x"], artist["y"]), xytext=(dx, dy),
                textcoords="offset points", ha=ha, va=va, fontsize=7.5, color=color, zorder=5,
            )  # fmt: skip
            box = text.get_window_extent(renderer).expanded(1.04, 1.15)
            overlap = sum(_overlap_area(box, other) for other in placed)
            if best_overlap is None or overlap < best_overlap:
                if best is not None:
                    best[0].remove()
                best, best_overlap = (text, box), overlap
            else:
                text.remove()
            if overlap == 0:
                break
        placed.append(best[1])


def _overlap_area(a: Any, b: Any) -> float:
    width = min(a.x1, b.x1) - max(a.x0, b.x0)
    height = min(a.y1, b.y1) - max(a.y0, b.y0)
    return width * height if width > 0 and height > 0 else 0.0


def draw_map(doc: dict[str, Any], cfg: Config, path: Path) -> None:
    p = _style(cfg)
    artists = doc["artists"]
    fig, ax = plt.subplots(figsize=(12, 12), dpi=130)
    sizes = {a["id"]: 10 + 26 * math.sqrt(a["plays"]) for a in artists}

    groups: dict[tuple[int, bool], list[dict[str, Any]]] = {}
    for artist in artists:
        groups.setdefault((artist["cluster"], artist["core"]), []).append(artist)
    for cluster, is_core in sorted(groups, key=lambda key: (key[1], key[0])):  # core on top
        members = groups[(cluster, is_core)]
        color, marker = _cluster_style(cluster, p.muted)
        ax.scatter(
            [a["x"] for a in members],
            [a["y"] for a in members],
            s=[sizes[a["id"]] for a in members],
            c=color,
            marker=marker,
            alpha=0.9 if is_core else 0.38,
            edgecolors=p.background,
            linewidths=0.9 if is_core else 0.35,
            zorder=3 if is_core else 2,
        )

    top = sorted(artists, key=lambda a: (-a["plays"], a["id"]))[: cfg.preview.label_top_artists]
    _place_labels(fig, ax, top, sizes, p.text)

    handles = [
        Line2D([], [], linestyle="", marker=_cluster_style(c["id"], p.muted)[1], markersize=8,
               color=_cluster_style(c["id"], p.muted)[0],
               label=f"{c['label']} ({c['size']} artists, {c['core_size']} core)")
        for c in doc["clusters"]
    ]  # fmt: skip
    handles.append(
        Line2D([], [], linestyle="", marker="o", markersize=8, color=p.muted, alpha=0.38,
               label="faded: attached to the nearest cluster (not core)")
    )  # fmt: skip
    legend = ax.legend(
        handles=handles, loc="upper left", frameon=False, fontsize=8.5, labelcolor=p.text,
        title="Cluster: top tags of core members", title_fontsize=8.5,
    )  # fmt: skip
    legend.get_title().set_color(p.muted)
    legend._legend_box.align = "left"

    ax.set_xlim(-1.08, 1.08)
    ax.set_ylim(-1.08, 1.08)
    ax.set_aspect("equal")
    ax.set_xticks([])
    ax.set_yticks([])
    for spine in ax.spines.values():
        spine.set_color(p.lines)
    meta = doc["meta"]
    ax.set_title(
        f"Taste map: {len(artists)} artists, {meta['listen_count']:,} listens",
        color=p.text, fontsize=13, loc="left", pad=12,
    )  # fmt: skip
    ax.text(
        1.0, 1.012,
        f"t-SNE of fused vectors: {meta['behavior_method'].upper()} behavior, "
        f"alpha = {meta['alpha']:g}; size = plays; top {len(top)} labeled",
        transform=ax.transAxes, ha="right", va="bottom", color=p.muted, fontsize=8,
    )  # fmt: skip
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def _scaled(value: float | None, axis: dict[str, Any]) -> float:
    """Position on the display scale: 0 at display_min, 1 at display_max.
    NaN for a null value, which leaves the polygon open there."""
    if value is None:
        return float("nan")
    span = axis["display_max"] - axis["display_min"]
    return (value - axis["display_min"]) / span if span > 0 else 0.5


def draw_polar(doc: dict[str, Any], cfg: Config, path: Path) -> None:
    """One panel per monthly window. Each axis runs from its display_min at
    the center ring to its display_max at the rim; the range is printed under
    the axis name. all_time is the faint reference; recent is not drawn."""
    p = _style(cfg)
    axes_meta = doc["axes"]
    count = len(axes_meta)
    angles = np.linspace(0, 2 * np.pi, count, endpoint=False).tolist()
    closed = [*angles, angles[0]]
    labels = [
        f"{axis['label']}\n{axis['display_min']:.2f} to {axis['display_max']:.2f}"
        for axis in axes_meta
    ]
    windows = doc["windows"]
    cols = 4
    rows = max(1, math.ceil(len(windows) / cols))
    fig, grid = plt.subplots(
        rows, cols, figsize=(4.7 * cols, 4.9 * rows + 0.9), dpi=110,
        subplot_kw={"projection": "polar"}, squeeze=False,
    )  # fmt: skip
    inner = 0.12  # keeps display_min off the exact center so shapes stay readable

    def ring(values: list[float]) -> list[float]:
        return [inner + (1 - inner) * v for v in values]

    reference = [
        _scaled(doc["profiles"]["all_time"]["values"][axis["key"]], axis) for axis in axes_meta
    ]
    eras = {era["id"]: era["label"] for era in doc["eras"]}

    for ax in grid.flat[len(windows) :]:
        ax.set_visible(False)
    for ax, window in zip(grid.flat, windows, strict=False):
        values = [_scaled(window["values"][axis["key"]], axis) for axis in axes_meta]
        ax.set_theta_offset(np.pi / 2)
        ax.set_theta_direction(-1)
        ref = ring(reference)
        ax.plot(closed, [*ref, ref[0]], color=p.muted, linewidth=1.0, alpha=0.6, zorder=2)
        if not any(math.isnan(v) for v in ref):
            ax.fill(closed, [*ref, ref[0]], color=p.muted, alpha=0.08, zorder=1)
        shape = ring(values)
        # NaN breaks the line, so a null axis leaves the outline open there.
        ax.plot(closed, [*shape, shape[0]], color=p.accent, linewidth=2.0, zorder=4)
        if not any(math.isnan(v) for v in shape):
            ax.fill(closed, [*shape, shape[0]], color=p.accent, alpha=0.16, zorder=3)
        known = [(angle, v) for angle, v in zip(angles, shape, strict=True) if not math.isnan(v)]
        ax.scatter([k[0] for k in known], [k[1] for k in known], s=13, color=p.accent, zorder=5)
        for angle, v in zip(angles, shape, strict=True):
            if math.isnan(v):
                ax.text(angle, 0.55, "n/a", color=p.muted, fontsize=7, ha="center", va="center")
        ax.set_ylim(0, 1)
        ax.set_yticks([inner, inner + (1 - inner) / 2, 1.0])
        ax.set_yticklabels([])
        ax.set_xticks(angles)
        ax.set_xticklabels(labels, fontsize=6.8, color=p.text)
        ax.tick_params(axis="x", pad=7)
        ax.grid(color=p.lines, linewidth=0.8)
        ax.spines["polar"].set_color(p.lines)
        flag = ", low confidence" if window["low_confidence"] else ""
        ax.set_title(
            f"{window['id']}  ({window['n_listens']:,} listens{flag})",
            color=p.text, fontsize=10, pad=20,
        )  # fmt: skip

    handles = [
        Line2D([], [], color=p.accent, linewidth=2.0, label="this month"),
        Line2D([], [], color=p.muted, linewidth=1.0, alpha=0.7, label="all time"),
    ]
    fig.legend(
        handles=handles, loc="lower center", ncol=2, frameon=False, fontsize=9,
        labelcolor=p.text,
    )  # fmt: skip
    fig.suptitle(
        "Behavioral profile by month, on each axis's display scale", color=p.text,
        fontsize=13, x=0.02, ha="left",
    )  # fmt: skip
    fig.text(
        0.98, 0.985,
        "Inner ring = display min, rim = display max (raw values under each axis name). "
        "n/a: too few eligible listens after the burn-in; the outline is left open there. "
        f"Eras: {'; '.join(eras.values())}.",
        ha="right", va="top", color=p.muted, fontsize=8,
    )  # fmt: skip
    fig.tight_layout(rect=(0, 0.035, 1, 0.955), h_pad=2.2, w_pad=3.0)
    fig.savefig(path)
    plt.close(fig)


def draw_drift(doc: dict[str, Any], cfg: Config, path: Path) -> None:
    """Both drift series on one axis (same unit: bits), era boundaries marked."""
    p = _style(cfg)
    windows = doc["drift"]["windows"]
    starts = [date.fromisoformat(w["start"]) for w in windows]
    series = [
        ("jsd_artists", "artist play shares", p.cool),
        ("jsd_tags", "tag distribution", p.accent),
    ]
    fig, ax = plt.subplots(figsize=(11, 4.6), dpi=130)
    top = 0.0
    for key, label, color in series:
        points = [(d, w[key]) for d, w in zip(starts, windows, strict=True) if w[key] is not None]
        if not points:
            continue
        xs, ys = zip(*points, strict=True)
        ax.plot(xs, ys, color=color, linewidth=2.0, marker="o", markersize=5, zorder=3, label=label)
        ax.annotate(
            f"{label} ({ys[-1]:.3f})", (xs[-1], ys[-1]), xytext=(8, 0),
            textcoords="offset points", ha="left", va="center", color=p.text, fontsize=8,
        )  # fmt: skip
        peak = max(points, key=lambda item: item[1])
        if peak[0] != xs[-1]:
            ax.annotate(
                f"{peak[1]:.3f}", peak, xytext=(-7, 5), textcoords="offset points",
                ha="right", color=p.text, fontsize=8,
            )  # fmt: skip
        top = max(top, max(ys))
    top = top * 1.25 if top > 0 else 1.0
    ax.set_ylim(0, top)
    for i, era in enumerate(doc["eras"]):
        start = date.fromisoformat(era["start"])
        if i > 0:
            ax.axvline(start, color=p.muted, linewidth=1.1, linestyle=(0, (4, 3)), zorder=2)
        ax.text(
            start, top * 0.97, f"  era: {era['label']}", color=p.muted, fontsize=8, va="top",
            ha="left",
        )  # fmt: skip
    ax.set_xticks(starts)
    ax.set_xticklabels([d.strftime("%Y-%m") for d in starts], rotation=0, fontsize=8)
    if len(starts) > 1:
        step = starts[1] - starts[0]
        ax.set_xlim(starts[0] - step * 0.3, starts[-1] + step * 2.4)  # room for end labels
    ax.set_ylabel("JSD to previous month (bits)")
    ax.grid(axis="y", color=p.lines, linewidth=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.legend(
        loc="lower right", bbox_to_anchor=(1.0, 1.01), ncol=2, frameon=False, fontsize=8.5,
        labelcolor=p.text,
    )  # fmt: skip
    ax.set_title(
        "Drift between consecutive monthly windows; dashed line = era boundary",
        color=p.text, fontsize=11, loc="left", pad=10,
    )  # fmt: skip
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def run(cfg: Config, docs_dir: Path | None = None) -> list[Path]:
    source = cfg.out_dir / "taste.v1.json"
    if not source.exists():
        raise FileNotFoundError(f"{source} is missing; run the build stage first")
    doc = json.loads(source.read_bytes())
    out_dir = cfg.out_dir / "preview"
    out_dir.mkdir(parents=True, exist_ok=True)
    draw_map(doc, cfg, out_dir / "tsne_map.png")
    draw_polar(doc, cfg, out_dir / "polar_windows.png")
    draw_drift(doc, cfg, out_dir / "drift.png")
    written = [out_dir / name for name in PREVIEW_NAMES]
    for name in RETIRED_NAMES:
        (out_dir / name).unlink(missing_ok=True)
    if docs_dir is not None:
        docs_dir.mkdir(parents=True, exist_ok=True)
        for path in written:
            shutil.copyfile(path, docs_dir / path.name)
        for name in RETIRED_NAMES:  # replaced images do not linger next to the new ones
            (docs_dir / name).unlink(missing_ok=True)
    print(f"preview: wrote {', '.join(p.name for p in written)} to {out_dir}")
    return written
