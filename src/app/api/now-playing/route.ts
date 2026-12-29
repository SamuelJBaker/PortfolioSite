import { getCloudflareContext } from "@opennextjs/cloudflare";

type ListenBrainzListen = {
  listened_at?: number;
  track_metadata?: {
    track_name?: string;
    artist_name?: string;
    release_name?: string;
    additional_info?: { origin_url?: string };
    mbid_mapping?: {
      recording_mbid?: string;
      release_mbid?: string;
      release_group_mbid?: string;
      caa_id?: number;
      caa_release_mbid?: string;
    };
  };
};

type ListenBrainzResponse = {
  payload?: { listens?: ListenBrainzListen[] };
};

interface CloudflareEnv {
  LISTENBRAINZ_USER?: string;
}

const API_ROOT = "https://api.listenbrainz.org/1/user";
const USER_AGENT = "samueljbaker.dev/1.0 (+https://samueljbaker.dev)";

// Upstream budget per ListenBrainz call; the client polls every 15 s.
const UPSTREAM_TIMEOUT_MS = 4_000;

async function readUser(): Promise<string | undefined> {
  try {
    const ctx = await getCloudflareContext({ async: true });
    const env = ctx.env as unknown as CloudflareEnv;
    if (env.LISTENBRAINZ_USER) return env.LISTENBRAINZ_USER;
  } catch {
    // No Cloudflare context (plain next start); fall through to process.env.
  }
  // Dev fallback only: .env* under next dev.
  return process.env.LISTENBRAINZ_USER;
}

// Returns the first listen (if any) on success, or the upstream status on a non-OK response.
async function fetchFirstListen(
  user: string,
  path: string
): Promise<{ ok: true; listen?: ListenBrainzListen } | { ok: false; status: number }> {
  const res = await fetch(`${API_ROOT}/${encodeURIComponent(user)}/${path}`, {
    cache: "no-store",
    headers: { "User-Agent": USER_AGENT },
    signal: AbortSignal.timeout(UPSTREAM_TIMEOUT_MS),
  });
  if (!res.ok) return { ok: false, status: res.status };
  const json = (await res.json()) as ListenBrainzResponse;
  return { ok: true, listen: json?.payload?.listens?.[0] };
}

type ListenMeta = NonNullable<ListenBrainzListen["track_metadata"]>;

// Art for listens ListenBrainz gave no caa_id for. At most one extra request;
// any failure just means no image.
async function resolveFallbackArt(meta: ListenMeta): Promise<string | undefined> {
  const init = {
    cache: "no-store" as const,
    headers: { "User-Agent": USER_AGENT },
    signal: AbortSignal.timeout(UPSTREAM_TIMEOUT_MS),
  };
  try {
    const originUrl = meta.additional_info?.origin_url;
    if (originUrl?.startsWith("https://open.spotify.com/")) {
      const res = await fetch(
        `https://open.spotify.com/oembed?url=${encodeURIComponent(originUrl)}`,
        init
      );
      if (!res.ok) return undefined;
      const json = (await res.json()) as { thumbnail_url?: string };
      return json.thumbnail_url?.startsWith("https://") ? json.thumbnail_url : undefined;
    }

    const mapping = meta.mbid_mapping;
    const artUrl = mapping?.release_group_mbid
      ? `https://coverartarchive.org/release-group/${mapping.release_group_mbid}/front-250`
      : mapping?.release_mbid
        ? `https://coverartarchive.org/release/${mapping.release_mbid}/front-250`
        : undefined;
    if (!artUrl) return undefined;
    // The archive redirects (307) to the image when art exists and 404s otherwise.
    const res = await fetch(artUrl, { ...init, method: "HEAD", redirect: "manual" });
    return res.status >= 300 && res.status < 400 ? artUrl : undefined;
  } catch {
    return undefined;
  }
}

export async function GET() {
  const user = await readUser();

  const cacheHeaders = {
    // Cloudflare cache (s-maxage) for 5s, allow serving stale while revalidating for 30s
    "Cache-Control": "public, s-maxage=5, stale-while-revalidate=30",
  };
  // Failures must not be cached at the edge (F38).
  const errorHeaders = { "Cache-Control": "no-store" };

  if (!user) {
    return Response.json(
      { ok: false, error: "Missing LISTENBRAINZ_USER." },
      { status: 500, headers: errorHeaders }
    );
  }

  try {
    let isPlaying = true;
    let result = await fetchFirstListen(user, "playing-now");
    if (result.ok && !result.listen) {
      isPlaying = false;
      result = await fetchFirstListen(user, "listens?count=1");
    }

    if (!result.ok) {
      return Response.json(
        { ok: false, error: `ListenBrainz HTTP ${result.status}` },
        { status: 502, headers: errorHeaders }
      );
    }

    const listen = result.listen;
    const meta = listen?.track_metadata;
    if (!meta?.track_name) {
      return Response.json(
        { ok: true, isPlaying: false },
        { status: 200, headers: cacheHeaders }
      );
    }

    const mapping = meta.mbid_mapping;
    const trackUrl =
      meta.additional_info?.origin_url ||
      (mapping?.recording_mbid
        ? `https://musicbrainz.org/recording/${mapping.recording_mbid}`
        : `https://listenbrainz.org/user/${encodeURIComponent(user)}/`);
    const imageUrl =
      mapping?.caa_release_mbid && mapping.caa_id
        ? `https://coverartarchive.org/release/${mapping.caa_release_mbid}/${mapping.caa_id}-250.jpg`
        : await resolveFallbackArt(meta);

    return Response.json(
      {
        ok: true,
        isPlaying,
        title: meta.track_name,
        artist: meta.artist_name ?? "",
        album: meta.release_name ?? "",
        trackUrl,
        imageUrl,
        playedAtUts: isPlaying ? undefined : listen?.listened_at,
      },
      { status: 200, headers: cacheHeaders }
    );
  } catch {
    return Response.json(
      { ok: false, error: "Failed to reach ListenBrainz." },
      { status: 502, headers: errorHeaders }
    );
  }
}
