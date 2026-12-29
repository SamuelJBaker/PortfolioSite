import { getTaste, TASTE_FRESH_SEC, TASTE_STALE_SEC } from "@/lib/listening/load";
import { shapeSummary } from "@/lib/listening/summary";

export const dynamic = "force-dynamic";

const CACHE_HEADERS = {
  "Cache-Control": `public, s-maxage=${TASTE_FRESH_SEC}, stale-while-revalidate=${TASTE_STALE_SEC}`,
};

/** Latest month of the listening profile for the Now teaser. { ok: false } when nothing is published. */
export async function GET() {
  // getTaste never throws: a missing or unreadable artifact comes back as null.
  const body = shapeSummary(await getTaste());
  // "Not published" must not stick at the edge once the file is uploaded.
  const headers = body.ok ? CACHE_HEADERS : { "Cache-Control": "no-store" };
  return Response.json(body, { status: 200, headers });
}
