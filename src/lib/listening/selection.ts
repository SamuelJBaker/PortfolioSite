/**
 * Month selection for the listening page: a window id ("YYYY-MM") or "all".
 * Mirrored in the URL as ?m=YYYY-MM (or ?m=all).
 */

export type Selection = string;
export const ALL: Selection = "all";
export const SELECTION_PARAM = "m";

/** The latest window: the default selection. */
export function defaultSelection(windowIds: readonly string[]): Selection {
  return windowIds.length > 0 ? windowIds[windowIds.length - 1] : ALL;
}

/** A selection from a raw ?m= value; anything unknown falls back to the default. */
export function parseSelection(
  raw: string | string[] | null | undefined,
  windowIds: readonly string[]
): Selection {
  const value = Array.isArray(raw) ? raw[0] : raw;
  if (typeof value !== "string") return defaultSelection(windowIds);
  const trimmed = value.trim().toLowerCase();
  if (trimmed === ALL) return ALL;
  return windowIds.includes(trimmed) ? trimmed : defaultSelection(windowIds);
}

/** Reads the selection from a location.search style string. */
export function selectionFromSearch(search: string, windowIds: readonly string[]): Selection {
  return parseSelection(new URLSearchParams(search).get(SELECTION_PARAM), windowIds);
}

/** The search string for a selection, keeping any other parameters. */
export function searchForSelection(search: string, selection: Selection): string {
  const params = new URLSearchParams(search);
  params.set(SELECTION_PARAM, selection);
  return `?${params.toString()}`;
}

/** Index of the selection among the windows, or -1 for "all" or unknown. */
export function selectionIndex(selection: Selection, windowIds: readonly string[]): number {
  return selection === ALL ? -1 : windowIds.indexOf(selection);
}

/** The window `delta` steps away, clamped to the ends. From "all", steps start at the latest. */
export function stepSelection(
  selection: Selection,
  delta: number,
  windowIds: readonly string[]
): Selection {
  if (windowIds.length === 0) return ALL;
  const index = selectionIndex(selection, windowIds);
  const from = index < 0 ? windowIds.length - 1 : index;
  const next = Math.min(windowIds.length - 1, Math.max(0, from + delta));
  return windowIds[next];
}
