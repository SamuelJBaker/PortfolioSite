"use client";

import * as React from "react";
import { motion, useReducedMotion } from "framer-motion";
import { displayPosition, formatAxisValue, polarPoint, ringRadius } from "../../lib/listening/scale";
import type { AxisValues, TasteAxis } from "../../lib/listening/types";

const VB_W = 460;
const VB_H = 380;
const CX = VB_W / 2;
const CY = VB_H / 2;
const RIM = 128;
/** display_min sits on this inner ring, not at the exact center, so shapes stay readable. */
const INNER = RIM * 0.14;
const LABEL_R = RIM + 16;

interface Vertex {
  x: number;
  y: number;
  /** False when the axis has no value for this profile. */
  known: boolean;
  clamped: "low" | "high" | null;
}

function vertices(axes: TasteAxis[], values: AxisValues): Vertex[] {
  return axes.map((axis, i) => {
    const pos = displayPosition(values[axis.key], axis);
    // An unknown vertex is parked on the inner ring: it keeps the fill and the
    // animated shapes well-formed, and the outline is simply not drawn there.
    const point = polarPoint(i, axes.length, ringRadius(pos?.t ?? 0, INNER, RIM), CX, CY);
    return { ...point, known: pos !== null, clamped: pos?.clamped ?? null };
  });
}

const pathOf = (points: Vertex[]) =>
  points.map((p, i) => `${i ? "L" : "M"}${p.x.toFixed(2)} ${p.y.toFixed(2)}`).join(" ") + " Z";

function anchorFor(x: number): "start" | "middle" | "end" {
  if (x > CX + 12) return "start";
  if (x < CX - 12) return "end";
  return "middle";
}

/**
 * Eight-axis behavioral profile. Every axis has its own scale: its
 * display_min sits on the inner ring and its display_max on the rim, so the
 * shape shows how a month compares with other months, not absolute size.
 *
 * - filled accent polygon: the selected month (omitted for "All time");
 * - thin muted polygon: the typical month (per-axis median of all months);
 * - optional dashed polygon: the recency-weighted profile.
 *
 * A null axis (too few eligible listens) leaves the outline open and prints
 * "n/a". Vertices animate between months unless reduced motion is requested.
 */
