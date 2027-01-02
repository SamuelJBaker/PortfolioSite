# tastemap

Offline pipeline that turns listening history (ListenBrainz and the Spotify
extended streaming history) into one versioned JSON artifact, `out/taste.v1.json`,
for the /listening page. Phase L1 ships the pipeline, the contract, tests, and
preview PNGs. It ships no site UI and uploads nothing.

Development notes (the plan, verified API notes, and the review of results on
real data) are kept outside the repo, in `../docs/listening-l1/` and
`../docs/listening-l2/` next to the repo root.

## Setup

Needs `uv` and Python 3.12 or newer (3.13 is pinned in `.python-version`).

    cd analytics/listening
    uv sync

That is the whole setup. The site's eslint config ignores `analytics/`, so the
`.venv` created here does not reach `npm run lint`.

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
  Writes `out/taste.v1.json`, `out/export_report.json` (size by section,
  sha256), and reports for review: `out/neighbors.md`,
  `out/imputation_report.json`, `out/cluster_grid.json`,
  `out/profiles_report.json`.

Also:

    uv run python -m tastemap preview        # PNGs to out/preview/, copied to preview.docs_dir
    uv run python -m tastemap all            # fetch, enrich, build, preview
    uv run python -m tastemap build --behavior sppmi  # comparison; does not write taste.v1.json
    uv run pytest
    uv run ruff check

To force a brand new export, delete `data/listenbrainz/export.zip` (and
`data/listenbrainz/pages/`). Do this rarely: the ListenBrainz docs ask for one
export plus incremental updates, not repeated full exports.

## Spotify extended streaming history

Drop the export's `Streaming_History_Audio_*.json` files into `data/spotify/`
and run `fetch` again (the `Streaming_History_Video_*.json` files are not
read). Rows with no track name or under 30 s played are kept for skip
statistics but are not listens.

A play starts at the row's `offline_timestamp` when it has one (exports carry
it from late 2022) and at `ts - ms_played` otherwise; `ts` is when it ended.
The two differ whenever a play was paused.

`history_start` in `config.toml` cuts the merged table: listens that began
before that local date are left out, whatever their source. The raw files stay
whole in `data/`, so changing the date only needs another `fetch`.

A Spotify stream and a ListenBrainz listen are treated as one play when the
ListenBrainz timestamp lies between the stream's start minus 120 s and its end
plus 120 s, and:

1. both carry a Spotify track id and the ids are equal; or
2. either side has no id, and normalized artist and track match.

The window runs to the end of the stream because ListenBrainz stamps many
listens with the time the play finished. On the real export (December 2026)
12,435 of 13,731 ListenBrainz listens matched a stream; of the rest, about 600
are newer than the export and the others have no unclaimed stream of at
least 30 s with the same names in that window. `fetch` prints the match count and writes
`out/field_coverage.json` (share of listens with spotify_id, isrc,
duration_ms).

Spotify rows carry no MusicBrainz ids. An artist heard only on Spotify gets
tags only if its name matches an artist that ListenBrainz resolved; otherwise
it is untagged and its content vector is imputed from co-listening neighbors.

## Determinism

One integer `seed` in `config.toml` goes to every stochastic stage. The same
cached input and config give a byte-identical `taste.v1.json`: sorted keys,
floats rounded to 4 decimals, ASCII-escaped, no wall-clock fields.
`meta.config_hash` is the sha256 of the config (without the `preview`
section). Compare `sha256` in `out/export_report.json` between builds.

This holds across separate processes and does not depend on `PYTHONHASHSEED`:
gensim runs with one worker, a fixed seed, a CRC32 hash function instead of
Python's salted `hash`, and a vocabulary built in sorted order. A test runs
the build in three interpreters with different hash salts and compares bytes.

## Publishing to R2

Not run by the pipeline. Syntax confirmed against
`npx wrangler r2 object put --help` (wrangler 4.157.0): the positional argument
is `{bucket}/{key}`, the file is given with `--file`, and `--remote` selects
the real bucket rather than local storage. From the repo root:

    npx wrangler r2 object put sjb-assets/listening/taste.v1.json \
      --file analytics/listening/out/taste.v1.json \
      --content-type application/json \
      --remote

## Local development of the /listening page

The site reads `listening/taste.v1.json` from the `R2_ASSETS` binding
(`src/lib/listening/load.ts`). To give `next dev` real data, seed the local R2
simulator (`--local` writes under `.wrangler/state`, never to Cloudflare).
From the repo root:

    npx wrangler r2 object put sjb-assets/listening/taste.v1.json \
      --file analytics/listening/out/taste.v1.json \
      --content-type application/json \
      --local

