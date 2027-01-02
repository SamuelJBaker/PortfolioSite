"""Load config.toml and derive paths and the config hash."""

from __future__ import annotations

import hashlib
import json
import os
import tomllib
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from zoneinfo import ZoneInfo

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config.toml"
USER_ENV = "LISTENBRAINZ_USER"
TOKEN_ENV = "LISTENBRAINZ_USER_TOKEN"

SECTIONS = (
    "listenbrainz",
    "spotify",
    "merge",
    "enrich",
    "sessions",
    "embed",
    "project",
    "eras",
    "profile",
    "export",
    "preview",
)


@dataclass(frozen=True)
class Config:
    seed: int
    timezone: str
    history_start: date | None
    listenbrainz: SimpleNamespace
    spotify: SimpleNamespace
    merge: SimpleNamespace
    enrich: SimpleNamespace
    sessions: SimpleNamespace
    embed: SimpleNamespace
    project: SimpleNamespace
    eras: SimpleNamespace
    profile: SimpleNamespace
    export: SimpleNamespace
    preview: SimpleNamespace
    raw: dict[str, Any]
    root: Path

    @property
    def data_dir(self) -> Path:
        return self.root / "data"

    @property
    def out_dir(self) -> Path:
        return self.root / "out"

    @property
    def history_start_ts(self) -> int | None:
        """Unix time of local midnight on history_start; None keeps everything."""
        if self.history_start is None:
            return None
        day = self.history_start
        local = datetime(day.year, day.month, day.day, tzinfo=ZoneInfo(self.timezone))
        return int(local.timestamp())

    @property
    def config_hash(self) -> str:
        """sha256 over the canonical JSON of every setting that shapes the data.

        The preview section only styles PNGs, so it is left out.
        """
        shaping = {k: v for k, v in self.raw.items() if k != "preview"}
        blob = json.dumps(shaping, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def load_config(path: Path | str | None = None, env: dict[str, str] | None = None) -> Config:
    path = Path(path) if path is not None else DEFAULT_CONFIG_PATH
    env = os.environ if env is None else env
    with path.open("rb") as fh:
        raw = tomllib.load(fh)

    missing = [name for name in ("seed", "timezone", *SECTIONS) if name not in raw]
    if missing:
        raise ValueError(f"{path}: missing config entries: {', '.join(missing)}")
    if not isinstance(raw["seed"], int):
        raise ValueError(f"{path}: seed must be an integer")

    start = raw.get("history_start", "")
    if not isinstance(start, str):
        raise ValueError(f"{path}: history_start must be a YYYY-MM-DD string or empty")
    try:
        history_start = date.fromisoformat(start) if start else None
    except ValueError as exc:
        raise ValueError(f"{path}: history_start must be a YYYY-MM-DD string or empty") from exc

    user = env.get(USER_ENV)
    if user:
        raw["listenbrainz"] = {**raw["listenbrainz"], "user": user}

    sections = {name: SimpleNamespace(**raw[name]) for name in SECTIONS}
    return Config(
        seed=raw["seed"],
        timezone=raw["timezone"],
        history_start=history_start,
        raw=raw,
        root=path.resolve().parent,
        **sections,
    )
