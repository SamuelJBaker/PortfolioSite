// One-time Spotify authorisation for /api/now-playing.
//
// Usage: node scripts/spotify-auth.mjs
//
// Reads SPOTIFY_CLIENT_ID and SPOTIFY_CLIENT_SECRET from .dev.vars, opens the
// Spotify consent page, and writes SPOTIFY_REFRESH_TOKEN back into .dev.vars.
// The token is never printed. Spotify refresh tokens last 180 days, so rerun
// this when the card stops updating. The redirect URI below must be registered
// on the Spotify app exactly as written.

import { spawn } from "node:child_process";
import { randomBytes } from "node:crypto";
import { readFileSync, writeFileSync } from "node:fs";
import { createServer } from "node:http";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const PORT = 8888;
const REDIRECT_URI = `http://127.0.0.1:${PORT}/callback`;
const SCOPES = "user-read-currently-playing user-read-recently-played";
const VARS_PATH = join(dirname(fileURLToPath(import.meta.url)), "..", ".dev.vars");
const TIMEOUT_MS = 5 * 60 * 1000;

function readVars() {
  const vars = {};
  for (const line of readFileSync(VARS_PATH, "utf8").split(/\r?\n/)) {
    const match = /^([A-Z0-9_]+)=(.*)$/.exec(line.trim());
    if (match) vars[match[1]] = match[2];
  }
  return vars;
}

function saveRefreshToken(token) {
  const lines = readFileSync(VARS_PATH, "utf8")
    .split(/\r?\n/)
    .filter((line) => line && !line.startsWith("SPOTIFY_REFRESH_TOKEN="));
  lines.push(`SPOTIFY_REFRESH_TOKEN=${token}`);
  writeFileSync(VARS_PATH, lines.join("\n") + "\n");
}

const { SPOTIFY_CLIENT_ID: clientId, SPOTIFY_CLIENT_SECRET: clientSecret } = readVars();
if (!clientId || !clientSecret) {
  console.error("Missing SPOTIFY_CLIENT_ID or SPOTIFY_CLIENT_SECRET in .dev.vars.");
  process.exit(1);
}

const state = randomBytes(16).toString("hex");
const authorizeUrl = new URL("https://accounts.spotify.com/authorize");
authorizeUrl.searchParams.set("client_id", clientId);
authorizeUrl.searchParams.set("response_type", "code");
authorizeUrl.searchParams.set("redirect_uri", REDIRECT_URI);
authorizeUrl.searchParams.set("scope", SCOPES);
authorizeUrl.searchParams.set("state", state);

function finish(res, code, message) {
  res.writeHead(code === 0 ? 200 : 400, { "Content-Type": "text/plain" });
  res.end(message + " You can close this tab.");
  console.log(message);
  server.close();
  process.exit(code);
}

const server = createServer(async (req, res) => {
  const url = new URL(req.url ?? "/", REDIRECT_URI);
  if (url.pathname !== "/callback") {
    res.writeHead(404).end();
    return;
  }
  if (url.searchParams.get("state") !== state) {
    finish(res, 1, "State mismatch; nothing was saved.");
    return;
  }
  const code = url.searchParams.get("code");
  if (!code) {
    finish(res, 1, `Spotify returned an error: ${url.searchParams.get("error") ?? "unknown"}.`);
    return;
  }

  try {
    const tokenRes = await fetch("https://accounts.spotify.com/api/token", {
      method: "POST",
      headers: {
        Authorization: `Basic ${Buffer.from(`${clientId}:${clientSecret}`).toString("base64")}`,
        "Content-Type": "application/x-www-form-urlencoded",
      },
      body: new URLSearchParams({
        grant_type: "authorization_code",
        code,
        redirect_uri: REDIRECT_URI,
      }),
    });
    const json = await tokenRes.json();
    if (!tokenRes.ok || !json.refresh_token) {
      finish(res, 1, `Token exchange failed (HTTP ${tokenRes.status}: ${json.error ?? "no refresh token"}).`);
      return;
    }
    saveRefreshToken(json.refresh_token);
    finish(res, 0, `Saved SPOTIFY_REFRESH_TOKEN to .dev.vars (scopes: ${json.scope}).`);
  } catch (err) {
    finish(res, 1, `Token exchange failed: ${err instanceof Error ? err.message : "unknown error"}.`);
  }
});

server.listen(PORT, "127.0.0.1", () => {
  console.log("Open this URL to authorise (trying to open your browser):\n");
  console.log(authorizeUrl.toString() + "\n");
  spawn("xdg-open", [authorizeUrl.toString()], { stdio: "ignore", detached: true })
    .on("error", () => {})
    .unref();
});

setTimeout(() => {
  console.error("Timed out waiting for the Spotify callback.");
  process.exit(1);
}, TIMEOUT_MS).unref();
