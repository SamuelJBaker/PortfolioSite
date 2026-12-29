import type { Metadata } from "next";
import { profile } from "../../../content";
import { ListeningView } from "../../../components/listening/ListeningView";
import { SiteFooter } from "../../../components/SiteFooter";
import { SiteNav } from "../../../components/SiteNav";
import { getTaste } from "../../../lib/listening/load";
import { parseSelection, SELECTION_PARAM } from "../../../lib/listening/selection";

// Reads R2 and KV through the Cloudflare context on every request.
export const dynamic = "force-dynamic";

const TITLE = `Listening - ${profile.name}`;
const DESCRIPTION =
  "A map of the artists I listen to and how my listening habits shift month to month, built from my ListenBrainz history.";

export const metadata: Metadata = {
  title: TITLE,
  description: DESCRIPTION,
  openGraph: {
    type: "website",
    title: TITLE,
    description: DESCRIPTION,
    url: `${profile.siteUrl}/listening`,
    images: [{ url: "/og.png", width: 1200, height: 630, alt: profile.name }],
  },
  twitter: {
    card: "summary_large_image",
    title: TITLE,
    description: DESCRIPTION,
    images: ["/og.png"],
  },
};

export default async function ListeningPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const [taste, params] = await Promise.all([getTaste(), searchParams]);
  // ?m=YYYY-MM picks the month on first paint; the client keeps the URL in step after that.
  const initialSelection = parseSelection(
    params[SELECTION_PARAM],
    taste ? taste.windows.map((w) => w.id) : []
  );

  return (
    <div className="relative min-h-screen bg-transparent text-neutral-100 overflow-hidden">
      <div className="pointer-events-none absolute inset-0 bg-gradient-to-b from-ink/35 via-transparent via-30% to-ink/60" />

      <SiteNav />

      <main id="top" className="relative z-10 container mx-auto px-6 py-14 md:py-20">
        <header>
          <p className="tracking-widest text-xs uppercase text-muted">Music</p>
          <h1 className="mt-2 text-4xl md:text-5xl font-semibold leading-tight">Listening</h1>
        </header>

        {taste ? (
          <ListeningView taste={taste} initialSelection={initialSelection} />
        ) : (
          <div className="mt-8 rounded-2xl border border-line bg-panel/25 p-6">
            <p className="text-sm text-body">The listening data is not published yet.</p>
            <p className="mt-2 text-sm text-muted">
              This page draws a map of artists and a monthly listening profile from a file that has not been
              uploaded. Check back soon.
            </p>
          </div>
        )}
      </main>

      <SiteFooter />
    </div>
  );
}
