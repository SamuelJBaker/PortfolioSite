import { AXIS_KEYS, TASTE_SCHEMA_VERSION, type Taste } from "./types";

/**
 * Hand-written guard for taste.v1.json. It checks schema_version and every
 * shape the UI reads, and returns null on anything unexpected; it does not
 * re-validate the whole JSON Schema (the pipeline does that on every build).
 */

type Obj = Record<string, unknown>;

const isObj = (v: unknown): v is Obj => typeof v === "object" && v !== null && !Array.isArray(v);
const isNum = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);
const isInt = (v: unknown): v is number => isNum(v) && Number.isInteger(v);
const isStr = (v: unknown): v is string => typeof v === "string";
const isBool = (v: unknown): v is boolean => typeof v === "boolean";
const isStrArray = (v: unknown): v is string[] => Array.isArray(v) && v.every(isStr);
const isUnit = (v: unknown) => isNum(v) && v >= 0 && v <= 1;
const isDate = (v: unknown) => isStr(v) && /^\d{4}-\d{2}-\d{2}$/.test(v);

function isAxisValues(v: unknown): boolean {
  if (!isObj(v)) return false;
  return AXIS_KEYS.every((key) => v[key] === null || isUnit(v[key]));
}

function isPlays(v: unknown): boolean {
  return isObj(v) && Object.values(v).every((n) => isInt(n) && n > 0);
}

function isTopArtists(v: unknown): boolean {
  return (
    Array.isArray(v) &&
    v.every((a) => isObj(a) && isStr(a.id) && isStr(a.name) && isInt(a.plays))
  );
}

function isMeta(v: unknown): boolean {
  return (
    isObj(v) &&
    v.schema_version === TASTE_SCHEMA_VERSION &&
    isInt(v.listen_count) &&
    isInt(v.first_listen) &&
    isInt(v.last_listen) &&
    isStr(v.timezone) &&
    isStr(v.behavior_method) &&
    isNum(v.alpha) &&
    isObj(v.coverage) &&
    isInt(v.coverage.artists) &&
    isInt(v.coverage.map_artists)
  );
}

function isAxes(v: unknown): boolean {
  if (!Array.isArray(v) || v.length !== AXIS_KEYS.length) return false;
  return v.every(
    (a, i) =>
      isObj(a) &&
      a.key === AXIS_KEYS[i] &&
      isStr(a.label) &&
      isStr(a.description) &&
      isUnit(a.display_min) &&
      isUnit(a.display_max) &&
      (a.display_max as number) > (a.display_min as number)
  );
}

function isArtist(a: unknown, clusterIds: Set<number>): boolean {
  return (
    isObj(a) &&
    isStr(a.id) &&
    isStr(a.name) &&
    isInt(a.plays) &&
    isNum(a.x) &&
    isNum(a.y) &&
    Math.abs(a.x) <= 1 &&
    Math.abs(a.y) <= 1 &&
    isInt(a.cluster) &&
    clusterIds.has(a.cluster) &&
    isBool(a.core) &&
    isNum(a.affinity) &&
    isStrArray(a.top_tags) &&
    isStr(a.content_source)
  );
}

function isCluster(c: unknown): boolean {
  return (
    isObj(c) &&
    isInt(c.id) &&
    c.id >= 0 &&
    isStr(c.label) &&
    isStrArray(c.top_tags) &&
    isInt(c.size) &&
    isInt(c.core_size)
  );
}

function isEra(e: unknown): boolean {
  return isObj(e) && isStr(e.id) && isDate(e.start) && isDate(e.end) && isStr(e.label);
}

function isWindow(w: unknown, eraIds: Set<string>): boolean {
  return (
    isObj(w) &&
    isStr(w.id) &&
    /^\d{4}-\d{2}$/.test(w.id) &&
    isDate(w.start) &&
    isDate(w.end) &&
    isStr(w.era_id) &&
    eraIds.has(w.era_id) &&
    isBool(w.partial) &&
    isInt(w.n_listens) &&
    isBool(w.low_confidence) &&
    isAxisValues(w.values) &&
    isTopArtists(w.top_artists) &&
    isStrArray(w.top_tags) &&
    isPlays(w.artist_plays)
  );
}

function isProfiles(v: unknown): boolean {
  if (!isObj(v)) return false;
  const { all_time: all, recent, window_median: median } = v;
  return (
    isObj(all) &&
    isAxisValues(all.values) &&
    isObj(recent) &&
    isAxisValues(recent.values) &&
    isNum(recent.half_life_days) &&
    isObj(median) &&
    isInt(median.n_windows) &&
    isAxisValues(median.values)
  );
}

function isDrift(v: unknown, windowCount: number): boolean {
  if (!isObj(v) || !Array.isArray(v.windows) || v.windows.length !== windowCount) return false;
  return v.windows.every(
    (p) =>
      isObj(p) &&
      isDate(p.start) &&
      (p.jsd_tags === null || isUnit(p.jsd_tags)) &&
      (p.jsd_artists === null || isUnit(p.jsd_artists))
  );
}

/** Returns the artifact typed, or null if it is not a usable taste.v1 document. */
export function parseTaste(input: unknown): Taste | null {
  if (!isObj(input)) return null;
  const { meta, axes, artists, clusters, eras, windows, profiles, drift } = input;
  if (!isMeta(meta) || !isAxes(axes)) return null;
  if (!Array.isArray(clusters) || !clusters.every(isCluster)) return null;
  const clusterIds = new Set(clusters.map((c) => (c as { id: number }).id));
  if (!Array.isArray(artists) || !artists.every((a) => isArtist(a, clusterIds))) return null;
  if (!Array.isArray(eras) || eras.length === 0 || !eras.every(isEra)) return null;
  const eraIds = new Set(eras.map((e) => (e as { id: string }).id));
  if (!Array.isArray(windows) || windows.length === 0) return null;
  if (!windows.every((w) => isWindow(w, eraIds))) return null;
  if (!isProfiles(profiles) || !isDrift(drift, windows.length)) return null;
  return input as unknown as Taste;
}
