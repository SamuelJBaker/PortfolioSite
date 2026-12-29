# tastemap

Offline pipeline that turns listening history (ListenBrainz now, Spotify
extended history later) into one versioned JSON artifact, `out/taste.v1.json`,
for the /listening page. Phase L1 ships the pipeline, the contract, tests, and
preview PNGs. It ships no site UI and uploads nothing.

Development notes (the plan, verified API notes, and the review of results on
real data) are kept outside the repo, in `../docs/listening-l1/` next to the
repo root.

## Setup

Needs `uv` and Python 3.12 or newer (3.13 is pinned in `.python-version`).

The virtualenv must live outside the repo. The site's `eslint .` lints any
JavaScript it finds, including files shipped inside Python packages, and the
eslint config is not ours to change here. A symlinked `.venv` is skipped by
eslint and honored by uv:

    cd analytics/listening
    mkdir -p ~/.cache/tastemap
    UV_PROJECT_ENVIRONMENT=$HOME/.cache/tastemap/venv uv sync
    ln -s ~/.cache/tastemap/venv .venv

Optional, for the `--behavior sgns` comparison only:

    UV_PROJECT_ENVIRONMENT=$HOME/.cache/tastemap/venv uv sync --extra sgns

Credentials: the first fetch needs a ListenBrainz user token
(https://listenbrainz.org/settings/) in the environment variable
`LISTENBRAINZ_USER_TOKEN`, or as a `LISTENBRAINZ_USER_TOKEN=...` line in the
repo's gitignored `.dev.vars`. It is sent only as an Authorization header to
api.listenbrainz.org and is never written to a cache, a log, or the repo. The
username comes from `config.toml` (`listenbrainz.user`); the environment
variable `LISTENBRAINZ_USER` overrides it.

## Full refresh: three commands

    uv run python -m tastemap fetch
    uv run python -m tastemap enrich
    uv run python -m tastemap build

- `fetch` (network): on the first run, requests one full-history export from
  the ListenBrainz export API (or reuses a completed one), polls, and downloads
  the ZIP to `data/listenbrainz/export.zip`. On later runs it only pages
  forward from the newest cached listen (`min_ts`) and re-reads listen-count.
  Then it merges ListenBrainz with any Spotify files and writes
  `out/listens.sqlite`.
- `enrich` (network): artist tags from ListenBrainz metadata, cached per
  artist in `data/enrich/`. A rerun with no new artists makes no request.
  Writes `out/enrichment.json` and `out/coverage.json`.
- `build` (no network): sessions, embeddings, map, clusters, eras, profiles,
  export. Validates against `schema/taste.v1.schema.json` and fails loudly.
  Writes `out/taste.v1.json`, `out/export_report.json` (size, sha256),
  `out/neighbors.md`, `out/profiles_report.json`.

Also:

    uv run python -m tastemap preview        # PNGs to out/preview/, copied to preview.docs_dir
    uv run python -m tastemap all            # fetch, enrich, build, preview
    uv run python -m tastemap build --behavior sgns   # comparison; does not write taste.v1.json
    uv run pytest
    uv run ruff check

To force a brand new export, delete `data/listenbrainz/export.zip` (and
`data/listenbrainz/pages/`). Do this rarely: the ListenBrainz docs ask for one
export plus incremental updates, not repeated full exports.

## Spotify extended streaming history

Drop the export's `Streaming_History_Audio_*.json` files into `data/spotify/`
and run `fetch` again. Rows with no track name or under 30 s played are kept
for skip statistics but are not listens. A Spotify stream and a ListenBrainz
listen are treated as one play when normalized artist and track match and the
start times are within 120 s. This rule has only been tested on synthetic
data; check the match count that `fetch` prints when the real export arrives.

## Determinism

One integer `seed` in `config.toml` goes to every stochastic stage. The same
cached input and config give a byte-identical `taste.v1.json`: sorted keys,
floats rounded to 4 decimals, ASCII-escaped, no wall-clock fields.
`meta.config_hash` is the sha256 of the config (without the `preview`
section). Compare `sha256` in `out/export_report.json` between builds.

## Publishing to R2

Not run by the pipeline. Syntax confirmed against
`npx wrangler r2 object put --help` (wrangler 4.157.0): the positional argument
is `{bucket}/{key}`, the file is given with `--file`, and `--remote` selects
the real bucket rather than local storage. From the repo root:

    npx wrangler r2 object put sjb-assets/listening/taste.v1.json \
      --file analytics/listening/out/taste.v1.json \
      --content-type application/json \
      --remote

## Config reference (`config.toml`)

| Key | Default | Meaning |
|---|---|---|
| `seed` | 20261229 | Seed for every stochastic stage |
| `timezone` | America/New_York | Calendar windows and night hours |
| `listenbrainz.user` | Bobcat908 | Public username; `LISTENBRAINZ_USER` overrides |
| `listenbrainz.user_agent` | tastemap/0.1 ( https://samueljbaker.dev ) | Sent on every request |
| `listenbrainz.min_interval_listenbrainz` | 1.0 | Seconds between requests to ListenBrainz |
| `listenbrainz.min_interval_musicbrainz` | 1.0 | Same for musicbrainz.org (not called in L1) |
| `listenbrainz.page_size` | 1000 | Listens per incremental page |
| `listenbrainz.artist_batch_size` | 50 | Artist MBIDs per metadata request |
| `listenbrainz.recording_batch_size` | 200 | Recording MBIDs per metadata request |
| `listenbrainz.export_poll_initial` / `export_poll_max` | 30 / 120 | Export polling delays, seconds |
| `spotify.min_ms_played` | 30000 | Shorter streams are not listens |
| `merge.tolerance_seconds` | 120 | Cross-source dedupe window (unvalidated) |
| `enrich.min_tag_count` | 2 | Minimum count for tags without a genre MBID |
| `enrich.top_tags_per_artist` | 10 | Tags per artist in era distributions |
| `sessions.session_gap_minutes` | 30 | A longer gap starts a new session |
| `embed.min_artist_plays` | 3 | Vocabulary threshold |
| `embed.behavior_method` | sppmi | `sppmi` or `sgns` |
| `embed.cooc_window` | 5 | Co-occurrence window in session sequences |
| `embed.sppmi_k` | 5 | PMI shift is log(k) |
| `embed.behavior_dim` / `content_dim` | 32 / 32 | SVD dimensions |
| `embed.alpha` | 0.5 | Fusion weight of the behavior block |
| `embed.sgns_epochs` / `sgns_negative` | 50 / 5 | gensim settings |
| `embed.sanity_top_artists` / `sanity_neighbors` | 20 / 8 | Neighbor table size |
| `project.max_map_artists` | 600 | Cap on map artists, by plays |
| `project.tsne_max_perplexity` | 30 | perplexity = min(this, (n - 1) / 3) |
| `project.min_cluster_size` | 8 | HDBSCAN |
| `project.cluster_label_tags` | 3 | Tags per cluster label |
| `eras.min_window_listens` | 60 | Smaller months merge into the next |
| `eras.max_eras` | 12 | Upper bound on eras |
| `eras.min_era_windows` | 2 | Minimum windows per era |
| `eras.svd_dim` | 8 | Dimensions fed to PELT |
| `profile.half_life_days` | 90 | Recency weighting of `recent` |
| `profile.discovery_days` | 30 | Discovery lookback |
| `profile.replay_days` | 7 | Replay lookback |
| `profile.long_session_min_tracks` | 10 | Long-session threshold |
| `profile.night_start_hour` / `night_end_hour` | 22 / 4 | Night, local time |
| `profile.low_confidence_listens` | 150 | Below this an era is flagged |
| `export.float_decimals` | 4 | Rounding in the JSON |
| `export.max_bytes` | 300000 | Above this, `artist_plays` is trimmed to map artists |
| `preview.docs_dir` | ../../../docs/listening-l1 | Where preview PNGs are copied (outside the repo); empty disables |
| `preview.*` | site palette | Colors and label count of the PNGs |

## Layout

    config.toml            every tunable
    schema/                taste.v1.schema.json and a synthetic example
    tastemap/              config, models, net, ingest_listenbrainz, ingest_spotify,
                           merge, enrich, sessions, embed, project, eras, profile,
                           export, preview, pipeline, cli
    tests/                 pytest on synthetic data; never touches the network
    data/  (gitignored)    raw export, incremental pages, metadata cache
    out/   (gitignored)    listens.sqlite, taste.v1.json, reports, previews
