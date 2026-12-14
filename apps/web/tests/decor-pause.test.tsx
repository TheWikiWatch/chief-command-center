import { readdirSync, readFileSync, statSync } from "node:fs";
import path from "node:path";

import { act, cleanup, render } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AnimatedBeam } from "@/components/beams";
import { BotFace } from "@/components/bot-face";
import { RecordingBar } from "@/components/chat/recording-bar";
import { Starfield } from "@/components/fleet/starfield";
import { FxRoot } from "@/components/fx-root";
import { OrbitSpace } from "@/components/orbit-space";
import { useFaceClock } from "@/lib/face-clock";

const shader = vi.hoisted(() => ({ speeds: [] as number[] }));
vi.mock("@paper-design/shaders-react", () => ({
  GodRays: ({ speed }: { speed: number }) => {
    shader.speeds.push(speed);
    return null;
  },
}));

const WEB_ROOT = path.join(__dirname, "..");

function walkSources(dir: string, exts: RegExp, out: string[] = []): string[] {
  for (const name of readdirSync(dir)) {
    const full = path.join(dir, name);
    if (statSync(full).isDirectory()) walkSources(full, exts, out);
    else if (exts.test(name)) out.push(full);
  }
  return out;
}

function setVisibility(state: DocumentVisibilityState) {
  Object.defineProperty(document, "visibilityState", { configurable: true, value: state });
  document.dispatchEvent(new Event("visibilitychange"));
}

