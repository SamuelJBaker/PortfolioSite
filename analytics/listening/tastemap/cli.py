"""Command line entry: python -m tastemap <stage>."""

from __future__ import annotations

import argparse
from collections.abc import Callable, Sequence

from tastemap.config import Config, load_config

STAGES = ("fetch", "enrich", "build", "preview", "all")


def run_fetch(cfg: Config, args: argparse.Namespace) -> None:
    """Refresh the raw cache, then merge sources into out/listens.sqlite."""
    from tastemap import ingest_listenbrainz, ingest_spotify, merge, pipeline

    ingest_listenbrainz.fetch(cfg)
    lb = ingest_listenbrainz.load_listens(cfg)
    history = ingest_spotify.load_history(cfg.data_dir / "spotify", cfg.spotify.min_ms_played)
    everything = merge.merge_listens(lb, history.listens, cfg.merge.tolerance_seconds)
    merged = merge.drop_before(everything, cfg.history_start_ts)
    merge.write_table(pipeline.table_path(cfg), merged)
    matched = sum(1 for row in merged if row.source == merge.SOURCE_MERGED)
    coverage = merge.field_coverage(merged)
    pipeline.write_json(cfg.out_dir / "field_coverage.json", coverage)
    print(
        "fetch: "
        + ", ".join(
            f"{name} on {coverage[name]['pct']}%" for name in ("spotify_id", "isrc", "duration_ms")
        )
    )
    print(
        f"fetch: {len(lb)} listenbrainz + {len(history.listens)} spotify listens, "
        f"{matched} matched, {len(merged)} rows in {pipeline.table_path(cfg).name}"
    )
    if cfg.history_start is not None:
        print(
            f"fetch: history_start {cfg.history_start.isoformat()} left out "
            f"{len(everything) - len(merged)} earlier listens"
        )


def run_enrich(cfg: Config, args: argparse.Namespace) -> None:
    """Resolve artist tags; write out/enrichment.json and out/coverage.json."""
    from tastemap import enrich, merge, pipeline

    enrich.run(cfg, merge.read_table(pipeline.table_path(cfg)))


def run_build(cfg: Config, args: argparse.Namespace) -> None:
    """Sessions through export. Never touches the network."""
    from tastemap import pipeline

    pipeline.build(cfg, args.behavior)


def run_preview(cfg: Config, args: argparse.Namespace) -> None:
    """Draw out/preview/*.png; copy them to preview.docs_dir if it is set."""
    from tastemap import preview

    target = getattr(cfg.preview, "docs_dir", "")
    preview.run(cfg, docs_dir=(cfg.root / target).resolve() if target else None)


def run_all(cfg: Config, args: argparse.Namespace) -> None:
    for stage in ("fetch", "enrich", "build", "preview"):
        RUNNERS[stage](cfg, args)


RUNNERS: dict[str, Callable[[Config, argparse.Namespace], None]] = {
    "fetch": run_fetch,
    "enrich": run_enrich,
    "build": run_build,
    "preview": run_preview,
    "all": run_all,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tastemap", description="Offline listening analytics pipeline."
    )
    parser.add_argument("stage", choices=STAGES)
    parser.add_argument("--config", default=None, help="path to config.toml")
    parser.add_argument(
        "--behavior",
        choices=("sppmi", "sgns"),
        default=None,
        help="override embed.behavior_method for a comparison run",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    cfg = load_config(args.config)
    RUNNERS[args.stage](cfg, args)
    return 0
