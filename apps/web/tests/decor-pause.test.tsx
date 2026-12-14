import { readFileSync } from "node:fs";
import path from "node:path";

import { act, cleanup, render } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { FxRoot } from "@/components/fx-root";
import { OrbitSpace } from "@/components/orbit-space";

const shader = vi.hoisted(() => ({ speeds: [] as number[] }));
vi.mock("@paper-design/shaders-react", () => ({
  GodRays: ({ speed }: { speed: number }) => {
    shader.speeds.push(speed);
    return null;
  },
}));

afterEach(() => {
  cleanup();
  act(() => void window.dispatchEvent(new Event("focus")));
});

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

it("the chief's orbiting dots spin only while they show (celebrating)", () => {
  const css = readFileSync(path.join(__dirname, "..", "app", "globals.css"), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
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
