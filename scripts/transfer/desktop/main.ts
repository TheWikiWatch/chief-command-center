// Managed build only. Nothing imports the working shell until the authenticated
// first-start comparison succeeds. No retry can enter the daily setup path.
import { app, dialog, protocol } from "electron";
import { APPROVED } from "./managed-releases";
import { openCustody, type Custody } from "./managed-custody";

function held() {
  try {
    dialog.showErrorBox("Chief needs a verified transfer",
      "Keep both copies of your data. Reopen the signed transfer controller to verify this installation and your recovery copy before starting Chief.");
  } finally { app.exit(1); }
}

async function enter(channel: Custody) {
  const { lifecycle } = await import("./managed-lifecycle");
  if (lifecycle.cancelled) return "aborted" as const;
  const gate=await import("./entry-gate");
  if (lifecycle.cancelled) return "aborted" as const;
  const entry=gate.inspect(channel);
  const launch=await import("./managed-shell");
  if (lifecycle.cancelled) return "aborted" as const;
  return launch.start(entry);
}

function begin() {
  // Stop before the single-instance lock, protocol registration, app paths
  // or any application data lookup whenever this build has no trusted host.
  if (!APPROVED.length || APPROVED.filter(r=>r.version===app.getVersion()).length!==1)
    return app.exit(1);
  const debug=["remote-debugging-port","remote-debugging-pipe","inspect","inspect-brk"]
    .some(option => app.commandLine.hasSwitch(option));
  if (!app.isPackaged || !process.windowsStore || process.platform!=="win32" || debug)
    return app.exit(1);
  const channel=openCustody();
  if (!channel) return app.exit(1);
  if (!app.requestSingleInstanceLock() || process.argv.includes("--quit")) {
    app.quit();
  } else {
    const { lifecycle } = require("./managed-lifecycle") as typeof import("./managed-lifecycle");
    lifecycle.arm({ exit: () => app.exit(0), held });
    // before-quit can repeat while the asynchronous shutdown is still active.
    // app.exit is the single final exit, after teardown.
    app.on("before-quit", event => {
      event.preventDefault();
      lifecycle.requestStop();
    });
    app.on("second-instance", (_event, argv) => {
      if (argv.includes("--quit")) lifecycle.requestStop();
    });
    app.on("window-all-closed", () => {
      if (!lifecycle.ready) lifecycle.requestStop();
    });
    const boot = require("./boot-protocol") as typeof import("./boot-protocol");
    boot.registerBootScheme(protocol);
    app.setAppUserModelId("org.chiefcommandcenter.desktop");
    void app.whenReady().then(() => lifecycle.run(() => enter(channel))).catch(held);
  }
}
try { begin(); } catch { app.exit(1); }
