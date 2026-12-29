import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { count, dayLabel, monthLabel, monthShort } from "./format";
import { parseTaste } from "./parse";
import { isListeningSummary, shapeSummary } from "./summary";
import { AXIS_KEYS } from "./types";

const taste = parseTaste(JSON.parse(readFileSync("analytics/listening/schema/taste.v1.example.json", "utf8")))!;

describe("shapeSummary", () => {
  it("returns ok false when nothing is published", () => {
    expect(shapeSummary(null)).toEqual({ ok: false });
    expect(isListeningSummary(shapeSummary(null))).toBe(false);
  });

  it("carries the latest window, the axis ranges, the typical month, and the counts", () => {
    const summary = shapeSummary(taste);
    if (!summary.ok) throw new Error("expected a summary");
    const latest = taste.windows[taste.windows.length - 1];
    expect(summary.window).toEqual({
      id: latest.id,
      partial: latest.partial,
      n_listens: latest.n_listens,
      values: latest.values,
    });
    expect(summary.axes.map((a) => a.key)).toEqual([...AXIS_KEYS]);
    expect(Object.keys(summary.axes[0]).sort()).toEqual(["display_max", "display_min", "key", "label"]);
    expect(summary.median).toEqual(taste.profiles.window_median.values);
    expect(summary.listens).toBe(taste.meta.listen_count);
    expect(summary.artists).toBe(taste.meta.coverage.artists);
    expect(summary.last_listen).toBe(taste.meta.last_listen);
    expect(isListeningSummary(summary)).toBe(true);
  });

  it("stays small: no artists, clusters, or per-artist plays", () => {
    const text = JSON.stringify(shapeSummary(taste));
    expect(text.length).toBeLessThan(2000);
    expect(text).not.toContain("artist_plays");
    expect(text).not.toContain("description");
  });

  it("guards the client against other shapes", () => {
    for (const bad of [null, {}, { ok: true }, { ok: false }, { ok: true, window: {}, axes: [], median: {} }, "ok"]) {
      expect(isListeningSummary(bad)).toBe(false);
    }
  });
});

describe("format", () => {
  it("names months", () => {
    expect(monthLabel("2026-03")).toBe("March 2026");
    expect(monthShort("2026-12")).toBe("Dec");
    expect(monthLabel("all")).toBe("all");
    expect(monthLabel("2026-13")).toBe("2026-13");
  });

  it("formats the last listen in the artifact's timezone", () => {
    // 2026-12-30 03:30 UTC is still December 29 in New York.
    const utc = Date.UTC(2026, 11, 30, 3, 30) / 1000;
    expect(dayLabel(utc, "America/New_York")).toBe("December 29, 2026");
    expect(dayLabel(utc, "UTC")).toBe("December 30, 2026");
    expect(dayLabel(utc, "Not/AZone")).toBe("2026-12-30");
  });

  it("groups thousands", () => {
    expect(count(13251)).toBe("13,251");
  });
});
