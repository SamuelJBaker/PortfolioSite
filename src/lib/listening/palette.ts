/**
 * Cluster colors and marker shapes for the taste map.
 *
 * Source of truth: analytics/listening/tastemap/preview.py (CLUSTER_COLORS and
 * CLUSTER_MARKERS). The eight hues are a fixed categorical order checked there
 * for color-vision separation on the site background (#0a0a0d); the marker
 * shape is the second encoding, so identity never rests on color alone. Keep
 * the two files in step. Clusters past the eighth fall back to the muted token.
 */

export type MarkerShape =
  | "circle"
  | "square"
  | "triangle-up"
  | "diamond"
  | "triangle-down"
  | "plus"
  | "cross"
  | "hexagon";

/** preview.py CLUSTER_COLORS, same order. */
export const CLUSTER_COLORS = [
  "#3987e5",
  "#d95926",
  "#199e70",
  "#c98500",
  "#d55181",
  "#008300",
  "#9085e9",
  "#e66767",
] as const;

/** preview.py CLUSTER_MARKERS ("o", "s", "^", "D", "v", "P", "X", "h"), same order. */
export const CLUSTER_MARKERS: readonly MarkerShape[] = [
  "circle",
  "square",
  "triangle-up",
  "diamond",
  "triangle-down",
  "plus",
  "cross",
  "hexagon",
];

/** The muted token; used for clusters beyond the palette. */
export const FALLBACK_COLOR = "#a3a3a3";

export function clusterStyle(cluster: number): { color: string; shape: MarkerShape } {
  if (Number.isInteger(cluster) && cluster >= 0 && cluster < CLUSTER_COLORS.length) {
    return { color: CLUSTER_COLORS[cluster], shape: CLUSTER_MARKERS[cluster] };
  }
  return { color: FALLBACK_COLOR, shape: "circle" };
}

const f = (n: number) => n.toFixed(2);

function polygon(cx: number, cy: number, points: Array<[number, number]>): string {
  return points.map(([x, y], i) => `${i ? "L" : "M"}${f(cx + x)} ${f(cy + y)}`).join("") + "Z";
}

/**
 * SVG path for a marker centered on (cx, cy). r is the radius of a circle of
 * the same visual weight; the other shapes are scaled to about the same area.
 */
export function markerPath(shape: MarkerShape, cx: number, cy: number, r: number): string {
  switch (shape) {
    case "circle":
      return `M${f(cx - r)} ${f(cy)}a${f(r)} ${f(r)} 0 1 0 ${f(2 * r)} 0a${f(r)} ${f(r)} 0 1 0 ${f(-2 * r)} 0Z`;
    case "square": {
      const h = r * 0.89;
      return polygon(cx, cy, [[-h, -h], [h, -h], [h, h], [-h, h]]);
    }
    case "triangle-up": {
      const h = r * 1.25;
      return polygon(cx, cy, [[0, -h], [h * 0.92, h * 0.72], [-h * 0.92, h * 0.72]]);
    }
    case "triangle-down": {
      const h = r * 1.25;
      return polygon(cx, cy, [[0, h], [h * 0.92, -h * 0.72], [-h * 0.92, -h * 0.72]]);
    }
    case "diamond": {
      const h = r * 1.25;
      return polygon(cx, cy, [[0, -h], [h, 0], [0, h], [-h, 0]]);
    }
    case "plus": {
      const a = r * 1.15;
      const b = r * 0.42;
      return polygon(cx, cy, [
        [-b, -a], [b, -a], [b, -b], [a, -b], [a, b], [b, b],
        [b, a], [-b, a], [-b, b], [-a, b], [-a, -b], [-b, -b],
      ]);
    }
    case "cross": {
      // The plus rotated by 45 degrees.
      const a = r * 1.15;
      const b = r * 0.42;
      const k = Math.SQRT1_2;
      const pts: Array<[number, number]> = [
        [-b, -a], [b, -a], [b, -b], [a, -b], [a, b], [b, b],
        [b, a], [-b, a], [-b, b], [-a, b], [-a, -b], [-b, -b],
      ];
      return polygon(cx, cy, pts.map(([x, y]) => [(x - y) * k, (x + y) * k]));
    }
    case "hexagon": {
      const h = r * 1.08;
      return polygon(
        cx,
        cy,
        [0, 1, 2, 3, 4, 5].map((i) => {
          const angle = (Math.PI / 3) * i + Math.PI / 6;
          return [h * Math.cos(angle), h * Math.sin(angle)];
        })
      );
    }
  }
}
