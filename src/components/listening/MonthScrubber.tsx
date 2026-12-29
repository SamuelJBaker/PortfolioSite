"use client";

import * as React from "react";
import { useReducedMotion } from "framer-motion";
import { count, monthLabel, monthShort } from "../../lib/listening/format";
import { ALL, selectionIndex, stepSelection, type Selection } from "../../lib/listening/selection";
import type { DriftPoint, TasteEra, TasteWindow } from "../../lib/listening/types";

const DEFAULT_W = 600;
const VB_H = 78;
/** Horizontal inset of the first and last month; the range input below uses the same. */
const INSET = 14;
const TOP = 8;
const BOTTOM = 52;
const PLAY_MS = 1600;

function linePath(points: Array<{ x: number; y: number } | null>): string {
  let d = "";
  let pen = false;
  for (const p of points) {
    if (!p) {
      pen = false;
      continue;
    }
    d += `${pen ? "L" : "M"}${p.x.toFixed(1)} ${p.y.toFixed(1)}`;
    pen = true;
  }
  return d;
}

/**
 * Month selection. A native range input does the work (keyboard, touch,
 * screen readers); the sparkline above it is context: how much the listening
 * changed from the month before, at artist level and at tag level, with the
 * detected era boundary marked.
 */
export function MonthScrubber({
  windows,
  eras,
  drift,
  selection,
  onSelect,
}: {
  windows: TasteWindow[];
  eras: TasteEra[];
  drift: DriftPoint[];
  selection: Selection;
  onSelect: (selection: Selection) => void;
}) {
  const reduced = useReducedMotion();
  const [playing, setPlaying] = React.useState(false);
  // The play button exists only on the client and only without reduced
  // motion; the server cannot know the preference, so it never renders it.
  const [canPlay, setCanPlay] = React.useState(false);
  React.useEffect(() => setCanPlay(!reduced), [reduced]);
  // The sparkline is drawn in real pixels (measured width) so text and
  // strokes keep their size at any panel width.
  const frameRef = React.useRef<HTMLDivElement>(null);
  const [width, setWidth] = React.useState(DEFAULT_W);
  React.useEffect(() => {
    const el = frameRef.current;
    if (!el) return;
    const measure = () => setWidth(Math.max(240, Math.round(el.getBoundingClientRect().width)));
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  const VB_W = width;
  const ids = React.useMemo(() => windows.map((w) => w.id), [windows]);
  const index = selectionIndex(selection, ids);
  const last = windows.length - 1;
  const current = index >= 0 ? windows[index] : null;

  // Autoplay: one month per tick, stopping at the latest month.
  React.useEffect(() => {
    if (!playing) return;
    if (index >= last) {
      setPlaying(false);
      return;
    }
    const timer = setTimeout(() => onSelect(stepSelection(selection, 1, ids)), PLAY_MS);
    return () => clearTimeout(timer);
  }, [playing, index, last, selection, ids, onSelect]);

  const x = (i: number) => (last > 0 ? INSET + (i / last) * (VB_W - 2 * INSET) : VB_W / 2);
  const peak = Math.max(0.0001, ...drift.map((p) => Math.max(p.jsd_artists ?? 0, p.jsd_tags ?? 0)));
  const y = (v: number) => BOTTOM - (v / peak) * (BOTTOM - TOP);
  const artistLine = linePath(drift.map((p, i) => (p.jsd_artists === null ? null : { x: x(i), y: y(p.jsd_artists) })));
  const tagLine = linePath(drift.map((p, i) => (p.jsd_tags === null ? null : { x: x(i), y: y(p.jsd_tags) })));

  // An era boundary sits halfway between the last month of one era and the first of the next.
  const boundaries = windows
    .map((w, i) => (i > 0 && w.era_id !== windows[i - 1].era_id ? i : -1))
    .filter((i) => i > 0)
    .map((i) => ({ x: (x(i - 1) + x(i)) / 2, era: eras.find((e) => e.id === windows[i].era_id) }));

  const startPlaying = () => {
    // From the latest month (or "All time") there is nowhere to go: restart at the first.
    if (index < 0 || index >= last) onSelect(ids[0]);
    setPlaying(true);
  };

  return (
    <div>
      <div className="mt-3 flex flex-wrap items-baseline justify-between gap-x-4 gap-y-2">
        <p className="text-sm text-body" aria-live="polite">
          {current ? (
            <>
              <span className="font-medium text-neutral-100">{monthLabel(current.id)}</span>
              <span className="text-muted">
                {" "}
                - {count(current.n_listens)} listens
                {current.partial ? ", partial month" : ""}
              </span>
            </>
          ) : (
            <>
              <span className="font-medium text-neutral-100">All time</span>
              <span className="text-muted"> - {count(windows.reduce((n, w) => n + w.n_listens, 0))} listens</span>
            </>
          )}
        </p>
        <div className="flex gap-2">
          {canPlay ? (
            <button
              type="button"
              onClick={() => (playing ? setPlaying(false) : startPlaying())}
              aria-pressed={playing}
              className="rounded-lg border border-line bg-panel/40 px-3 py-1 text-xs text-neutral-200 transition hover:bg-panel/70"
            >
              {playing ? "Pause" : "Play months"}
            </button>
          ) : null}
          <button
            type="button"
            onClick={() => {
              setPlaying(false);
              onSelect(selection === ALL ? ids[last] : ALL);
            }}
            aria-pressed={selection === ALL}
            className={
              "rounded-lg border px-3 py-1 text-xs transition " +
              (selection === ALL
                ? "border-accent/70 bg-panel/70 text-accent-text"
                : "border-line bg-panel/40 text-neutral-200 hover:bg-panel/70")
            }
          >
            All time
          </button>
        </div>
      </div>

      <div ref={frameRef} className="mt-3">
        <svg viewBox={`0 0 ${VB_W} ${VB_H}`} width={VB_W} height={VB_H} className="block max-w-full" aria-hidden="true">
        <line x1={INSET} y1={BOTTOM} x2={VB_W - INSET} y2={BOTTOM} className="stroke-line" strokeWidth={1} />
        {boundaries.map((b) => (
          <line
            key={b.x}
            x1={b.x}
            y1={TOP - 4}
            x2={b.x}
            y2={BOTTOM + 4}
            className="stroke-muted"
            strokeWidth={1}
            strokeDasharray="3 3"
            opacity={0.8}
          />
        ))}
        <path d={tagLine} fill="none" className="stroke-accent" strokeWidth={1.25} opacity={0.4} />
        <path d={artistLine} fill="none" className="stroke-accent" strokeWidth={2} strokeLinejoin="round" />
        {current ? (
          <g>
            <line x1={x(index)} y1={TOP - 4} x2={x(index)} y2={BOTTOM} className="stroke-accent-text" strokeWidth={1} opacity={0.7} />
            {drift[index]?.jsd_artists != null ? (
              <circle cx={x(index)} cy={y(drift[index].jsd_artists as number)} r={3.5} className="fill-accent-text" />
            ) : null}
          </g>
        ) : null}
        {windows.map((w, i) => (
          <g key={w.id}>
            <line x1={x(i)} y1={BOTTOM} x2={x(i)} y2={BOTTOM + 4} className="stroke-muted" strokeWidth={1} />
            <text
              x={x(i)}
              y={BOTTOM + 17}
              textAnchor="middle"
              fontSize={10}
              className={i === index ? "fill-accent-text" : "fill-muted"}
            >
              {width < 420 ? monthShort(w.id).slice(0, 1) : monthShort(w.id)}
            </text>
          </g>
        ))}
      </svg>
      </div>

      <div style={{ paddingInline: INSET - 8 }}>
        <input
          type="range"
          min={0}
          max={last}
          step={1}
          value={index >= 0 ? index : last}
          onChange={(e) => {
            setPlaying(false);
            onSelect(ids[Number(e.target.value)]);
          }}
          aria-label="Month"
          aria-valuetext={current ? monthLabel(current.id) : "All time"}
          className={"block h-6 w-full cursor-pointer accent-accent " + (selection === ALL ? "opacity-50" : "")}
        />
      </div>

      <p className="mt-2 text-xs text-muted">
        Line: how much the mix of artists changed from the month before (fainter line: the mix of tags).
        {boundaries.length > 0 ? " Dashed marker: where the listening shifted enough to count as a new era." : ""}
      </p>
    </div>
  );
}
