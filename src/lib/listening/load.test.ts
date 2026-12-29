import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import type { CacheKv } from "@/lib/cache";
import { loadTaste, readTasteFromBucket, TASTE_CACHE_KEY, type TasteBucket } from "./load";
import { TASTE_R2_KEY } from "./types";

const EXAMPLE = readFileSync("analytics/listening/schema/taste.v1.example.json", "utf8");

function memoryKv(): CacheKv & { store: Map<string, string> } {
  const store = new Map<string, string>();
  return {
    store,
    async get(key) {
      return store.get(key) ?? null;
    },
    async put(key, value) {
      store.set(key, value);
    },
  };
}

function bucket(body: string | null): TasteBucket & { reads: string[] } {
  const reads: string[] = [];
  return {
    reads,
    async get(key) {
      reads.push(key);
      return body === null ? null : { text: async () => body };
    },
  };
}

const noWait = () => undefined;

describe("readTasteFromBucket", () => {
  it("reads the published key and returns the parsed artifact", async () => {
    const b = bucket(EXAMPLE);
    const taste = await readTasteFromBucket(b);
    expect(b.reads).toEqual([TASTE_R2_KEY]);
    expect(TASTE_R2_KEY).toBe("listening/taste.v1.json");
    expect(taste.meta.schema_version).toBe(1);
  });

  it("throws when the object is missing, not JSON, or not a taste document", async () => {
    await expect(readTasteFromBucket(bucket(null))).rejects.toThrow();
    await expect(readTasteFromBucket(bucket("<html>"))).rejects.toThrow();
    await expect(readTasteFromBucket(bucket('{"meta":{"schema_version":2}}'))).rejects.toThrow();
  });
});

describe("loadTaste", () => {
  it("returns null and caches nothing when the object is not published", async () => {
    const kv = memoryKv();
    const taste = await loadTaste({ R2_ASSETS: bucket(null), ANALYTICS_KV: kv }, noWait);
    expect(taste).toBeNull();
    expect(kv.store.size).toBe(0);
  });

  it("serves from KV while fresh and does not read R2 again", async () => {
    const kv = memoryKv();
    const b = bucket(EXAMPLE);
    let t = 1_000_000;
    const now = () => t;
    const first = await loadTaste({ R2_ASSETS: b, ANALYTICS_KV: kv }, noWait, now);
    expect(first?.meta.listen_count).toBeGreaterThan(0);
    expect(kv.store.has(TASTE_CACHE_KEY)).toBe(true);
    t += 599_000;
    const second = await loadTaste({ R2_ASSETS: bucket(null), ANALYTICS_KV: kv }, noWait, now);
    expect(second?.meta.config_hash).toBe(first?.meta.config_hash);
    expect(b.reads.length).toBe(1);
  });

  it("serves the stale copy and refreshes in the background after ten minutes", async () => {
    const kv = memoryKv();
    let t = 1_000_000;
    const now = () => t;
    await loadTaste({ R2_ASSETS: bucket(EXAMPLE), ANALYTICS_KV: kv }, noWait, now);
    t += 601_000;
    const pending: Promise<unknown>[] = [];
    const b = bucket(EXAMPLE);
    const stale = await loadTaste({ R2_ASSETS: b, ANALYTICS_KV: kv }, (p) => pending.push(p), now);
    expect(stale).not.toBeNull();
    await Promise.all(pending);
    expect(b.reads.length).toBe(1);
  });

  it("returns null when a cached entry no longer passes the guard", async () => {
    const kv = memoryKv();
    kv.store.set(TASTE_CACHE_KEY, JSON.stringify({ data: { meta: { schema_version: 0 } }, fetchedAt: Date.now() }));
    expect(await loadTaste({ R2_ASSETS: bucket(EXAMPLE), ANALYTICS_KV: kv }, noWait)).toBeNull();
  });
});
