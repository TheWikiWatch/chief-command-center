import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ChiefChat } from "@/components/chief-chat";
import { ConnectModel } from "@/components/onboarding/connect-model";
import { modelsChanged } from "@/lib/app-events";
import type { LocalModel, LocalStatus } from "@/lib/local-models";
import type { Person } from "@/lib/types";
import { useNeedsOnboarding } from "@/lib/use-needs-onboarding";

vi.mock("@blobatar/react/gaze", () => ({ useGaze: () => ({ ref: null, lookAt: () => {} }) }));
vi.mock("@/lib/dashboard-prefs", () => ({
  VOICE_EVENT: "voice",
  fullPhotosOn: () => true,
  useDashboardPrefs: () => ({ fontPx: 16, speakOn: false, compactChat: false }),
}));
vi.mock("@/lib/bridge", () => ({
  fetchTranscript: async () => ({
    sessionKey: "s-fresh",
    lastId: 0,
    generating: false,
    messages: [],
  }),
  fetchVoiceConfig: async () => ({ ok: true }),
  resetChatModel: vi.fn(),
  sendToChief: vi.fn(),
  resolveApproval: vi.fn(),
}));
vi.mock("@/components/bot-face", () => ({
  BotFace: () => null,
  FaceRing: ({ children }: { children: unknown }) => children,
  faceProps: () => ({}),
}));
vi.mock("@/components/emoji-picker", () => ({ EmojiPicker: () => null }));
vi.mock("@/components/mic-button", () => ({ MicButton: () => null }));
vi.mock("streamdown", () => ({ Streamdown: ({ children }: { children: unknown }) => children }));

const CATALOG = {
  ok: true,
  provider: "",
  model: "",
  status: { ready: false, provider: "", model: "", error: "No model is chosen yet." },
  providers: [
    { slug: "openrouter", name: "OpenRouter", kind: "key", authType: "api_key", keyEnv: "OPENROUTER_API_KEY", connected: false, current: false, models: [], featured: [], warning: "" },
    { slug: "deepseek", name: "DeepSeek", kind: "key", authType: "api_key", keyEnv: "DEEPSEEK_API_KEY", connected: false, current: false, models: [], featured: [], warning: "" },
    { slug: "custom", name: "custom", kind: "custom", authType: "api_key", keyEnv: "", connected: false, current: false, models: [], featured: [], warning: "" },
  ],
};

const CHIEF: Person = {
  id: "chief",
  name: "Nova - Chief of Staff",
  title: "Chief of Staff",
  description: "",
  section: "chief",
  shape: "circle",
  color: "#6b8afd",
  imageKind: "shape",
  custom: false,
  model: "",
  provider: "",
  flavor: "",
  isChief: true,
  ring: "idle",
  jobTitle: "",
};

const HELPER: Person = {
  id: "atlas",
  name: "Atlas - Research",
  title: "Research",
  description: "",
  section: "specialists",
  shape: "hex",
  color: "#34d399",
  imageKind: "shape",
  custom: false,
  model: "deepseek-chat",
  provider: "deepseek",
  flavor: "",
  isChief: false,
  ring: "idle",
  jobTitle: "",
};

function makeLocalStatus(overrides: Partial<LocalStatus> = {}): LocalStatus {
  return {
    ok: true,
    enabled: false,
    engine: { installed: false, backend: null, version: null, updateAvailable: false },
    server: { running: false },
    active: null,
    loaded: {},
    models: [],
    machine: { gpu: "Example GPU", vram: "16 GB", vramBytes: 16 * 1024 ** 3, ramBytes: 32 * 1024 ** 3, sharedMemory: false },
    folder: { path: "D:\\Chief models", chosen: true, supported: true, suggested: "D:\\Chief models", freeBytes: 200 * 1024 ** 3, models: 0 },
    jobs: [],
    ...overrides,
  };
}

const LOCAL_CATALOG: LocalModel[] = [
  { id: "qwen-x", display_name: "Qwen X", recommended: true, fits: true, size_label: "16.5 GB", fit_summary: "runs at full context", vision: true },
];

