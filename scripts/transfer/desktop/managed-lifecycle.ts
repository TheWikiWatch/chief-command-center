// Managed builds only. A close accepted during startup is irreversible for
// this attempt. Never ask an unverified bridge whether there is work.
type Control = {
  abort(): void;
  drain(): Promise<boolean>;
  verify(): Promise<boolean>;
  quit(): Promise<void>;
};
type Host = {
  exit(): void;
  held(): void;
};
type Result = "ready" | "published" | "failed" | "aborted";

export class ManagedLifecycle {
  private host?: Host;
  private control?: Control;
  private entered = false;
  private closed = false;
  private stopping = false;
  private opened = false;

  get ready() { return this.opened; }
  get cancelled() { return this.stopping || this.closed; }

  arm(host: Host) {
    if (this.host) throw new Error("The startup handler is already installed.");
    this.host = host;
  }

  bind(control: Control) {
    if (!this.entered || this.control || this.cancelled) throw new Error("Startup already ended.");
    this.control = control;
  }

  requestStop() {
    if (this.cancelled) return;
    if (this.opened) {
      // Retain the busy-work dialog, including its cancel and wait paths.
      void this.control!.quit().catch(() => undefined);
      return;
    }
    this.stopping = true;
    if (!this.entered) return this.finish(true);
    // Revoke launch synchronously. The owner of the pending operation
    // drains only after its final reply, even when cancellation wins.
    this.control?.abort();
  }

  private finish(ok: boolean) {
    if (this.closed) return;
    this.closed = true;
    if (ok) this.host!.exit();
    else this.host!.held();
  }

  async verifiedStop() {
    if (!this.opened || this.cancelled || !this.control) return false;
    this.stopping = true;
    return await this.control.verify() === true;
  }

  finishStop(verified: boolean) {
    this.finish(verified && this.opened && this.stopping);
  }

  async run(start: () => Promise<Result>) {
    if (this.cancelled || this.entered || !this.host) return;
    this.entered = true;
    let result: Result = "failed";
    try { result = await start(); } catch { /* drain before reporting */ }
    if (result === "published" && this.control) return this.finish(true);
    if (!this.stopping && result === "ready" && this.control) {
      this.opened = true;
      return;
    }
    const cancelled = this.stopping;
    if (!cancelled) this.requestStop();
    let drained = !this.control;
    try {
      if (this.control) drained = await this.control.drain() === true;
    } catch { drained = false; }
    this.finish(cancelled && drained);
  }
}

export const lifecycle = new ManagedLifecycle();
