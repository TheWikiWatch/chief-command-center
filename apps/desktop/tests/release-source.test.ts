import { createHash, generateKeyPairSync, sign } from "node:crypto";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";

import { afterAll, describe, expect, it } from "vitest";

import { builtInFeed, builtInReportEmail, effectiveFeed, feedStatus, githubSource, MAX_REDIRECTS, newestRelease, parseGithub, sameFeed } from "../src/release-source";
import { Updater } from "../src/updater";

describe("the update source a build carries", () => {
  const dir = mkdtempSync(path.join(tmpdir(), "chief-feed-"));
  afterAll(() => rmSync(dir, { recursive: true, force: true }));

  it("reads chiefUpdateFeed from the packaged package.json, and is empty without one", () => {
    expect(builtInFeed(dir)).toBe("");
    writeFileSync(path.join(dir, "package.json"), JSON.stringify({ name: "x" }));
    expect(builtInFeed(dir)).toBe("");
    writeFileSync(path.join(dir, "package.json"), JSON.stringify({ chiefUpdateFeed: " github:me/chief-releases " }));
    expect(builtInFeed(dir)).toBe("github:me/chief-releases");
  });

  it("lets a source saved in Settings win, and falls back to the built-in one when it is cleared", () => {
    expect(effectiveFeed("E:\\ChiefReleases", "github:me/chief-releases")).toBe("E:\\ChiefReleases");
    expect(effectiveFeed("  ", "github:me/chief-releases")).toBe("github:me/chief-releases");
    expect(effectiveFeed("", "")).toBe("");
  });

  it("reports whether the effective source differs from the built-in default", () => {
    expect(feedStatus("", "github:me/chief-releases")).toEqual({ feed: "github:me/chief-releases", custom: false, defaultFeed: "github:me/chief-releases" });
    expect(feedStatus("github:me/chief-releases", "github:me/chief-releases").custom).toBe(false);
    expect(feedStatus("https://github.com/ME/chief-releases/", "github:me/chief-releases").custom).toBe(false);
    expect(feedStatus("github:other/releases", "github:me/chief-releases")).toEqual({ feed: "github:other/releases", custom: true, defaultFeed: "github:me/chief-releases" });
    expect(feedStatus("E:\\ChiefReleases", "github:me/chief-releases")).toEqual({ feed: "E:\\ChiefReleases", custom: true, defaultFeed: "github:me/chief-releases" });
    expect(feedStatus("", "")).toEqual({ feed: "", custom: true, defaultFeed: "" });
    expect(sameFeed("github:me/r", "https://github.com/me/r.git")).toBe(true);
    expect(sameFeed("github:me/r", "github:other/r")).toBe(false);
  });
});

describe("parseGithub", () => {
  it("reads owner/repo from the forms the Settings field accepts, and nothing else", () => {
    expect(parseGithub("github:me/chief-releases")).toEqual({ owner: "me", repo: "chief-releases" });
    expect(parseGithub("https://github.com/me/chief-releases.git")).toEqual({ owner: "me", repo: "chief-releases" });
    expect(parseGithub(" https://github.com/me/chief-releases/ ")).toEqual({ owner: "me", repo: "chief-releases" });
    expect(parseGithub("E:\\ChiefReleases")).toBeNull();
    expect(parseGithub("https://example.com/me/repo")).toBeNull();
  });
});

/** A tiny fake GitHub: the latest release's assets, served through a redirect to a download host. */
function fakeGithub(files: Record<string, Buffer>, opts: { status?: number } = {}) {
  const calls: { url: string; auth: string | null; range: string | null }[] = [];
  const ids = Object.keys(files);
  const impl = (async (input: string | URL, init?: RequestInit) => {
    const url = String(input);
    const headers = new Headers(init?.headers);
    calls.push({ url, auth: headers.get("authorization"), range: headers.get("range") });
    if (opts.status) return new Response("no", { status: opts.status });
    if (url.endsWith("/releases/latest")) return Response.json({ assets: ids.map((name, id) => ({ id, name })) });
    const asset = /\/releases\/assets\/(\d+)$/.exec(url);
    if (asset) return new Response(null, { status: 302, headers: { location: `https://objects.example/${asset[1]}` } });
    const blob = /^https:\/\/objects\.example\/(\d+)$/.exec(url);
    if (blob) {
      const body = files[ids[Number(blob[1])]];
      const range = headers.get("range");
      if (range) {
        const start = Number(/bytes=(\d+)-/.exec(range)![1]);
        return new Response(body.subarray(start), { status: 206 });
      }
      return new Response(body, { status: 200 });
    }
    return new Response("?", { status: 404 });
  }) as typeof fetch;
  return { impl, calls };
}

