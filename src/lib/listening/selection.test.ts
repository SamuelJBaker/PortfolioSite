import { describe, expect, it } from "vitest";
import {
  ALL,
  defaultSelection,
  parseSelection,
  searchForSelection,
  selectionFromSearch,
  selectionIndex,
  stepSelection,
} from "./selection";

const ids = ["2026-01", "2026-02", "2026-03"];

describe("selection", () => {
  it("defaults to the latest window", () => {
    expect(defaultSelection(ids)).toBe("2026-03");
    expect(defaultSelection([])).toBe(ALL);
  });

  it("parses a window id or all, and falls back on anything else", () => {
    expect(parseSelection("2026-02", ids)).toBe("2026-02");
    expect(parseSelection("all", ids)).toBe("all");
    expect(parseSelection(" ALL ", ids)).toBe("all");
    for (const bad of ["2025-12", "2026-2", "march", "", null, undefined, "<script>"]) {
      expect(parseSelection(bad, ids)).toBe("2026-03");
    }
    // Next.js hands repeated parameters over as an array: the first wins.
    expect(parseSelection(["2026-01", "2026-02"], ids)).toBe("2026-01");
    expect(parseSelection([], ids)).toBe("2026-03");
  });

  it("reads ?m= from a search string", () => {
    expect(selectionFromSearch("?m=2026-01", ids)).toBe("2026-01");
    expect(selectionFromSearch("?x=1&m=all", ids)).toBe("all");
    expect(selectionFromSearch("", ids)).toBe("2026-03");
    expect(selectionFromSearch("?m=nope", ids)).toBe("2026-03");
  });

  it("writes ?m= and keeps other parameters", () => {
    expect(searchForSelection("", "2026-02")).toBe("?m=2026-02");
    expect(searchForSelection("?m=2026-01", "all")).toBe("?m=all");
    expect(searchForSelection("?ref=home&m=2026-01", "2026-03")).toBe("?ref=home&m=2026-03");
  });

  it("round-trips through the URL", () => {
    for (const selection of [...ids, ALL]) {
      expect(selectionFromSearch(searchForSelection("?a=b", selection), ids)).toBe(selection);
    }
  });

  it("finds the index and steps within bounds", () => {
    expect(selectionIndex("2026-02", ids)).toBe(1);
    expect(selectionIndex(ALL, ids)).toBe(-1);
    expect(stepSelection("2026-01", 1, ids)).toBe("2026-02");
    expect(stepSelection("2026-03", 1, ids)).toBe("2026-03");
    expect(stepSelection("2026-01", -1, ids)).toBe("2026-01");
    expect(stepSelection(ALL, -1, ids)).toBe("2026-02");
    expect(stepSelection(ALL, 1, ids)).toBe("2026-03");
    expect(stepSelection("2026-01", 1, [])).toBe(ALL);
  });
});
