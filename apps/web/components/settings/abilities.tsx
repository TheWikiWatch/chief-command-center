"use client";

import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";

import { DownloadIcon, WrenchIcon } from "@/components/icons";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/controls";
import { Group } from "@/components/ui/settings-group";
import { fetchAbilities, fetchToolSetup, setAbility, startToolSetup, type AbilitiesState, type Ability, type ToolSetup } from "@/lib/bridge";
import { useAssistantName } from "@/lib/identity";
import { friendlyError } from "@/lib/request";
import { openSettings } from "@/lib/settings-nav";

/*
 * Settings → Tools, first section: what the assistant can do, each with a switch (bridge abilities.py). A switch says
 * what you allow; the line under it says whether it works yet, with the button that fixes it. Hermes hides a tool it
 * can't run without a word, so the two are never shown as one.
 */

type Words = { label: string; about: string };

const SECTIONS: { title: string; items: Record<string, Words> }[] = [
  {
    title: "On this PC",
    items: {
      computer: { label: "Use apps on this PC", about: "Sees windows, clicks and types in them, in the background: your mouse stays yours." },
      browser: { label: "Use a web browser", about: "Opens sites in a browser of its own and works through them." },
      files: { label: "Work with files", about: "Reads, writes and searches files on this PC." },
      commands: { label: "Run commands and code", about: "Uses the terminal and short programs. Many jobs depend on it." },
    },
  },
  {
    title: "Finding things out",
    items: {
      web: { label: "Search the web", about: "Looks things up and reads web pages." },
      see: { label: "Look at pictures", about: "Reads photos, screenshots and scans." },
      history: { label: "Search past conversations", about: "Finds what you talked about before." },
    },
  },
  {
    title: "Making and organising",
    items: {
      images: { label: "Make images", about: "Draws pictures when you ask." },
      speech: { label: "Make audio", about: "Turns text into a spoken recording." },
      helpers: { label: "Hand work to helpers", about: "Splits a big job up and works on the parts side by side." },
      routines: { label: "Set up routines", about: "Schedules jobs from a chat. Routines you already have keep running." },
    },
  },
  {
    title: "Extras",
    items: {
      watch: { label: "Watch videos", about: "Describes what happens in a video." },
      videos: { label: "Make videos", about: "Creates short clips. Usually paid per clip." },
      x: { label: "Search X", about: "Looks through posts on X. Needs an xAI account." },
    },
  },
];

/** Sections of this page an ability's service is chosen in (tools.tsx). */
const SERVICE_SECTION: Record<string, string> = { web: "tools-web", images: "tools-images" };

