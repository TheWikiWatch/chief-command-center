import { createHash, generateKeyPairSync, sign } from "node:crypto";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";

import { afterAll, beforeEach, describe, expect, it, vi } from "vitest";

import { folderSource } from "../src/release-source";
import { compareVersions, Updater, type Release, type UpdateState, type UpdaterDeps } from "../src/updater";

const { publicKey, privateKey } = generateKeyPairSync("ed25519");
const PUB = publicKey.export({ type: "spki", format: "der" }).toString("base64");
const other = generateKeyPairSync("ed25519");
const root = mkdtempSync(path.join(tmpdir(), "chief-updater-"));
afterAll(() => rmSync(root, { recursive: true, force: true }));

let feed: string;
let updates: string;
const pkg = Buffer.alloc(3 * 1024 * 1024 + 11, 7);

function publish(version: string, opts: { body?: Buffer; key?: typeof privateKey; tamper?: boolean; bytes?: number } = {}) {
  const body = opts.body ?? pkg;
  const file = `ChiefCommandCenter-${version}.msix`;
  writeFileSync(path.join(feed, file), body);
  const manifest = {
    format: "chief-release",
    format_version: 1,
    version,
    published: "2026-10-01T00:00:00Z",
    notes: "Fixes.",
    package: { file, bytes: opts.bytes ?? pkg.length, sha256: createHash("sha256").update(pkg).digest("hex") },
    hermes: { base_version: "2026.9.24", commit: "abc" },
    data: { schema: 1, min_reader: version },
  };
  let bytes = Buffer.from(JSON.stringify(manifest, null, 2));
  const sig = sign(null, bytes, opts.key ?? privateKey).toString("base64");
  if (opts.tamper) bytes = Buffer.from(bytes.toString().replace("Fixes.", "Fixes!"));
  writeFileSync(path.join(feed, "release.json"), bytes);
  writeFileSync(path.join(feed, "release.json.sig"), sig);
  return file;
}

function make(over: Partial<UpdaterDeps> = {}) {
  const log: string[] = [];
  const states: UpdateState[] = [];
  const updater = new Updater({
    source: () => folderSource(feed),
    currentVersion: "1.0.0",
    publicKey: PUB,
    updatesDir: updates,
    skipped: () => [],
    freeBytes: async () => 10e9,
    activeWork: async () => ({ busy: false, reasons: [] }),
    backup: async () => (log.push("backup"), { ok: true }),
    stopChief: async () => void log.push("stop"),
    handOff: async (file, _release, staged) => (log.push(`hand off ${path.basename(file)}${staged ? " (staged)" : ""}`), { ok: true, via: "helper" }),
    onState: (s) => states.push(s),
    ...over,
  });
  return { updater, log, states };
}

beforeEach(() => {
  feed = mkdtempSync(path.join(root, "feed-"));
  updates = path.join(mkdtempSync(path.join(root, "data-")), "updates");
});