beforeEach(() => {
  sessionStorage.clear();
  localStorage.clear();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe("ConnectModel built-in local models", () => {
  it("offers Models on this PC in onboarding, stays searchable, and hides inside Settings/addOnly", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const path = new URL(String(input), "http://127.0.0.1:3100").pathname.replace("/api/bridge/", "");
        if (path === "setup/providers") return Response.json(CATALOG);
        return Response.json({ ok: false }, { status: 404 });
      }),
    );

    const view = render(<ConnectModel />);
    expect(await screen.findByRole("button", { name: /Models on this PC/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Local or custom endpoint/ })).toBeInTheDocument();

    fireEvent.change(screen.getByPlaceholderText("Search providers"), { target: { value: "free" } });
    expect(screen.getByRole("button", { name: /Models on this PC/ })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /OpenRouter/ })).toBeNull();
    view.unmount();

    const inSettingsView = render(<ConnectModel inSettings />);
    await screen.findByRole("button", { name: /OpenRouter/ });
    expect(screen.queryByRole("button", { name: /Models on this PC/ })).toBeNull();
    inSettingsView.unmount();

    const addOnlyView = render(<ConnectModel addOnly />);
    await screen.findByRole("button", { name: /OpenRouter/ });
    expect(screen.queryByRole("button", { name: /Models on this PC/ })).toBeNull();
    addOnlyView.unmount();
  });

  it("sets up a built-in local model via quickstart and completes onboarding when the job finishes", async () => {
    let localStatus = makeLocalStatus();
    let jobDone = false;
    const posts: { path: string; body: Record<string, unknown> }[] = [];
    const done = vi.fn();

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const path = new URL(String(input), "http://127.0.0.1:3100").pathname.replace("/api/bridge/", "");
        if (init?.method === "POST") {
          const body = JSON.parse(String(init.body)) as Record<string, unknown>;
          posts.push({ path, body });
          if (path === "local-models/quickstart") {
            localStatus = makeLocalStatus({
              jobs: [{ job_id: "qs1", kind: "quickstart", target: "Qwen X", status: "running", phase: "downloading", detail: "Downloading Qwen X", percent: 20 }],
            });
            return Response.json({ ok: true, job_id: "qs1" });
          }
        }
        if (path === "setup/providers") return Response.json(CATALOG);
        if (path === "local-models") return Response.json(localStatus);
        if (path === "local-models/catalog") return Response.json({ ok: true, models: LOCAL_CATALOG });
        if (path === "local-models/job/qs1") {
          if (jobDone) {
            localStatus = makeLocalStatus({
              enabled: true,
              engine: { installed: true, backend: "cuda", version: "b9000", updateAvailable: false },
              server: { running: true },
              active: "qwen-x-Q4",
              models: [{ id: "qwen-x-Q4", size_bytes: 16 * 1024 ** 3, size_label: "16.5 GB" }],
              jobs: [{ job_id: "qs1", kind: "quickstart", target: "Qwen X", status: "done", phase: "done", detail: "Ready", percent: 100 }],
            });
            return Response.json({ ok: true, job: localStatus.jobs[0] });
          }
          return Response.json({ ok: true, job: localStatus.jobs[0] });
        }
        if (path === "setup/status") {
          return Response.json({ ok: true, ready: true, provider: "llamacpp", model: "qwen-x-Q4", error: "" });
        }
        return Response.json({ ok: false, error: `unexpected ${path}` }, { status: 404 });
      }),
    );

    vi.useFakeTimers({ shouldAdvanceTime: true });
    render(<ConnectModel onDone={done} />);
    fireEvent.click(await screen.findByRole("button", { name: /Models on this PC/ }));
    expect(await screen.findByRole("heading", { name: "Models on this PC" })).toBeInTheDocument();
    expect(await screen.findByText(/Example GPU · 16 GB/)).toBeInTheDocument();

    fireEvent.click(await screen.findByRole("button", { name: "Set it up" }));
    await waitFor(() => expect(posts).toContainEqual({ path: "local-models/quickstart", body: { model: "" } }));
    expect(await screen.findByRole("progressbar")).toHaveAttribute("aria-valuenow", "20");

    jobDone = true;
    await vi.advanceTimersByTimeAsync(2100);

    expect(await screen.findByRole("heading", { name: "Connected" })).toBeInTheDocument();
    expect(screen.getByText(/Your local model is ready\./)).toBeInTheDocument();
    expect(done).toHaveBeenCalledWith(expect.objectContaining({ ready: true, provider: "llamacpp", model: "qwen-x-Q4" }));
  });

  it("activates an already-active local model via local-models/activate and supports Back to cloud providers", async () => {
    const done = vi.fn();
    const posts: { path: string; body: Record<string, unknown> }[] = [];
    const activeStatus = makeLocalStatus({
      enabled: true,
      engine: { installed: true, backend: "cuda", version: "b9000", updateAvailable: false },
      server: { running: true },
      active: "qwen-x-Q4",
      models: [{ id: "qwen-x-Q4", size_bytes: 16 * 1024 ** 3, size_label: "16.5 GB" }],
    });
    const downloadedCatalog: LocalModel[] = [{ ...LOCAL_CATALOG[0], downloaded: true, downloaded_model_id: "qwen-x-Q4" }];

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const path = new URL(String(input), "http://127.0.0.1:3100").pathname.replace("/api/bridge/", "");
        if (init?.method === "POST") {
          posts.push({ path, body: JSON.parse(String(init.body)) as Record<string, unknown> });
          if (path === "local-models/activate") return Response.json({ ok: true });
        }
        if (path === "setup/providers") return Response.json(CATALOG);
        if (path === "local-models") return Response.json(activeStatus);
        if (path === "local-models/catalog") return Response.json({ ok: true, models: downloadedCatalog });
        if (path === "setup/status") return Response.json({ ok: true, ready: true, provider: "llamacpp", model: "qwen-x-Q4", error: "" });
        return Response.json({ ok: false }, { status: 404 });
      }),
    );

    render(<ConnectModel onDone={done} />);
    fireEvent.click(await screen.findByRole("button", { name: /Models on this PC/ }));
    expect(await screen.findByText(/is active on this PC\./)).toBeInTheDocument();

    // Back returns cleanly to the provider picker.
    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    expect(await screen.findByRole("button", { name: /OpenRouter/ })).toBeInTheDocument();

    // Re-enter and activate the active model so Chief's config points to it before finishing.
    fireEvent.click(screen.getByRole("button", { name: /Models on this PC/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Use this model" }));
    expect(await screen.findByRole("heading", { name: "Connected" })).toBeInTheDocument();
    expect(posts).toContainEqual({ path: "local-models/activate", body: { model: "qwen-x-Q4" } });
    expect(done).toHaveBeenCalledWith(expect.objectContaining({ ready: true, model: "qwen-x-Q4" }));
  });
});