export function Abilities() {
  const chief = useAssistantName();
  const [data, setData] = useState<AbilitiesState | null>(null);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState("");
  const [rowError, setRowError] = useState<{ id: string; text: string } | null>(null);
  const live = useRef(true);

  const load = useCallback(async () => {
    try {
      const next = await fetchAbilities();
      if (!live.current) return;
      setData(next);
      setError("");
    } catch (err) {
      if (live.current) setError(friendlyError(err, "Couldn't read the tools."));
    }
  }, []);

  useEffect(() => {
    live.current = true;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- the first read; state is set when it answers
    void load();
    return () => {
      live.current = false;
    };
  }, [load]);

  // While something downloads, ask how far it is; when it ends, read every row again.
  const running = data?.setup?.state === "running";
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(() => {
      fetchToolSetup()
        .then((res) => {
          if (!live.current || !res.ok) return;
          // The end comes with the rows (load): shown on its own, the old "needs a newer version" flashes up again.
          if (res.setup?.state === "running") setData((d) => (d ? { ...d, setup: res.setup } : d));
          else void load();
        })
        .catch(() => undefined); // the next tick asks again
    }, 1_000);
    return () => clearInterval(timer);
  }, [running, load]);

  async function change(id: string, work: () => Promise<void>) {
    setSaving(id);
    setRowError(null);
    try {
      await work();
    } catch (err) {
      if (live.current) setRowError({ id, text: friendlyError(err, "That wasn't saved. Try again.") });
    } finally {
      if (live.current) setSaving("");
    }
  }

  const toggle = (id: string, on: boolean) =>
    change(id, async () => {
      const next = await setAbility(id, on);
      if (live.current) setData(next);
    });
  const setUp = (id: string) =>
    change(id, async () => {
      const { setup } = await startToolSetup(id);
      if (live.current) setData((d) => (d ? { ...d, setup } : d));
    });

  const byId = new Map(data?.abilities.map((a) => [a.id, a]));
  const isOn = (id: string) => !!byId.get(id)?.on;

  return (
    <Group
      icon={<WrenchIcon className="size-4" />}
      title={`What ${chief} can do`}
      hint={`Switch off anything ${chief} shouldn’t use. A change counts from your next message. What needs your approval stays the same.`}
    >
      {!data ? (
        error ? (
          <div className="flex items-center gap-3 px-3.5 py-3">
            <p role="alert" className="min-w-0 flex-1 text-callout text-fg-2">
              {error}
            </p>
            <Button variant="secondary" size="sm" onClick={() => void load()}>
              Try again
            </Button>
          </div>
        ) : (
          <div className="h-40" role="status" aria-label="Loading what the assistant can do…" />
        )
      ) : (
        SECTIONS.map((section) => (
          <div key={section.title} role="group" aria-label={section.title} className="py-1.5">
            <p className="px-3.5 pb-0.5 pt-1.5 text-caption font-medium text-fg-3">{section.title}</p>
            {Object.entries(section.items).map(([id, words]) => {
              const ability = byId.get(id);
              if (!ability) return null;
              return (
                <AbilityRow
                  key={id}
                  ability={ability}
                  words={words}
                  setup={data.setup?.id === id ? data.setup : null}
                  busy={!!saving}
                  otherSetup={running && data.setup?.id !== id}
                  error={rowError?.id === id ? rowError.text : ""}
                  // The switch takes away the tool, not what a command can do: say so instead of promising more.
                  offNote={id === "computer" && isOn("commands") ? `${chief} could still move the mouse with a command. To rule that out, switch off “Run commands and code” too.` : ""}
                  onToggle={(on) => void toggle(id, on)}
                  onSetUp={() => void setUp(id)}
                />
              );
            })}
          </div>
        ))
      )}
      {data ? (
        <p className="px-3.5 py-3 text-caption text-fg-3">
          Always on, because the app relies on them: asking you questions, memory, skills, to-do lists, the board, connections and your team. Each bot has its own tools, on its card under Team.
        </p>
      ) : null}
    </Group>
  );
}

function AbilityRow({
  ability,
  words,
  setup,
  busy,
  otherSetup,
  error,
  offNote,
  onToggle,
  onSetUp,
}: {
  ability: Ability;
  words: Words;
  setup: ToolSetup | null;
  busy: boolean;
  otherSetup: boolean;
  error: string;
  offNote: string;
  onToggle: (on: boolean) => void;
  onSetUp: () => void;
}) {
  const settingUp = setup?.state === "running";
  // Hermes keeps a tool that only just became possible out of a conversation that is already open.
  const justReady = setup?.state === "done" && ability.on && ability.status === "ready" && !ability.blockedBy;
  const failed = setup?.state === "error" && ability.status !== "ready" ? setup.error : "";
  return (
    <div className="px-3.5 py-2.5">
      <div className="flex items-start gap-3">
        <div className="min-w-0 flex-1">
          <p className="text-body text-fg">{words.label}</p>
          <p className="mt-0.5 text-caption text-fg-3">{words.about}</p>
        </div>
        <Switch label={words.label} checked={ability.on} disabled={busy || settingUp} onChange={onToggle} />
      </div>
      {settingUp ? (
        <SetupProgress label={words.label} setup={setup} />
      ) : justReady ? (
        <p role="status" className="mt-1.5 text-callout text-ok">
          Ready. Start a new conversation to use it.
        </p>
      ) : ability.on ? (
        <Missing ability={ability} busy={busy || otherSetup} onSetUp={onSetUp} />
      ) : offNote ? (
        <p className="mt-1.5 text-caption text-fg-3">{offNote}</p>
      ) : null}
      {error || failed ? (
        <p role="alert" className="mt-1.5 text-callout text-danger">
          {error || failed}
        </p>
      ) : null}
    </div>
  );
}

