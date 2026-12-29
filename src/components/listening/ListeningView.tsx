"use client";

import * as React from "react";
import { count, dayLabel, monthLabel } from "../../lib/listening/format";
import type { Taste } from "../../lib/listening/types";
import { PolarChart } from "./PolarChart";
import { ClusterLegend, TasteMap } from "./TasteMap";

/** Card treatment shared by every block on the page (same as the Now cards). */
export function Panel({
  title,
  aside,
  className,
  children,
}: {
  title?: string;
  aside?: React.ReactNode;
  className?: string;
  children: React.ReactNode;
}) {
  return (
    <section className={"min-w-0 rounded-2xl border border-line bg-panel/25 p-5 md:p-6 " + (className ?? "")}>
      {title ? (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-sm font-medium text-neutral-200">{title}</h2>
          {aside}
        </div>
      ) : null}
      {children}
    </section>
  );
}

export function ListeningView({ taste }: { taste: Taste }) {
  const { meta } = taste;
  const [isolate, setIsolate] = React.useState<number | null>(null);
  const latest = taste.windows[taste.windows.length - 1];

  return (
    <>
      <p className="mt-3 text-sm text-muted">
        {count(meta.listen_count)} listens, {count(meta.coverage.artists)} artists, data through{" "}
        {dayLabel(meta.last_listen, meta.timezone)}
      </p>

      <div className="mt-8 grid gap-6 lg:grid-cols-5">
        <Panel title="Taste map" className="lg:col-span-3">
          <TasteMap artists={taste.artists} clusters={taste.clusters} window={null} isolate={isolate} />
        </Panel>
        <Panel title="Listening profile" className="lg:col-span-2">
          <PolarChart
            axes={taste.axes}
            values={latest.values}
            median={taste.profiles.window_median.values}
            recent={taste.profiles.recent.values}
            halfLifeDays={taste.profiles.recent.half_life_days}
            caption={monthLabel(latest.id)}
          />
        </Panel>
      </div>

      <Panel title="Month" className="mt-6">
        <div className="mt-4 h-24" />
      </Panel>

      <div className="mt-6 grid gap-6 lg:grid-cols-2">
        <Panel title="This month">
          <div className="mt-4 h-32" />
        </Panel>
        <Panel title="Clusters">
          <ClusterLegend clusters={taste.clusters} isolate={isolate} onIsolate={setIsolate} />
        </Panel>
      </div>

      <Panel title="How this works" className="mt-6">
        <div className="mt-4 h-24" />
      </Panel>

      <p className="mt-6 text-xs text-neutral-500">
        Data from{" "}
        <a href="https://listenbrainz.org" target="_blank" rel="noreferrer" className="text-accent/70 hover:text-accent">
          ListenBrainz
        </a>{" "}
        and{" "}
        <a href="https://musicbrainz.org" target="_blank" rel="noreferrer" className="text-accent/70 hover:text-accent">
          MusicBrainz
        </a>
        . Processed offline; updated by hand.
      </p>
    </>
  );
}
