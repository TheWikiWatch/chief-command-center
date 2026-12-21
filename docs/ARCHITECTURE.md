# Architecture

## Processes

The desktop app (Electron main process) is the only supervisor. It starts and watches:

| Process | What it runs | Lifetime |
| --- | --- | --- |
| Window | A BrowserWindow on `http://127.0.0.1:<ui port>` (a loopback client) | Closing it hides to the tray |
| Web server | The Next.js standalone server (`apps/web`), under Electron's Node | While the app runs |
| Chief gateway | `hermes -p chief gateway run` from the bundled payload, with this repo's plugins | In the background until Quit (cron jobs and phone alerts depend on it) |

The browser UI never sees a credential. The web server holds the bridge token in its environment and proxies `/api/bridge/*` to the gateway's loopback bridge (`hermes/plugins/chief-dashboard-bridge`).

## Data

| Where | What |
| --- | --- |
| The installed package (read-only) | Electron, the web server build, the Hermes payload (pinned upstream commit + patch queue), plugins |
| `%LOCALAPPDATA%\ChiefCommandCenter\hermes` | Chief's home (`HERMES_HOME`): `profiles/` (each bot's SOUL, memory, skills, routines, chat history, config, API keys), `kanban.db`, `fleet/records/` (mint records), `fleet/inbox/` (helper results), `fleet-archive/`, and `learning/` |
| `%LOCALAPPDATA%\ChiefCommandCenter\app` | App settings, logs, the downloaded speech model |
| The Second Brain folder (the user's choice) | Notes, tasks, the knowledge wiki |
| A backup folder (the user's choice) | `.chiefbackup` files |

Nothing personal is ever in this repository or the installer.

## Hermes: pinned, patched, app-owned

`hermes/pin.json` names the upstream commit; `hermes/patches` holds the few local patches, each with its reason and upstream status. `packaging/payload` builds the runtime with upstream's own native bundle builder, selecting only the tools and Python extras the app needs, and writes an install stamp that makes the app the payload's steward: `hermes update` refuses to modify it. Updates reach users only through app releases, after the compatibility suite passes on the new pin.

The payload is built on the release PC, so anything in it that names a folder names that PC's. Its venv's launchers (`venv\Scripts`) do, and fail elsewhere: the app never puts them on a PATH, and patch 0004 has Hermes put the interpreter itself first instead, with the bundled packages on PYTHONPATH. Nothing the app writes into a profile names the installed app's folder either, since it changes with every version.

Isolation from other Hermes installs on the same PC:

- `HERMES_HOME` is always set explicitly for app processes (a machine-wide `HERMES_HOME` from an older installer is never inherited).
- New installs use their own `HERMES_GATEWAY_LOCK_DIR`, because Hermes allows one gateway per lock directory ("one per host").
- An existing install that is adopted in place keeps the shared lock directory, so an old launcher can never start a second gateway beside the app's.

## Helper lifecycle and role packs

Specialist helpers run as separate Hermes profiles under `<HERMES_HOME>/profiles/<id>`, managed through the shared `fleet` module (`hermes/plugins/chief-dashboard-bridge/fleet.py` and `role_packs.py`, used by both the dashboard and the chief's `fleet` tools):

- **Mint (`fleet.mint` + `role_packs.setup`):** Gated by Hermes's `pre_tool_call` approval sheet (showing the SOUL, role pack, Second Brain access level, tool preset, first job, 2–5 acceptance checks, and optional routine). Calls `create_profile(..., no_alias=True, no_skills=True)` so no user-wide `.cmd` alias is created outside `HERMES_HOME`. Assigns one of five role packs from `role_packs.json`: `researcher` (`researcher-runbook`, vault `read`), `writer` (`writer-runbook`, vault `read`), `builder` (`builder-runbook`, vault `none`), `operator` (`operator-runbook`, `operator-health-check`, vault `read`, optional birth routine), and `reviewer` (`reviewer-checklist`, vault `read`).
  - Role runbooks live in `role_skills/` (outside `skills/` so provisioning does not install them into the chief), are copied into `<profile>/skills/helper-role/<name>/SKILL.md` with hashes in `.chief-bundled.json`, and are pinned in `skills/.usage.json`.
  - Tool presets are written to `agent.disabled_toolsets` (owners can toggle left-out toolsets back on in the helper's drawer, except `terminal` is locked out whenever vault access is `read`).
  - `curator.archive_after_days` is set to `90` (protecting skills created by the helper's background review; pinned role runbooks stay visible in `curator status`).
  - Writes a mint record to `<HERMES_HOME>/fleet/records/<id>.json` with birth settings and a `written` inventory. Partial mint failures roll back the profile, record, board card, and team section entry.
- **Probation:** Minting creates the helper's first card on `<HERMES_HOME>/kanban.db` in `goal_mode` (1-hour runtime cap) with the owner's 2–5 acceptance checks (`pending`, `needs work`, or `passed`). Fleet Health tracks new helpers for a **60-day window** (`newHelpers`), flagging an unfinished first job after 7 days, a role skill unused after 14 days, or a missing role skill.
- **Learning:** The bridge's `skill_events.py` hooks `on_skill_lifecycle` in both the chief and worker-mode helpers, appending events (with `SKILL.md` SHA-256 hashes) to `<HERMES_HOME>/learning/skill-events.jsonl` (rotated at 2 MB). The 30-minute learning ledger joins these to recorded skill versions (`skillUse`) and scores 48-hour edit episodes 14 days later against desk cards; the weekly distill reads `newHelpers` and `skillUse` and can emit `kind: "template"` proposals (which, when approved, update the chief's `fleet-builder` skill).
- **Retire, restore, and pre-0.1.59 helpers:** `fleet.retire` refuses while a helper is busy, exports the profile via `export_profile` (omitting secrets) into `<HERMES_HOME>/fleet-archive/` with the mint record embedded as `mintRecord` in the sidecar JSON, removes only the profile directory (never `delete_profile`), and drops the live record. `fleet.restore` imports the archive, re-grants provider keys, and writes `mintRecord` back to `fleet/records/<id>.json`. Helpers created before 0.1.59 have no mint record and remain unaffected (keeping legacy vault sharing, no read-only guard, and no inbox routing; owners can opt them into worker-mode guards via `role_packs.turn_on_guards`).

## Worker mode and Second Brain write guard

Every role-pack helper gets a copy of `chief-dashboard-bridge` in `<profile>/plugins/` configured with `settings.mode: worker` and `allow_tool_override: false` (never copying `.token`, and kept synced by provisioning). In worker mode the plugin registers only runtime hooks (`mail_guard`, `routines` guard, `vault_guard`, `skill_events`) — no HTTP server, no fleet tools, and no prompt sections.

Second Brain write access is never the default for a helper (only granted when ticked on the owner's approval sheet). A `read`-level helper receives `second-brain` (auto-loaded) and only the read-side toolkit skills (`obsidian-find`, `obsidian-recap`) as individual `skills.external_dirs` entries locked in its scope, without `second-brain-writes`.

In worker mode, `vault_guard.py` enforces read-only vault access for any helper whose mint record says `vault: "read"`:

- **File and patch blocking:** `write_file` and `patch` (including V4A file and move targets) pointing into `OBSIDIAN_VAULT_PATH` or self-guard files (`plugins/chief-dashboard-bridge`, `config.yaml`, `fleet/records/`) are blocked.
- **Terminal blocking:** `terminal` and `process_manage` are blocked outright (even if re-enabled manually; `terminal` is locked off in the drawer), because shell text cannot bound write targets and bundled Git MSYS tools crash at Low integrity.
- **Read-only code execution (`code_guard.py`):** `vault_guard.py` prepends `code_guard.install()` to every `execute_code` cell (after leading docstrings and `from __future__` imports). On a local Windows kernel, `code_guard.py` drops the kernel process to **Low mandatory integrity** (`S-1-16-4096`) — Windows refuses writes to ordinary folders from Python, C libraries, `ctypes`, and child processes while allowing reads, and integrity cannot be raised back (a drop failure aborts the cell) — and installs a `sys.addaudithook` that raises a plain error directing saves to `write_file()`. On non-Windows or non-local kernels, `vault_guard.ask_pre_tool_call` prompts the owner per cell (keyed by the cell's SHA-256; bypassed if approvals are off or in YOLO mode).
- **Known limits:** MCP tools, `computer_use` (left out of every role preset), and other plugins' tools are outside `vault_guard.py`; Windows brokers accepting Low-integrity requests are not blocked by Low integrity; helpers without a mint record (pre-0.1.59) are untouched.

## Helper results flow

Role-pack helpers have `reportTo: "chief"` and run in-app routines with `deliver: local` (worker profiles do not serve Command Center). On the gateway watch loop, `routines.relay()` routes completed runs:

- **Successes** (for in-app routines without an owner-chosen thread override) are filed as JSON items in `<HERMES_HOME>/fleet/inbox/` (deduplicated against `inbox/` and `inbox/handed/`).
- **Failures** bypass the inbox and post straight to the owner's chat as a routine failure card (unless failure alerts are muted).
- **Wake-gated chief review:** The chief's hourly `Fleet: helper results` job runs `scripts/helper_results.py` (copied from `ledger/helper_results.py`) before waking the model. If `fleet/inbox/` is empty, it prints `{"wakeAgent": false}` so no model call happens. Otherwise it hands up to 20 oldest-first items to the chief to check and summarize (or answer `[SILENT]`), moving processed items to `fleet/inbox/handed/` (keeping the newest 200). Fresh installs arm this job at setup; adopted installs arm it when the first role-pack helper is minted.

## Configuration

The web server reads only its environment (`apps/web/lib/server/app-config.ts`); the plugin reads the chief profile's environment (`hermes/plugins/chief-dashboard-bridge/README.md`). Optional integrations are off unless configured:

- Home's tasks can come from an Ops-compatible task service (`CHIEF_OPS_URL`) or, by default, the Second Brain folder.
- Fleet Health can read a learning ledger's report (`CHIEF_LEARNING_DIR`).
- Phone access uses Tailscale Serve, set up from Settings → Phone. The desktop app reads Tailscale's state and adds (or removes) one Serve entry, HTTPS → `http://127.0.0.1:<dashboard port>`; the dashboard admits a Serve request only with an allowed Tailscale login (`CHIEF_DASHBOARD_TAILSCALE_USER`, set by the same page; "only you" by default).

## Phone alerts

The bridge implements Web Push itself (`webpush.py`: RFC 8291 encryption, RFC 8292 VAPID) on the `cryptography` package Hermes already ships, so alerts need no extra dependency or interpreter.
