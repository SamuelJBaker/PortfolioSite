import type { TasteAxis } from "./types";

/**
 * Pure geometry for the listening charts: the polar display scale, vertex
 * positions, and the map's marker size scale.
 */

export interface DisplayPosition {
  /** 0 at display_min, 1 at display_max, clamped to [0, 1]. */
  t: number;
  /** Set when the raw value lies outside the display range. */
  clamped: "low" | "high" | null;
}

type Range = Pick<TasteAxis, "display_min" | "display_max">;

/** Where a raw axis value sits on its display scale. null stays null (no data). */
export function displayPosition(value: number | null, axis: Range): DisplayPosition | null {
  if (value === null || !Number.isFinite(value)) return null;
  const span = axis.display_max - axis.display_min;
  if (!(span > 0)) return { t: 0.5, clamped: null };
  const t = (value - axis.display_min) / span;
  // A hair of tolerance: the range is rounded to 2 decimals, values to 4.
  if (t < -1e-9) return { t: 0, clamped: "low" };
  if (t > 1 + 1e-9) return { t: 1, clamped: "high" };
  return { t: Math.min(1, Math.max(0, t)), clamped: null };
}

/** Radius for a display position: the inner ring at t = 0, the rim at t = 1. */
export function ringRadius(t: number, inner: number, outer: number): number {
  return inner + (outer - inner) * Math.min(1, Math.max(0, t));
}

/** Angle of axis `index` of `count`, clockwise from 12 o'clock, in radians. */
export function axisAngle(index: number, count: number): number {
  return -Math.PI / 2 + (2 * Math.PI * index) / count;
}

export function polarPoint(
  index: number,
  count: number,
  radius: number,
  cx: number,
  cy: number
): { x: number; y: number } {
  const angle = axisAngle(index, count);
  return { x: cx + radius * Math.cos(angle), y: cy + radius * Math.sin(angle) };
}

/**
 * Marker radius on a square-root scale, so marker AREA is proportional to
 * plays. Zero (or missing) plays give exactly rMin.
 */
export function sizeScale(plays: number, maxPlays: number, rMin: number, rMax: number): number {
  if (!(plays > 0) || !(maxPlays > 0)) return rMin;
  return rMin + (rMax - rMin) * Math.sqrt(Math.min(plays, maxPlays) / maxPlays);
}

/** Four decimals in the data, two on screen. */
export function formatAxisValue(value: number | null): string {
  return value === null ? "n/a" : value.toFixed(2);
}