describe("useNeedsOnboarding and Chat no-model guardrail bar", () => {
  function OnboardingProbe({ connected }: { connected: boolean }) {
    const ob = useNeedsOnboarding(connected);
    return (
      <div>
        <span data-testid="needed">{String(ob.needed)}</span>
        <span data-testid="missing">{String(ob.missingModel)}</span>
        <button type="button" onClick={ob.later}>
          Later
        </button>
        <button type="button" onClick={ob.reopen}>
          Reopen
        </button>
        <button type="button" onClick={() => ob.finish({ ready: true, provider: "llamacpp", model: "qwen-x-Q4", error: "" })}>
          Finish
        </button>
      </div>
    );
  }

  it("never flashes while loading, stays open during Step 1 modelsChanged until finish/later, and clears guardrail when deferred", async () => {
    let resolveStatus!: (value: Response) => void;
    let ready = false;
    let first = true;
    vi.stubGlobal(
      "fetch",
      vi.fn(() => {
        if (first) {
          first = false;
          return new Promise<Response>((res) => {
            resolveStatus = res;
          });
        }
        return Promise.resolve(Response.json({ ok: true, ready, provider: ready ? "deepseek" : "", model: ready ? "deepseek-chat" : "", error: ready ? "" : "No model" }));
      }),
    );

    render(<OnboardingProbe connected />);
    // While status is loading: neither needed nor missingModel flashes.
    expect(screen.getByTestId("needed")).toHaveTextContent("false");
    expect(screen.getByTestId("missing")).toHaveTextContent("false");

    await act(async () => {
      resolveStatus(Response.json({ ok: true, ready: false, provider: "", model: "", error: "No model is chosen yet." }));
    });
    expect(screen.getByTestId("needed")).toHaveTextContent("true");
    expect(screen.getByTestId("missing")).toHaveTextContent("true");

    // "Set up later" closes the dialog but keeps missingModel true for Chat's guardrail bar.
    fireEvent.click(screen.getByRole("button", { name: "Later" }));
    expect(screen.getByTestId("needed")).toHaveTextContent("false");
    expect(screen.getByTestId("missing")).toHaveTextContent("true");

    // Reopen brings onboarding right back.
    fireEvent.click(screen.getByRole("button", { name: "Reopen" }));
    expect(screen.getByTestId("needed")).toHaveTextContent("true");
    expect(screen.getByTestId("missing")).toHaveTextContent("true");

    // While the wizard is open, connecting a local model in Step 1 emits modelsChanged:
    // missingModel clears, but needed stays true so the user isn't kicked out before Steps 2-3.
    ready = true;
    act(() => {
      modelsChanged();
    });
    await waitFor(() => expect(screen.getByTestId("missing")).toHaveTextContent("false"));
    expect(screen.getByTestId("needed")).toHaveTextContent("true");

    // Completing the wizard closes Onboarding.
    fireEvent.click(screen.getByRole("button", { name: "Finish" }));
    expect(screen.getByTestId("needed")).toHaveTextContent("false");
    expect(screen.getByTestId("missing")).toHaveTextContent("false");
  });

  it("clears missingModel while deferred when a model is connected from Settings", async () => {
    let ready = false;
    vi.stubGlobal(
      "fetch",
      vi.fn(() => Promise.resolve(Response.json({ ok: true, ready, provider: ready ? "deepseek" : "", model: ready ? "deepseek-chat" : "", error: ready ? "" : "No model" }))),
    );

    render(<OnboardingProbe connected />);
    await waitFor(() => expect(screen.getByTestId("needed")).toHaveTextContent("true"));

    fireEvent.click(screen.getByRole("button", { name: "Later" }));
    expect(screen.getByTestId("needed")).toHaveTextContent("false");
    expect(screen.getByTestId("missing")).toHaveTextContent("true");

    ready = true;
    act(() => {
      modelsChanged();
    });
    await waitFor(() => expect(screen.getByTestId("missing")).toHaveTextContent("false"));
    expect(screen.getByTestId("needed")).toHaveTextContent("false");
  });

  it("shows the calm Connect a model guardrail bar in Chat when missingModel is true and hides it when ready or offline", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => Response.json({ app: "0.1.63", hermes: "1.0.3", reportEmail: "" })),
    );
    const onConnect = vi.fn();

    const view = render(<ChiefChat chief={CHIEF} people={[CHIEF]} lookAtEl={null} connected compact missingModel onConnectModel={onConnect} />);
    const region = await screen.findByRole("region", { name: "Model setup" });
    expect(region).toHaveTextContent("Nova needs a model before it can reply.");
    const connectBtn = screen.getByRole("button", { name: "Connect a model" });
    expect(connectBtn.className).toContain("min-h-11");
    fireEvent.click(connectBtn);
    expect(onConnect).toHaveBeenCalledOnce();

    // Hidden when model is ready.
    view.rerender(<ChiefChat chief={CHIEF} people={[CHIEF]} lookAtEl={null} connected compact missingModel={false} onConnectModel={onConnect} />);
    expect(screen.queryByRole("region", { name: "Model setup" })).toBeNull();

    // Hidden while offline.
    view.rerender(<ChiefChat chief={CHIEF} people={[CHIEF]} lookAtEl={null} connected={false} compact missingModel onConnectModel={onConnect} />);
    expect(screen.queryByRole("region", { name: "Model setup" })).toBeNull();
  });
});