/** Why a switched-on ability doesn't work yet, and the way to fix it. Nothing at all when it does. */
function Missing({ ability, busy, onSetUp }: { ability: Ability; busy: boolean; onSetUp: () => void }) {
  if (ability.blockedBy) return <Notice text="Doesn’t work while “Run commands and code” is off." />;
  if (ability.status === "ready") return null;
  if (ability.status === "setup" || ability.status === "update") {
    const update = ability.status === "update";
    return (
      <Notice text={update ? "Stopped working: it needs a newer version." : "Not set up yet: it needs a one-time download."}>
        <Button variant="secondary" size="sm" icon={<DownloadIcon className="size-4" />} disabled={busy} onClick={onSetUp}>
          {update ? "Update" : "Set up"}
        </Button>
      </Notice>
    );
  }
  if (ability.status === "model") {
    return (
      <Notice text="Needs a model that can see. Yours can’t.">
        <Button variant="secondary" size="sm" onClick={() => openSettings("models")}>
          Models
        </Button>
      </Notice>
    );
  }
  if (ability.status === "service") {
    const section = SERVICE_SECTION[ability.id];
    if (section) {
      return (
        <Notice text="Needs a service to work with.">
          <Button variant="secondary" size="sm" onClick={() => document.getElementById(section)?.scrollIntoView({ block: "start", behavior: "smooth" })}>
            Choose one
          </Button>
        </Notice>
      );
    }
    if (ability.id === "speech") {
      return (
        <Notice text="Needs a voice service.">
          <Button variant="secondary" size="sm" onClick={() => openSettings("voice")}>
            Voice
          </Button>
        </Notice>
      );
    }
    return <Notice text={ability.id === "x" ? "Won’t work until xAI is connected." : "Won’t work until a video service is connected. The app can’t do that yet."} />;
  }
  return <Notice text="Couldn’t check whether this works." />;
}

function Notice({ text, children }: { text: string; children?: ReactNode }) {
  return (
    <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1.5 rounded-ctl bg-warn/10 px-3 py-2">
      <span aria-hidden className="size-2 shrink-0 rounded-full bg-warn" />
      <p className="min-w-0 flex-1 text-callout text-fg-2">{text}</p>
      {children}
    </div>
  );
}

const mb = (bytes: number) => Math.max(1, Math.round(bytes / 1_000_000));

function SetupProgress({ label, setup }: { label: string; setup: ToolSetup }) {
  const known = setup.stage === "download" && setup.total > 0;
  const percent = known ? Math.min(100, Math.round((setup.received / setup.total) * 100)) : 0;
  const text = setup.stage === "install" ? "Installing…" : setup.stage === "check" ? "Checking that it works…" : known ? `Downloading… ${mb(setup.received)} of ${mb(setup.total)} MB` : "Starting the download…";
  return (
    <div className="mt-2 space-y-1.5">
      <p className="text-caption text-fg-3">{text}</p>
      <div
        role="progressbar"
        aria-label={`Setting up: ${label}`}
        aria-valuetext={text}
        {...(known ? { "aria-valuemin": 0, "aria-valuemax": 100, "aria-valuenow": percent } : {})}
        className="h-2 overflow-hidden rounded-full bg-fill-2"
      >
        <div className={`h-full rounded-full bg-accent-solid transition-[width] duration-base ${known ? "" : "animate-pulse"}`} style={{ width: known ? `${percent}%` : "100%" }} />
      </div>
    </div>
  );
}
