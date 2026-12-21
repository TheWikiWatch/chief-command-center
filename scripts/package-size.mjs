// A release refuses a package that grew a lot since the last one. From 0.1.57 to 0.1.62 every download carried a
// 601 MB build cache nobody noticed, because its name had changed and the package filter no longer matched it.
import { existsSync, readdirSync, statSync } from "node:fs";
import path from "node:path";

export const MAX_GROWTH = 0.1;
const NAME = /^Chief Command Center (\d+)\.(\d+)\.(\d+)\.appx$/;
const mb = (bytes) => `${Math.round(bytes / 1048576).toLocaleString("en-US")} MB`;
const order = (a, b) => a[0] - b[0] || a[1] - b[1] || a[2] - b[2];

/** The newest kept package older than `version`, or null when there is none. */
export function previousPackage(dir, version) {
  if (!existsSync(dir)) return null;
  const now = version.split(".").map(Number);
  const older = readdirSync(dir)
    .map((name) => ({ name, at: NAME.exec(name)?.slice(1).map(Number) }))
    .filter((p) => p.at && order(p.at, now) < 0)
    .sort((a, b) => order(b.at, a.at));
  return older.length ? { version: older[0].at.join("."), size: statSync(path.join(dir, older[0].name)).size } : null;
}

/** Why a package of `size` bytes is too much bigger than `before`; "" when it isn't. */
export function growth(size, before) {
  if (size <= before.size * (1 + MAX_GROWTH)) return "";
  return `The package is ${mb(size)}; ${before.version} was ${mb(before.size)}. Something new is in it: compare the two, and pass --allow-growth if it belongs there.`;
}
