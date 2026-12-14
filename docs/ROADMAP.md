# Roadmap

Status as of 2026-12-14 (through version 0.1.61).

## Shipped through 0.1.61

- **Core desktop app and chat:** Bundled Windows desktop shell supervising the local dashboard and a pinned, patched Hermes runtime (upgraded through Hermes 1.0.3). Includes guided first-run onboarding, provider and model selection (keyed and local), streaming chat with threads and attachments, native approval cards, an identity and memory editor with version history, voice typing with consented local speech models and a system check, light and dark appearance, encrypted backup and restore with rollback, security hardening, and signed public releases.
- **Second Brain:** Bundled Markdown notes and knowledge-wiki setup for new or existing folders, a built-in Today task board and Vault browser, scheduled Second Brain routines, and automatic Second Brain grounding and write rules for the chief.
- **Fleet and helper onboarding:** Team view with animated faces and customizable looks, guided helper minting with role types (researcher, writer, builder, operator, reviewer), pinned role runbooks, per-role tool presets, mint records, first-card goal mode with probation, hourly chief triage of helper results, and worker-mode guards.
- **Read-only Second Brain write guard:** Read-only helpers cannot alter the Second Brain through file tools, terminal access (kept disabled and blocked even if re-added), or code execution (write privileges are dropped at the operating system level before code runs, or owner approval is required off-machine), and cannot modify their own guard or access record.
- **Fleet Health and self-improvement:** Bundled learning ledger tracking skill changes, episodes and before-and-after verdicts, actionable flags and phone alerts, skill-use tracking, a 60-day new-helper table, weekly lessons distillation with owner-approved skill and template proposals, and monthly roster reviews.
- **Phone access and alerts:** Optional private phone access over Tailscale Serve with a login allow-list, responsive mobile chat, and built-in Web Push notifications for replies, approvals, and Fleet Health flags.
- **Updater and go-back recovery:** Signed background updates with a calm restart hand-off, automatic pre-update backups across engine upgrades, and in-app Go back recovery with step progress, safe full-disk handling, and automatic startup rollback after a crash or power loss.
- **Background idle efficiency and Windows capture:** Near-zero CPU use and lower memory while the window sits behind other windows (pausing decorative shaders, starfield, orbiting dots, and idle face blinking while keeping active work visible), plus native Windows drawing so background capture and accessibility tools see the live window instead of a black frame or parked page.

## Next up

- **Updates card cleanup:** Tidy the Updates card layout by moving the update source and update key into a conditional Advanced fold.
- **Documentation refresh:** Update helper lifecycle and architecture documentation to match how the app works today.
- **Team sheet and helper drawer details:** Show each helper's role type, birth date, and probation status on the team sheet and in the helper drawer.
- **Second Brain vault map template:** Clean up the bundled Second Brain vault map template by removing stale paths, retired models, and placeholder desks.
- **Plugin write guard for read-only helpers:** Design and evaluate a write guard that covers MCP and other plugin tools for read-only helpers.
- **Minted helper sandbox verification:** Run a minted helper's first card end-to-end inside the compatibility sandbox.
- **Scoped, stable learning proposals:** Ensure learning proposals target a specific skill copy and receive stable content-based identifiers.
- **Background idle CPU regression tests:** Verify and lock down background idle CPU loops with automated tests.