describe("Cold-start empty-chat suggestions", () => {
  it("shows fresh-install suggestions when 0 helpers exist and fills the draft on tap", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => Response.json({ app: "0.1.63", hermes: "1.0.3", reportEmail: "" })),
    );

    render(<ChiefChat chief={CHIEF} people={[CHIEF]} lookAtEl={null} connected compact />);
    const introChip = await screen.findByRole("button", { name: "Let me introduce myself and what I'm working on" });
    expect(screen.getByRole("button", { name: "Help me set up my Second Brain with key facts" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Help me create my first specialist helper" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Give me a fleet status" })).toBeNull();
    expect(screen.queryByRole("button", { name: "What did you finish since yesterday?" })).toBeNull();

    fireEvent.click(introChip);
    expect(screen.getByRole("textbox", { name: "Message Nova" })).toHaveValue("Let me introduce myself and what I'm working on");
  });

  it("preserves returning-user suggestions when helpers exist on the team", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => Response.json({ app: "0.1.63", hermes: "1.0.3", reportEmail: "" })),
    );

    render(<ChiefChat chief={CHIEF} people={[CHIEF, HELPER]} lookAtEl={null} connected compact />);
    expect(await screen.findByRole("button", { name: "What's on my plate today?" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Give me a fleet status" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "What did you finish since yesterday?" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Help me create my first specialist helper" })).toBeNull();
  });
});
