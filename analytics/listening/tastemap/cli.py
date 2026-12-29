"""Command line entry: python -m tastemap <stage>."""

from __future__ import annotations

import argparse
from collections.abc import Callable, Sequence

from tastemap.config import Config, load_config

STAGES = ("fetch", "enrich", "build", "preview", "all")


def run_fetch(cfg: Config, args: argparse.Namespace) -> None:
    raise NotImplementedError("fetch arrives in step 2")


def run_enrich(cfg: Config, args: argparse.Namespace) -> None:
    raise NotImplementedError("enrich arrives in step 3")


def run_build(cfg: Config, args: argparse.Namespace) -> None:
    """Sessions through export. Never touches the network."""
    raise NotImplementedError("build arrives in steps 4 to 8")


def run_preview(cfg: Config, args: argparse.Namespace) -> None:
    raise NotImplementedError("preview arrives in step 9")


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
        help="override embed.behavior_method (sgns needs the 'sgns' extra)",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    cfg = load_config(args.config)
    RUNNERS[args.stage](cfg, args)
    return 0
