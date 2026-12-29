"use client";

import * as React from "react";
import Link from "next/link";
import { monthLabel } from "../../lib/listening/format";
import { displayPosition, polarPoint, ringRadius } from "../../lib/listening/scale";
import { isListeningSummary, type ListeningSummary } from "../../lib/listening/summary";
import type { AxisValues } from "../../lib/listening/types";

const SIZE = 120;
const C = SIZE / 2;
const RIM = 52;
const INNER = RIM * 0.14;
/** Start loading a little before the Now section reaches the viewport. */
const ROOT_MARGIN = "400px 0px";

function outline(summary: ListeningSummary, values: AxisValues): string {
  const n = summary.axes.length;
  return (
    summary.axes
      .map((axis, i) => {
        // A missing value is parked on the inner ring; the teaser is a sketch, not a readout.
        const t = displayPosition(values[axis.key], axis)?.t ?? 0;
        const p = polarPoint(i, n, ringRadius(t, INNER, RIM), C, C);
        return `${i ? "L" : "M"}${p.x.toFixed(1)} ${p.y.toFixed(1)}`;
      })
      .join(" ") + " Z"
  );
}

/**
 * Teaser for /listening inside the Now section: a small unlabeled outline of
 * the latest month's listening profile and a link. It fetches its summary when
 * the Now section nears the viewport and renders nothing until that succeeds,
 * so a missing artifact or a failed request leaves the section as it was.
 */
export function NowTaste() {
  const [summary, setSummary] = React.useState<ListeningSummary | null>(null);

  React.useEffect(() => {
    const section = document.getElementById("now");
    if (!section || typeof IntersectionObserver === "undefined") return;
    let cancelled = false;

    const observer = new IntersectionObserver(
      (entries) => {
        if (!entries.some((entry) => entry.isIntersecting)) return;
        observer.disconnect();
        (async () => {
          try {
            const res = await fetch("/api/listening/summary");
            if (!res.ok) return;
            const data: unknown = await res.json();
            if (!cancelled && isListeningSummary(data)) setSummary(data);
          } catch {
            // Leave the section untouched.
          }
        })();
      },
      { rootMargin: ROOT_MARGIN }
    );
    observer.observe(section);
    return () => {
      cancelled = true;
      observer.disconnect();
    };
  }, []);

  if (!summary) return null;

  const month = monthLabel(summary.window.id);
  return (
    <div className="mt-4 flex items-center gap-4 border-t border-line pt-4">
      <svg
        viewBox={`0 0 ${SIZE} ${SIZE}`}
        width={SIZE}
        height={SIZE}
        className="flex-none"
        role="img"
        aria-label={`Outline of my listening profile for ${month} against a typical month`}
      >
        <circle cx={C} cy={C} r={RIM} fill="none" className="stroke-line" strokeWidth={1} />
        <circle cx={C} cy={C} r={INNER} fill="none" className="stroke-line" strokeWidth={1} />
        <path d={outline(summary, summary.median)} fill="none" className="stroke-muted" strokeWidth={1} opacity={0.7} />
        <path
          d={outline(summary, summary.window.values)}
          className="fill-accent stroke-accent"
          fillOpacity={0.14}
          strokeWidth={1.75}
          strokeLinejoin="round"
        />
      </svg>
      <p className="min-w-0 text-sm text-body">
        My listening habits in {month}, against a typical month.{" "}
        <Link href="/listening" className="text-accent/90 hover:text-accent">
          See the map and profile
        </Link>
      </p>
    </div>
  );
}
