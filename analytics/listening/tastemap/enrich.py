"""Resolve artists and their tags; write the enrichment and coverage report.

Artist identity for a listen:
1. the first artist MBID of its mbid_mapping (the lead credited artist);
2. else an exact match of its normalized artist name against the names of
   already-resolved artists;
3. else a name slug ("name:<slug>"), untagged.

Tags come from GET /1/metadata/artist/ (inc=tag), field tag.artist[].
Many small artists have no artist-level tags on MusicBrainz. For those only,
the tags of the recordings the user played and of their release groups
(POST /1/metadata/recording/, fields tag.recording[] and tag.release_group[])
stand in, under the same normalization and filter. tag_source records which.
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from tastemap.config import Config
from tastemap.merge import normalize_name
from tastemap.models import Listen
from tastemap.net import Client

API_ROOT = "https://api.listenbrainz.org"
_SPACES = re.compile(r"\s+")
_NON_SLUG = re.compile(r"[^\w]+", re.UNICODE)


# -- tags --------------------------------------------------------------------


def normalize_tag(tag: str) -> str:
    """Lowercase, hyphen to space, trim (inner whitespace collapsed)."""
    return _SPACES.sub(" ", tag.lower().replace("-", " ")).strip()


def normalize_tags(entries: list[dict[str, Any]], min_tag_count: int) -> list[dict[str, Any]]:
    """Merge duplicates by summing counts, then filter.

    An entry with a genre_mbid is always kept; any other tag needs a merged
    count of at least min_tag_count. Sorted by count (desc), genres first on
    ties, then name.
    """
    counts: Counter[str] = Counter()
    genres: set[str] = set()
    for entry in entries:
        tag = normalize_tag(str(entry.get("tag") or ""))
        if not tag:
            continue
        counts[tag] += int(entry.get("count") or 0)
        if entry.get("genre_mbid"):
            genres.add(tag)
    kept = [
        {"tag": tag, "count": count, "genre": tag in genres}
        for tag, count in counts.items()
        if tag in genres or count >= min_tag_count
    ]
    kept.sort(key=lambda t: (-t["count"], not t["genre"], t["tag"]))
    return kept


# -- artist identity -----------------------------------------------------------


def slugify(name: str) -> str:
    slug = _NON_SLUG.sub("-", normalize_name(name)).strip("-")
    return slug or "unknown"


def primary_mbid(listen: Listen) -> str | None:
    return listen.artist_mbids[0] if listen.artist_mbids else None


def build_name_index(listens: list[Listen], metadata: dict[str, Any]) -> dict[str, str]:
    """normalized name -> artist MBID, for listens that have no mapping.

    Names come from the metadata `name` of each resolved artist and from the
    credited name of listens mapped to exactly one artist. A name claimed by
    several MBIDs goes to the one with the most plays (ties: smallest MBID).
    """
    plays: Counter[str] = Counter()
    claims: dict[str, set[str]] = defaultdict(set)
    for listen in listens:
        mbid = primary_mbid(listen)
        if mbid is None:
            continue
        plays[mbid] += 1
        if len(listen.artist_mbids) == 1:
            claims[normalize_name(listen.artist_name)].add(mbid)
    for mbid in plays:
        name = (metadata.get(mbid) or {}).get("name")
        if name:
            claims[normalize_name(name)].add(mbid)
    return {
        name: min(mbids, key=lambda m: (-plays[m], m))
        for name, mbids in sorted(claims.items())
        if name
    }


def resolve_artist_id(listen: Listen, name_index: dict[str, str]) -> str:
    mbid = primary_mbid(listen)
    if mbid:
        return mbid
    matched = name_index.get(normalize_name(listen.artist_name))
    return matched or f"name:{slugify(listen.artist_name)}"


# -- metadata fetch ------------------------------------------------------------


def metadata_path(cfg: Config) -> Path:
    return cfg.data_dir / "enrich" / "artist_metadata.json"


def load_metadata(cfg: Config) -> dict[str, Any]:
    path = metadata_path(cfg)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def fetch_metadata(cfg: Config, client: Client, mbids: list[str]) -> dict[str, Any]:
    """Fetch metadata for MBIDs not yet on disk. Answers are kept forever,
    including "not found", so a rerun makes no request."""
    metadata = load_metadata(cfg)
    todo = sorted(set(mbids) - set(metadata))
    size = int(cfg.listenbrainz.artist_batch_size)
    for start in range(0, len(todo), size):
        batch = todo[start : start + size]
        found = client.request_json(
            "GET",
            f"{API_ROOT}/1/metadata/artist/",
            params={"artist_mbids": ",".join(batch), "inc": "tag"},
        )
        by_mbid = {item.get("artist_mbid") or item.get("mbid"): item for item in found}
        for mbid in batch:
            item = by_mbid.get(mbid)
            if item is None:
                metadata[mbid] = {"found": False, "name": None, "tags": []}
            else:
                metadata[mbid] = {
                    "found": True,
                    "name": item.get("name"),
                    "tags": [
                        {k: t[k] for k in ("tag", "count", "genre_mbid") if k in t}
                        for t in (item.get("tag") or {}).get("artist") or []
                    ],
                }
        _write_json(metadata_path(cfg), metadata)
        print(f"enrich: metadata {min(start + size, len(todo))}/{len(todo)}")
    return metadata


def recording_tags_path(cfg: Config) -> Path:
    return cfg.data_dir / "enrich" / "recording_tags.json"


def load_recording_tags(cfg: Config) -> dict[str, Any]:
    path = recording_tags_path(cfg)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _slim_tags(entries: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    return [{k: t[k] for k in ("tag", "count", "genre_mbid") if k in t} for t in entries or []]


def fetch_recording_tags(cfg: Config, client: Client, mbids: list[str]) -> dict[str, Any]:
    """Recording and release-group tags for recordings not yet on disk."""
    store = load_recording_tags(cfg)
    todo = sorted(set(mbids) - set(store))
    size = int(cfg.listenbrainz.recording_batch_size)
    for start in range(0, len(todo), size):
        batch = todo[start : start + size]
        found = client.request_json(
            "POST",
            f"{API_ROOT}/1/metadata/recording/",
            body={"recording_mbids": batch, "inc": "tag release"},
        )
        for mbid in batch:
            item = found.get(mbid) or {}
            tags = item.get("tag") or {}
            store[mbid] = {
                "found": mbid in found,
                "release_group_mbid": (item.get("release") or {}).get("release_group_mbid"),
                "recording": _slim_tags(tags.get("recording")),
                "release_group": _slim_tags(tags.get("release_group")),
            }
        _write_json(recording_tags_path(cfg), store)
        print(f"enrich: recording tags {min(start + size, len(todo))}/{len(todo)}")
    return store


def recordings_by_artist(listens: list[Listen]) -> dict[str, list[str]]:
    """Distinct recording MBIDs per lead artist MBID."""
    found: dict[str, set[str]] = defaultdict(set)
    for listen in listens:
        mbid = primary_mbid(listen)
        if mbid and listen.recording_mbid:
            found[mbid].add(listen.recording_mbid)
    return {mbid: sorted(recs) for mbid, recs in found.items()}


def fallback_entries(recordings: list[str], recording_tags: dict[str, Any]) -> list[dict[str, Any]]:
    """Raw tag entries for one artist from its recordings. A release group
    counts once however many of its tracks were played."""
    entries: list[dict[str, Any]] = []
    seen_groups: set[str] = set()
    for mbid in recordings:
        item = recording_tags.get(mbid)
        if not item:
            continue
        entries.extend(item.get("recording") or [])
        group = item.get("release_group_mbid") or f"recording:{mbid}"
        if group not in seen_groups:
            seen_groups.add(group)
            entries.extend(item.get("release_group") or [])
    return entries


# -- enrichment ----------------------------------------------------------------


def build_enrichment(
    listens: list[Listen],
    metadata: dict[str, Any],
    min_tag_count: int,
    recording_tags: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Artists keyed by id, with display name, plays, and normalized tags."""
    name_index = build_name_index(listens, metadata)
    plays: Counter[str] = Counter()
    credit_names: dict[str, Counter[str]] = defaultdict(Counter)
    for listen in listens:
        artist_id = resolve_artist_id(listen, name_index)
        plays[artist_id] += 1
        credit_names[artist_id][listen.artist_name] += 1

    recordings = recordings_by_artist(listens) if recording_tags else {}
    artists: dict[str, Any] = {}
    for artist_id in sorted(plays):
        meta = metadata.get(artist_id) or {}
        credited = min(credit_names[artist_id].items(), key=lambda kv: (-kv[1], kv[0]))[0]
        tags = normalize_tags(meta.get("tags") or [], min_tag_count)
        source = "artist" if tags else None
        if not tags and recording_tags:
            entries = fallback_entries(recordings.get(artist_id, []), recording_tags)
            tags = normalize_tags(entries, min_tag_count)
            source = "recordings" if tags else None
        artists[artist_id] = {
            "name": meta.get("name") or credited,
            "mbid": None if artist_id.startswith("name:") else artist_id,
            "plays": plays[artist_id],
            "tags": tags,
            "tag_source": source,
        }
    return {"artists": artists, "name_index": name_index}


