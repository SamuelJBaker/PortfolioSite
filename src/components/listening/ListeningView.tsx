"use client";

import * as React from "react";
import { count, dayLabel, monthLabel } from "../../lib/listening/format";
import { ALL, searchForSelection, type Selection } from "../../lib/listening/selection";
import type { Taste, TasteWindow, TopArtist } from "../../lib/listening/types";
import { MonthScrubber } from "./MonthScrubber";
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

function RankedList({ title, items }: { title: string; items: Array<{ key: string; text: string; value?: string }> }) {
  return (
    <div className="min-w-0">
      <p className="text-xs uppercase tracking-widest text-muted">{title}</p>
      {items.length > 0 ? (
        <ol className="mt-2 grid gap-1.5 text-sm">
          {items.map((item, i) => (
            <li key={item.key} className="flex items-baseline gap-2">
              <span className="w-4 flex-none font-mono text-xs text-neutral-500">{i + 1}</span>
              <span className="min-w-0 flex-1 truncate text-body">{item.text}</span>
              {item.value ? <span className="flex-none font-mono text-xs text-muted">{item.value}</span> : null}
            </li>
          ))}
        </ol>
      ) : (
        <p className="mt-2 text-sm text-muted">None.</p>
      )}
    </div>
  );
}

function MonthDetail({ taste, month }: { taste: Taste; month: TasteWindow | null }) {
  const artists: TopArtist[] = month
    ? month.top_artists
    : [...taste.artists].sort((a, b) => b.plays - a.plays).slice(0, 5);
  const listens = month ? month.n_listens : taste.meta.listen_count;
  return (
    <div>
      <p className="mt-2 text-sm text-muted">
        {count(listens)} listens
        {month?.partial ? " (partial month: the history starts or ends inside it)" : ""}
      </p>
      {month?.low_confidence ? (
        <p className="mt-2 rounded-lg border border-line bg-panel/40 px-3 py-2 text-xs text-accent-text">
          Low confidence: this month has few listens, so its profile is noisy.
        </p>
      ) : null}
      <div className="mt-4 grid gap-6 sm:grid-cols-2">
        <RankedList
          title="Top artists"
          items={artists.map((a) => ({ key: a.id, text: a.name, value: count(a.plays) }))}
        />
        {month ? (
          <RankedList title="Top tags" items={month.top_tags.map((tag) => ({ key: tag, text: tag }))} />
        ) : (
          <div className="min-w-0">
            <p className="text-xs uppercase tracking-widest text-muted">Top tags</p>
            <p className="mt-2 text-sm text-muted">Tags are summarized per month. Pick a month to see them.</p>
          </div>
        )}
      </div>
    </div>
  );
}

function HowThisWorks({ taste }: { taste: Taste }) {
  const { meta } = taste;
  return (
    <div className="mt-3 grid gap-6 text-sm leading-relaxed text-body lg:grid-cols-2">
      <div className="grid gap-3">
        <p>
          Every play is grouped into a session: a run of listens with no gap longer than thirty minutes. Each artist
          then gets a vector learned from those sessions with a skip-gram model, so artists I tend to play together
          end up close to each other.
        </p>
        <p>
          That vector is fused with a second one built from the artist&apos;s MusicBrainz tags, weighted{" "}
          {Math.round(meta.alpha * 100)} to {Math.round((1 - meta.alpha) * 100)} toward the listening behavior.
          Artists with no tags borrow a tag vector from their nearest tagged neighbors and are never shown invented
          tags.
        </p>
        <p>
          The map is a t-SNE projection of the fused vectors, so only nearness is meaningful: the axes have no units
          and distances between far-apart groups say little. Clusters come from HDBSCAN run on the full vectors, not on
          the picture; artists it left unassigned were attached to the cluster of their nearest neighbors.
        </p>
        <p>
          The profile chart scores each month on eight habits. Each axis is scaled to its own range across the months
          (lowest month on the inner ring, highest on the rim), which makes months comparable with each other but not
          the axes with one another.
        </p>
      </div>
      <dl className="grid content-start gap-2 text-xs">
        {taste.axes.map((axis) => (
          <div key={axis.key} className="grid grid-cols-[7.5rem_1fr] gap-3">
            <dt className="text-neutral-200">{axis.label}</dt>
            <dd className="text-muted">{axis.description}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

export function ListeningView({ taste, initialSelection }: { taste: Taste; initialSelection: Selection }) {
  const { meta } = taste;
  const [selection, setSelection] = React.useState<Selection>(initialSelection);
  const [isolate, setIsolate] = React.useState<number | null>(null);

  const month = selection === ALL ? null : (taste.windows.find((w) => w.id === selection) ?? null);
  const caption = month ? monthLabel(month.id) : "All time";

  // Mirror the selection in the URL (?m=YYYY-MM) without adding history entries.
  const select = React.useCallback((next: Selection) => {
    setSelection(next);
    const url = window.location.pathname + searchForSelection(window.location.search, next) + window.location.hash;
    window.history.replaceState(window.history.state, "", url);
  }, []);

  return (
    <>
      <p className="mt-3 text-sm text-muted">
        {count(meta.listen_count)} listens, {count(meta.coverage.artists)} artists, data through{" "}
        {dayLabel(meta.last_listen, meta.timezone)}
      </p>

      <div className="mt-8 grid gap-6 lg:grid-cols-5">
        <Panel title="Taste map" className="lg:col-span-3">
          <TasteMap artists={taste.artists} clusters={taste.clusters} window={month} isolate={isolate} />
        </Panel>
        <Panel title="Listening profile" className="lg:col-span-2">
          <PolarChart
            axes={taste.axes}
            values={month ? month.values : null}
            median={taste.profiles.window_median.values}
            recent={taste.profiles.recent.values}
            halfLifeDays={taste.profiles.recent.half_life_days}
            caption={caption}
          />
        </Panel>
      </div>

      <Panel title="Month" className="mt-6">
        <MonthScrubber
          windows={taste.windows}
          eras={taste.eras}
          drift={taste.drift.windows}
          selection={selection}
          onSelect={select}
        />
      </Panel>

      <div className="mt-6 grid gap-6 lg:grid-cols-2">
        <Panel title={caption}>
          <MonthDetail taste={taste} month={month} />
        </Panel>
        <Panel title="Clusters">
          <ClusterLegend clusters={taste.clusters} isolate={isolate} onIsolate={setIsolate} />
        </Panel>
      </div>

      <Panel title="How this works" className="mt-6">
        <HowThisWorks taste={taste} />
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