export function PolarChart({
  axes,
  values,
  median,
  recent,
  halfLifeDays,
  caption,
}: {
  axes: TasteAxis[];
  /** The selected month's values, or null when "All time" is selected. */
  values: AxisValues | null;
  median: AxisValues;
  recent: AxisValues;
  halfLifeDays: number;
  /** Name of the selected profile, e.g. "March 2026". */
  caption: string;
}) {
  const reduced = useReducedMotion();
  const [showRecent, setShowRecent] = React.useState(false);
  const [focusAxis, setFocusAxis] = React.useState<number | null>(null);
  const toggleId = React.useId();

  const n = axes.length;
  const typical = vertices(axes, median);
  const month = values ? vertices(axes, values) : null;
  const recentShape = vertices(axes, recent);
  const transition = reduced ? { duration: 0 } : { duration: 0.45, ease: "easeInOut" as const };
  const anyClamped = showRecent && recentShape.some((v) => v.clamped);
  const focused = focusAxis !== null ? axes[focusAxis] : null;

  return (
    <div>
      <div className="relative mx-auto mt-2 w-full max-w-[30rem]">
        <svg
          viewBox={`0 0 ${VB_W} ${VB_H}`}
          className="h-auto w-full"
          role="img"
          aria-label={`Listening profile for ${caption}: eight axes, each on its own monthly scale. Values are listed after the chart.`}
        >
          {/* Rings and spokes */}
          <g fill="none" className="stroke-line" strokeWidth={1}>
            <circle cx={CX} cy={CY} r={INNER} />
            <circle cx={CX} cy={CY} r={(INNER + RIM) / 2} strokeDasharray="2 4" />
            <circle cx={CX} cy={CY} r={RIM} />
            {axes.map((axis, i) => {
              const a = polarPoint(i, n, INNER, CX, CY);
              const b = polarPoint(i, n, RIM, CX, CY);
              return <line key={axis.key} x1={a.x} y1={a.y} x2={b.x} y2={b.y} />;
            })}
          </g>

          {/* Typical month */}
          <path d={pathOf(typical)} fill="none" className="stroke-muted" strokeWidth={1.25} opacity={0.75} />

          {/* Recency-weighted profile */}
          {showRecent ? (
            <g>
              <path
                d={pathOf(recentShape)}
                fill="none"
                className="stroke-accent-text"
                strokeWidth={1.25}
                strokeDasharray="5 4"
              />
              {recentShape.map((v, i) =>
                v.clamped ? (
                  // Off the scale on this axis: pinned to the ring and marked.
                  <circle key={axes[i].key} cx={v.x} cy={v.y} r={4.5} fill="none" className="stroke-accent-text" strokeWidth={1.5}>
                    <title>
                      {`${axes[i].label}: ${formatAxisValue(recent[axes[i].key])} is ${v.clamped === "high" ? "above" : "below"} this scale`}
                    </title>
                  </circle>
                ) : null
              )}
            </g>
          ) : null}

          {/* Selected month */}
          {month ? (
            <g>
              <motion.path
                initial={false}
                animate={{ d: pathOf(month) }}
                transition={transition}
                className="fill-accent"
                fillOpacity={0.16}
                stroke="none"
              />
              {month.map((v, i) => {
                const next = month[(i + 1) % n];
                return (
                  <motion.line
                    key={axes[i].key}
                    initial={false}
                    animate={{ x1: v.x, y1: v.y, x2: next.x, y2: next.y, opacity: v.known && next.known ? 1 : 0 }}
                    transition={transition}
                    className="stroke-accent"
                    strokeWidth={2}
                    strokeLinecap="round"
                  />
                );
              })}
              {month.map((v, i) => (
                <motion.circle
                  key={axes[i].key}
                  initial={false}
                  animate={{ cx: v.x, cy: v.y, opacity: v.known ? 1 : 0 }}
                  transition={transition}
                  r={3}
                  className="fill-accent"
                />
              ))}
            </g>
          ) : null}

          {/* Axis labels: name and the raw value for the selected month */}
          {axes.map((axis, i) => {
            const p = polarPoint(i, n, LABEL_R, CX, CY);
            const anchor = anchorFor(p.x);
            const raw = values ? values[axis.key] : median[axis.key];
            const above = p.y < CY - 12;
            const y = above ? p.y - 12 : p.y + (Math.abs(p.y - CY) <= 12 ? -3 : 6);
            const on = focusAxis === i;
            return (
              <g
                key={axis.key}
                tabIndex={0}
                role="group"
                aria-label={
                  `${axis.label}: ${formatAxisValue(raw)}. ${axis.description} ` +
                  `Scale ${axis.display_min.toFixed(2)} to ${axis.display_max.toFixed(2)}.`
                }
                onFocus={() => setFocusAxis(i)}
                onBlur={() => setFocusAxis((cur) => (cur === i ? null : cur))}
                onMouseEnter={() => setFocusAxis(i)}
                onMouseLeave={() => setFocusAxis((cur) => (cur === i ? null : cur))}
                className="cursor-help outline-none"
              >
                {/* Generous invisible hit area */}
                <rect
                  x={anchor === "start" ? p.x - 6 : anchor === "end" ? p.x - 96 : p.x - 51}
                  y={y - 13}
                  width={102}
                  height={32}
                  rx={6}
                  fill="transparent"
                  className={on ? "stroke-accent/60" : "stroke-transparent"}
                />
                <text x={p.x} y={y} textAnchor={anchor} fontSize={11.5} className={on ? "fill-neutral-100" : "fill-body"}>
                  {axis.label}
                </text>
                <text x={p.x} y={y + 13} textAnchor={anchor} fontSize={11} className="fill-muted font-mono">
                  {values && values[axis.key] === null ? "n/a" : formatAxisValue(raw)}
                </text>
              </g>
            );
          })}
        </svg>
      </div>

      {/* Axis definition on hover or focus; fixed height so nothing shifts. */}
      <p className="mt-1 min-h-[3.25rem] text-xs text-muted" aria-live="polite">
        {focused ? (
          <>
            <span className="text-neutral-200">{focused.label}.</span> {focused.description} Scale{" "}
            {focused.display_min.toFixed(2)} to {focused.display_max.toFixed(2)}.
          </>
        ) : values ? (
          "Each axis runs from its lowest to its highest month, so the shape shows how this month differs from the others. Hover or focus an axis for its definition."
        ) : (
          "All time is selected: year-long values are not on a month's scale, so only the typical month is drawn. Pick a month below to compare."
        )}
      </p>

      <div className="mt-2 flex flex-wrap items-center gap-x-5 gap-y-2 text-xs text-muted">
        {values ? (
          <span className="inline-flex items-center gap-2">
            <span className="h-0.5 w-5 rounded bg-accent" aria-hidden="true" />
            {caption}
          </span>
        ) : null}
        <span className="inline-flex items-center gap-2">
          <span className="h-px w-5 bg-muted" aria-hidden="true" />
          typical month
        </span>
        <label htmlFor={toggleId} className="inline-flex cursor-pointer items-center gap-2">
          <input
            id={toggleId}
            type="checkbox"
            checked={showRecent}
            onChange={(e) => setShowRecent(e.target.checked)}
            className="h-3.5 w-3.5 accent-accent"
          />
          Recent ({halfLifeDays}-day half-life)
        </label>
      </div>
      {anyClamped ? (
        <p className="mt-2 text-xs text-neutral-500">
          A ring marks a recent value outside that axis&apos;s monthly scale; it is drawn at the nearest edge.
        </p>
      ) : null}

      <ul className="sr-only">
        {axes.map((axis) => (
          <li key={axis.key}>
            {axis.label}: {values ? formatAxisValue(values[axis.key]) : "not shown"}; typical month{" "}
            {formatAxisValue(median[axis.key])}
            {showRecent ? `; recent ${formatAxisValue(recent[axis.key])}` : ""}
          </li>
        ))}
      </ul>
    </div>
  );
}
