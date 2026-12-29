import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { parseTaste } from "./parse";
import { AXIS_KEYS } from "./types";

// The synthetic example the pipeline validates against its JSON Schema.
const EXAMPLE_PATH = "analytics/listening/schema/taste.v1.example.json";
// The edits below reach deep into untyped JSON on purpose.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Doc = Record<string, any>;
const example = (): Doc => JSON.parse(readFileSync(EXAMPLE_PATH, "utf8"));

/** Applies one edit to a fresh copy of the example and parses it. */
function broken(edit: (doc: Doc) => void) {
  const doc = example();
  edit(doc);
  return parseTaste(doc);
}

describe("parseTaste", () => {
  it("accepts the schema example and returns it typed", () => {
    const taste = parseTaste(example());
    expect(taste).not.toBeNull();
    expect(taste!.meta.schema_version).toBe(1);
    expect(taste!.axes.map((a) => a.key)).toEqual([...AXIS_KEYS]);
    expect(taste!.windows.length).toBeGreaterThan(0);
    expect(taste!.profiles.window_median.n_windows).toBe(taste!.windows.length);
    expect(typeof taste!.windows[0].partial).toBe("boolean");
  });

  it("accepts null axis values (burn-in)", () => {
    expect(broken((d) => (d.windows[0].values.discovery = null))).not.toBeNull();
    expect(broken((d) => (d.profiles.recent.values.replay = null))).not.toBeNull();
  });

  it("accepts an era without artist_plays (dropped when the file is over size)", () => {
    expect(broken((d) => delete d.eras[0].artist_plays)).not.toBeNull();
  });

  it("rejects non-objects", () => {
    for (const input of [null, undefined, "taste", 3, [], [example()]]) {
      expect(parseTaste(input)).toBeNull();
    }
  });

  it("rejects another schema version", () => {
    expect(broken((d) => (d.meta.schema_version = 2))).toBeNull();
    expect(broken((d) => delete d.meta.schema_version)).toBeNull();
    expect(broken((d) => (d.meta.schema_version = "1"))).toBeNull();
  });

  it("rejects missing top-level sections", () => {
    for (const key of ["meta", "axes", "artists", "clusters", "eras", "windows", "profiles", "drift"]) {
      expect(broken((d) => delete d[key]), key).toBeNull();
    }
  });

  it("rejects axes that are missing, reordered, or without a usable range", () => {
    expect(broken((d) => d.axes.pop())).toBeNull();
    expect(broken((d) => d.axes.reverse())).toBeNull();
    expect(broken((d) => delete d.axes[0].display_min)).toBeNull();
    expect(broken((d) => (d.axes[0].display_max = d.axes[0].display_min))).toBeNull();
    expect(broken((d) => (d.axes[2].display_max = 1.2))).toBeNull();
  });

  it("rejects artists the map cannot draw", () => {
    expect(broken((d) => (d.artists[0].x = "0.1"))).toBeNull();
    expect(broken((d) => (d.artists[0].y = 1.5))).toBeNull();
    expect(broken((d) => (d.artists[0].cluster = 99))).toBeNull();
    expect(broken((d) => (d.artists[0].cluster = -1))).toBeNull();
    expect(broken((d) => delete d.artists[0].core)).toBeNull();
    expect(broken((d) => (d.artists[0].top_tags = [1, 2]))).toBeNull();
    expect(broken((d) => (d.artists = {}))).toBeNull();
  });

  it("rejects windows with bad values, ids, or era links", () => {
    expect(broken((d) => (d.windows[0].values.breadth = 1.5))).toBeNull();
    expect(broken((d) => delete d.windows[0].values.night_share)).toBeNull();
    expect(broken((d) => (d.windows[0].values.replay = "n/a"))).toBeNull();
    expect(broken((d) => (d.windows[0].id = "January"))).toBeNull();
    expect(broken((d) => (d.windows[0].era_id = "era-99"))).toBeNull();
    expect(broken((d) => delete d.windows[0].partial)).toBeNull();
    expect(broken((d) => (d.windows[0].artist_plays = { a: 0.5 }))).toBeNull();
    expect(broken((d) => (d.windows = []))).toBeNull();
  });

  it("rejects profiles without the typical month and drift out of step with windows", () => {
    expect(broken((d) => delete d.profiles.window_median)).toBeNull();
    expect(broken((d) => (d.profiles.window_median.values.breadth = -0.1))).toBeNull();
    expect(broken((d) => d.drift.windows.pop())).toBeNull();
    expect(broken((d) => (d.drift.windows[1].jsd_artists = "high"))).toBeNull();
    expect(broken((d) => delete d.drift.windows[1].jsd_tags)).toBeNull();
  });
});
