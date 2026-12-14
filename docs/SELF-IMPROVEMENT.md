# How the chief and its team get better, and what checks it

Two layers. Hermes itself improves skills and memory after conversations. The app adds the oversight: a record of every change, a verdict on whether it helped, and a weekly set of proposals the owner decides on.

This table compares the owner's original install (the reference this app reproduces) with the app as shipped. "Original" lists only what the app aims to match; integrations specific to one person's setup are listed at the end.

| Piece | What it does | Original install | The app |
| --- | --- | --- | --- |
| Background review (Hermes) | After a conversation, a background pass saves lasting facts to memory and patches or creates skills | On (Hermes default) | On (Hermes default) |
| Curator (Hermes) | Marks agent-made skills unused for 14 days stale, archives them after 30 (recoverable) | On | On, with a 90-day window (`curator.archive_after_days: 90`) for the chief and every role-pack helper (set at provisioning/mint unless the owner chose), guarding skills created by background review; role runbooks are pinned in `skills/.usage.json` at birth |
| Skill change log (Hermes) | Every skill mutation logged with before/after, `hermes curator rollback` | On | On |
| Memory | A bounded memory and user profile in every prompt | Chief's limits raised to 4400 / 2750 characters | The same for the chief (set at provisioning unless the owner chose); bots keep Hermes's 2200 / 1375. Fleet Health flags a memory 95 % full |
| Learning ledger | Every 30 minutes, records each skill file that changed and what changed it (background review or not). The app's own writes (an update's skills, its Second Brain skills, a copy into a new bot) are labelled as such and never counted as edits | The owner's own tool, scheduled by hand | Bundled (`ledger/learning_ledger.py`), armed automatically: `Fleet: learning ledger` |
| Episodes and verdicts | Edits within 48 hours are one episode; 14 days after, its desk's cards before and after decide "helped", "worse", "no clear change", "confounded" (crashes) | Yes | Yes (same code) |
| Flags | Churn (saying whether the background review made the edits), bloat, growth, a "worse" episode, a full memory, a stale proposal | Yes, pushed to the phone once each | Yes, pushed to the phone once each |
| Fleet Health view | Flags, skills by churn, episodes, diffs, hold-to-revert with a count of later edits, proposals | Yes | Yes, on by default |
| Weekly lessons distill | Reads the report, the owner's decisions and the week's corrections; writes up to five proposals; never applies anything | The owner's skill, Sundays | Bundled `fleet-lessons-distill` skill and job `Fleet: lessons distill (weekly)`; also reads `newHelpers` and `skillUse`, and appends the week to `learning/LEARNINGS.md` |
| Approve / Dismiss | The owner's decision on each proposal, shared by every device; an approved one is "applied" once the skill it names changes | Yes | Yes |
| New helpers | A helper's first 60 days: its first card (in goal mode, with 2–5 owner checks), days to its first finished card, rework, whether it loaded its role skills; flags for no finished first job after 7 days, a role skill never loaded in 14 days, or a missing role skill | No | Fleet Health's `newHelpers` table, from each helper's mint record (`fleet/records/<id>.json`), `kanban.db`, and `skill-events.jsonl` |
| Skill use | Which skill each run loaded, and which version (Hermes's `on_skill_lifecycle` hook, in the chief and in every worker-mode helper) | No | `learning/skill-events.jsonl` (rotated at 2 MB), joined by `SKILL.md` SHA-256 to the ledger's versions in `skillUse` |
| Template proposals | A lesson about how bots are set up; the distill proposes it, the owner approves, the chief edits its `fleet-builder` skill and Fleet Health observes the edit | No | `kind: template` in `proposals.json` |
| Helper results | A role-pack helper's scheduled results go to the chief, which checks them and tells the owner what matters; failures go straight to the owner's chat | No | `fleet/inbox/` → hourly wake-gated job `Fleet: helper results` (`helper_results.py`, silent when empty) |
| Monthly roster review | Who is busy, who is idle, at most three proposed changes | Yes | `fleet-ops` skill's roster review, job `Fleet: roster review (monthly)` |
| Second Brain routines | Morning note, nightly consolidation, weekly review, health check | Yes (the owner's vault skills) | Yes, from the bundled `obsidian-second-brain` toolkit; on/off and time in Settings |
| Second Brain first | The chief checks the Second Brain before answering from memory; every write follows the full rules | SOUL rule and a write-gate skill | SOUL section, `second-brain` skill auto-loaded in every conversation, `CRITICAL_FACTS.md` read into each of the chief's conversations as it starts (the file is the only copy; bots read it when needed), `second-brain-writes` write gate |
| Reasoning effort | How hard the model thinks | Set to the maximum by the owner | The provider's default (the owner's choice) |

## Helper lifecycle

Every specialist helper minted from 0.1.59 onward follows a three-stage lifecycle — **mint → probation → learning** — with explicit bounds on what it can touch and how its work reaches the owner.

### 1. Mint and role packs

Minting (`fleet.py`, `role_packs.py`) requires the owner's approval on Hermes's approval sheet (showing the SOUL, role pack, Second Brain access level, tool preset, first job with 2–5 acceptance checks, and optional routine). The SOUL must open with `"You are …"`, include the five required headings (`Job`, `Hard constraints`, `Reporting and hand-off`, `What you are not`, `When you disagree`), and reference only skills the helper will actually have.

Each helper chooses one of five role packs defined in `role_packs.json`:

| Role type | Role skills (`role_skills/`) | Default Second Brain | Toolsets left out at birth (`agent.disabled_toolsets`) | Birth routine |
| --- | --- | --- | --- | --- |
| `researcher` | `researcher-runbook` | `read` | `computer_use`, `image_gen`, `tts`, `cronjob`, `terminal` | No |
| `writer` | `writer-runbook` | `read` | `computer_use`, `browser`, `terminal`, `code_execution`, `cronjob` | No |
| `builder` | `builder-runbook` | `none` | `computer_use`, `tts`, `cronjob` | No |
| `operator` | `operator-runbook`, `operator-health-check` | `read` | `computer_use`, `image_gen`, `tts`, `terminal` | Optional |
| `reviewer` | `reviewer-checklist` | `read` | `computer_use`, `image_gen`, `tts`, `cronjob`, `code_execution`, `terminal` | No |

At mint:
- Role runbooks live in `role_skills/` (outside the bridge's `skills/` tree so provisioning does not install them into the chief) and are copied into `<profile>/skills/helper-role/<name>/SKILL.md`, hashed into `skills/.chief-bundled.json` (so Fleet Health treats them as app writes, not edits), and pinned in `skills/.usage.json`.
- `curator.archive_after_days` is set to `90`. Because Hermes's curator manages agent-created skills (`created_by: agent`), the 90-day window protects skills the helper's background review creates, while the pins keep its role runbooks visible in `curator status`.
- Tool presets leave out the role's unused toolsets (plus `terminal` whenever Second Brain access is `read`). The owner can add left-out toolsets back in the helper's drawer — except `terminal`, which stays locked out for read-only helpers.
- A copy of the bridge plugin is installed into the helper in **worker mode** (`mode: worker`, `allow_tool_override: false`, without `.token`), enabling the mail guard, routine guard, Second Brain read-only guard, and skill-use observer inside the helper's own runs.
- A **mint record** is written to `<Hermes root>/fleet/records/<id>.json` with the helper's metadata, approval, SOUL hash, pack/template versions, first card, vault level, pinned/locked skills, tool preset, `reportTo: "chief"`, and a `written` inventory. If minting fails part-way, the profile, record, board card, and team section entry are all cleaned up.
- **Retire and restore:** `fleet.retire` exports the profile without secrets into `<Hermes root>/fleet-archive/`, embeds the mint record under `mintRecord` in the archive sidecar, removes only that profile directory (never calling `delete_profile`), and drops the live record. `fleet.restore` imports the archive, re-grants the provider key, and writes `mintRecord` back to `fleet/records/<id>.json`.
- **Pre-0.1.59 helpers:** Helpers created before mint records exist have no file in `fleet/records/`. They stay untouched (legacy Second Brain sharing, no read-only write guard, no inbox routing), and the owner can optionally turn on the worker-mode mail/routine/skill-event hooks for them (`role_packs.turn_on_guards`).

### 2. Probation (first 60 days)

Minting creates the helper's first card on `<Hermes root>/kanban.db` in **goal mode** (`goal_mode: true`, 1-hour runtime cap) containing the owner's 2–5 acceptance checks. Its probation state is `pending`, `needs work` (if `changes_requested`, `blocked`, `gave_up`, or `crashed` occurred before completion), or `passed` (once `done`).

For the helper's first **60 days** (`NEW_HELPER_DAYS = 60`), Fleet Health's `newHelpers` view tracks probation status, days to first finished card, card rework count, and whether each role skill is present, pinned, and loaded. It raises three helper-specific flags:
- First job still not finished after **7 days** (warning).
- A pinned role skill is missing or archived (warning).
- A role skill has never been loaded after **14 days** (info).

### 3. Learning and curation

- **Skill-use events (`skill_events.py`):** In both the chief and every worker-mode helper, Hermes's `on_skill_lifecycle` hook appends events (`at`, `profile`, `skill`, `action`, `provenance`, `sha`, `task`, `session`) to `<Hermes root>/learning/skill-events.jsonl` (rotated at 2 MB, one backup `.jsonl.1`). For `loaded`, `patched`, `edited`, and `created`, `sha` records the resolved `SKILL.md` SHA-256 so the ledger can join usage to exact skill versions in `skillUse`.
- **Ledger episodes and verdicts (`ledger/learning_ledger.py`):** Runs every 30 minutes (`Fleet: learning ledger`), grouping edits within 48 hours into episodes and judging each episode 14 days after its last edit against the relevant desk's kanban cards (`helped`, `worse`, `no clear change`, `confounded`, `too early`, `too little work`).
- **Weekly distill and template proposals:** `Fleet: lessons distill (weekly)` reads `report.json` (including `newHelpers` and `skillUse`), `decisions.json`, and `proposals.json`. Lessons about how bots are built become `kind: "template"` proposals; once approved by the owner, the chief edits its `fleet-builder` skill and Fleet Health tracks the resulting change.
- **Curator window:** The 90-day `curator.archive_after_days` window protects agent-created skills from premature archival while pinned role runbooks stay anchored to the role.

### 4. Helper results flow

A role-pack helper's mint record sets `reportTo: "chief"`. Its in-app scheduled routines run with `deliver: local`, and the bridge's routine relay (`routines.py`) separates outcomes:
- **Successes** (for in-app routines without an owner-chosen thread override) are written as JSON items in `<Hermes root>/fleet/inbox/` (deduplicated against `inbox/` and `inbox/handed/`).
- **Failures** bypass the inbox and post straight to the owner's chat as a routine failure card (unless failure alerts are muted for that routine).
- **Chief's wake-gated review:** `Fleet: helper results` runs hourly using `scripts/helper_results.py` (installed from `ledger/helper_results.py`). When `fleet/inbox/` is empty, the script prints `{"wakeAgent": false}` so Hermes skips the model call completely. When items are waiting, it prints up to 20 oldest-first items for the chief to check against the roster and report only what matters (or reply `[SILENT]`), then moves them to `fleet/inbox/handed/` (keeping the newest 200). Fresh installs arm this job at setup; adopted installs arm it when their first role-pack helper is minted.

### 5. Read-only Second Brain access and the write guard

Write access to the Second Brain is never the default for a helper — it requires the owner's explicit tick on the approval sheet. A `read`-level helper gets the auto-loaded `second-brain` skill plus only the toolkit's read-side skills (`obsidian-find`, `obsidian-recap`), locked in its scope, with no `second-brain-writes` skill.

In worker mode, `vault_guard.py` enforces read-only access by destination rather than by parsing intent:
- **File and patch tools:** `write_file` and `patch` (including V4A file/move paths) targeting the Second Brain (`OBSIDIAN_VAULT_PATH`) or self-guard files (the helper's plugin copy, `config.yaml`, and `<Hermes root>/fleet/records/`) are blocked with a plain message.
- **Terminal:** `terminal` and `process_manage` are blocked outright (even if re-enabled in config, and locked off in the drawer) because shell command text cannot reliably bound write paths and bundled Git MSYS tools crash at Low integrity.
- **Code execution (`code_guard.py`):** Every `execute_code` cell is rewritten to call `code_guard.install()` first inside the persistent Python kernel. On a local Windows kernel, it lowers the kernel process token to **Low mandatory integrity** (`S-1-16-4096`) — Windows refuses writes to ordinary folders from Python, C extensions, `ctypes`, and child processes while allowing reads, and the process cannot raise its level back (if lowering fails, the cell does not run) — and registers a Python `sys.addaudithook` returning a plain message directing saves to `write_file()`. On non-Windows or non-local kernels, `vault_guard.ask_pre_tool_call` falls back to per-cell owner approval (keyed by the cell's SHA-256; bypassed if approvals are off or in YOLO mode).
- **Known limits:** MCP tools, `computer_use` (left out of every role preset), and other plugins' tools are not covered by `vault_guard.py`; a Windows broker accepting Low-integrity requests is not blocked by Low integrity; and pre-0.1.59 helpers without a mint record are unaffected.

## Not bundled (one person's setup)

Each of these depends on an account, a device or a habit of the original owner. A new owner can ask the chief to set up their own equivalent:

- drop-folder ingest and its integrity recovery;
- a weekday human-feedback brief;
- mail response watches tied to one mail client;
- watchdogs for one machine's gateway and other services;
- health sweeps for named bots.

## Where things are

- Fleet Health data: `<Hermes root>/learning/` (`report.json`, `report.md`, `ledger.db`, `proposals.json`, `decisions.json`, `LEARNINGS.md`, `skill-events.jsonl`).
- Helper lifecycle data: `<Hermes root>/fleet/records/<id>.json` (mint records), `<Hermes root>/fleet/inbox/` and `handed/` (helper results queue), `<Hermes root>/fleet-archive/` (retired helper archives with `mintRecord` sidecars), `<Hermes root>/kanban.db` (first cards and desk work).
- Jobs: the chief's cron jobs named `Fleet: …` and `Second Brain: …`. The app recreates a missing one, and leaves one the owner paused or retimed alone.
- Code: `hermes/plugins/chief-dashboard-bridge/learning.py` (jobs), `ledger/learning_ledger.py` (the ledger), `second_brain.py` (routines, auto-load, vault sharing), `skills/autonomous-ai-agents/` (distill, fleet-ops).
- Helpers and guards: `fleet.py` (mint, retire, restore), `role_packs.json` (role types, skills, tool presets, vault levels), `role_packs.py` (setup, mint records, probation, drawer settings), `role_skills/` (helper runbooks), `skill_events.py`, `vault_guard.py`, `code_guard.py`, `routines.py` (relay), `ledger/helper_results.py`.
