"use client";

import * as React from "react";
import { count, monthLabel } from "../../lib/listening/format";
import { placeLabels, type LabelCandidate } from "../../lib/listening/labels";
import { clusterStyle, markerPath } from "../../lib/listening/palette";
import { sizeScale } from "../../lib/listening/scale";
import type { TasteArtist, TasteCluster, TasteWindow } from "../../lib/listening/types";

const MIN_SCALE = 1;
const MAX_SCALE = 6;
const ZOOM_STEP = 1.6;
const PAD = 26;
const R_MIN = 2.4;
/** Pointer travel (px) below which a press counts as a tap, not a drag. */
const TAP_SLOP = 6;
const TABLE_ROWS = 50;
const INK = "#0a0a0d";

interface View {
  k: number;
  /** Center of the view in unit plot coordinates (0..1). */
  cx: number;
  cy: number;
}

const HOME: View = { k: 1, cx: 0.5, cy: 0.5 };

function clampView(view: View): View {
  const k = Math.min(MAX_SCALE, Math.max(MIN_SCALE, view.k));
  const half = 0.5 / k;
  const clamp = (v: number) => Math.min(1 - half, Math.max(half, v));
  return { k, cx: clamp(view.cx), cy: clamp(view.cy) };
}

interface Dot {
  artist: TasteArtist;
  x: number;
  y: number;
  r: number;
  /** Plays under the current selection (the month's, or total). */
  plays: number;
  dimmed: boolean;
  quiet: boolean;
}

function ZoomButton({
  label,
  onClick,
  disabled,
  children,
}: {
  label: string;
  onClick: () => void;
  disabled?: boolean;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      onClick={onClick}
      disabled={disabled}
      className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-line bg-ink/70 text-sm text-neutral-200 transition hover:bg-panel disabled:opacity-40"
    >
      {children}
    </button>
  );
}

/**
 * The 2D artist map. Position comes from the artifact (t-SNE), color and
 * marker shape from the cluster, marker area from plays: the selected month's
 * plays when `window` is set, total plays otherwise.
 *
 * Interaction: hover (mouse) or tap (touch) the nearest point for a tooltip;
 * plus, minus and reset buttons zoom; dragging pans once zoomed in. The wheel
 * is left alone so the page keeps scrolling. The points are not tabbable; the
 * "View as table" list below carries the same data for keyboard and screen
 * reader users.
 */
