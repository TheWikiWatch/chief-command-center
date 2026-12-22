const bridgeGet = new Set(["health", "snapshot", "transcript", "approvals", "voice-config", "settings", "file", "preview", "thumb", "events", "push/vapidPublicKey", "push/subscriptions","setup/status", "setup/providers", "setup/models", "setup/second-brain", "voice/model", "persona", "persona/soul/version", "fleet", "fleet/models", "fleet/models/all", "fleet/effort", "fleet/helpers", "fleet/backup", "second-brain/routines", "usage", "about", "threads", "routines", "tools", "tools/abilities", "tools/setup", "pets/catalog", "connections", "background/tail", "app-look", "local-models", "local-models/catalog"]);
const bridgePost = new Set(["send", "stop", "steer", "queue", "retry", "take-back", "discard", "model-reset", "choice", "approve", "transcribe", "speak", "push/subscribe", "push/vapidPublicKey", "push/unsubscribe", "push/test", "setup/key", "setup/model", "setup/endpoint/check", "setup/endpoint/save", "setup/test", "report/draft", "setup/second-brain", "setup/second-brain/inspect", "setup/soul/seed", "voice/model/download", "voice/model/cancel", "voice/model/delete", "persona/soul", "persona/soul/restore", "persona/memory", "fleet/model", "fleet/effort", "fleet/helpers", "fleet/backup", "fleet/favorite", "fleet/retire", "fleet/restore", "fleet/archive/remove", "fleet/tools", "fleet/guards", "fleet/vault", "setup/key/remove", "clarify", "second-brain/routines", "profile/rename", "usage/budget", "threads", "threads/rename", "threads/archive", "threads/fresh", "routines", "routines/update", "routines/run", "routines/stop", "routines/delete", "tools/test", "tools/ability", "tools/setup", "connections/connect", "connections/cancel", "connections/disconnect", "connections/account/rename", "connections/account/remove", "connections/nous/start", "connections/nous/cancel", "connections/nous/signout", "background/steer", "background/stop", "app-look", "local-models/folder", "local-models/engine", "local-models/quickstart", "local-models/download", "local-models/pause", "local-models/resume", "local-models/remove", "local-models/activate", "local-models/server"]);
const bridgePatch = new Set(["settings", "tools"]);
// Routes with one id segment (`:id`: letters, digits, _ and -): a bot's look, photo, portrait and pet; pet pictures.
const bridgeTemplates = new Set(["GET look/:id", "POST look/:id", "PUT look/:id/avatar", "POST look/:id/portrait", "POST look/:id/pet", "GET pet/:id/sheet", "GET pets/thumb/:id", "GET connections/op/:id", "GET connections/nous/:id", "GET local-models/job/:id"]);
const opsGet = new Set(["health", "meta", "boards", "focus", "today", "pulse", "attention", "settings"]);

function templated(method: string, path: string[]): boolean {
  for (const template of bridgeTemplates) {
    const [want, route] = template.split(" ");
    const parts = route.split("/");
    if (want === method && parts.length === path.length && parts.every((part, i) => (part === ":id" ? /^[\w-]+$/.test(path[i]) : part === path[i]))) return true;
  }
  return false;
}

export function permittedOperation(service: "bridge" | "ops", method: string, path: string[]): boolean {
  if (!path.length || path.some(p => !p || p === "." || p === ".." || /[\\/?#%]/.test(p))) return false;
  const route = path.join("/");
  if (service === "ops") return method === "GET" ? opsGet.has(route) : method === "POST" ? route === "launch" : method === "PUT" && route === "settings";
  if (templated(method, path)) return true;
  if (method === "GET") return bridgeGet.has(route) || (path.length === 2 && ["profile", "avatar"].includes(path[0]) && /^[\w-]+$/.test(path[1]));
  if (method === "POST") return bridgePost.has(route);
  return method === "PATCH" && bridgePatch.has(route);
}

/**
 * Paths the proxy refuses before an older installed bridge sees them: the token,
 * Hermes SQLite files (state.db-wal holds recent chat) and NTFS stream paths (file::$DATA).
 * Network paths (\\host\share, //host/share) too: opening one makes Windows connect to that host with the owner's
 * sign-in, so a path written in a chat reply must never reach it. And NT-namespace paths (\\?\, \\.\, \??\), which
 * reach past the usual path rules (one of them can name a network share too).
 */
export function deniedFilePath(raw: string): boolean {
  if (/(^|[\\/])\.token(?:$|[\\/])/i.test(raw)) return true;
  if (/\.(db|sqlite3?)(-wal|-shm|-journal)?$/i.test(raw)) return true;
  if (/^[\\/]{2}|^[\\/]\?\?[\\/]/.test(raw)) return true;
  return raw.replace(/^[A-Za-z]:/, "").includes(":");
}

/** Browser writes must carry the exact origin of the addressed dashboard host. */
export function validMutationOrigin(headers: Headers, requestUrl: string): boolean {
  if (headers.get("sec-fetch-site") === "cross-site") return false;
  const raw = headers.get("origin");
  if (!raw || raw === "null") return false;
  try {
    const origin = new URL(raw);
    const target = new URL(requestUrl);
    const host = headers.get("host") || target.host;
    const local = /^(localhost|127\.0\.0\.1|\[::1\])(?::\d+)?$/i.test(host);
    return origin.origin === raw && origin.host.toLowerCase() === host.toLowerCase() &&
      (local ? ["http:", "https:"].includes(origin.protocol) : origin.protocol === "https:");
  } catch { return false; }
}

/**
 * The security headers of every answer from a file route (a vault file; the bridge's files, previews and thumbnails).
 * next.config.ts leaves those routes out of its app-wide set, because Next sets a config header before the route
 * runs and keeps it over the route's own: under it, a file's sandbox never reached the browser. So these routes set
 * the whole set themselves. Anything opened as a page is sandboxed (no scripts, an origin of its own) and can't be
 * framed. A PDF needs the browser's viewer, which a sandbox turns off, and the Vault shows it in a frame of its own.
 */
export function fileSecurityHeaders(headers: Headers): void {
  const pdf = (headers.get("content-type") || "").split(";")[0].trim().toLowerCase() === "application/pdf";
  headers.set("Content-Security-Policy", pdf ? "frame-ancestors 'self'" : "sandbox; default-src 'none'; img-src 'self' data:; media-src 'self'; style-src 'unsafe-inline'; frame-ancestors 'none'");
  headers.set("X-Frame-Options", pdf ? "SAMEORIGIN" : "DENY");
  headers.set("X-Content-Type-Options", "nosniff");
  headers.set("Referrer-Policy", "no-referrer");
  headers.set("Cross-Origin-Resource-Policy", "same-origin");
}

export function protectFileHeaders(headers: Headers, route = "file"): void {
  // Originals are never cached on the phone. Thumbnails are small derived frames, so a
  // PWA relaunch should not refetch every video poster in the history.
  headers.set("Cache-Control", route === "thumb" ? "private, max-age=3600" : "private, no-store");
  const type = (headers.get("content-type") || "").split(";")[0].toLowerCase();
  const inline = /^(image\/(png|jpeg|gif|webp|bmp)|audio\/[\w.+-]+|video\/[\w.+-]+|application\/pdf)$/.test(type);
  if (!inline) headers.set("Content-Disposition", (headers.get("content-disposition") || "attachment").replace(/^inline/i, "attachment"));
}
