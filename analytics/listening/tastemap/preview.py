"""Static preview PNGs, drawn from out/taste.v1.json alone.

Reading only the exported JSON is deliberate: if a preview can be drawn from
it, the /listening page can be too.

Cluster hues are a fixed categorical order checked for adjacent-pair
color-vision separation on the site background; each cluster also gets its own
marker shape and a legend entry, so identity never rests on color alone.
Noise points and clusters past the eighth are drawn in the muted color.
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
PREVIEW_NAMES = ("tsne_map.png", "polar_eras.png", "drift.png")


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

    groups: dict[int, list[dict[str, Any]]] = {}
    for artist in artists:
        key = artist["cluster"] if 0 <= artist["cluster"] < len(CLUSTER_COLORS) else -1
        groups.setdefault(key, []).append(artist)
    for key in sorted(groups):  # noise (-1) first, so clusters draw on top
        members = groups[key]
        color, marker = _cluster_style(key, p.muted)
        ax.scatter(
            [a["x"] for a in members],
            [a["y"] for a in members],
            s=[sizes[a["id"]] for a in members],
            c=color,
            marker=marker,
            alpha=0.45 if key == -1 else 0.85,
            edgecolors=p.background,
            linewidths=0.8,
            zorder=2 if key == -1 else 3,
        )

    top = sorted(artists, key=lambda a: (-a["plays"], a["id"]))[: cfg.preview.label_top_artists]
    _place_labels(fig, ax, top, sizes, p.text)

    handles = [
        Line2D([], [], linestyle="", marker=_cluster_style(c["id"], p.muted)[1], markersize=8,
               color=_cluster_style(c["id"], p.muted)[0],
               label=f"{c['label']} ({c['size']})")
        for c in doc["clusters"]
    ]  # fmt: skip
    noise = sum(1 for a in artists if a["cluster"] == -1)
    if noise:
        handles.append(
            Line2D([], [], linestyle="", marker="o", markersize=8, color=p.muted, alpha=0.6,
                   label=f"no cluster ({noise})")
        )  # fmt: skip
    legend = ax.legend(
        handles=handles, loc="upper left", frameon=False, fontsize=8.5, labelcolor=p.text,
        title="Cluster: top tags (artists)", title_fontsize=8.5,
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
        f"t-SNE of fused vectors ({meta['behavior_method']} + tags); size = plays; "
        f"top {len(top)} labeled",
        transform=ax.transAxes, ha="right", va="bottom", color=p.muted, fontsize=8,
    )  # fmt: skip
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def _closed(values: list[float]) -> list[float]:
    return [*values, values[0]]


def draw_polar(doc: dict[str, Any], cfg: Config, path: Path) -> None:
    p = _style(cfg)
    axes_meta = doc["axes"]
    keys = [axis["key"] for axis in axes_meta]
    labels = [axis["label"].replace(" ", "\n") for axis in axes_meta]
    angles = _closed(np.linspace(0, 2 * np.pi, len(keys), endpoint=False).tolist())
    eras = doc["eras"]
    cols = min(4, len(eras))
    rows = math.ceil(len(eras) / cols)
    fig, grid = plt.subplots(
        rows, cols, figsize=(4.6 * cols, 4.9 * rows + 0.7), dpi=130,
        subplot_kw={"projection": "polar"}, squeeze=False,
    )  # fmt: skip
    all_time = _closed([doc["profiles"]["all_time"]["values"][k] for k in keys])
    recent = _closed([doc["profiles"]["recent"]["values"][k] for k in keys])

    for ax in grid.flat[len(eras) :]:
        ax.set_visible(False)
    for ax, era in zip(grid.flat, eras, strict=False):
        values = _closed([era["values"][k] for k in keys])
        ax.set_theta_offset(np.pi / 2)
        ax.set_theta_direction(-1)
        ax.plot(angles, all_time, color=p.muted, linewidth=1.0, alpha=0.55, zorder=2)
        ax.fill(angles, all_time, color=p.muted, alpha=0.08, zorder=1)
        ax.plot(angles, recent, color=p.cool, linewidth=1.2, linestyle=(0, (4, 3)), zorder=3)
        ax.plot(angles, values, color=p.accent, linewidth=2.0, zorder=4)
        ax.fill(angles, values, color=p.accent, alpha=0.16, zorder=3)
        ax.scatter(angles[:-1], values[:-1], s=14, color=p.accent, zorder=5)
        ax.set_ylim(0, 1)
        ax.set_yticks([0.25, 0.5, 0.75, 1.0])
        ax.set_yticklabels(["", "0.5", "", "1.0"], fontsize=6.5, color=p.muted)
        ax.set_rlabel_position(22.5)
        ax.set_xticks(angles[:-1])
        ax.set_xticklabels(labels, fontsize=8, color=p.text)
        ax.tick_params(axis="x", pad=6)
        ax.grid(color=p.lines, linewidth=0.8)
        ax.spines["polar"].set_color(p.lines)
        flag = "  (low confidence)" if era["low_confidence"] else ""
        ax.set_title(
            f"{era['label']}\n{era['n_listens']:,} listens{flag}",
            color=p.text, fontsize=10, pad=18,
        )  # fmt: skip

    handles = [
        Line2D([], [], color=p.accent, linewidth=2.0, label="this era"),
        Line2D([], [], color=p.muted, linewidth=1.0, alpha=0.7, label="all time"),
        Line2D([], [], color=p.cool, linewidth=1.2, linestyle=(0, (4, 3)),
               label=f"recent ({doc['profiles']['recent']['half_life_days']:g}-day half-life)"),
    ]  # fmt: skip
    fig.legend(
        handles=handles, loc="lower center", ncol=3, frameon=False, fontsize=9,
        labelcolor=p.text,
    )  # fmt: skip
    fig.suptitle("Behavioral profile by era", color=p.text, fontsize=13, x=0.02, ha="left")
    fig.tight_layout(rect=(0, 0.05, 1, 0.95))
    fig.savefig(path)
    plt.close(fig)


def draw_drift(doc: dict[str, Any], cfg: Config, path: Path) -> None:
    p = _style(cfg)
    windows = doc["drift"]["windows"]
    starts = [date.fromisoformat(w["start"]) for w in windows]
    points = [(d, w["jsd_tags"]) for d, w in zip(starts, windows, strict=True) if w["jsd_tags"] is not None]
    fig, ax = plt.subplots(figsize=(11, 4.2), dpi=130)
    if points:
        xs, ys = zip(*points, strict=True)
        ax.plot(xs, ys, color=p.accent, linewidth=2.0, marker="o", markersize=5, zorder=3)
        peak = max(points, key=lambda item: item[1])
        ax.annotate(
            f"{peak[1]:.3f}", peak, xytext=(-8, 4), textcoords="offset points",
            ha="right", color=p.text, fontsize=8,
        )  # fmt: skip
        top = max(ys) * 1.3
    else:
        top = 1.0
    ax.set_ylim(0, top)
    for i, era in enumerate(doc["eras"]):
        start = date.fromisoformat(era["start"])
        if i > 0:
            ax.axvline(start, color=p.cool, linewidth=1.2, linestyle=(0, (4, 3)), zorder=2)
        ax.text(
            start, top * 0.96, f"  {era['label']}", color=p.cool, fontsize=8, va="top", ha="left"
        )
    ax.set_xticks(starts)
    ax.set_xticklabels([d.strftime("%Y-%m") for d in starts], rotation=0, fontsize=8)
    ax.set_ylabel("JSD to previous window (bits)")
    ax.grid(axis="y", color=p.lines, linewidth=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.set_title(
        "Tag drift between consecutive monthly windows; dashed lines are era boundaries",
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
    draw_polar(doc, cfg, out_dir / "polar_eras.png")
    draw_drift(doc, cfg, out_dir / "drift.png")
    written = [out_dir / name for name in PREVIEW_NAMES]
    if docs_dir is not None:
        docs_dir.mkdir(parents=True, exist_ok=True)
        for path in written:
            shutil.copyfile(path, docs_dir / path.name)
    print(f"preview: wrote {', '.join(p.name for p in written)} to {out_dir}")
    return written
