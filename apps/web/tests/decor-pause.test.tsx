import { act, cleanup, render } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";

import { FxRoot } from "@/components/fx-root";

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