afterEach(() => {
  cleanup();
  setVisibility("visible");
  act(() => void window.dispatchEvent(new Event("focus")));
  delete document.documentElement.dataset.decor;
  shader.speeds.length = 0;
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function stubRaf() {
  let nextId = 1;
  const pending = new Map<number, FrameRequestCallback>();
  vi.stubGlobal("requestAnimationFrame", (cb: FrameRequestCallback) => {
    const id = nextId++;
    pending.set(id, cb);
    return id;
  });
  vi.stubGlobal("cancelAnimationFrame", (id: number) => {
    pending.delete(id);
  });
  return {
    count: () => pending.size,
    runFrames(n: number, stepMs = 40) {
      for (let i = 0; i < n; i++) {
        const batch = [...pending.entries()];
        pending.clear();
        for (const [, cb] of batch) cb(performance.now() + (i + 1) * stepMs);
      }
    },
  };
}

function mockCanvas2d() {
  const ctx = {
    setTransform: vi.fn(),
    clearRect: vi.fn(),
    beginPath: vi.fn(),
    arc: vi.fn(),
    roundRect: vi.fn(),
    fill: vi.fn(),
    globalAlpha: 1,
    fillStyle: "",
  };
  return vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(ctx as unknown as CanvasRenderingContext2D);
}

it("the decorative animations hold still while the window is in the background, and resume in front", () => {
  render(
    <FxRoot>
      <span className="shimmer-text">Thinking</span>
    </FxRoot>,
  );
  const root = document.documentElement;
  expect(root.dataset.decor).toBeUndefined();
  act(() => void window.dispatchEvent(new Event("blur")));
  expect(root.dataset.decor).toBe("paused");
  act(() => void window.dispatchEvent(new Event("focus")));
  expect(root.dataset.decor).toBeUndefined();
});

it("a window that opened behind another one starts with the decorative animations held still", () => {
  const hasFocus = vi.spyOn(document, "hasFocus").mockReturnValue(false);
  try {
    render(
      <FxRoot>
        <span className="shimmer-text">Thinking</span>
      </FxRoot>,
    );
    expect(document.documentElement.dataset.decor).toBe("paused");
    act(() => void window.dispatchEvent(new Event("focus")));
    expect(document.documentElement.dataset.decor).toBeUndefined();
  } finally {
    hasFocus.mockRestore();
  }
});

it("hiding the document pauses decorative animations even without a blur event, and stays paused if unfocused on return", () => {
  render(
    <FxRoot>
      <span className="shimmer-text">Thinking</span>
    </FxRoot>,
  );
  expect(document.documentElement.dataset.decor).toBeUndefined();
  act(() => setVisibility("hidden"));
  expect(document.documentElement.dataset.decor).toBe("paused");
  const hasFocus = vi.spyOn(document, "hasFocus").mockReturnValue(false);
  try {
    act(() => setVisibility("visible"));
    expect(document.documentElement.dataset.decor).toBe("paused");
  } finally {
    hasFocus.mockRestore();
  }
  act(() => setVisibility("visible"));
  expect(document.documentElement.dataset.decor).toBeUndefined();
});

it("the chief's orbiting dots spin only while they show (celebrating)", () => {
  const css = readFileSync(path.join(WEB_ROOT, "app", "globals.css"), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
  const rule = (selector: string) => css.match(new RegExp(`(?:^|\\n)${selector.replace(/[.[\]="]/g, "\\$&")} \\{([^}]*)\\}`))?.[1] ?? "";
  expect(rule(".pr-orbit")).toMatch(/opacity: 0;/);
  expect(rule(".pr-orbit")).toMatch(/animation-play-state: paused;/);
  expect(rule('.presence[data-mood="celebrating"] .pr-orbit')).toMatch(/animation-play-state: running;/);
});

it("the team's light rays stop drawing while the window is in the background", () => {
  render(<OrbitSpace reduced={false} />);
  expect(shader.speeds.at(-1)).toBeGreaterThan(0);
  act(() => void window.dispatchEvent(new Event("blur")));
  expect(shader.speeds.at(-1)).toBe(0);
  act(() => void window.dispatchEvent(new Event("focus")));
  expect(shader.speeds.at(-1)).toBeGreaterThan(0);
});

it("the team's light rays start paused from the very first render when the window opens unfocused", () => {
  const hasFocus = vi.spyOn(document, "hasFocus").mockReturnValue(false);
  try {
    render(<OrbitSpace reduced={false} />);
    expect(shader.speeds).toEqual([0]);
    act(() => void window.dispatchEvent(new Event("focus")));
    expect(shader.speeds.at(-1)).toBeGreaterThan(0);
  } finally {
    hasFocus.mockRestore();
  }
});

describe("dynamic rAF pause and resume on blur", () => {
  it("starfield stops scheduling frames on blur, starts paused when unfocused, and resumes on focus", () => {
    const raf = stubRaf();
    mockCanvas2d();
    render(<Starfield count={12} />);
    act(() => raf.runFrames(3));
    expect(raf.count()).toBe(1);

    act(() => void window.dispatchEvent(new Event("blur")));
    // One static frame may be painted on pause, after which zero frames remain scheduled.
    act(() => raf.runFrames(3));
    expect(raf.count()).toBe(0);

    act(() => void window.dispatchEvent(new Event("focus")));
    act(() => raf.runFrames(2));
    expect(raf.count()).toBe(1);
    cleanup();

    // Unfocused boot: never starts a continuous rAF loop.
    const hasFocus = vi.spyOn(document, "hasFocus").mockReturnValue(false);
    try {
      render(<Starfield count={12} />);
      act(() => raf.runFrames(3));
      expect(raf.count()).toBe(0);
      act(() => void window.dispatchEvent(new Event("focus")));
      act(() => raf.runFrames(2));
      expect(raf.count()).toBe(1);
    } finally {
      hasFocus.mockRestore();
    }
  });

  it("idle faces and decorative face-clock listeners hold still in the background even when another face is busy", () => {
    const raf = stubRaf();
    let idleTicks = 0;
    function IdleOrbitProbe() {
      const ref = { current: document.body };
      useFaceClock(ref, () => {
        idleTicks++;
      });
      return null;
    }
    render(
      <>
        <IdleOrbitProbe />
        <BotFace name="busy-bot" profileId="busy-bot" shape="triangle" size={48} ring="working" />
      </>,
    );
    act(() => raf.runFrames(3));
    expect(idleTicks).toBeGreaterThan(1);

    act(() => void window.dispatchEvent(new Event("blur")));
    const ticksAtBlur = idleTicks;
    const body = document.querySelector("svg g") as SVGGElement;
    const before = body.getAttribute("transform");
    act(() => raf.runFrames(20));
    expect(raf.count()).toBe(1);
    expect(body.getAttribute("transform")).not.toBe(before);
    expect(idleTicks).toBe(ticksAtBlur);

    act(() => void window.dispatchEvent(new Event("focus")));
    act(() => raf.runFrames(3));
    expect(idleTicks).toBeGreaterThan(ticksAtBlur);
  });

  it("idle faces mounted behind another window schedule zero frames until focused", () => {
    const raf = stubRaf();
    const hasFocus = vi.spyOn(document, "hasFocus").mockReturnValue(false);
    try {
      render(<BotFace name="idle-bot" profileId="idle-bot" shape="circle" size={48} />);
      act(() => raf.runFrames(3));
      expect(raf.count()).toBe(0);
      act(() => void window.dispatchEvent(new Event("focus")));
      expect(raf.count()).toBe(1);
    } finally {
      hasFocus.mockRestore();
    }
  });

  it("blob faces mark busy moods so blobatar/motion.css pauses idle faces and keeps busy ones moving", () => {
    const { container, rerender } = render(<BotFace name="Chief" profileId="chief" shape="blobatar:seed:hexagon" size={48} mood="idle" />);
    expect(container.querySelector('[data-face-busy="true"]')).toBeNull();
    for (const mood of ["thinking", "working", "speaking", "listening", "celebrating"] as const) {
      rerender(<BotFace name="Chief" profileId="chief" shape="blobatar:seed:hexagon" size={48} mood={mood} />);
      expect(container.querySelector('[data-face-busy="true"]')).not.toBeNull();
    }
    for (const mood of ["idle", "waiting", "failed", "asleep"] as const) {
      rerender(<BotFace name="Chief" profileId="chief" shape="blobatar:seed:hexagon" size={48} mood={mood} />);
      expect(container.querySelector('[data-face-busy="true"]')).toBeNull();
    }
  });

  it("recording waveform pauses its rAF loop on blur, starts paused unfocused, and resumes on focus", () => {
    const raf = stubRaf();
    mockCanvas2d();
    render(<RecordingBar cancelling={false} dragX={0} />);
    expect(raf.count()).toBe(1);
    act(() => raf.runFrames(2));
    expect(raf.count()).toBe(1);

    act(() => void window.dispatchEvent(new Event("blur")));
    expect(raf.count()).toBe(0);
    act(() => raf.runFrames(2));
    expect(raf.count()).toBe(0);

    act(() => void window.dispatchEvent(new Event("focus")));
    expect(raf.count()).toBe(1);
    cleanup();

    const hasFocus = vi.spyOn(document, "hasFocus").mockReturnValue(false);
    try {
      render(<RecordingBar cancelling={false} dragX={0} />);
      expect(raf.count()).toBe(0);
      act(() => void window.dispatchEvent(new Event("focus")));
      expect(raf.count()).toBe(1);
    } finally {
      hasFocus.mockRestore();
    }
  });

  it("animated beam uses the shared face clock with no unpausable SVG SMIL <animate> tag", () => {
    const raf = stubRaf();
    const a = { current: document.createElement("div") };
    const b = { current: document.createElement("div") };
    const c = { current: document.createElement("div") };
    const { container } = render(<AnimatedBeam containerRef={c} fromRef={a} toRef={b} />);
    expect(container.querySelector("animate")).toBeNull();
    act(() => void window.dispatchEvent(new Event("blur")));
    act(() => raf.runFrames(2));
    expect(raf.count()).toBe(0);
  });
});

describe("static audit: every infinite CSS animation, Tailwind animate-* utility, SMIL tag, and rAF loop is covered", () => {
  const globalsCss = readFileSync(path.join(WEB_ROOT, "app", "globals.css"), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");

  /** Split a CSS selector list on top-level commas, ignoring commas inside :is(...) / :not(...) / :has(...). */
  function splitSelectors(selGroup: string): string[] {
    const parts: string[] = [];
    let depth = 0;
    let start = 0;
    for (let i = 0; i < selGroup.length; i++) {
      const ch = selGroup[i];
      if (ch === "(") depth++;
      else if (ch === ")" && depth > 0) depth--;
      else if (ch === "," && depth === 0) {
        parts.push(selGroup.slice(start, i));
        start = i + 1;
      }
    }
    parts.push(selGroup.slice(start));
    return parts.map((s) => s.trim().replace(/\s+/g, " ")).filter(Boolean);
  }

  /** Extract selectors paused by :root[data-decor="paused"] (via animation-play-state: paused or --draft-blink: none). */
  function pausedSelectorsFromGlobals(css: string): Set<string> {
    const paused = new Set<string>();
    const blockRe = /([^{}@]+)\{([^{}]+)\}/g;
    for (const m of css.matchAll(blockRe)) {
      const selGroup = m[1].trim();
      const body = m[2];
      const pauses = /animation-play-state\s*:\s*paused\b/.test(body) || /--draft-blink\s*:\s*none\b/.test(body);
      if (!pauses) continue;
      for (const s of splitSelectors(selGroup)) {
        const match = s.match(/^:root\[data-decor="paused"\]\s+(.+)$/);
        if (match) paused.add(match[1]);
      }
    }
    return paused;
  }

  /** Strip @keyframes blocks so keyframe stops aren't mistaken for selectors. */
  function stripKeyframes(css: string): string {
    let out = "";
    let i = 0;
    while (i < css.length) {
      const idx = css.indexOf("@keyframes", i);
      if (idx === -1) {
        out += css.slice(i);
        break;
      }
      out += css.slice(i, idx);
      let j = css.indexOf("{", idx);
      if (j === -1) break;
      let depth = 0;
      for (; j < css.length; j++) {
        if (css[j] === "{") depth++;
        else if (css[j] === "}") {
          depth--;
          if (depth === 0) {
            j++;
            break;
          }
        }
      }
      i = j;
    }
    return out;
  }

  /** Find every selector in a CSS file that defines an infinite animation. */
  function infiniteAnimationSelectors(css: string): string[] {
    const cleaned = stripKeyframes(css.replace(/\/\*[\s\S]*?\*\//g, ""));
    const found: string[] = [];
    const blockRe = /([^{}@]+)\{([^{}]+)\}/g;
    for (const m of cleaned.matchAll(blockRe)) {
      const selGroup = m[1].trim();
      const body = m[2];
      const isInfinite =
        /animation\s*:[^;]*\binfinite\b/.test(body) || /animation-iteration-count\s*:\s*infinite\b/.test(body);
      if (!isInfinite) continue;
      for (const s of splitSelectors(selGroup)) {
        found.push(s);
      }
    }
    return found;
  }

  /** Does a selector `sel` match any paused rule target in `paused`? */
  function isSelectorPaused(sel: string, paused: Set<string>): boolean {
    if (paused.has(sel)) return true;
    // Strip attribute qualifiers like [data-mood="thinking"] so `.presence[data-mood="thinking"] .pr-bloom`
    // is recognized as covered by `.presence .pr-bloom`.
    const withoutAttrs = sel.replace(/\[[^\]]+\]/g, "").replace(/\s+/g, " ").trim();
    if (paused.has(withoutAttrs)) return true;
    // Child selectors like `.chat-aurora .au-a` are covered by `.chat-aurora span` (the DOM uses <span class="au-a">).
    if (/^\.chat-aurora\s+\.au-[ab]$/.test(sel) && paused.has(".chat-aurora span")) return true;
    // `.draft-md ...::after` is covered by `:root[data-decor="paused"] .draft-md { --draft-blink: none }`.
    if (sel.startsWith(".draft-md") && paused.has(".draft-md")) return true;
    // Base `.pr-ring` and `.pr-orbit` live inside `.presence` and are covered by `.presence .pr-ring` / `.presence .pr-orbit`.
    if ((sel === ".pr-ring" || sel === ".pr-orbit") && paused.has(`.presence ${sel}`)) return true;
    return false;
  }

  it("every infinite CSS animation in apps/web/app/*.css is paused under :root[data-decor='paused']", () => {
    const paused = pausedSelectorsFromGlobals(globalsCss);
    const cssFiles = walkSources(path.join(WEB_ROOT, "app"), /\.css$/);
    const uncovered: string[] = [];
    for (const file of cssFiles) {
      const text = readFileSync(file, "utf8");
      const rel = path.relative(WEB_ROOT, file).replace(/\\/g, "/");
      for (const sel of infiniteAnimationSelectors(text)) {
        if (!isSelectorPaused(sel, paused)) uncovered.push(`${rel}: ${sel}`);
      }
    }
    expect(uncovered).toEqual([]);
  });

  it("every infinite CSS animation imported from blobatar/motion.css is paused for idle faces and resumed for busy ones", () => {
    const paused = pausedSelectorsFromGlobals(globalsCss);
    const blobMotionPath = path.join(WEB_ROOT, "node_modules", "blobatar", "dist", "motion.css");
    const blobCss = readFileSync(blobMotionPath, "utf8");
    const blobInfinite = infiniteAnimationSelectors(blobCss);
    expect(blobInfinite.length).toBeGreaterThan(0);

    const unpaused = blobInfinite.filter((sel) => !paused.has(sel.replace(/>/g, " > ").replace(/\s+/g, " ").trim()));
    expect(unpaused).toEqual([]);

    for (const sel of blobInfinite) {
      const normalized = sel.replace(/>/g, " > ").replace(/\s+/g, " ").trim();
      expect(globalsCss).toContain(`[data-face-busy="true"] ${normalized}`);
    }
  });

  it("every Tailwind animate-* utility used in apps/web is paused under :root[data-decor='paused']", () => {
    const paused = pausedSelectorsFromGlobals(globalsCss);
    const tsFiles = [
      ...walkSources(path.join(WEB_ROOT, "app"), /\.(ts|tsx)$/),
      ...walkSources(path.join(WEB_ROOT, "components"), /\.(ts|tsx)$/),
    ];
    const uncovered: string[] = [];
    for (const file of tsFiles) {
      const text = readFileSync(file, "utf8");
      const rel = path.relative(WEB_ROOT, file).replace(/\\/g, "/");
      // Match Tailwind animate-* utility tokens (including variants like motion-reduce:animate-none or arbitrary animate-[...]).
      for (const m of text.matchAll(/(?<![a-zA-Z0-9_-])((?:[a-z0-9-]+:)*animate-(?:\[[^\]]+\]|[a-z0-9-]+))/g)) {
        const token = m[1];
        if (token === "animate-none" || token.endsWith(":animate-none")) continue;
        if (!paused.has(`.${token}`)) uncovered.push(`${rel}: ${token}`);
      }
    }
    expect(uncovered).toEqual([]);
  });

  it("no component uses an infinite SVG SMIL <animate> tag (unpausable by CSS data-decor)", () => {
    const tsxFiles = [
      ...walkSources(path.join(WEB_ROOT, "app"), /\.tsx$/),
      ...walkSources(path.join(WEB_ROOT, "components"), /\.tsx$/),
    ];
    const offenders: string[] = [];
    for (const file of tsxFiles) {
      const text = readFileSync(file, "utf8");
      if (/<animate(?:Transform|Motion)?\b[^>]*repeatCount\s*=\s*["']indefinite["']/.test(text)) {
        offenders.push(path.relative(WEB_ROOT, file).replace(/\\/g, "/"));
      }
    }
    expect(offenders).toEqual([]);
  });

  it("every requestAnimationFrame site in apps/web is either blur-guarded or an allowlisted one-shot UI helper", () => {
    /** One-shot layout/focus/scroll helpers that never reschedule themselves in a loop. */
    const ONE_SHOT_RAF_ALLOWED = new Set([
      "components/bot-tip.tsx",
      "components/chat/chat-header.tsx",
      "components/chat/composer.tsx",
      "components/fleet-health.tsx",
    ]);
    const files = [
      ...walkSources(path.join(WEB_ROOT, "app"), /\.(ts|tsx)$/),
      ...walkSources(path.join(WEB_ROOT, "components"), /\.(ts|tsx)$/),
      ...walkSources(path.join(WEB_ROOT, "lib"), /\.(ts|tsx)$/),
    ];
    const unguarded: string[] = [];
    for (const file of files) {
      const text = readFileSync(file, "utf8");
      if (!/\brequestAnimationFrame\b/.test(text)) continue;
      const rel = path.relative(WEB_ROOT, file).replace(/\\/g, "/");
      if (ONE_SHOT_RAF_ALLOWED.has(rel)) continue;
      const guardsBackground = /\b(inBackgroundNow|subscribeBackground|useDecorPaused)\b/.test(text);
      if (!guardsBackground) unguarded.push(rel);
    }
    expect(unguarded).toEqual([]);
  });
});