describe("githubSource", () => {
  it("reads the latest release's files with the key, and never sends the key to the download host", async () => {
    const gh = fakeGithub({ "release.json": Buffer.from("{}"), "pkg.msix": Buffer.from("0123456789") });
    const src = githubSource("me", "chief-releases", "github_pat_x", gh.impl);
    await src.refresh();
    expect((await src.read("release.json")).toString()).toBe("{}");
    const tail = await src.open("pkg.msix", 4);
    const chunks: Buffer[] = [];
    for await (const c of tail) chunks.push(Buffer.from(c as Uint8Array));
    expect(Buffer.concat(chunks).toString()).toBe("456789");
    expect(gh.calls.filter((c) => c.url.startsWith("https://api.github.com")).every((c) => c.auth === "Bearer github_pat_x")).toBe(true);
    expect(gh.calls.filter((c) => c.url.startsWith("https://objects.example")).every((c) => c.auth === null)).toBe(true);
    expect(gh.calls.at(-1)?.range).toBe("bytes=4-");
  });

  it("says plainly when the key is refused or the repository can't be read", async () => {
    await expect(githubSource("me", "r", "old", fakeGithub({}, { status: 401 }).impl).refresh()).rejects.toThrow(/expired or been revoked/);
    await expect(githubSource("me", "r", "k", fakeGithub({}, { status: 404 }).impl).refresh()).rejects.toThrow(/wasn't found, or the key can't read it/);
    const empty = githubSource("me", "r", "k", fakeGithub({}).impl);
    await empty.refresh();
    await expect(empty.read("release.json")).rejects.toThrow(/has no release.json/);
  });
});

describe("early updates (the owner's soak)", () => {
  const rel = (tag: string, extra: Record<string, unknown> = {}, names = ["release.json", "release.json.sig"]) => ({ tag_name: tag, assets: names.map((name, id) => ({ id, name })), ...extra });

  it("takes the highest published version with a release description, prereleases included, drafts never", () => {
    expect(newestRelease([rel("v0.1.30"), rel("v0.1.31", { prerelease: true }), rel("v0.1.32", { draft: true }), rel("v0.1.33", {}, ["notes.txt"])])?.tag_name).toBe("v0.1.31");
    expect(newestRelease([rel("v0.1.9"), rel("v0.1.10")])?.tag_name).toBe("v0.1.10"); // numeric, not text, order
    expect(newestRelease([])).toBeNull();
  });

  it("reads the release list only when early updates are on; otherwise /releases/latest, which skips prereleases", async () => {
    const urls: string[] = [];
    const impl = (async (input: string | URL) => {
      const url = String(input);
      urls.push(url);
      if (url.endsWith("/releases?per_page=20")) return Response.json([rel("v0.1.30"), rel("v0.1.31", { prerelease: true })]);
      if (url.endsWith("/releases/latest")) return Response.json(rel("v0.1.30"));
      return new Response("?", { status: 404 });
    }) as typeof fetch;
    let early = false;
    const src = githubSource("me", "r", "k", impl, { early: () => early });
    await src.refresh();
    early = true;
    await src.refresh();
    expect(urls).toEqual(["https://api.github.com/repos/me/r/releases/latest", "https://api.github.com/repos/me/r/releases?per_page=20"]);
  });
});

describe("Updater with a GitHub source", () => {
  const root = mkdtempSync(path.join(tmpdir(), "chief-gh-updater-"));
  afterAll(() => rmSync(root, { recursive: true, force: true }));

  it("offers, downloads and verifies a release from the private repository", async () => {
    const { publicKey, privateKey } = generateKeyPairSync("ed25519");
    const pkg = Buffer.alloc(1024 * 1024 + 3, 9);
    const manifest = Buffer.from(
      JSON.stringify({
        format: "chief-release", format_version: 1, version: "2.0.0", published: "2026-10-01T00:00:00Z", notes: "New.",
        package: { file: "Chief-2.0.0.appx", bytes: pkg.length, sha256: createHash("sha256").update(pkg).digest("hex") },
        hermes: { base_version: "2026.9.24", commit: "abc" }, data: { schema: 1, min_reader: "2.0.0" },
      }),
    );
    const gh = fakeGithub({ "release.json": manifest, "release.json.sig": Buffer.from(sign(null, manifest, privateKey).toString("base64")), "Chief-2.0.0.appx": pkg });
    const updater = new Updater({
      source: () => githubSource("me", "chief-releases", "k", gh.impl),
      currentVersion: "1.0.0",
      publicKey: publicKey.export({ type: "spki", format: "der" }).toString("base64"),
      updatesDir: path.join(root, "updates"),
      skipped: () => [],
      freeBytes: async () => 10e9,
      activeWork: async () => ({ busy: false, reasons: [] }),
      backup: async () => ({ ok: true }),
      stopChief: async () => undefined,
      handOff: async () => ({ ok: true, via: "helper" }),
    });
    expect((await updater.check()).status).toBe("available");
    const ready = await updater.prepare();
    expect(ready.status === "error" ? ready.error : ready.status).toBe("ready");
    if (ready.status === "ready") expect(readFileSync(ready.file).equals(pkg)).toBe(true);
  });

  it("offers, downloads and verifies a release from a public repository without a key", async () => {
    const { publicKey, privateKey } = generateKeyPairSync("ed25519");
    const pkg = Buffer.alloc(64 * 1024 + 5, 7);
    const manifest = Buffer.from(
      JSON.stringify({
        format: "chief-release", format_version: 1, version: "2.1.0", published: "2026-10-02T00:00:00Z", notes: "Public.",
        package: { file: "Chief-2.1.0.appx", bytes: pkg.length, sha256: createHash("sha256").update(pkg).digest("hex") },
        hermes: { base_version: "2026.9.24", commit: "abc" }, data: { schema: 1, min_reader: "2.1.0" },
      }),
    );
    const gh = fakeGithub({ "release.json": manifest, "release.json.sig": Buffer.from(sign(null, manifest, privateKey).toString("base64")), "Chief-2.1.0.appx": pkg });
    const updater = new Updater({
      source: () => githubSource("me", "chief-releases", "", gh.impl),
      currentVersion: "1.0.0",
      publicKey: publicKey.export({ type: "spki", format: "der" }).toString("base64"),
      updatesDir: path.join(root, "updates-public"),
      skipped: () => [],
      freeBytes: async () => 10e9,
      activeWork: async () => ({ busy: false, reasons: [] }),
      backup: async () => ({ ok: true }),
      stopChief: async () => undefined,
      handOff: async () => ({ ok: true, via: "helper" }),
    });
    expect((await updater.check()).status).toBe("available");
    const ready = await updater.prepare();
    expect(ready.status === "error" ? ready.error : ready.status).toBe("ready");
    if (ready.status === "ready") expect(readFileSync(ready.file).equals(pkg)).toBe(true);
    expect(gh.calls.every((c) => c.auth === null)).toBe(true);
  });
});

