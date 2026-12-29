import { getCloudflareContext } from "@opennextjs/cloudflare";

type SpotifyTrack = {
  type?: string;
  name?: string;
  artists?: { name?: string }[];
  album?: { name?: string; images?: { url?: string; width?: number | null }[] };
  external_urls?: { spotify?: string };
};

type SpotifyCurrentlyPlaying = { is_playing?: boolean; item?: SpotifyTrack | null };
type SpotifyRecentlyPlayed = { items?: { track?: SpotifyTrack; played_at?: string }[] };
type SpotifyToken = { access_token?: string; expires_in?: number };

type Secrets = { clientId?: string; clientSecret?: string; refreshToken?: string };

interface CloudflareEnv {
  SPOTIFY_CLIENT_ID?: string;
  SPOTIFY_CLIENT_SECRET?: string;
  SPOTIFY_REFRESH_TOKEN?: string;
}

const API_ROOT = "https://api.spotify.com/v1/me/player";
const USER_AGENT = "samueljbaker.dev/1.0 (+https://samueljbaker.dev)";

// Upstream budget per Spotify call; the client polls every 15 s.
const UPSTREAM_TIMEOUT_MS = 4_000;

// Access tokens last an hour; reuse one per isolate instead of refreshing per request.
let cachedToken: { value: string; expiresAt: number } | undefined;

class UpstreamError extends Error {
  constructor(readonly status: number) {
    super(`Spotify HTTP ${status}`);
  }
}

async function readSecrets(): Promise<Secrets> {
  // Dev fallback only: .env* under next dev.
  let env = process.env as CloudflareEnv;
  try {
    const ctx = await getCloudflareContext({ async: true });
    const cfEnv = ctx.env as unknown as CloudflareEnv;
    if (cfEnv.SPOTIFY_REFRESH_TOKEN) env = cfEnv;
  } catch {
    // No Cloudflare context (plain next start); keep process.env.
  }
  return {
    clientId: env.SPOTIFY_CLIENT_ID,
    clientSecret: env.SPOTIFY_CLIENT_SECRET,
    refreshToken: env.SPOTIFY_REFRESH_TOKEN,
  };
}

async function getAccessToken(secrets: Required<Secrets>): Promise<string> {
  if (cachedToken && cachedToken.expiresAt > Date.now()) return cachedToken.value;

  const res = await fetch("https://accounts.spotify.com/api/token", {
    method: "POST",
    cache: "no-store",
    headers: {
      Authorization: `Basic ${btoa(`${secrets.clientId}:${secrets.clientSecret}`)}`,
      "Content-Type": "application/x-www-form-urlencoded",
      "User-Agent": USER_AGENT,
    },
    body: new URLSearchParams({
      grant_type: "refresh_token",
      refresh_token: secrets.refreshToken,
    }),
    signal: AbortSignal.timeout(UPSTREAM_TIMEOUT_MS),
  });
  if (!res.ok) throw new UpstreamError(res.status);

  const json = (await res.json()) as SpotifyToken;
  if (!json.access_token) throw new UpstreamError(res.status);
  cachedToken = {
    value: json.access_token,
    // Refresh a minute early so a token never expires mid-request.
    expiresAt: Date.now() + ((json.expires_in ?? 3600) - 60) * 1000,
  };
  return cachedToken.value;
}

// Returns the parsed body, or undefined for 204 (nothing to report).
async function spotifyGet<T>(path: string, token: string): Promise<T | undefined> {
  const res = await fetch(`${API_ROOT}/${path}`, {
    cache: "no-store",
    headers: { Authorization: `Bearer ${token}`, "User-Agent": USER_AGENT },
    signal: AbortSignal.timeout(UPSTREAM_TIMEOUT_MS),
  });
  if (res.status === 204) return undefined;
  if (!res.ok) {
    // A rejected token should not be reused by the next request.
    if (res.status === 401) cachedToken = undefined;
    throw new UpstreamError(res.status);
  }
  return (await res.json()) as T;
}

// Album images come widest first; take the smallest that still covers the card.
function pickImage(track: SpotifyTrack): string | undefined {
  const images = track.album?.images ?? [];
  const fit = [...images].reverse().find((image) => (image.width ?? 0) >= 250);
  return (fit ?? images[0])?.url;
}

export async function GET() {
  const { clientId, clientSecret, refreshToken } = await readSecrets();

  const cacheHeaders = {
    // Cloudflare cache (s-maxage) for 5s, allow serving stale while revalidating for 30s
    "Cache-Control": "public, s-maxage=5, stale-while-revalidate=30",
  };
  // Failures must not be cached at the edge (F38).
  const errorHeaders = { "Cache-Control": "no-store" };

  if (!clientId || !clientSecret || !refreshToken) {
    return Response.json(
      {
        ok: false,
        error: "Missing SPOTIFY_CLIENT_ID, SPOTIFY_CLIENT_SECRET or SPOTIFY_REFRESH_TOKEN.",
      },
      { status: 500, headers: errorHeaders }
    );
  }

  try {
    const token = await getAccessToken({ clientId, clientSecret, refreshToken });

    // A paused track still comes back here with is_playing false; podcasts and
    // ads have no track item and fall through to the last played track.
    const current = await spotifyGet<SpotifyCurrentlyPlaying>("currently-playing", token);
    let track = current?.item?.type === "track" ? current.item : undefined;
    const isPlaying = !!track && current?.is_playing === true;
    let playedAtUts: number | undefined;

    if (!track) {
      const recent = await spotifyGet<SpotifyRecentlyPlayed>("recently-played?limit=1", token);
      const last = recent?.items?.[0];
      track = last?.track;
      const playedAtMs = last?.played_at ? Date.parse(last.played_at) : NaN;
      playedAtUts = Number.isNaN(playedAtMs) ? undefined : Math.floor(playedAtMs / 1000);
    }

    if (!track?.name) {
      return Response.json(
        { ok: true, isPlaying: false },
        { status: 200, headers: cacheHeaders }
      );
    }

    return Response.json(
      {
        ok: true,
        isPlaying,
        title: track.name,
        artist: (track.artists ?? []).map((artist) => artist.name).filter(Boolean).join(", "),
        album: track.album?.name ?? "",
        trackUrl: track.external_urls?.spotify ?? "",
        imageUrl: pickImage(track),
        playedAtUts,
      },
      { status: 200, headers: cacheHeaders }
    );
  } catch (err) {
    const error = err instanceof UpstreamError ? err.message : "Failed to reach Spotify.";
    return Response.json({ ok: false, error }, { status: 502, headers: errorHeaders });
  }
}
