"""The offline build: sessions through export. No network access.

Reads out/listens.sqlite and out/enrichment.json (written by the fetch and
enrich stages) and derives everything else.
"""

from __future__ import annotations

import json
import unicodedata
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tastemap import embed, enrich, eras, export, merge, profile, project, sessions
from tastemap.config import Config
from tastemap.models import Listen


@dataclass(frozen=True)
class Dataset:
    listens: list[Listen]  # ascending by listened_at
    artist_ids: list[str]  # lead artist id per listen
    session_ids: list[int]  # session index per listen
    artists: dict[str, Any]  # enrichment: id -> {name, mbid, plays, tags, tag_source}

    @property
    def plays(self) -> dict[str, int]:
        return embed.play_counts(self.artist_ids)

    @property
    def names(self) -> dict[str, str]:
        return {artist_id: info["name"] for artist_id, info in self.artists.items()}


def table_path(cfg: Config) -> Path:
    return cfg.out_dir / "listens.sqlite"


def make_dataset(listens: list[Listen], enrichment: dict[str, Any], gap_minutes: float) -> Dataset:
    listens = sorted(listens, key=merge.sort_key)
    return Dataset(
        listens=listens,
        artist_ids=enrich.artist_ids(listens, enrichment),
        session_ids=sessions.split_sessions([row.listened_at for row in listens], gap_minutes),
        artists=enrichment["artists"],
    )


def load_dataset(cfg: Config) -> Dataset:
    return make_dataset(
        merge.read_table(table_path(cfg)),
        enrich.load_enrichment(cfg),
        cfg.sessions.session_gap_minutes,
    )


# The settings the L1 artifact was built with, kept only so reports can show
# before and after.
L1_SETTINGS = {"method": "sppmi", "sppmi_k": 5, "alpha": 0.5, "impute_k": 0}


def make_embedding(
    cfg: Config, data: Dataset, method: str | None = None, **overrides: Any
) -> embed.Embedding:
    e = cfg.embed
    options: dict[str, Any] = dict(
        min_artist_plays=e.min_artist_plays,
        window=e.cooc_window,
        sppmi_k=e.sppmi_shift_k,
        behavior_dim=e.behavior_dim,
        content_dim=e.content_dim,
        alpha=e.alpha,
        method=method or e.behavior_method,
        sgns_negative=e.sgns_negative,
        sgns_epochs=e.sgns_epochs,
        seed=cfg.seed,
        impute_k=e.impute_k,
        tag_sources={aid: info.get("tag_source") for aid, info in data.artists.items()},
    )
    options.update(overrides)
    return embed.build_embedding(
        sessions.artist_sequences(data.artist_ids, data.session_ids),
        data.plays,
        artist_tag_weights(data),
        **options,
    )


def artist_tag_weights(data: Dataset) -> dict[str, dict[str, float]]:
    return {aid: embed.tag_weights(info["tags"]) for aid, info in data.artists.items()}


def make_projection(
    cfg: Config, data: Dataset, emb: embed.Embedding, **overrides: Any
) -> project.Projection:
    options: dict[str, Any] = dict(
        max_map_artists=cfg.project.max_map_artists,
        max_perplexity=cfg.project.tsne_max_perplexity,
        min_cluster_size=cfg.project.min_cluster_size,
        min_samples=cfg.project.min_samples,
        attach_k=cfg.project.attach_k,
        label_tags=cfg.project.cluster_label_tags,
        seed=cfg.seed,
    )
    options.update(overrides)
    return project.build_projection(
        emb.ids, emb.fused, data.plays, artist_tag_weights(data), **options
    )


def make_eras(cfg: Config, data: Dataset) -> dict[str, Any]:
    return eras.build_eras(
        [row.listened_at for row in data.listens],
        data.artist_ids,
        artist_tag_weights(data),
        data.names,
        timezone=cfg.timezone,
        min_window_listens=cfg.eras.min_window_listens,
        top_tags_per_artist=cfg.enrich.top_tags_per_artist,
        svd_dim=cfg.eras.svd_dim,
        min_era_windows=cfg.eras.min_era_windows,
        max_eras=cfg.eras.max_eras,
    )


