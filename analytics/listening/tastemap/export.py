"""Assemble, canonicalize, validate, and write taste.v1.json.

Determinism: keys sorted, floats rounded to a fixed number of decimals, no
wall-clock fields, ASCII-escaped, one trailing newline. The same cached input
and config give the same bytes.
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any

import jsonschema

from tastemap import project
from tastemap.config import Config
from tastemap.merge import SOURCE_MERGED
from tastemap.profile import AXES, display_range

SCHEMA_VERSION = 1
SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schema" / "taste.v1.schema.json"
EXAMPLE_PATH = SCHEMA_PATH.with_name("taste.v1.example.json")
OUTPUT_NAME = "taste.v1.json"


class ExportError(RuntimeError):
    pass


def round_floats(value: Any, decimals: int) -> Any:
    """Round every float in a JSON-like tree; -0.0 becomes 0.0."""
    if isinstance(value, bool) or value is None or isinstance(value, (int, str)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ExportError(f"non-finite number in export: {value}")
        return round(value, decimals) + 0.0
    if isinstance(value, dict):
        return {str(key): round_floats(item, decimals) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [round_floats(item, decimals) for item in value]
    if hasattr(value, "item"):  # numpy scalar
        return round_floats(value.item(), decimals)
    raise ExportError(f"cannot export value of type {type(value).__name__}")


def canonical_json(document: dict[str, Any], decimals: int) -> bytes:
    text = json.dumps(
        round_floats(document, decimals),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    )
    return (text + "\n").encode("ascii")


def load_schema() -> dict[str, Any]:
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def validate(document: dict[str, Any]) -> None:
    """Raise ExportError listing every schema violation."""
    validator = jsonschema.Draft202012Validator(load_schema())
    errors = sorted(validator.iter_errors(document), key=lambda e: list(e.absolute_path))
    if errors:
        lines = [
            f"  {'/'.join(str(p) for p in error.absolute_path) or '<root>'}: {error.message}"
            for error in errors[:20]
        ]
        raise ExportError(
            f"taste.v1 failed schema validation ({len(errors)} errors):\n" + "\n".join(lines)
        )


def _sources(listens: list[Any]) -> list[str]:
    found: set[str] = set()
    for listen in listens:
        found.update(
            listen.source.split("+") if listen.source == SOURCE_MERGED else [listen.source]
        )
    return sorted(found)


def build_document(
    cfg: Config, results: dict[str, Any], coverage: dict[str, Any], *, era_plays: bool = True
) -> dict[str, Any]:
    """era_plays=False leaves artist_plays out of eras[] (it is the sum of the
    era's windows); used only when the document is over the size target."""
    data, emb = results["data"], results["embedding"]
    proj, era_result, profiles = results["projection"], results["eras"], results["profiles"]

    first: dict[str, int] = {}
    last: dict[str, int] = {}
    for listen, artist in zip(data.listens, data.artist_ids, strict=True):
        first.setdefault(artist, listen.listened_at)
        last[artist] = listen.listened_at
    plays = data.plays
    on_map = set(proj.ids)
    source = dict(zip(emb.ids, emb.content_source, strict=True))

    artists = [
        {
            "id": artist,
            "name": data.artists[artist]["name"],
            "plays": plays[artist],
            "first_listen": first[artist],
            "last_listen": last[artist],
            "x": proj.xy[i, 0],
            "y": proj.xy[i, 1],
            "cluster": proj.cluster[i],
            "core": proj.core[i],
            "affinity": proj.affinity[i],
            "top_tags": [tag["tag"] for tag in data.artists[artist]["tags"][:3]],
            "content_source": source[artist],
        }
        for i, artist in enumerate(proj.ids)
    ]

    def map_plays(artist_plays: dict[str, int]) -> dict[str, int]:
        return {a: n for a, n in artist_plays.items() if a in on_map}

    eras = []
    for era, prof in zip(era_result["eras"], profiles["eras"], strict=True):
        item = {
            "id": era["id"],
            "start": era["start"],
            "end": era["end"],
            "label": era["label"],
            "n_listens": era["n_listens"],
            "low_confidence": prof["low_confidence"],
            "values": prof["values"],
            "top_artists": era["top_artists"],
            "top_tags": era["top_tags"],
        }
        if era_plays:
            item["artist_plays"] = map_plays(era["artist_plays"])
        eras.append(item)

    windows = [
        {
            "id": info["id"],
            "start": info["start"],
            "end": info["end"],
            "era_id": info["era_id"],
            "partial": info["partial"],
            "n_listens": info["n_listens"],
            "low_confidence": prof["low_confidence"],
            "values": prof["values"],
            "top_artists": info["top_artists"],
            "top_tags": info["top_tags"],
            "artist_plays": map_plays(info["artist_plays"]),
        }
        for info, prof in zip(era_result["window_info"], profiles["windows"], strict=True)
    ]

    decimals = int(cfg.export.float_decimals)
    # Monthly windows only: all_time and recent are not on a month's scale.
    scale_from = windows
    axes = []
    for axis in AXES:
        # Ranges are taken from the values as exported (already rounded), so a
        # reader recomputing them from the JSON gets the same numbers.
        shown = [
            None if (v := item["values"][axis["key"]]) is None else round(v, decimals)
            for item in scale_from
        ]
        low, high = display_range(shown)
        axes.append({**axis, "display_min": low, "display_max": high})

    total = len(data.listens)
    recent = profiles["recent"]
    return {
        "meta": {
            "schema_version": SCHEMA_VERSION,
            "seed": cfg.seed,
            "config_hash": cfg.config_hash,
            "listen_count": total,
            "first_listen": data.listens[0].listened_at if total else 0,
            "last_listen": data.listens[-1].listened_at if total else 0,
            "sources": _sources(data.listens),
            "timezone": cfg.timezone,
            "behavior_method": emb.behavior_method,
            "alpha": float(cfg.embed.alpha),
            "era_method": era_result["method"],
            "coverage": {
                "artists": coverage["artists"],
                "map_artists": len(proj.ids),
                "pct_listens_with_artist_mbid": coverage["pct_listens_with_artist_mbid"],
                "pct_artists_with_tag": coverage["pct_artists_with_tag"],
                "pct_listens_with_tag": coverage["pct_listens_with_tag"],
                "pct_listens_on_map": (
                    100.0 * sum(plays[a] for a in on_map) / total if total else 0.0
                ),
            },
        },
        "axes": axes,
        "artists": artists,
        "clusters": proj.clusters,
        "eras": eras,
        "windows": windows,
        "profiles": {
            "all_time": {
                "n_listens": profiles["all_time"]["n_listens"],
                "values": profiles["all_time"]["values"],
            },
            "recent": {
                "n_listens": recent["n_listens"],
                "effective_listens": recent["weight"],
                "values": recent["values"],
                "half_life_days": recent["half_life_days"],
                "t_ref": recent["t_ref"],
            },
            "window_median": profiles["window_median"],
        },
        "drift": {"windows": era_result["drift"]},
    }


def export(cfg: Config, results: dict[str, Any], coverage: dict[str, Any]) -> dict[str, Any]:
    """Write out/taste.v1.json. Drops eras[].artist_plays when the full
    document is over export.max_bytes. Fails loudly if invalid."""
    decimals = int(cfg.export.float_decimals)
    full = canonical_json(build_document(cfg, results, coverage), decimals)
    payload, trimmed = full, False
    if len(full) > cfg.export.max_bytes:
        payload = canonical_json(build_document(cfg, results, coverage, era_plays=False), decimals)
        trimmed = True

    validate(json.loads(payload))  # validate exactly what is written
    path = cfg.out_dir / OUTPUT_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)

    _check_projection(results["projection"])
    report = {
        "path": str(path.relative_to(cfg.root)),
        "bytes": len(payload),
        "bytes_untrimmed": len(full),
        "era_artist_plays_dropped": trimmed,
        "over_target": len(payload) > cfg.export.max_bytes,
        "target_bytes": cfg.export.max_bytes,
        "sha256": hashlib.sha256(payload).hexdigest(),
        "bytes_by_section": {
            key: len(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True))
            for key, value in json.loads(payload).items()
        },
    }
    (cfg.out_dir / "export_report.json").write_text(
        json.dumps(report, indent=1, sort_keys=True) + "\n", encoding="utf-8"
    )
    return report


def _check_projection(proj: project.Projection) -> None:
    if len(proj.ids) != len(proj.xy) or len(proj.ids) != len(proj.cluster):
        raise ExportError("projection arrays are out of step")