describe("Updater", () => {
  it("offers a newer signed release, prepares it while Chief works (download, backup, stage), and restarts only on request", async () => {
    publish("1.1.0");
    const staged: string[] = [];
    const { updater, log, states } = make({
      stage: async (file, _r, onProgress) => {
        onProgress(40);
        onProgress(100);
        staged.push(path.basename(file));
        return { ok: true };
      },
    });
    const checked = await updater.check();
    expect(checked).toMatchObject({ status: "available", release: { version: "1.1.0", notes: "Fixes." } });
    const ready = await updater.prepare();
    expect(ready).toMatchObject({ status: "ready", staged: true });
    expect(readFileSync(path.join(updates, "ChiefCommandCenter-1.1.0.msix")).equals(pkg)).toBe(true);
    expect(staged).toEqual(["ChiefCommandCenter-1.1.0.msix"]);
    expect(states.some((s) => s.status === "preparing" && s.step === "stage" && s.pct === 100)).toBe(true);
    expect(log).toEqual(["backup"]); // Chief was never stopped while preparing
    await updater.restart();
    expect(log).toEqual(["backup", "stop", "hand off ChiefCommandCenter-1.1.0.msix (staged)"]);
    expect(updater.state).toMatchObject({ status: "restarting" });
  });

  it("a staging failure only costs time: the restart installs the whole package", async () => {
    publish("1.1.0");
    const { updater, log } = make({ stage: async () => ({ ok: false, error: "0x80073CF3" }) });
    await updater.check();
    expect(await updater.prepare()).toMatchObject({ status: "ready", staged: false });
    await updater.restart();
    expect(log.at(-1)).toBe("hand off ChiefCommandCenter-1.1.0.msix");
  });

  it("preparing again after a failed staging only stages again (the backup already ran)", async () => {
    publish("1.1.0");
    let tries = 0;
    const { updater, log } = make({ stage: async () => ((tries += 1), tries > 1 ? { ok: true } : { ok: false, error: "busy" }) });
    await updater.check();
    expect(await updater.prepare()).toMatchObject({ staged: false });
    expect(await updater.prepare()).toMatchObject({ status: "ready", staged: true });
    expect(log.filter((l) => l === "backup")).toHaveLength(1);
  });

  it("a check while an update is prepared (or preparing) keeps it; a newer release replaces it", async () => {
    publish("1.1.0");
    const { updater } = make();
    await updater.check();
    await updater.prepare();
    expect((await updater.check()).status).toBe("ready");
    publish("1.2.0");
    expect(await updater.check()).toMatchObject({ status: "available", release: { version: "1.2.0" } });
  });

  it("prepares once and restarts once, however many times they're asked for", async () => {
    publish("1.1.0");
    let release: () => void = () => undefined;
    const slowCheck = new Promise<void>((r) => (release = r));
    const { updater, log } = make({ activeWork: async () => (await slowCheck, { busy: false, reasons: [] }) });
    await updater.check();
    await Promise.all([updater.prepare(), updater.prepare()]); // the automatic prepare and a click
    const first = updater.restart();
    const second = updater.restart(); // a double click, or the same card in Settings
    release();
    await Promise.all([first, second]);
    expect(log.filter((l) => l.startsWith("hand off"))).toEqual(["hand off ChiefCommandCenter-1.1.0.msix"]);
    expect(log.filter((l) => l === "backup")).toHaveLength(1);
  });

  it("an update that didn't finish is reported at the next start, with the release to retry when it's kept", () => {
    const { updater } = make({ history: () => [{ version: "1.1.0" } as never] });
    expect(updater.noteFailedUpdate("The update to 1.1.0 didn't finish.", "1.1.0")).toMatchObject({ status: "error", release: { version: "1.1.0" } });
    expect(updater.noteFailedUpdate("The update to 0.9.0 didn't finish.", "0.9.0")).toEqual({ status: "error", error: "The update to 0.9.0 didn't finish." });
  });

  it("says up to date only after a successful check, and honours Skip this version", async () => {
    publish("1.0.0");
    expect((await make().updater.check()).status).toBe("up-to-date");
    publish("1.1.0");
    expect((await make({ skipped: () => ["1.1.0"] }).updater.check()).status).toBe("up-to-date");
  });

  it("offline: the check fails with the reason, never 'up to date'", async () => {
    feed = path.join(root, "unreachable-share");
    const state = await make().updater.check();
    expect(state).toEqual({ status: "error", error: expect.stringMatching(/isn't reachable/) });
  });

  it("a bad signature or a tampered manifest is refused before anything is downloaded", async () => {
    publish("1.1.0", { key: other.privateKey });
    expect(await make().updater.check()).toEqual({ status: "error", error: expect.stringMatching(/couldn't be verified/) });
    publish("1.1.0", { tamper: true });
    expect((await make().updater.check()).status).toBe("error");
    expect(existsSync(updates)).toBe(false);
  });

  it("a truncated download resumes; a package that doesn't match its checksum is deleted", async () => {
    const file = publish("1.1.0", { body: pkg.subarray(0, 1024 * 1024) });
    const { updater } = make();
    await updater.check();
    expect(await updater.download()).toEqual(expect.objectContaining({ status: "error", error: expect.stringMatching(/incomplete.*resumes/) }));
    expect(readFileSync(path.join(updates, `${file}.part`)).length).toBe(1024 * 1024);
    writeFileSync(path.join(feed, file), pkg); // the rest becomes available
    expect((await updater.download()).status).toBe("ready");

    const bad = Buffer.from(pkg);
    bad[bad.length - 1] ^= 1;
    rmSync(updates, { recursive: true, force: true });
    publish("1.1.0", { body: bad });
    const second = make().updater;
    await second.check();
    expect(await second.download()).toEqual(expect.objectContaining({ status: "error", error: expect.stringMatching(/didn't match its checksum.*deleted/) }));
    expect(existsSync(path.join(updates, file))).toBe(false);
    expect(existsSync(path.join(updates, `${file}.part`))).toBe(false);
  });

  it("a package larger than its description is refused", async () => {
    publish("1.1.0", { body: Buffer.concat([pkg, Buffer.alloc(10)]) });
    const { updater } = make();
    await updater.check();
    expect(await updater.download()).toEqual(expect.objectContaining({ status: "error", error: expect.stringMatching(/larger than/) }));
  });

  it("disk full: says how much space is needed and writes nothing", async () => {
    publish("1.1.0");
    const { updater } = make({ freeBytes: async () => 1_000_000 });
    await updater.check();
    expect(await updater.download()).toEqual(expect.objectContaining({ status: "error", error: expect.stringMatching(/needs about 4 MB/) }));
  });

  it("never interrupts a turn unless the owner says Restart now", async () => {
    publish("1.1.0");
    let busy = true;
    const { updater, log } = make({ activeWork: async () => ({ busy, reasons: busy ? ["Chief is writing a reply."] : [] }) });
    await updater.check();
    await updater.prepare();
    expect(await updater.restart()).toEqual(expect.objectContaining({ status: "busy", reasons: ["Chief is writing a reply."] }));
    expect(log).toEqual(["backup"]);
    await updater.restart(true);
    expect(log).toEqual(["backup", "stop", "hand off ChiefCommandCenter-1.1.0.msix"]);
    busy = false;
  });

  it("a failed backup stops the prepare; a restart that couldn't hand over brings Chief back", async () => {
    publish("1.1.0");
    const failing = make({ backup: async () => ({ ok: false, error: "disk full" }) });
    await failing.updater.check();
    expect(await failing.updater.prepare()).toEqual(expect.objectContaining({ status: "error", error: expect.stringMatching(/backup before it failed: disk full/) }));
    expect(failing.log).toEqual([]);
    const sentence = make({ backup: async () => ({ ok: false, error: "This PC ran out of memory." }) });
    await sentence.updater.check();
    expect(await sentence.updater.prepare()).toEqual(expect.objectContaining({ error: expect.stringMatching(/ran out of memory\.$/) }));
    const restarted: string[] = [];
    const refused = make({ handOff: async () => ({ ok: false, error: "Windows didn't start the installer." }), startChief: async () => void restarted.push("start") });
    await refused.updater.check();
    await refused.updater.prepare();
    expect(await refused.updater.restart()).toEqual(expect.objectContaining({ status: "error", error: "Windows didn't start the installer." }));
    // Chief was stopped for the restart, so it is started again.
    expect(refused.log).toEqual(["backup", "stop"]);
    expect(restarted).toEqual(["start"]);
    const thrown = make({ handOff: async () => { throw new Error("powershell missing"); }, startChief: async () => undefined });
    await thrown.updater.check();
    await thrown.updater.prepare();
    expect(await thrown.updater.restart()).toEqual(expect.objectContaining({ status: "error", error: "powershell missing" }));
  });

  it("reports download progress a few times a second, not once per chunk", async () => {
    publish("1.1.0");
    let t = 0;
    const { updater, states } = make({ now: () => (t += 10) });
    await updater.check();
    await updater.download();
    const progress = states.filter((s) => s.status === "downloading");
    expect(progress.length).toBeGreaterThan(1);
    expect(progress.length).toBeLessThan(12); // ~50 chunks of 64 KB, at most one report per 250 ms
    expect(progress.at(-1)).toMatchObject({ done: pkg.length, total: pkg.length });
  });

  it("going back and a background prepare take turns: the restart after going back is into the version gone back to", async () => {
    publish("1.2.0");
    const old = { ...JSON.parse(readFileSync(path.join(feed, "release.json"), "utf8")), version: "1.0.0", package: { file: "ChiefCommandCenter-1.0.0.msix", bytes: pkg.length, sha256: createHash("sha256").update(pkg).digest("hex") } } as Release;
    mkdirSync(updates, { recursive: true });
    writeFileSync(path.join(updates, old.package.file), pkg);
    let open!: () => void;
    const gate = new Promise<void>((r) => (open = r));
    const steps: string[] = [];
    const { updater, log } = make({
      currentVersion: "1.1.0",
      history: () => [old],
      // Going back backs up first (minutes on a large setup).
      backup: async (r) => {
        steps.push(`backup ${r.version}`);
        if (r.version === "1.0.0") await gate;
        return { ok: true };
      },
      stage: async (_file, r) => (steps.push(`stage ${r.version}`), { ok: true }),
    });
    const goingBack = updater.rollback("1.0.0");
    await vi.waitFor(() => expect(steps).toEqual(["backup 1.0.0"]), { timeout: 10_000 });
    // Meanwhile the daily check finds 1.2.0 and prepares it in the background.
    const daily = updater.check().then(() => updater.prepare());
    await new Promise((r) => setTimeout(r, 50));
    // Before: that prepare ran beside it (its download even pruned the package going back needs), and the restart
    // after going back took whatever had been staged last.
    expect(steps).toEqual(["backup 1.0.0"]);
    open();
    expect(await goingBack).toMatchObject({ status: "restarting", release: { version: "1.0.0" } });
    expect(steps).toEqual(["backup 1.0.0", "stage 1.0.0"]);
    expect(log.filter((l) => l.startsWith("hand off"))).toEqual(["hand off ChiefCommandCenter-1.0.0.msix (staged)"]);
    await daily;
    expect(steps).toEqual(["backup 1.0.0", "stage 1.0.0"]); // restarting: the check leaves it alone
  });

  it("a restart meant for one version refuses another in hand, and leaves that one offered", async () => {
    publish("1.1.0");
    const { updater, log } = make();
    await updater.check();
    await updater.prepare();
    expect(await updater.restart(false, "1.0.9")).toMatchObject({ status: "error", error: expect.stringMatching(/another update got ready/) });
    expect(updater.state).toMatchObject({ status: "ready", release: { version: "1.1.0" } });
    expect(log).toEqual(["backup"]);
  });

  it("a check waits while a prepare is under way", async () => {
    publish("1.1.0");
    let open!: () => void;
    const gate = new Promise<void>((r) => (open = r));
    const { updater } = make({ stage: async () => (await gate, { ok: true }) });
    await updater.check();
    const preparing = updater.prepare();
    await vi.waitFor(() => expect(updater.state).toMatchObject({ status: "preparing", step: "stage" }), { timeout: 10_000 });
    const checking = updater.check();
    let answered = false;
    void checking.then(() => (answered = true));
    await new Promise((r) => setTimeout(r, 30));
    expect(answered).toBe(false); // it takes its turn
    open();
    await preparing;
    expect(await checking).toMatchObject({ status: "ready", release: { version: "1.1.0" } });
  });

  it("compares versions numerically", () => {
    expect(compareVersions("1.10.0", "1.9.9")).toBe(1);
    expect(compareVersions("1.0.0", "1.0.0")).toBe(0);
    expect(compareVersions("0.9.0", "1.0.0")).toBe(-1);
    mkdirSync(updates, { recursive: true });
  });
});
