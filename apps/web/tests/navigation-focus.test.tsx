import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { SurfaceFocusContext, SurfaceTabs, type Surface } from "@/components/surface-tabs";
import { VaultPane } from "@/components/vault-pane";

vi.mock("@/lib/app-config", () => ({ useAppConfig: () => ({ features: { vault: true } }) }));

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  localStorage.clear();
});

it("consumes the compact tab request when the delayed destination header mounts", () => {
  const pending = vi.fn((surface: Surface) => surface === "vault");
  const tab = (surface: Surface) => (
    <SurfaceFocusContext.Provider value={pending}>
      <SurfaceTabs key={surface} surface={surface} onChange={() => {}} />
    </SurfaceFocusContext.Provider>
  );
  const view = render(tab("today"));
  expect(pending).toHaveBeenLastCalledWith("today");
  view.rerender(<div>Loading</div>);
  view.rerender(tab("vault"));
  expect(screen.getByRole("tab", { name: "Vault" })).toHaveFocus();
  expect(pending).toHaveBeenLastCalledWith("vault");
});

it("a delayed tab request cannot steal focus from the composer", () => {
  const pending = vi.fn((surface: Surface) => surface === "vault");
  const frame = (ready: boolean) => (
    <SurfaceFocusContext.Provider value={pending}>
      <textarea aria-label="Message" />
      {ready && <SurfaceTabs surface="vault" onChange={() => {}} />}
    </SurfaceFocusContext.Provider>
  );
  const view = render(frame(false));
  screen.getByRole("textbox").focus();
  view.rerender(frame(true));
  expect(screen.getByRole("textbox")).toHaveFocus();
  expect(pending).toHaveBeenLastCalledWith("vault");
});

async function narrowVault() {
  const note = { name: "Visit.txt", path: "Visit.txt", kind: "text", dir: false, mtime: Date.now() };
  vi.stubGlobal("fetch", async (url: string) => {
    if (url.startsWith("/api/vault/tree")) return Response.json({ ok: true, entries: [note] });
    if (url.startsWith("/api/vault/file")) return new Response("Visit the studio.");
    throw new TypeError("Unexpected request");
  });
  render(<VaultPane phone surface="vault" onSurface={() => {}} />);
  return screen.findByRole("button", { name: /Visit/ });
}

// happy-dom lacks browser keyboard modality. Chromium coverage exercises the native selector.
function activate(target: HTMLElement, keyboard: boolean) {
  target.focus();
  const matches = target.matches.bind(target);
  vi.spyOn(target, "matches").mockImplementation((selector) => selector === ":focus-visible" ? keyboard : matches(selector));
  fireEvent.click(target, { detail: keyboard ? 0 : 1 });
}

it("the narrow reader keeps keyboard focus on Back and restores the search control", async () => {
  activate(await narrowVault(), true);
  const back = await screen.findByRole("button", { name: "Back" });
  expect(back).toHaveFocus();
  activate(back, true);
  await waitFor(() => expect(screen.getByLabelText("Search the vault")).toHaveFocus());
});

it("a tap on Back does not raise the phone keyboard", async () => {
  activate(await narrowVault(), false);
  const back = await screen.findByRole("button", { name: "Back" });
  expect(back).not.toHaveFocus();
  activate(back, false);
  await waitFor(() => expect(screen.queryByRole("button", { name: "Back" })).toBeNull());
  expect(screen.getByLabelText("Search the vault")).not.toHaveFocus();
});