def make_profiles(
    cfg: Config, data: Dataset, emb: embed.Embedding, era_result: dict[str, Any]
) -> dict[str, Any]:
    p = cfg.profile
    features = profile.listen_features(
        data.listens,
        data.artist_ids,
        data.session_ids,
        timezone=cfg.timezone,
        discovery_lookback_days=p.discovery_lookback_days,
        replay_lookback_days=p.replay_lookback_days,
        long_session_min_tracks=p.long_session_min_tracks,
        night_start_hour=p.night_start_hour,
        night_end_hour=p.night_end_hour,
    )
    usable = emb.has_behavior | emb.has_content
    vectors = {artist: emb.fused[i] for i, artist in enumerate(emb.ids) if usable[i]}
    everything = range(len(data.listens))
    floor = p.min_eligible_listens

    weights, t_ref = profile.recency_weights(features.timestamps, p.half_life_days)
    recent = profile.compute_profile(features, everything, weights, vectors, floor)
    recent.update(half_life_days=p.half_life_days, t_ref=t_ref)

    era_profiles = []
    for era in era_result["eras"]:
        result = profile.compute_profile(features, era["rows"], None, vectors, floor)
        result["low_confidence"] = result["n_listens"] < p.low_confidence_listens
        era_profiles.append(result)
    window_profiles = []
    for window in era_result["windows"]:
        result = profile.compute_profile(features, window.rows, None, vectors, floor)
        result["low_confidence"] = result["n_listens"] < p.low_confidence_listens
        window_profiles.append(result)
    return {
        "all_time": profile.compute_profile(features, everything, None, vectors, floor),
        "recent": recent,
        "eras": era_profiles,
        "correlation_eras": profile.axis_correlation([e["values"] for e in era_profiles]),
        "correlation_windows": profile.axis_correlation([w["values"] for w in window_profiles]),
        "windows": window_profiles,
        "window_median": {
            "n_windows": len(window_profiles),
            "values": profile.window_median([w["values"] for w in window_profiles]),
        },
    }


_ASCII_SWAPS = {
    0x2018: "'",
    0x2019: "'",
    0x201C: '"',
    0x201D: '"',
    0x2010: "-",
    0x2011: "-",
    0x2013: "-",
    0x2014: "-",
    0x00D8: "O",
    0x00F8: "o",
    0x00DF: "ss",
}


