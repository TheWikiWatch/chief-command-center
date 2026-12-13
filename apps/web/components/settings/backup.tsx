"use client";

import { useEffect, useState } from "react";
import { RefreshCwIcon, HardDriveDownloadIcon } from "@/components/icons";
import { BackupPanel } from "@/components/backup/backup-panel";
import { UpdatesPanel, startGoBack, useFailedGoBack, useUpdates } from "@/components/updates/update-card";
import { wasCancelled } from "@/lib/desktop";
import { UpdateHistoryButton } from "@/components/updates/update-history";
import { Group, Row } from "@/components/ui/settings-group";
import { btn } from "@/components/ui/button";
import { LoadingLine } from "@/components/ui/surface";

/* Settings → Backup & updates. */

export function UpdatesGroup() {
  const { api } = useUpdates();
  if (!api) return null;
  return (
    <Group icon={<RefreshCwIcon className="size-4" />} title="Updates" hint="New versions of the app, including its tested Hermes." action={<UpdateHistoryButton />}>
      <div className="px-3 py-3">
        <UpdatesPanel />
      </div>
      <GoBackRow />
    </Group>
  );
}

/**
 * "Go back to X.Y.Z": the previous version, when its package is still on this PC (the app keeps the installed
 * version's package until the next update), or when the app can still go back to it across a Hermes upgrade and
 * downloads its package first (`download`, 0.1.58 on). It installs like an update: backup first, then Chief restarts. A go-back
 * that fails says why here, once (the Updates line and the floating card stay out of it), and Try again goes back again.
 */
function GoBackRow() {
  const { api, state } = useUpdates();
  const [version, setVersion] = useState("");
  const [download, setDownload] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const failed = useFailedGoBack(api, state);
  useEffect(() => {
    void api?.rollbackOptions?.().then(
      (options) => {
        setVersion(options[0]?.version || "");
        setDownload(!!options[0]?.download);
      },
      () => undefined,
    );
  }, [api]);
  // An error only the answer carried (one the shell didn't make the state) lasts until the next state.
  const [shown, setShown] = useState(state);
  if (shown !== state) {
    setShown(state);
    if (error) setError("");
  }
  const target = failed || version;
  if (!api?.rollback || !target) return null;
  const why = (failed && state?.status === "error" ? state.error : "") || error;
  return (
    <Row
      label={download && target === version ? `Go back to ${target} · downloads first` : `Go back to ${target}`}
      hint={
        why ? (
          <span role="alert" className="text-danger">
            {why}
          </span>
        ) : download && target === version ? (
          "If this version misbehaves, the app can go back to the previous one. It downloads that version first, then backs up your setup, and Chief restarts."
        ) : (
          "If this version misbehaves, the previous one is still on this PC. Your setup is backed up first, and Chief restarts."
        )
      }
    >
      <div className="mt-2 flex gap-2">
        {/* The app's own dialog asks before going back (a page can't downgrade the app by itself). */}
        <button
          type="button"
          disabled={busy}
          className={btn("secondary", "md")}
          onClick={() => {
            setBusy(true);
            setError("");
            startGoBack(target);
            void api.rollback!(target)
              .then((result) => {
                if (wasCancelled(result)) return startGoBack("");
                if (result.status === "error") setError(result.error);
              })
              .catch((e: unknown) => setError(e instanceof Error ? e.message : "Couldn't go back."))
              .finally(() => setBusy(false));
          }}
        >
          {busy ? "Going back…" : why ? "Try again" : "Go back…"}
        </button>
      </div>
    </Row>
  );
}

/* ------------------------------------------------------------------ Backup & restore */

export function BackupGroup() {
  const [open, setOpen] = useState(false);
  return (
    <Group
      icon={<HardDriveDownloadIcon className="size-4" />}
      title="Backup & restore"
      hint="Your setup and Second Brain, to a folder you choose."
      action={
        <button type="button" onClick={() => setOpen((v) => !v)} className="press min-h-11 rounded-full border border-line-2 px-3 text-callout text-fg-2 hover:text-fg">
          {open ? "Close" : "Open"}
        </button>
      }
    >
      {open ? (
        <div className="px-3 py-3">
          <BackupPanel />
        </div>
      ) : (
        <BackupSummaryRow />
      )}
    </Group>
  );
}

export function BackupSummaryRow() {
  const [line, setLine] = useState("");
  useEffect(() => {
    import("@/lib/backup-client").then(({ backups, agoLabel }) =>
      backups
        .status()
        .then((s) =>
          setLine(!s.ok ? s.error || "Not available on this install." : s.lastBackup ? `Last backup: ${agoLabel(s.lastBackup.at)}${s.remind ? " — time for a new one" : ""}` : s.settings.folder ? "No backups yet." : "Not set up yet."),
        )
        .catch(() => setLine("Not available right now.")),
    );
  }, []);
  return <Row label={line || <LoadingLine className="w-44" label="Checking backups" />} />;
}

/* ------------------------------------------------------------------ Check my system */