The page keeps the parsed file in KV for ten minutes (key
`listening:taste:v1`), then refreshes from R2 in the background. To see a
reseeded or removed file at once in development, delete that key:

    npx wrangler kv key delete "listening:taste:v1" --binding ANALYTICS_KV --local

To test the empty state, remove the object the same way:

    npx wrangler r2 object delete sjb-assets/listening/taste.v1.json --local

## Config reference (`config.toml`)

| Key | Default | Meaning |
|---|---|---|
| `seed` | 20261229 | Seed for every stochastic stage |
| `timezone` | America/New_York | Calendar windows and night hours |
| `history_start` | 2022-01-01 | Listens that began before this local date are left out of `listens.sqlite`; empty keeps everything |
| `listenbrainz.user` | Bobcat908 | Public username; `LISTENBRAINZ_USER` overrides |
| `listenbrainz.user_agent` | tastemap/0.1 ( https://samueljbaker.dev ) | Sent on every request |
| `listenbrainz.min_interval_listenbrainz` | 1.0 | Seconds between requests to ListenBrainz |
| `listenbrainz.min_interval_musicbrainz` | 1.0 | Same for musicbrainz.org (not called in L1) |
| `listenbrainz.page_size` | 1000 | Listens per incremental page |
| `listenbrainz.artist_batch_size` | 50 | Artist MBIDs per metadata request |
| `listenbrainz.recording_batch_size` | 200 | Recording MBIDs per metadata request |
| `listenbrainz.export_poll_initial` / `export_poll_max` | 30 / 120 | Export polling delays, seconds |
| `spotify.min_ms_played` | 30000 | Shorter streams are not listens |
| `merge.tolerance_seconds` | 120 | Cross-source dedupe: widens the stream's start-to-end window on each side |
| `enrich.min_tag_count` | 2 | Minimum count for tags without a genre MBID |
| `enrich.top_tags_per_artist` | 10 | Tags per artist in era distributions |
| `sessions.session_gap_minutes` | 30 | A longer gap starts a new session |
| `embed.min_artist_plays` | 3 | Vocabulary threshold |
| `embed.behavior_method` | sgns | `sgns` (gensim skip-gram, negative sampling) or `sppmi` |
| `embed.cooc_window` | 5 | Window in session sequences (both methods) |
| `embed.sppmi_shift_k` | 1 | PMI shift is log(k) for the `sppmi` alternative; 1 = no shift |
| `embed.behavior_dim` / `content_dim` | 32 / 32 | Vector dimensions |
| `embed.alpha` | 0.8 | Fusion weight of the behavior block |
| `embed.impute_k` | 10 | Tagged behavioral neighbors an untagged artist borrows content from; 0 disables |
| `embed.sgns_epochs` / `sgns_negative` | 50 / 5 | gensim settings |
| `embed.sanity_top_artists` / `sanity_neighbors` | 20 / 8 | Neighbor table size |
| `project.max_map_artists` | 600 | Cap on map artists, by plays |
| `project.tsne_max_perplexity` | 30 | perplexity = min(this, (n - 1) / 3) |
| `project.min_cluster_size` / `min_samples` | 12 / 1 | HDBSCAN, chosen from the grid: most clusters within 5 to 8, no duplicate labels |
| `project.grid_min_cluster_sizes` / `grid_min_samples` | [5, 8, 12] / [1, 2, 3] | Grid written to `out/cluster_grid.json` on every build |
| `project.attach_k` | 5 | Nearest core artists that vote a non-core artist into a cluster |
| `project.cluster_label_tags` | 3 | Tags per cluster label |
| `eras.min_window_listens` | 60 | Smaller months merge into the next |
| `eras.max_eras` | 12 | Upper bound on eras |
| `eras.min_era_windows` | 2 | Minimum windows per era |
| `eras.svd_dim` | 8 | Dimensions fed to PELT |
| `profile.half_life_days` | 90 | Recency weighting of `recent` |
| `profile.discovery_lookback_days` | 30 | Discovery lookback, and its burn-in at the start of the history; artists first heard inside the burn-in never count as discoveries |
| `profile.replay_lookback_days` | 7 | Replay lookback, and its burn-in |
| `profile.min_eligible_listens` | 150 | Below this, discovery or replay is null for a profile |
| `profile.long_session_min_tracks` | 10 | Long-session threshold |
| `profile.night_start_hour` / `night_end_hour` | 22 / 4 | Night, local time |
| `profile.low_confidence_listens` | 150 | Below this a window or era is flagged |
| `export.float_decimals` | 4 | Rounding in the JSON |
| `export.max_bytes` | 500000 | Above this, `eras[].artist_plays` is dropped |
| `preview.docs_dir` | ../../../docs/listening-l2 | Where preview PNGs are copied (outside the repo); empty disables |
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
