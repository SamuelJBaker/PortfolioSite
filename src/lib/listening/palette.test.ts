import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { CLUSTER_COLORS, CLUSTER_MARKERS, FALLBACK_COLOR, clusterStyle, markerPath } from "./palette";

describe("cluster palette", () => {
  it("matches the colors in the pipeline's preview module", () => {
    const source = readFileSync("analytics/listening/tastemap/preview.py", "utf8");
    const block = source.slice(source.indexOf("CLUSTER_COLORS = ["), source.indexOf("CLUSTER_MARKERS"));
    expect(block.match(/#[0-9a-f]{6}/g)).toEqual([...CLUSTER_COLORS]);
    const markers = source.slice(source.indexOf("CLUSTER_MARKERS = ["), source.indexOf("PREVIEW_NAMES"));
    expect(markers.match(/"(.)"/g)?.map((m) => m[1])).toEqual(["o", "s", "^", "D", "v", "P", "X", "h"]);
    expect(CLUSTER_MARKERS).toHaveLength(8);
  });

  it("gives each of the first eight clusters its own color and shape", () => {
    const styles = [0, 1, 2, 3, 4, 5, 6, 7].map(clusterStyle);
    expect(new Set(styles.map((s) => s.color)).size).toBe(8);
    expect(new Set(styles.map((s) => s.shape)).size).toBe(8);
  });

  it("falls back to the muted circle past the palette", () => {
    for (const id of [8, 99, -1, 1.5]) {
      expect(clusterStyle(id)).toEqual({ color: FALLBACK_COLOR, shape: "circle" });
    }
  });

  it("draws a closed path around the center for every shape", () => {
    for (const shape of CLUSTER_MARKERS) {
      const d = markerPath(shape, 100, 50, 6);
      expect(d.startsWith("M")).toBe(true);
      expect(d.endsWith("Z")).toBe(true);
      const numbers = d.match(/-?\d+\.\d+/g)!.map(Number);
      expect(numbers.every(Number.isFinite)).toBe(true);
    }
    // The plus reaches 1.15 r from the center on each axis.
    expect(markerPath("plus", 0, 0, 10)).toContain("11.50");
  });
});
