import { getCloudflareContext } from "@opennextjs/cloudflare";
import { cached, type CacheKv } from "@/lib/cache";
import { parseTaste } from "./parse";
import { TASTE_R2_KEY, type Taste } from "./types";

/**
 * Loads the listening artifact (taste.v1.json) published to R2.
 *
 * Same get-or-refresh pattern as the chess card: the parsed artifact is kept
 * in KV, served as it is for TASTE_FRESH_SEC, then served stale while a
 * background read of R2 replaces it. A newly published file therefore shows
 * up within about ten minutes. A missing or malformed object is never cached.
 */

export const TASTE_CACHE_KEY = "listening:taste:v1";
export const TASTE_FRESH_SEC = 600;
export const TASTE_STALE_SEC = 86400;

/** The subset of R2Bucket this module needs; tests pass a stub. */
export interface TasteBucket {
  get(key: string): Promise<{ text(): Promise<string> } | null>;
}

export interface ListeningEnv {
  R2_ASSETS: TasteBucket;
  ANALYTICS_KV: CacheKv;
}

/** Reads and validates the object. Throws when it is missing or not a taste.v1 document. */
export async function readTasteFromBucket(bucket: TasteBucket): Promise<Taste> {
  const object = await bucket.get(TASTE_R2_KEY);
  if (!object) throw new Error(`${TASTE_R2_KEY} is not in the bucket`);
  const taste = parseTaste(JSON.parse(await object.text()));
  if (!taste) throw new Error(`${TASTE_R2_KEY} is not a valid taste.v1 document`);
  return taste;
}

export async function loadTaste(
  env: ListeningEnv,
  waitUntil: (p: Promise<unknown>) => void,
  now?: () => number
): Promise<Taste | null> {
  const result = await cached<Taste | null>({
    kv: env.ANALYTICS_KV,
    key: TASTE_CACHE_KEY,
    freshSec: TASTE_FRESH_SEC,
    staleSec: TASTE_STALE_SEC,
    load: () => readTasteFromBucket(env.R2_ASSETS),
    waitUntil,
    fallback: null,
    now,
  });
  // A cached entry written by an older build may not match today's guard.
  return result.data ? parseTaste(result.data) : null;
}

/** The artifact, or null when it is not published or cannot be read. Never throws. */
export async function getTaste(): Promise<Taste | null> {
  try {
    const { env, ctx } = await getCloudflareContext({ async: true });
    return await loadTaste(env as unknown as ListeningEnv, (p) => ctx.waitUntil(p));
  } catch (err) {
    console.error("[listening] getTaste failed:", err);
    return null;
  }
}