def ascii_fold(text: str) -> str:
    """Best-effort ASCII for docs (the repo's docs are ASCII-only)."""
    folded = unicodedata.normalize("NFKD", text.translate(_ASCII_SWAPS))
    return "".join(ch if ord(ch) < 128 else "?" for ch in folded if not unicodedata.combining(ch))


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def build(cfg: Config, method: str | None = None) -> dict[str, Any]:
    enrichment = enrich.load_enrichment(cfg)
    data = make_dataset(
        merge.read_table(table_path(cfg)), enrichment, cfg.sessions.session_gap_minutes
    )
    emb = make_embedding(cfg, data, method)

    rows = embed.neighbor_table(
        emb, data.names, data.plays, cfg.embed.sanity_top_artists, cfg.embed.sanity_neighbors
    )
    is_default = emb.behavior_method == cfg.embed.behavior_method
    suffix = "" if is_default else f".{emb.behavior_method}"
    write_json(cfg.out_dir / f"neighbors{suffix}.json", rows)
    (cfg.out_dir / f"neighbors{suffix}.md").write_text(
        ascii_fold(embed.neighbor_markdown(rows)), encoding="utf-8"
    )
    count = cfg.embed.sanity_neighbors
    write_json(
        cfg.out_dir / f"imputation_report{suffix}.json",
        {
            "content_source": dict(sorted(Counter(emb.content_source).items())),
            "new_settings": embed.untagged_neighbor_share(emb, count),
            # Reference points: what co-listening alone gives, and what the
            # new settings give with imputation switched off.
            "new_settings_behavior_only": embed.untagged_neighbor_share(emb, count, "behavior"),
            "new_settings_without_imputation": embed.untagged_neighbor_share(
                make_embedding(cfg, data, method, impute_k=0), count
            ),
            "l1_settings": embed.untagged_neighbor_share(
                make_embedding(cfg, data, **L1_SETTINGS), count
            ),
        },
    )
    n_sessions = data.session_ids[-1] + 1 if data.session_ids else 0
    print(
        f"build: {len(data.listens)} listens, {n_sessions} sessions, "
        f"{len(emb.ids)} artists in vocabulary "
        f"({int((~emb.has_behavior).sum())} without behavior vector; content: "
        + ", ".join(f"{n} {src}" for src, n in sorted(Counter(emb.content_source).items()))
        + f"), behavior={emb.behavior_method}, alpha={cfg.embed.alpha}"
    )
    proj = make_projection(cfg, data, emb)
    keep, _skipped = project.select_map_artists(
        emb.ids, emb.fused, data.plays, cfg.project.max_map_artists
    )
    grid = project.cluster_grid(
        emb.fused[keep], cfg.project.grid_min_cluster_sizes, cfg.project.grid_min_samples
    )

    def duplicate_labels(row: dict[str, Any]) -> bool:
        candidate = make_projection(
            cfg,
            data,
            emb,
            min_cluster_size=row["min_cluster_size"],
            min_samples=row["min_samples"],
            xy=proj.xy,
        )
        return project.has_duplicate_labels(candidate.clusters)

    chosen = project.choose_setting(grid, duplicate_labels)
    for row in grid:
        row["duplicate_labels"] = duplicate_labels(row)
    configured = {
        "min_cluster_size": cfg.project.min_cluster_size,
        "min_samples": cfg.project.min_samples,
    }
    write_json(
        cfg.out_dir / f"cluster_grid{suffix}.json",
        {
            "grid": grid,
            "rule_choice": chosen,
            "configured": configured,
            "configured_matches_rule": all(chosen[k] == v for k, v in configured.items()),
        },
    )
    attached = sum(1 for is_core in proj.core if not is_core)
    print(
        f"build: map has {len(proj.ids)} artists, {len(proj.clusters)} clusters "
        f"(min_cluster_size {configured['min_cluster_size']}, min_samples "
        f"{configured['min_samples']}), {attached} non-core artists attached, "
        f"{len(proj.skipped)} artists without any vector left off"
    )
    if not all(chosen[k] == v for k, v in configured.items()):
        print(
            "build: NOTE the grid rule would now pick min_cluster_size "
            f"{chosen['min_cluster_size']}, min_samples {chosen['min_samples']}; "
            "config.toml has other values"
        )
    era_result = make_eras(cfg, data)
    print(
        f"build: {len(era_result['windows'])} windows, {len(era_result['eras'])} eras "
        f"({era_result['method']}): " + ", ".join(e["label"] for e in era_result["eras"])
    )
    profiles = make_profiles(cfg, data, emb, era_result)
    write_json(
        cfg.out_dir / f"profiles_report{suffix}.json",
        {
            "all_time": profiles["all_time"],
            "recent": profiles["recent"],
            "window_median": profiles["window_median"],
            "eras": [
                {"label": era["label"], **prof}
                for era, prof in zip(era_result["eras"], profiles["eras"], strict=True)
            ],
            "windows": [
                {"id": info["id"], **prof}
                for info, prof in zip(era_result["window_info"], profiles["windows"], strict=True)
            ],
            "correlation_eras": profiles["correlation_eras"],
            "correlation_windows": profiles["correlation_windows"],
        },
    )
    print(
        "build: all_time "
        + ", ".join(
            f"{k}={'null' if v is None else format(v, '.3f')}"
            for k, v in profiles["all_time"]["values"].items()
        )
    )
    results = {
        "data": data,
        "embedding": emb,
        "projection": proj,
        "eras": era_result,
        "profiles": profiles,
    }
    # The published artifact is always the configured method; --behavior with
    # the other method is a comparison run and must not overwrite it.
    if is_default:
        coverage = enrich.coverage_report(data.listens, enrichment)
        report = export.export(cfg, results, coverage)
        results["export"] = report
        print(
            f"build: wrote {report['path']} ({report['bytes']} bytes, "
            f"sha256 {report['sha256'][:16]}..., schema valid)"
        )
    else:
        print("build: comparison run; taste.v1.json not written")
    return results
