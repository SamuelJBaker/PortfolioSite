/**
 * Greedy label placement for the taste map. Labels are offered in priority
 * order; each takes the first candidate position around its point that stays
 * inside the plot and does not overlap a label already placed, and is skipped
 * when none does. Text width is estimated from the character count, so the
 * result is the same on the server and in the browser.
 */

export interface LabelCandidate {
  id: string;
  text: string;
  /** Point center and marker radius, in plot pixels. */
  x: number;
  y: number;
  r: number;
}

export interface Box {
  x0: number;
  y0: number;
  x1: number;
  y1: number;
}

export interface PlacedLabel {
  id: string;
  text: string;
  /** Text anchor position (middle, baseline). */
  x: number;
  y: number;
  box: Box;
}

export interface LabelOptions {
  /** Most labels to place. */
  limit: number;
  width: number;
  height: number;
  /** Average glyph advance and line height in pixels (defaults fit 11 px text). */
  charWidth?: number;
  lineHeight?: number;
  /** Gap between marker and label. */
  gap?: number;
}

export function overlaps(a: Box, b: Box): boolean {
  return a.x0 < b.x1 && b.x0 < a.x1 && a.y0 < b.y1 && b.y0 < a.y1;
}

export function estimateTextWidth(text: string, charWidth: number): number {
  return Math.max(1, text.length) * charWidth;
}

export function placeLabels(candidates: LabelCandidate[], options: LabelOptions): PlacedLabel[] {
  const charWidth = options.charWidth ?? 6.1;
  const lineHeight = options.lineHeight ?? 13;
  const gap = options.gap ?? 3;
  const placed: PlacedLabel[] = [];

  for (const item of candidates) {
    if (placed.length >= options.limit) break;
    const w = estimateTextWidth(item.text, charWidth);
    const reach = item.r + gap;
    // Centers of the label box: above, below, right, left of the marker.
    const centers: Array<[number, number]> = [
      [item.x, item.y - reach - lineHeight / 2],
      [item.x, item.y + reach + lineHeight / 2],
      [item.x + reach + w / 2, item.y],
      [item.x - reach - w / 2, item.y],
    ];
    for (const [cx, cy] of centers) {
      const box: Box = { x0: cx - w / 2, y0: cy - lineHeight / 2, x1: cx + w / 2, y1: cy + lineHeight / 2 };
      const inside = box.x0 >= 0 && box.y0 >= 0 && box.x1 <= options.width && box.y1 <= options.height;
      if (!inside || placed.some((other) => overlaps(box, other.box))) continue;
      // Baseline sits about 70 percent down the line box.
      placed.push({ id: item.id, text: item.text, x: cx, y: box.y0 + lineHeight * 0.72, box });
      break;
    }
  }
  return placed;
}