it("a public release repository is read without a key, and no Authorization header is sent", async () => {
  const gh = fakeGithub({ "release.json": Buffer.from("{}") });
  const src = githubSource("me", "chief-releases", "", gh.impl);
  await src.refresh();
  expect((await src.read("release.json")).toString()).toBe("{}");
  expect(gh.calls.length).toBeGreaterThan(0);
  expect(gh.calls.every((c) => c.auth === null)).toBe(true);
});

describe("a download's redirects", () => {
  const link = "https://github.com/me/r/releases/download/v1/pkg.msix";
  /** The release's download link, then a redirect to each of `chain` in turn, the last one answering with the file. */
  function redirecting(chain: string[]) {
    const seen: string[] = [];
    const impl = (async (input: string | URL) => {
      const url = String(input);
      seen.push(url);
      if (url.endsWith("/releases/latest")) return Response.json({ assets: [{ id: 0, name: "pkg.msix", browser_download_url: link }] });
      const next = url === link ? 0 : chain.indexOf(url) + 1;
      return next < chain.length ? new Response(null, { status: 302, headers: { location: chain[next] } }) : new Response("package bytes", { status: 200 });
    }) as typeof fetch;
    return { impl, seen };
  }
  const read = async (chain: string[]) => {
    const gh = redirecting(chain);
    const src = githubSource("me", "r", "", gh.impl);
    await src.refresh();
    return { body: src.read("pkg.msix").then((b) => b.toString()), seen: gh.seen };
  };
  const hops = (n: number) => Array.from({ length: n }, (_, i) => `https://objects.example/hop-${i}`);

  it(`follows up to ${MAX_REDIRECTS}, all https`, async () => {
    expect(await (await read(hops(MAX_REDIRECTS))).body).toBe("package bytes");
  });

  it("refuses one more, and any that leaves https, before fetching it", async () => {
    // Before: redirects were followed without end, to any scheme the fetch would take.
    await expect((await read(hops(MAX_REDIRECTS + 1))).body).rejects.toThrow(/redirected too many times/);
    const plain = await read(["https://objects.example/a", "http://objects.example/b"]);
    await expect(plain.body).rejects.toThrow(/away from https/);
    expect(plain.seen).not.toContain("http://objects.example/b");
    await expect((await read(["file:///C:/Windows/win.ini"])).body).rejects.toThrow(/away from https/);
  });
});

it("without a key, a private or missing repository and the rate limit are explained", async () => {
  await expect(githubSource("me", "r", "", fakeGithub({}, { status: 404 }).impl).refresh()).rejects.toThrow(/or is private \(then it needs an update key/);
  await expect(githubSource("me", "r", "", fakeGithub({}, { status: 403 }).impl).refresh()).rejects.toThrow(/limit for checks without a key/);
});

describe("the report address a build carries", () => {
  const dir = mkdtempSync(path.join(tmpdir(), "chief-report-"));
  afterAll(() => rmSync(dir, { recursive: true, force: true }));

  it("reads chiefReportEmail from the packaged package.json, and ignores anything that isn't an address", () => {
    expect(builtInReportEmail(dir)).toBe("");
    writeFileSync(path.join(dir, "package.json"), JSON.stringify({ chiefReportEmail: " dev@example.com " }));
    expect(builtInReportEmail(dir)).toBe("dev@example.com");
    writeFileSync(path.join(dir, "package.json"), JSON.stringify({ chiefReportEmail: "not an address" }));
    expect(builtInReportEmail(dir)).toBe("");
  });
});
