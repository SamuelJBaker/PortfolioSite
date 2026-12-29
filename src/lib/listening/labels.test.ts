import { describe, expect, it } from "vitest";
import { estimateTextWidth, overlaps, placeLabels, type LabelCandidate } from "./labels";

const opts = { limit: 12, width: 400, height: 300, charWidth: 6, lineHeight: 12, gap: 2 };
const at = (id: string, x: number, y: number, r = 4, text = id): LabelCandidate => ({ id, text, x, y, r });

describe("overlaps", () => {
  it("is true only for boxes that share area", () => {
    const a = { x0: 0, y0: 0, x1: 10, y1: 10 };
    expect(overlaps(a, { x0: 5, y0: 5, x1: 15, y1: 15 })).toBe(true);
    expect(overlaps(a, { x0: 10, y0: 0, x1: 20, y1: 10 })).toBe(false); // touching edges
    expect(overlaps(a, { x0: 0, y0: 11, x1: 10, y1: 20 })).toBe(false);
  });
});

describe("placeLabels", () => {
  it("puts a label above its marker, centered", () => {
    const [label] = placeLabels([at("abcd", 200, 150)], opts);
    expect(estimateTextWidth("abcd", 6)).toBe(24);
    expect(label.box).toEqual({ x0: 188, y0: 132, x1: 212, y1: 144 });
    expect(label.x).toBe(200);
    expect(label.y).toBeGreaterThan(132);
    expect(label.y).toBeLessThan(144);
  });

  it("uses the first free position: above, then below", () => {
    const placed = placeLabels([at("aaaa", 200, 150), at("bbbb", 200, 138)], opts);
    expect(placed.map((p) => p.id)).toEqual(["aaaa", "bbbb"]);
    // "bbbb" still fits above its own marker: y 120..132 only touches aaaa's 132..144.
    expect(placed[1].box.y1).toBe(132);

    // Same point twice: the second takes the slot below.
    const twice = placeLabels([at("aaaa", 200, 150), at("bbbb", 200, 150)], opts);
    expect(twice[1].box).toEqual({ x0: 188, y0: 156, x1: 212, y1: 168 });
  });

  it("skips a label when every position overlaps one already placed", () => {
    const crowd = [
      at("first", 200, 150, 4, "wwwwwwwwwwwwwwwwwwww"), // wide label above
      at("below", 200, 150, 4, "wwwwwwwwwwwwwwwwwwww"), // takes below
      at("right", 200, 150, 4, "wwwwwwwwwwwwwwwwwwww"), // takes right
      at("left", 200, 150, 4, "wwwwwwwwwwwwwwwwwwww"), // takes left
      at("none", 200, 150, 4, "wwwwwwwwwwwwwwwwwwww"), // nothing left
    ];
    const placed = placeLabels(crowd, opts);
    expect(placed.map((p) => p.id)).toEqual(["first", "below", "right", "left"]);
    for (let i = 0; i < placed.length; i++) {
      for (let j = i + 1; j < placed.length; j++) {
        expect(overlaps(placed[i].box, placed[j].box)).toBe(false);
      }
    }
  });

  it("keeps labels inside the plot", () => {
    // Near the top edge there is no room above: the label goes below.
    const [top] = placeLabels([at("edge", 200, 5)], opts);
    expect(top.box.y0).toBeGreaterThanOrEqual(0);
    expect(top.box.y0).toBe(11);
    // In a corner too small for any position the label is dropped.
    expect(placeLabels([at("a very long label indeed", 5, 5)], { ...opts, width: 60, height: 30 })).toEqual([]);
  });

  it("stops at the limit and respects candidate order", () => {
    const row = [0, 1, 2, 3, 4].map((i) => at(`p${i}`, 40 + i * 70, 150));
    const placed = placeLabels(row, { ...opts, limit: 3 });
    expect(placed.map((p) => p.id)).toEqual(["p0", "p1", "p2"]);
    expect(placeLabels(row, { ...opts, limit: 0 })).toEqual([]);
  });

  it("is deterministic", () => {
    const pts = [at("a", 100, 100), at("b", 104, 100), at("c", 100, 104), at("d", 300, 200)];
    expect(placeLabels(pts, opts)).toEqual(placeLabels(pts, opts));
  });
});
