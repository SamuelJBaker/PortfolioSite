/**
 * Types for the listening artifact (taste.v1.json), mirroring
 * analytics/listening/schema/taste.v1.schema.json. Timestamps are UTC seconds,
 * dates are YYYY-MM-DD in meta.timezone, floats carry 4 decimals.
 */

export const TASTE_SCHEMA_VERSION = 1;
export const TASTE_R2_KEY = "listening/taste.v1.json";

export const AXIS_KEYS = [
  "breadth",
  "eclecticism",
  "discovery",
  "replay",
  "artist_binge",
  "album_mode",
  "long_session",
  "night_share",
] as const;

export type AxisKey = (typeof AXIS_KEYS)[number];

/** null: too few eligible listens for that axis in that profile (burn-in). */
export type AxisValues = Record<AxisKey, number | null>;

export type ContentSource = "tags" | "recording_tags" | "imputed" | "none";

export interface TasteMeta {
  schema_version: 1;
  seed: number;
  config_hash: string;
  listen_count: number;
  first_listen: number;
  last_listen: number;
  sources: string[];
  timezone: string;
  behavior_method: "sgns" | "sppmi";
  alpha: number;
  era_method: "pelt" | "calendar_year";
  coverage: {
    artists: number;
    map_artists: number;
    pct_listens_with_artist_mbid: number;
    pct_artists_with_tag: number;
    pct_listens_with_tag: number;
    pct_listens_on_map: number;
  };
}

export interface TasteAxis {
  key: AxisKey;
  label: string;
  description: string;
  display_min: number;
  display_max: number;
}

export interface TasteArtist {
  id: string;
  name: string;
  plays: number;
  first_listen: number;
  last_listen: number;
  /** Map position, both in [-1, 1]. */
  x: number;
  y: number;
  cluster: number;
  /** True if the clustering itself placed the artist; false if attached afterwards. */
  core: boolean;
  affinity: number;
  top_tags: string[];
  content_source: ContentSource;
}

export interface TasteCluster {
  id: number;
  label: string;
  top_tags: string[];
  size: number;
  core_size: number;
  cx: number;
  cy: number;
}

export interface TopArtist {
  id: string;
  name: string;
  plays: number;
}

export interface TasteEra {
  id: string;
  start: string;
  end: string;
  label: string;
  n_listens: number;
  low_confidence: boolean;
  values: AxisValues;
  top_artists: TopArtist[];
  top_tags: string[];
  /** Dropped from the file when it is over its size target. */
  artist_plays?: Record<string, number>;
}

export interface TasteWindow {
  /** "YYYY-MM". */
  id: string;
  start: string;
  end: string;
  era_id: string;
  /** The calendar month reaches before the first listen or past the last one. */
  partial: boolean;
  n_listens: number;
  low_confidence: boolean;
  values: AxisValues;
  top_artists: TopArtist[];
  top_tags: string[];
  /** Plays per artist id, map artists only. */
  artist_plays: Record<string, number>;
}

export interface TasteProfiles {
  all_time: { n_listens: number; values: AxisValues };
  recent: {
    n_listens: number;
    effective_listens: number;
    values: AxisValues;
    half_life_days: number;
    t_ref: number;
  };
  /** Per-axis median over the monthly windows: the typical month. */
  window_median: { n_windows: number; values: AxisValues };
}

export interface DriftPoint {
  start: string;
  jsd_tags: number | null;
  jsd_artists: number | null;
}

export interface Taste {
  meta: TasteMeta;
  axes: TasteAxis[];
  artists: TasteArtist[];
  clusters: TasteCluster[];
  eras: TasteEra[];
  windows: TasteWindow[];
  profiles: TasteProfiles;
  drift: { windows: DriftPoint[] };
}