def artist_ids(listens: list[Listen], enrichment: dict[str, Any]) -> list[str]:
    index = enrichment["name_index"]
    return [resolve_artist_id(listen, index) for listen in listens]


def coverage_report(listens: list[Listen], enrichment: dict[str, Any]) -> dict[str, Any]:
    artists = enrichment["artists"]
    ids = artist_ids(listens, enrichment)
    total = len(listens)
    mapped = sum(1 for listen in listens if listen.artist_mbids)
    with_mbid = sum(1 for artist_id in ids if not artist_id.startswith("name:"))
    tagged_listens = sum(1 for artist_id in ids if artists[artist_id]["tags"])
    tagged_artists = sum(1 for artist in artists.values() if artist["tags"])
    from_recordings = [a for a in artists.values() if a.get("tag_source") == "recordings"]

    tag_listens: Counter[str] = Counter()
    tag_artists: Counter[str] = Counter()
    for artist in artists.values():
        for tag in artist["tags"]:
            tag_listens[tag["tag"]] += artist["plays"]
            tag_artists[tag["tag"]] += 1

    def pct(part: int, whole: int) -> float:
        return round(100.0 * part / whole, 2) if whole else 0.0

    top = sorted(tag_listens.items(), key=lambda kv: (-kv[1], kv[0]))[:30]
    return {
        "listens": total,
        "artists": len(artists),
        "pct_listens_with_artist_mbid": pct(mapped, total),
        "pct_listens_with_artist_mbid_after_name_fallback": pct(with_mbid, total),
        "listens_recovered_by_name_fallback": with_mbid - mapped,
        "pct_artists_with_tag": pct(tagged_artists, len(artists)),
        "pct_listens_with_tag": pct(tagged_listens, total),
        "artists_tagged_from_recordings": len(from_recordings),
        "listens_tagged_from_recordings": sum(a["plays"] for a in from_recordings),
        "distinct_tags": len(tag_listens),
        "top_tags": [
            {"tag": tag, "listens": count, "artists": tag_artists[tag]} for tag, count in top
        ],
    }