export function TasteMap({
  artists,
  clusters,
  window: month,
  isolate,
}: {
  artists: TasteArtist[];
  clusters: TasteCluster[];
  window: TasteWindow | null;
  /** Cluster id to isolate, or null. */
  isolate: number | null;
}) {
  const frameRef = React.useRef<HTMLDivElement>(null);
  const [size, setSize] = React.useState(640);
  const [view, setView] = React.useState<View>(HOME);
  const [activeId, setActiveId] = React.useState<string | null>(null);
  const [pinned, setPinned] = React.useState(false);
  const drag = React.useRef<{ x: number; y: number; view: View; moved: boolean } | null>(null);

  React.useEffect(() => {
    const el = frameRef.current;
    if (!el) return;
    const measure = () => setSize(Math.max(240, Math.round(el.getBoundingClientRect().width)));
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  const clusterById = React.useMemo(() => new Map(clusters.map((c) => [c.id, c])), [clusters]);
  const compact = size < 480;
  const rMax = Math.min(20, Math.max(11, size * 0.032));

  // The layout rarely fills a square: fit the frame to the data's bounding box
  // (between 1:1 and 16:9) so the map is not mostly empty space.
  const bounds = React.useMemo(() => {
    const xs = artists.map((a) => a.x);
    const ys = artists.map((a) => a.y);
    const x0 = Math.min(...xs, 0);
    const x1 = Math.max(...xs, 0);
    const y0 = Math.min(...ys, 0);
    const y1 = Math.max(...ys, 0);
    const dx = Math.max(x1 - x0, 1e-6);
    const dy = Math.max(y1 - y0, 1e-6);
    return { x0, y1, dx, dy, aspect: Math.min(16 / 9, Math.max(1, dx / dy)) };
  }, [artists]);
  const height = Math.round(size / bounds.aspect);

  const dots = React.useMemo<Dot[]>(() => {
    const playsOf = (a: TasteArtist) => (month ? (month.artist_plays[a.id] ?? 0) : a.plays);
    const maxPlays = artists.reduce((m, a) => Math.max(m, playsOf(a)), 0);
    // One scale for both axes (the aspect ratio of the layout is preserved),
    // centered in the frame; y is flipped so the map matches the preview image.
    const scale = Math.min((size - 2 * PAD) / bounds.dx, (height - 2 * PAD) / bounds.dy);
    const spanX = bounds.dx * scale;
    const spanY = bounds.dy * scale;
    return artists.map((artist) => {
      const ux = (artist.x - bounds.x0) / bounds.dx;
      const uy = (bounds.y1 - artist.y) / bounds.dy;
      const plays = playsOf(artist);
      return {
        artist,
        x: size / 2 + (ux - view.cx) * spanX * view.k,
        y: height / 2 + (uy - view.cy) * spanY * view.k,
        r: sizeScale(plays, maxPlays, R_MIN, rMax),
        plays,
        dimmed: isolate !== null && artist.cluster !== isolate,
        quiet: month !== null && plays === 0,
      };
    });
  }, [artists, month, size, height, bounds, view, isolate, rMax]);

  // Large markers first so small ones stay on top and reachable.
  const drawOrder = React.useMemo(() => [...dots].sort((a, b) => b.r - a.r), [dots]);

  const labels = React.useMemo(() => {
    const visible = dots.filter(
      (d) => !d.dimmed && !d.quiet && d.x >= 0 && d.x <= size && d.y >= 0 && d.y <= height
    );
    const ranked = [...visible].sort((a, b) => b.plays - a.plays || a.artist.id.localeCompare(b.artist.id));
    const limit = compact ? 6 : 12;
    // Only the top `limit` by current size are offered; one that cannot be
    // placed without overlap is skipped, not replaced by a smaller artist.
    const candidates: LabelCandidate[] = ranked
      .slice(0, limit)
      .map((d) => ({ id: d.artist.id, text: d.artist.name, x: d.x, y: d.y, r: d.r }));
    return placeLabels(candidates, { limit, width: size, height });
  }, [dots, size, height, compact]);

  // No tooltip for a marker that has since been dimmed or panned out of the frame.
  const active =
    (activeId
      ? dots.find(
          (d) => d.artist.id === activeId && !d.dimmed && d.x >= 0 && d.x <= size && d.y >= 0 && d.y <= height
        )
      : null) ?? null;

  const nearest = (clientX: number, clientY: number): Dot | null => {
    const box = frameRef.current?.getBoundingClientRect();
    if (!box) return null;
    const px = clientX - box.left;
    const py = clientY - box.top;
    let best: Dot | null = null;
    let bestScore = Infinity;
    for (const d of dots) {
      if (d.dimmed) continue;
      const distance = Math.hypot(d.x - px, d.y - py);
      // Generous hit area: the marker plus a margin, larger on touch screens.
      if (distance > d.r + 12) continue;
      const score = distance - d.r * 0.5;
      if (score < bestScore) {
        best = d;
        bestScore = score;
      }
    }
    return best;
  };

  const onPointerDown = (e: React.PointerEvent) => {
    drag.current = { x: e.clientX, y: e.clientY, view, moved: false };
    if (view.k > 1) (e.currentTarget as Element).setPointerCapture?.(e.pointerId);
  };

  const onPointerMove = (e: React.PointerEvent) => {
    const start = drag.current;
    if (start && view.k > 1) {
      const dx = e.clientX - start.x;
      const dy = e.clientY - start.y;
      if (!start.moved && Math.hypot(dx, dy) < TAP_SLOP) return;
      start.moved = true;
      setView(
        clampView({
          k: start.view.k,
          cx: start.view.cx - dx / ((size - 2 * PAD) * start.view.k),
          cy: start.view.cy - dy / ((height - 2 * PAD) * start.view.k),
        })
      );
      return;
    }
    if (e.pointerType === "mouse" && !pinned) {
      setActiveId(nearest(e.clientX, e.clientY)?.artist.id ?? null);
    }
  };

  const onPointerUp = (e: React.PointerEvent) => {
    const start = drag.current;
    drag.current = null;
    if (start?.moved) return;
    // A tap or click pins the nearest point; on empty space it clears the pin.
    const hit = nearest(e.clientX, e.clientY);
    setActiveId(hit?.artist.id ?? null);
    setPinned(hit !== null && e.pointerType !== "mouse");
  };

  const onPointerLeave = (e: React.PointerEvent) => {
    if (e.pointerType === "mouse" && !pinned) setActiveId(null);
  };

  const zoomBy = (factor: number) => setView((v) => clampView({ ...v, k: v.k * factor }));

  const monthName = month ? monthLabel(month.id) : null;
  const tableRows = React.useMemo(
    () => [...dots].sort((a, b) => b.plays - a.plays || b.artist.plays - a.artist.plays).slice(0, TABLE_ROWS),
    [dots]
  );

  const tooltip = active
    ? (() => {
        const cluster = clusterById.get(active.artist.cluster);
        const a = active.artist;
        const left = Math.min(Math.max(active.x, 110), size - 110);
        const below = active.y < 160;
        return (
          <div
            role="status"
            className="pointer-events-none absolute z-10 w-52 -translate-x-1/2 rounded-xl border border-line bg-ink/95 p-3 text-xs shadow-lg"
            style={{
              left,
              top: below ? active.y + active.r + 10 : undefined,
              bottom: below ? undefined : height - active.y + active.r + 10,
            }}
          >
            <p className="text-sm font-medium text-neutral-100">{a.name}</p>
            <p className="mt-1 text-body">
              {count(a.plays)} plays in total
              {month ? `, ${count(active.plays)} in ${monthName}` : ""}
            </p>
            <p className="mt-1 text-muted">Cluster: {cluster?.label ?? "none"}</p>
            <p className="mt-1 text-muted">
              {a.content_source === "imputed"
                ? "Tags inferred from neighbors"
                : a.top_tags.length > 0
                  ? `Tags: ${a.top_tags.join(", ")}`
                  : "No tags"}
            </p>
            <p className="mt-1 text-neutral-500">Core member of its cluster: {a.core ? "yes" : "no"}</p>
          </div>
        );
      })()
    : null;

  return (
    <div>
      <div
        ref={frameRef}
        className="relative mt-4 w-full overflow-hidden rounded-xl border border-line bg-ink/60"
        style={{ aspectRatio: String(bounds.aspect) }}
      >
        <svg
          role="img"
          aria-label={
            `Taste map: ${artists.length} artists in ${clusters.length} clusters, positioned by similarity. ` +
            (month ? `Marker size shows plays in ${monthName}.` : "Marker size shows total plays.") +
            " The table below lists the top artists."
          }
          viewBox={`0 0 ${size} ${height}`}
          className="absolute inset-0 h-full w-full select-none"
          style={{ touchAction: view.k > 1 ? "none" : "pan-y", cursor: view.k > 1 ? "grab" : "default" }}
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          onPointerLeave={onPointerLeave}
          onPointerCancel={() => (drag.current = null)}
        >
          <g>
            {drawOrder.map((d) => {
              const style = clusterStyle(d.artist.cluster);
              const isActive = d.artist.id === activeId;
              return (
                <path
                  key={d.artist.id}
                  d={markerPath(style.shape, d.x, d.y, d.r)}
                  fill={style.color}
                  stroke={isActive ? "#f1dfa8" : INK}
                  strokeWidth={isActive ? 2 : 1}
                  opacity={d.dimmed ? 0.1 : d.quiet ? 0.25 : 0.9}
                />
              );
            })}
          </g>
          <g aria-hidden="true" fontSize={11} textAnchor="middle" className="fill-body">
            {labels.map((label) => (
              <text
                key={label.id}
                x={label.x}
                y={label.y}
                stroke={INK}
                strokeWidth={3}
                strokeLinejoin="round"
                paintOrder="stroke"
              >
                {label.text}
              </text>
            ))}
          </g>
        </svg>

        {tooltip}

        <div className="absolute right-2 top-2 flex gap-1.5">
          <ZoomButton label="Zoom in" onClick={() => zoomBy(ZOOM_STEP)} disabled={view.k >= MAX_SCALE}>
            +
          </ZoomButton>
          <ZoomButton label="Zoom out" onClick={() => zoomBy(1 / ZOOM_STEP)} disabled={view.k <= MIN_SCALE}>
            -
          </ZoomButton>
          <ZoomButton label="Reset zoom" onClick={() => setView(HOME)} disabled={view.k === 1}>
            <span className="text-[10px]">1:1</span>
          </ZoomButton>
        </div>
      </div>

      <p className="mt-3 text-xs text-muted">
        Each marker is an artist; nearby artists are played in similar sessions or share tags. Marker area shows{" "}
        {month ? `plays in ${monthName}` : "total plays"}. Hover or tap a marker for details
        {view.k > 1 ? "; drag to pan" : ""}.
      </p>

      <details className="mt-3 text-sm">
        <summary className="cursor-pointer text-accent/80 hover:text-accent">View as table</summary>
        <div className="mt-3 max-h-80 overflow-auto rounded-xl border border-line">
          <table className="w-full text-left text-xs">
            <caption className="sr-only">
              Top {tableRows.length} artists by {month ? `plays in ${monthName}` : "total plays"}
            </caption>
            <thead className="sticky top-0 bg-ink text-muted">
              <tr>
                <th scope="col" className="px-3 py-2 font-medium">Artist</th>
                <th scope="col" className="px-3 py-2 font-medium">Cluster</th>
                {month ? <th scope="col" className="px-3 py-2 text-right font-medium">{monthName}</th> : null}
                <th scope="col" className="px-3 py-2 text-right font-medium">Total plays</th>
              </tr>
            </thead>
            <tbody>
              {tableRows.map((d) => (
                <tr key={d.artist.id} className="border-t border-line/60">
                  <th scope="row" className="px-3 py-1.5 font-normal text-neutral-200">{d.artist.name}</th>
                  <td className="px-3 py-1.5 text-muted">{clusterById.get(d.artist.cluster)?.label ?? ""}</td>
                  {month ? <td className="px-3 py-1.5 text-right font-mono text-body">{count(d.plays)}</td> : null}
                  <td className="px-3 py-1.5 text-right font-mono text-body">{count(d.artist.plays)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </div>
  );
}

/** One button per cluster: marker, label, size. Clicking isolates that cluster; again clears. */
export function ClusterLegend({
  clusters,
  isolate,
  onIsolate,
}: {
  clusters: TasteCluster[];
  isolate: number | null;
  onIsolate: (cluster: number | null) => void;
}) {
  return (
    <div>
      <ul className="mt-4 grid gap-2 sm:grid-cols-2">
        {clusters.map((cluster) => {
          const style = clusterStyle(cluster.id);
          const on = isolate === cluster.id;
          return (
            <li key={cluster.id}>
              <button
                type="button"
                aria-pressed={on}
                onClick={() => onIsolate(on ? null : cluster.id)}
                className={
                  "flex w-full items-start gap-2.5 rounded-xl border px-3 py-2 text-left text-xs transition " +
                  (on ? "border-accent/70 bg-panel/60" : "border-line bg-panel/20 hover:bg-panel/45") +
                  (isolate !== null && !on ? " opacity-60" : "")
                }
              >
                <svg viewBox="0 0 16 16" className="mt-0.5 h-4 w-4 flex-none" aria-hidden="true">
                  <path d={markerPath(style.shape, 8, 8, 5.5)} fill={style.color} />
                </svg>
                <span className="min-w-0">
                  <span className="block text-neutral-200">{cluster.label}</span>
                  <span className="block text-muted">
                    {cluster.size} artists, {cluster.core_size} core
                  </span>
                </span>
              </button>
            </li>
          );
        })}
      </ul>
      <p className="mt-3 text-xs text-muted">
        Labels are the three most distinctive tags of each cluster&apos;s core members. Select a cluster to isolate it
        on the map; select it again to clear.
      </p>
    </div>
  );
}
