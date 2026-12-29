import { describe, expect, it } from "vitest";
import { axisAngle, displayPosition, formatAxisValue, polarPoint, ringRadius, sizeScale } from "./scale";

const axis = { display_min: 0.2, display_max: 0.6 };

describe("displayPosition", () => {
  it("maps display_min to 0 and display_max to 1", () => {
    expect(displayPosition(0.2, axis)).toEqual({ t: 0, clamped: null });
    expect(displayPosition(0.6, axis)).toEqual({ t: 1, clamped: null });
    expect(displayPosition(0.4, axis)?.t).toBeCloseTo(0.5, 10);
    expect(displayPosition(0.3, axis)?.t).toBeCloseTo(0.25, 10);
  });

  it("clamps values outside the range and says which side", () => {
    expect(displayPosition(0.1, axis)).toEqual({ t: 0, clamped: "low" });
    expect(displayPosition(0.95, axis)).toEqual({ t: 1, clamped: "high" });
    expect(displayPosition(0, axis)).toEqual({ t: 0, clamped: "low" });
  });

  it("does not flag float noise at the edges as clamped", () => {
    // 0.7 to 0.86: (0.86 - 0.7) / (0.86 - 0.7) is 1.0000000000000002 in floating point.
    expect(displayPosition(0.86, { display_min: 0.7, display_max: 0.86 })).toEqual({ t: 1, clamped: null });
    expect(displayPosition(0.7, { display_min: 0.7, display_max: 0.86 })).toEqual({ t: 0, clamped: null });
  });

  it("keeps null as null and survives a degenerate range", () => {
    expect(displayPosition(null, axis)).toBeNull();
    expect(displayPosition(Number.NaN, axis)).toBeNull();
    expect(displayPosition(0.5, { display_min: 0.5, display_max: 0.5 })).toEqual({ t: 0.5, clamped: null });
  });
});

describe("ring geometry", () => {
  it("puts t = 0 on the inner ring and t = 1 on the rim", () => {
    expect(ringRadius(0, 10, 110)).toBe(10);
    expect(ringRadius(1, 10, 110)).toBe(110);
    expect(ringRadius(0.5, 10, 110)).toBe(60);
    expect(ringRadius(-3, 10, 110)).toBe(10);
    expect(ringRadius(7, 10, 110)).toBe(110);
  });

  it("starts at 12 o'clock and runs clockwise", () => {
    expect(axisAngle(0, 8)).toBeCloseTo(-Math.PI / 2);
    const top = polarPoint(0, 8, 100, 200, 200);
    expect(top.x).toBeCloseTo(200);
    expect(top.y).toBeCloseTo(100);
    const right = polarPoint(2, 8, 100, 200, 200);
    expect(right.x).toBeCloseTo(300);
    expect(right.y).toBeCloseTo(200);
    const bottom = polarPoint(4, 8, 100, 200, 200);
    expect(bottom.y).toBeCloseTo(300);
  });
});

describe("sizeScale", () => {
  it("is a square-root scale: area proportional to plays", () => {
    expect(sizeScale(100, 100, 2, 22)).toBe(22);
    expect(sizeScale(25, 100, 2, 22)).toBe(12); // sqrt(0.25) = 0.5 of the way
    expect(sizeScale(1, 100, 2, 22)).toBe(4);
    const half = sizeScale(50, 100, 0, 10);
    expect(half * half).toBeCloseTo(50, 6);
  });

  it("gives the minimum size for zero or missing plays", () => {
    expect(sizeScale(0, 100, 2, 22)).toBe(2);
    expect(sizeScale(-5, 100, 2, 22)).toBe(2);
    expect(sizeScale(10, 0, 2, 22)).toBe(2);
    expect(sizeScale(Number.NaN, 100, 2, 22)).toBe(2);
  });

  it("never exceeds the maximum", () => {
    expect(sizeScale(500, 100, 2, 22)).toBe(22);
  });
});

describe("formatAxisValue", () => {
  it("shows two decimals, or n/a for null", () => {
    expect(formatAxisValue(0.8063)).toBe("0.81");
    expect(formatAxisValue(0)).toBe("0.00");
    expect(formatAxisValue(null)).toBe("n/a");
  });
});