def enrichment_path(cfg: Config) -> Path:
    return cfg.out_dir / "enrichment.json"


def load_enrichment(cfg: Config) -> dict[str, Any]:
    path = enrichment_path(cfg)
    if not path.exists():
        raise FileNotFoundError(f"{path} is missing; run the enrich stage first")
    return json.loads(path.read_text(encoding="utf-8"))


def run(cfg: Config, listens: list[Listen], client: Client | None = None) -> dict[str, Any]:
    mbids = sorted({mbid for listen in listens if (mbid := primary_mbid(listen))})
    owns_client = client is None
    if client is None:
        client = Client(
            cfg.listenbrainz.user_agent,
            cfg.data_dir / "cache" / "http",
            min_interval={"api.listenbrainz.org": cfg.listenbrainz.min_interval_listenbrainz},
        )
    min_count = int(cfg.enrich.min_tag_count)
    try:
        metadata = fetch_metadata(cfg, client, mbids)
        untagged = {
            mbid
            for mbid in mbids
            if not normalize_tags((metadata.get(mbid) or {}).get("tags") or [], min_count)
        }
        wanted = sorted(
            rec
            for mbid, recs in recordings_by_artist(listens).items()
            if mbid in untagged
            for rec in recs
        )
        recording_tags = fetch_recording_tags(cfg, client, wanted)
    finally:
        if owns_client:
            client.close()

    enrichment = build_enrichment(listens, metadata, min_count, recording_tags)
    coverage = coverage_report(listens, enrichment)
    _write_json(enrichment_path(cfg), enrichment)
    _write_json(cfg.out_dir / "coverage.json", coverage)
    print(
        f"enrich: {coverage['artists']} artists; "
        f"{coverage['pct_listens_with_artist_mbid']}% of listens mapped, "
        f"{coverage['pct_artists_with_tag']}% of artists and "
        f"{coverage['pct_listens_with_tag']}% of listens tagged"
    )
    return coverage


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(value, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(path)
