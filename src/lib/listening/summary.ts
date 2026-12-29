import type { AxisKey, AxisValues, Taste } from "./types";

/** Payload of /api/listening/summary: just enough for the Now teaser. */
export interface ListeningSummary {
  ok: true;
  window: { id: string; partial: boolean; n_listens: number; values: AxisValues };
  axes: Array<{ key: AxisKey; label: string; display_min: number; display_max: number }>;
  /** The typical month (per-axis median over the monthly windows). */
  median: AxisValues;
  listens: number;
  artists: number;
  /** UTC seconds. */
  last_listen: number;
  timezone: string;
}

export interface ListeningSummaryMissing {
  ok: false;
}

export type ListeningSummaryResponse = ListeningSummary | ListeningSummaryMissing;

export function shapeSummary(taste: Taste | null): ListeningSummaryResponse {
  const latest = taste?.windows[taste.windows.length - 1];
  if (!taste || !latest) return { ok: false };
  return {
    ok: true,
    window: {
      id: latest.id,
      partial: latest.partial,
      n_listens: latest.n_listens,
      values: latest.values,
    },
    axes: taste.axes.map(({ key, label, display_min, display_max }) => ({
      key,
      label,
      display_min,
      display_max,
    })),
    median: taste.profiles.window_median.values,
    listens: taste.meta.listen_count,
    artists: taste.meta.coverage.artists,
    last_listen: taste.meta.last_listen,
    timezone: taste.meta.timezone,
  };
}

/** Client-side guard for the summary response. */
export function isListeningSummary(input: unknown): input is ListeningSummary {
  if (typeof input !== "object" || input === null) return false;
  const v = input as Partial<ListeningSummary>;
  return (
    v.ok === true &&
    typeof v.window === "object" &&
    v.window !== null &&
    typeof v.window.id === "string" &&
    typeof v.window.values === "object" &&
    v.window.values !== null &&
    Array.isArray(v.axes) &&
    v.axes.length > 0 &&
    v.axes.every(
      (a) => typeof a?.key === "string" && typeof a.display_min === "number" && typeof a.display_max === "number"
    ) &&
    typeof v.median === "object" &&
    v.median !== null
  );
}
