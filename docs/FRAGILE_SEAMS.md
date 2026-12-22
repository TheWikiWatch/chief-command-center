# ChiefDashboard fragile seams (test map)

| Seam | Failure mode we hit | Covered by |
|------|---------------------|------------|
| One-time approval | Plain text prompts leave native approval buttons deny-only | `test_adapter_media.py`, `run_chat_controls_contract.py` |
| Earlier engine recovery | Provisioning can open a database before startup records the new version | `boot.test.ts`, `upgrade54.test.ts` |
| Bundled npm | A nested negative glob can silently omit expected files | `packaging/payload/test_npm_tools.py` |
| Thinking vs tools+text | Assistant bubble with tools[] never cleared wait | `chat-tone.test.ts`, `thinking-chrome.test.ts` |
| Idle orphan Thinking | Status? unanswered after APPCRASH still showed Thinking | `chat-tone.test.ts`, `thinking-chrome.test.ts` |
| First-send race | busy cleared before generating; no optimistic timestamp | `thinking-chrome.test.ts` |
| pendingReply stick | Never cleared if the chief dropped turn | `thinking-chrome.test.ts` |
| Compact chat | Must not filter thinking transcript | `compact-filter.test.ts` |
| UTF-8 mojibake | TOOL Â· / Voice Â· / chevrons | `encoding-source.test.ts` |
| Prefs keys | Compact + font localStorage | `dashboard-prefs.test.ts` |
| Bridge /events | Pasted handler shadowed SSE → 404 | `bridge-contract.test.ts` (live) |
| Bridge auth | 401 without bearer | `bridge-contract.test.ts` (live) |
| generating flag | UI must trust bridge idle | `bridge-contract.test.ts` + chrome unit |
| Gateway APPCRASH mid-turn | Status? accepted then unclean exit | documented; soak via ops inject |
| Double `gateway run` | Job-object / duplicate process risk | manual/ops note in PROGRESS |
| Blobatar mouth | `blobatar._layout` is internal; React replaces the blob's markup on an expression change, so the injected mouth must re-attach | `mouth.test.tsx` (layout contract, re-attach); blobatar pinned to an exact version |
| Face clock measure/draw | Layout reads interleaved with transform writes thrash layout per face | `pointer-attention.test.tsx` (measure before draw) |
| Cursor attention | Eyes that lock onto a parked cursor, or flap at the edge of the radius | `pointer-attention.test.tsx`, `attentive-gaze.test.tsx` (decay, hysteresis) |
| VoiceStudio plugin | Backend down or slow must never silence the chief (Edge fallback); text must stay on loopback | `tests/python/test_voicestudio.py` |
| Phone alerts | Gateway's Python 3.14 can't load pywebpush (compiled 3.11 deps): every push failed silently; `ttl=0` dropped alerts to a dozing phone; a blocking send on the chief's event loop | `test_bridge.py` PushTests (ttl/timeout/Topic, helper fallback, never blocks); on a real install, Settings → Phone → Send a test alert |
| Service worker | Navigating the open app reloads it (lost state, unspoken replies); a push while the app is visible | `service-worker.test.ts`, `open-target.test.ts` |
| Skill revert | Reverting an older change wrote back the version before it, silently discarding every later edit | `test_learning_ledger.py` (refuses without `--discard-newer N`), `fleet-health.test.tsx` (arms first), `fleet-routes.test.ts` |
| Ledger output | Diffs with `→` crashed a Windows child's cp1252 stdout (500 on /api/fleet/diff) | ledger forces UTF-8; `runLedger` sets `PYTHONIOENCODING` |
| Rework flags | Counting edits flagged every skill Hermes' background review uses (it is told to edit after most conversations); counting files, front matter, moves and a new skill's first days inflated it; "Ask" fed the count | `test_learning_ledger.py` (saves, rework, front matter, moves, grace, asked tidy-ups, acknowledgements, run ids); PLAN-2026-10-06-fleet-health-rework |
| Today's sections | Ranking with a cap let old overdue cards hide everything due today; sections never cut Today off | `today-sections.test.ts` (16 overdue vs 2 due today) |
| DeepSeek peak holidays | `lib/deepseek-schedule.ts` HOLIDAYS covers 2026 only: a 2027 Chinese holiday shows as peak until it's added (published ~November) | `deepseek-schedule.test.ts` (unknown year says so) |
| Phone header widths | A `shrink-0` chip or status label beside a title that can shrink to nothing draws over it; status truncates first, titles keep a minimum | `deepseek-chip.test.tsx`; check at 375 px |
| Shared skill verdicts | Judged on every desk's cards, every shared skill edited in the same fortnight got the same "worse" numbers; judged on the desks in `.usage.json` instead | `test_learning_ledger.py` (`skill_users`, judgedOn, no desk → no verdict) |
| Flag acknowledgements | `flag-acks.json` is written by the dashboard and read by the ledger: both apply the same rule (hidden until `evidenceAt` passes the acknowledgement, or a week when it is null) | `fleet-routes.test.ts`, `test_learning_ledger.py` (`acknowledged`) |
| Outbox | A retry that doubles a message; a queued bubble matched by an arriving copy; the flush loop cancelled by its own commits | `chat-actions.test.tsx` (same id, reload, Cancel), `outbox.test.ts` |
| Long-poll | A bridge that answers at once turns the poll into a tight loop; header marks Chat stale during a 25s hold | client backs off after 3 quick returns; stale window 40s while long-polling; `transcript-live.test.tsx`, `LivePathTests`, live contract |
| Bridge token in the agent's environment | Hermes builds every child's environment from `os.environ` and its scrub doesn't know `CHIEF_DASHBOARD_TOKEN`, so the agent's terminal could call `/approve` on its own prompt | `bridge_token.take()` removes it at registration; `run_chat_controls_contract.py` ("the agent's terminal doesn't see the bridge token", via the fake model's `ENVCHECK`); `BridgeTokenTests` |
| Load earlier | History before a compaction is archived (`active = 0`); each compaction's copies duplicate its tail; a page of filtered rows repeats forever | `LivePathTests` (archived rows, all windows flagged, cursor moves on), `transcript-live.test.tsx` |
| Role-pack skills in the chief | Role runbooks live in `role_skills/`, outside the bridge's `skills/`: provision installs `skills/*/*/SKILL.md` into the chief, so a runbook there would land in the chief too | `test_role_packs.py` (`test_role_skills_stay_out_of_the_chiefs_own_skills`) |
| Curator and pins | Hermes 1.0.3's curator only manages skills marked `created_by: agent`; the app's role skills aren't, so their pins keep them visible in `curator status` rather than being what saves them. The 90-day window guards the skills a helper's background review creates | `run_mint_e2e_contract.py` (curator phase: kept at 60 days, put away after 90, the pinned runbook stays) |
| Second Brain read level | Most toolkit skills write notes (panel, synthesis, projects, world's PINNED.md, daily-note logs); only `obsidian-find` and `obsidian-recap` read. A read-only helper's writes are judged by where they land, in its own processes (`vault_guard.py`, worker mode): its `write_file`/`patch` into the vault, or into its own guard (its plugin copy, `config.yaml`, the mint records), is blocked; its terminal and `process_manage` are blocked outright, even when added back by hand (the drawer no longer offers it), because a shell command's text can't say where it writes and Git's msys tools crash at Low integrity, so no read-only terminal exists; every `execute_code` cell starts with a line that runs `code_guard.install()` in the kernel, which drops the kernel to Low integrity (Windows refuses its writes to ordinary folders, from Python, ctypes or any program it starts; reads work; it can't climb back) and adds an audit hook with a plain message. So a read-only helper's code writes no files anywhere and saves through `write_file()`. `vault_guard.py` also enforces a default-deny built-in allowlist (`SAFE_TOOLS`, `SAFE_PREFIXES`: `browser_`, `kanban_`, `connectors__`) plus recursive `tool_call` inspection, blocking MCP tools (`mcp_*`), other plugins' tools, `computer_*`, and unknown tools even when arguments carry no vault path. Limits: a third-party plugin registering a `browser_*`/`kanban_*`/`connectors__*` name (needs Hermes tool-origin provenance in `pre_tool_call`); remote MCP servers are blocked on `vault: "read"` helpers (use `vault: "none"` or `"write"`); newly added upstream Hermes built-in tools fail closed until allowlisted (caught by `compat.py`); a non-Windows or non-local kernel gets only the audit hook, so the owner is asked per cell (`ask_pre_tool_call`; approvals off or YOLO let it through); a Windows broker that accepts Low-integrity requests isn't covered; the level is read from the mint record, so a helper without one (made before 0.1.59) is untouched | `test_role_packs.py` (`VaultGuardTests`, `tools_off`, `set_tool`), `test_code_guard.py` (real child interpreter: open, rename, delete, mkdir, copy, sqlite, ctypes, cmd, a Python child; control without the guard), `fleet-ui.test.tsx`, `run_mint_e2e_contract.py` (vault phase: real terminal, kernel, file-tool, and simulated plugin/MCP writes through Hermes's dispatch) |
| Window occlusion (Windows) | Chromium parks the renderer of a window that other windows cover, or when the display is off: it paints nothing, its accessibility tree goes stale and tools that read windows report it hung. `CalculateNativeWinOcclusion` is turned off before ready (merged into any other `disable-features`); `backgroundThrottling` stays on and `disable-renderer-backgrounding` is never added, so a minimised or tray window is still throttled. The decorative animations pause while the window is blurred (`data-decor`) to offset the cost | `chromium-switches.test.ts`, `guards.test.ts` (visibility log), `decor-pause.test.tsx` |
| Reading and capturing the window (Windows) | Two traps for tools that read Chief from the background. UIA: Chromium answers UI Automation natively and builds the page's tree only when a client first asks, so the first answer has the window but no page (it comes ~0.4 s later), and `accessibility-support-changed` never fires for it (`window.accessibility` in the log says nothing about UIA). `UiaProvider` is no longer a feature in Chromium 152; forcing accessibility on costs renderer time on every change. Any UIA action (Invoke, Select, Toggle, SetValue) brings the window to the front: Chromium focuses the element as a user gesture. Pixels: with DirectComposition a classic capture (`PrintWindow` without PW_RENDERFULLCONTENT, GDI) is black, so `disable-direct-composition` is set on Windows. Idle cost: everything that animates must stop while the window is in the background (`data-decor`, the face clock, the team's light-ray shader), including a window that opened behind another and never saw a blur | `chromium-switches.test.ts`, `decor-pause.test.tsx`, `face-clock.test.tsx` |
| Kanban connect | `connect` lives in `hermes_cli.kanban_db_connect` in 1.0.3, not `hermes_cli.kanban_db` (which only re-exports `init_db`); the first card is made through it | `hermes_api.CAPABILITIES["role packs"]`, `run_mint_e2e_contract.py` |
| Worker-mode plugin copy | A helper's `plugins/chief-dashboard-bridge` is a copy; provisioning re-syncs it only when its config says `mode: worker`, and never copies `.token` | `test_provision_toolkit.py` (`HelperTendingTests`), `test_role_packs.py` |
| Helper results | A role-pack helper's in-app routine results go to `<root>/fleet/inbox/` and reach the owner only through the chief's wake-gated `Fleet: helper results` job; its failures go straight to the owner's chat. An adopted install arms that job only with its first role-pack helper (minting arms it) | `test_routines.py` (relay), `test_role_packs.py` (`HelperResultsTests`), `run_mint_e2e_contract.py` |
| Updates card Advanced fold | The desktop shell exposes `updates:feedStatus` alongside `updates:feed` so the page can tell a custom source from the build's built-in default (older shells fall back to treating empty or folder sources as custom); saved keys are never deleted automatically | `update-card.test.tsx`, `update-from-behind.test.tsx`, `release-source.test.ts` |
| Bundled vault templates & Folder Maps | Every folder named in the PARA/Wiki Folder Maps must exist in its template manifest, and `install_bundled_skills` updates only unedited copies matching `.chief-bundled.json` | `test_provision_toolkit.py` (`BundledVaultTemplateTests`, `BundledSkillsInstallTests`) |
| Background idle animations | Every infinite CSS animation in `globals.css` (plus `blobatar/motion.css`'s `.mo-*` rules and Tailwind `.animate-ping`/`.animate-pulse`/`.animate-spin`/`.animate-bounce`) must pause under `:root[data-decor="paused"]` (with `[data-face-busy="true"]` keeping busy Blobatar faces moving), no component may use infinite SVG SMIL `<animate>`, and every `requestAnimationFrame` loop must guard against `inBackgroundNow()` / `visibilityState === "hidden"` (with `face-clock.ts` skipping non-busy entries in the background) | `decor-pause.test.tsx` (static + runtime), `face-clock.test.tsx`, `check-my-system.test.tsx` |
| Proposal hashing & scoping | `learning_ledger.py` (`proposal_hash`) and `apps/web/lib/server/fleet.ts` (`proposalDigest`) must compute the exact same compact UTF-8 SHA-256 over `[id, kind, target, change, scope ?? "", why ?? ""]` (rejecting non-string `scope`/`why`), and `skill` proposals match edits only on exact `(scope, target)` so sibling copies in other profiles or `shared` never cross-match; unhashed legacy decisions stay read-safe and flag conflict if still in the live queue | `test_learning_ledger.py`, `fleet-routes.test.ts`, `upgrade-reservations.test.ts` |
| Compat sandbox first card (Windows breakaway) | Hermes 1.0.3's `kanban_worker_client` auto-starts an absent profile gateway via `spawn_unmanaged_gateway` (`CREATE_BREAKAWAY_FROM_JOB`), which fails with `windows_breakaway_unavailable` inside a Windows Job Object without `JOB_OBJECT_LIMIT_BREAKAWAY_OK`, and reconnects to cold-start the root multiplexer gateway (with embedded kanban dispatcher enabled) if a helper gateway lacks `gateway.standalone: true` or exits before the worker client finishes polling its terminal `prompt.receipt`; minted helpers MUST NOT persist `gateway.standalone: true` (Hermes's `profiles_to_serve(multiplex=True)` skips standalone profiles, silently stopping Chief's gateway from ticking any helper's routines) or `kanban.dispatch_in_gateway: false`; `with_helper_gateway_isolation` stays test-only and strictly scoped to `phase_first_card()` with byte-for-byte restore, while Chief's gateway holds `.dispatcher.lock` in production and dispatches helpers' first and subsequent cards | `test_role_packs.py`, `test_provision_toolkit.py`, `test_compat_first_card.py`, `run_mint_e2e_contract.py` (`phase_first_card`) |
| First-card chat notify & turn cap | `role_packs.create_first_card()` calls `kanban_db.create_task()` directly (bypassing `tools/kanban_tools.py` auto-subscribe), so it explicitly sets `goal_max_turns` (`8`) and subscribes Chief's Command Center DM via `hermes_cli.kanban_db_notify.add_notify_sub` (graceful on older/stubbed Hermes) with `notifier_profile="chief"` so helper gateways ignore it | `test_role_packs.py` (`FirstCardTests`), `test_hermes_api.py`, `run_mint_e2e_contract.py` |
| Helper role-skill flag keys | Helper role-skill flags (`role-skill-archived`, `role-skill-unused`) must emit `<scope>/<skill>` keys matching `skills[].key` and `flag-acks.json` `asked` entries (and `resolveSkillKey` stays scoped to `flag.desk` on legacy bare names and hides dead "Show changes" jumps when an unedited/missing skill isn't in 30-day `report.skills`) | `test_learning_ledger.py`, `fleet-health-probation.test.tsx` |
| Structured mint approval parser | `apps/web/lib/mint-approval.ts` parses `fleet.py`'s `_mint_sheet` lines strictly and returns `null` (falling back verbatim in `ApprovalSheet`) on any unrecognized header line, duplicate `Its SOUL:` marker (newline spoofing in `Id:` / `Working folder:`), or non-write card containing a ticked Second Brain write line so security warnings are never hidden or softened | `mint-approval-card.test.tsx`, `approval-honest.test.tsx` |
| Pre-approval mint quality gates | `fleet.pre_tool_call` runs right before `fleet.ask_pre_tool_call` (`__init__.py`) to block invalid `fleet_mint` drafts (and affirmative SOUL contradictions against `toolsOff` or read-only/none Second Brain, without flagging negative prohibitions) before an Approve sheet opens; valid calls return `None` so `ask_pre_tool_call` still requires the owner's click, and `fleet.mint()` repeats every check as defense-in-depth | `test_role_packs.py` (`SoulTests`, `WorkerModeTests`), `test_fleet.py` (`PreApprovalMintGateTests`), `run_mint_e2e_contract.py` (`phase_mint`) |
| Per-helper model & effort at mint | When minting on a non-Chief provider, `fleet.mint()` passes `seed_model=False` to `create_profile` (when supported) and grants only the chosen connected provider inside the rollback block; `role_packs.json`'s `suggestedEffort` is hint-only (never silently applied), `providers.provider_label()` never leaks secrets, and `provision.tend_helpers()` never alters existing helpers' model or effort | `test_fleet.py`, `test_role_packs.py`, `mint-approval-card.test.tsx`, `run_mint_e2e_contract.py` |
| Post-mint Second Brain access control | `role_packs.set_vault_access()` is owner-UI-only (`POST /fleet/vault` in `bridgePost` requiring `owner_confirmed is True`, never in `fleet.TOOLS`), fails closed when lowering to `"read"` (locks out `readOnlyToolsOff` and bumps mint-record `(mtime_ns, size)` before skill updates so `vault_guard._refresh()` flips immediately), `second_brain.setup()` never auto-grants waiting helpers, and `profileResponse()` in `apps/web/app/api/bridge/[...path]/route.ts` forwards a strictly sanitized `HelperSetup` | `test_role_packs.py`, `test_second_brain.py`, `test_bridge.py`, `vault-access-control.test.tsx`, `second-brain-setup.test.tsx` |

## Commands

```text
npm test             # unit/regression; live bridge checks stay skipped
npm run test:bridge  # three live checks; see README "Check" for the enable flag
```

Live checks need `CHIEF_BRIDGE_SMOKE=1` and `CHIEF_BRIDGE_TOKEN` (same secret as `CHIEF_DASHBOARD_TOKEN`, process environment only). Optional `CHIEF_BRIDGE_URL` overrides `http://127.0.0.1:7790`.

## Stopping a gateway when more than one Hermes install is on the PC

`hermes -p <profile> gateway stop` on Windows is not scoped to `HERMES_HOME`. It ends the per-user scheduled task named after the profile (`Hermes_Gateway_<profile>`), and it sweeps gateway processes. On 2026-09-30 a test run of it, against a throwaway home, stopped the live install's gateway on the same PC; its guard restarted it within about a minute.

This app never calls it. To stop its own gateway, it writes Hermes's own planned-stop marker in its own profile home for its own gateway pid; the gateway drains and exits. Only then, if needed, does it end its own process tree. The code is `requestScopedStop` in `apps/desktop/src/gateway.ts`, and `gateway_smoke` in `packaging/upstream/compat.py`.

Quit asks "Chief is busy: Wait / Quit now" (a native dialog) while a turn is still ending, and the chief's words show before its turn ends. The Electron smoke test (`scripts/smoke-electron.mjs`) answers that dialog "Wait for Chief" before quitting; without it, the quit timed out whenever the timing landed in that moment. On a timeout it ends the whole process tree, or the throwaway gateway keeps running and its folder stays locked.

After a clean quit, the throwaway gateway can still hold a cache lock or write a log for a few seconds, so deleting the smoke test's work folder failed with EBUSY or ENOTEMPTY and failed the release over cleanup alone. The smoke test now waits (Node's own retries, about 14 s) and only reports a folder it still can't remove.

The gateway's `gateway.pid` appears a few seconds after `/health` answers, so a stop right after start must wait for it. A test that stops its own gateway should check that a live install on the same PC is unaffected: its `gateway-starts.log` line count doesn't change.


## Creating and removing worker profiles

Two Hermes profile helpers reach outside the profile they are given:

- `hermes_cli.profiles.create_profile` writes a command wrapper (`<name>.cmd`) into a user-wide folder on `PATH`, unless it is called with `no_alias=True`. A second install's wrapper would shadow the first's. `fleet.mint` always passes `no_alias=True`.
- `hermes_cli.profiles.delete_profile` disables the per-user scheduled task `Hermes_Gateway_<name>` and deletes the wrapper, both by name, so it can break a profile of the same name in another install. `fleet.retire` never calls it: it exports the profile (Hermes's own `export_profile`, which leaves out keys), refuses while the bot is working, and then removes only that profile's folder itself.

`hermes/tests/contract/run_fleet_contract.py` checks that minting writes no wrapper and that the archive holds no `.env` or `auth.json`.

Since 0.1.59 a mint also writes a record, `<root>/fleet/records/<id>.json` (`role_packs.py`), listing every file and setting it wrote (`written`). Retiring moves the record into the archive's sidecar (`mintRecord`) and restoring writes it back; a mint that fails part-way removes the profile, the record, its place on the team and its first card. `hermes/tests/contract/run_mint_e2e_contract.py` mints one helper per role type on a fresh install in a sandbox where every home folder is redirected, and checks nothing lands outside the Hermes root.

## What the chat shows besides transcript rows

`hermes/plugins/chief-dashboard-bridge/chat_state.py`; test map: `hermes/tests/test_chat_state.py`, and the questions and live-steps checks in `hermes/tests/contract/run_chat_controls_contract.py`.

- **The chief's questions (`clarify`).** The adapter overrides Hermes's `send_clarify`, so no text prompt goes to the outbox. The bridge reads the open question from `tools.clarify_gateway` (`get_pending_for_session(..., include_choice_prompts=True)`) and answers through `resolve_gateway_clarify`. The adapter marks every question as accepting free text (`mark_awaiting_text`), so a typed message answers it too. If Hermes renames these, the contract fails at "the question comes with the transcript".
- **Notices.** Every adapter send is written to the outbox, replies included. A notice is an outbox row whose text isn't a transcript reply, or a piece of one. Hermes saves a reply's row before it sends it; if that order ever flips, a reply could flash as a notice. "⏳ Working" busy lines are never notices and never push to the phone.
- **Live steps.** A turn's rows reach `state.db` only when the turn ends. The adapter declares `supports_status_text`, so Hermes calls `set_status_text` as each tool starts. To label steps in the app's words, the plugin wraps `agent.display.build_status_phrase` (`chat_state.install_status_capture`). The wrapper notes the tool and arguments on the same thread, just before `set_status_text`. Without the wrapper, the bridge falls back to Hermes's own phrase, tidied. Deferred tools (Hermes's `tool_search` defer list) that the model calls directly are refused before they start, so they show no step. The test model uses `skills_list` for that reason.

## The bundled Second Brain toolkit

`hermes/vendor/obsidian-second-brain/` is a pinned release of the public `obsidian-second-brain` toolkit (MIT), built with its own Hermes build. It is re-vendored with `packaging/upstream/osb_vendor.py --tag <tag>`. Test map: `hermes/tests/test_provision_toolkit.py` and `hermes/tests/contract/run_second_brain_contract.py`.

- **Script calls.** The toolkit's skills run its helper scripts with `uv run --directory "$HOME/.hermes/skills/obsidian-second-brain" …`. That would make `uv` download the toolkit's dependency set, and it names the wrong folder. `provision.install_toolkit` rewrites each call to `PYTHONPATH="<site-packages>" "<the app's Python>" "<install root>/scripts/<script>.py"`. A new upstream form of the call that the rewrite doesn't match leaves a `uv run` behind; the test "never call uv" fails.
- **Left out.** The research skills (paid keys, Whisper and PyTorch downloads), `create-command` and `obsidian-retrieval-eval` (Ollama). `vendor.json` lists them.
- **Folders.** The toolkit finds folders through a `## Folder Map` table in the vault's rules file. It looks for `_CLAUDE.md`, which in this app is a pointer to `AGENTS.md`. The app's template writes the map, and `second_brain.upgrade()` appends it to an app-made `AGENTS.md` that lacks one.
- **Routines** are cron jobs in the chief's profile named `Second Brain: …`; the app finds them by name. Renaming one in Hermes makes the app create it again.
- **Second Brain first.** `skills.auto_load: [second-brain]` pins the skill into every new session. `CRITICAL_FACTS.md` is never copied into it: the bridge registers a system prompt section (`chief-critical-facts`, `second_brain.facts_prompt`) that reads the file when each of the chief's conversations starts, in every chief process (gateway, jobs, terminal). Bots get the skill through `share_with()` and read the file when they need it; the toolkit comes through `skills.external_dirs`. Copying the facts into the skill made it churn in Fleet Health and undid hand edits within a minute.
- **Skills the app writes must say so, and must not name a moving path.** Each is recorded with its content hash (`.chief-bundled.json` for bundled skills and the toolkit, `skills/.chief-generated.json` for the rendered Second Brain skills), and the learning ledger labels a file matching its record `installed`, not an edit. An edited one is kept and no longer updated. A path in a skill's text must not change between versions: the installed app's folder is named for its version, so the toolkit calls plain `python` (the agent's own, see below). Otherwise every update rewrites those files and Fleet Health reports churn.
- **The default SOUL.** `seed_soul()` replaces an unedited earlier default. It recognizes those by digest (`_PREVIOUS_DEFAULT_SOULS`). When `second_brain/SOUL.md` changes, a unit test fails until the old digest is recorded.

## Threads, routines and usage

`threads.py`, `routines.py` and `usage.py` in `hermes/plugins/chief-dashboard-bridge/`. Test map: `hermes/tests/test_threads.py`, `hermes/tests/test_usage.py`, `hermes/tests/contract/run_usage_contract.py`, `hermes/tests/contract/run_routines_contract.py`, and the thread and routine checks in `hermes/tests/contract/run_chat_controls_contract.py`.

- **A thread is a chat id.** The main thread is the home channel (`owner`). Others are `owner.t-<8 hex>`, so their session keys are `agent:main:command_center:dm:owner.t-…`. `data.resolve_session_key` skips those keys when it looks for the main chat. If Hermes changes how it builds session keys from chat ids, the contract fails at "their transcripts stay apart".
- **Fresh start answers Hermes's confirmation.** `/new` asks through `tools.slash_confirm`. The bridge waits up to 8 s for `get_pending(session_key)` and then sends `/approve`. If Hermes stops asking, the fresh start still works; if it renames the module, the bridge never approves and the contract fails at "a fresh start is accepted".
- **A bot's routine can't deliver into the app itself.** Hermes's pre-run check blocks a job whose delivery platform the job's profile doesn't serve (`cron/scheduler_preflight.py`), and bots don't serve the Command Center. A bot's routine is saved with `deliver: local`. Its thread is kept in the chief's profile (`routine_threads.json`), and `routines.relay()` (watch loop, about every 10 s) posts each new run's `## Response` from the job's output folder into that thread. The last run relayed is in `routine_relayed.json`. If Hermes changes its output file layout, nothing is relayed, and the contract fails at "a bot's routine runs and reports into the main thread". The chief's own routines still deliver through Hermes (`command_center:<chat>`).
- **Built-in routines are found by name** (`Second Brain: …`, `Fleet: …`), as before.
- **Usage is read from Hermes's per-model ledger, not the session row.** The model picker switches a live conversation without a new session, and `sessions.model` keeps the model the session *started* on (`COALESCE(model, ?)`). So `usage.py` reads `session_model_usage`: one row per session, model, provider and task, added to on every API call with the model that call used (task `''` is the conversation, other tasks are titles, compression and so on). Whatever a session's totals hold beyond its ledger rows stays with the session's own model. The run contract fails at "the ledger splits the conversation by model and provider" if Hermes stops recording it that way.
  - **Days come from the bridge's own journal** (`usage_journal.db` in the chief's profile), because Hermes keeps only running totals: a long conversation's row covers its whole life, and dating it by its last call put weeks of use on one day (0.1.12–0.1.15 showed about 50× the real tokens for "today"). Each sync (on every read, and every 5 minutes through the watch loop's budget check) records only what each row grew since its mark, on the day of the row's latest call. A row seen for the first time is spread over its active days by the chief's replies (assistant messages) per day. `exactSince` in the summary is when the journal began; earlier days are estimates, and the Usage page says so.
  - The journal keeps usage after Hermes prunes sessions, and a shrinking total never makes a negative day. Deleting the journal rebuilds it on the next read, with every day before then estimated again.
  - Provider dashboards count days in UTC; the journal uses this PC's local days, so a single day can differ a little near midnight.
  - A row's cost is its actual cost when Hermes has one, else its estimate. Tokens with no cost count as unpriced, not free. The budget lives in the chief's profile (`usage_budget.json`). One notification is sent per month, and nothing is ever stopped.

## Second Brain formats

`second_brain.py`, `second_brain/template-wiki/`, the `skill-*` folders beside it, `drop_gate.py`, and `apps/web/lib/server/today-index.ts`. Test map: `hermes/tests/contract/run_second_brain_contract.py` (the wiki section), `apps/web/tests/today-kanban.test.ts`, `apps/web/tests/second-brain-setup.test.tsx`.

- **The rules file decides.** `manual()` treats `_CLAUDE.md` as the folder's own manual unless it is the app's short pointer (`# Rules for agents` … `[[AGENTS]]`), then `AGENTS.md` unless it is the pointer the other way. If those pointer texts change, an app-made vault looks like an owner's own manual, and keep-mode setup adds nothing to it.
- **Format detection:** `wiki/` plus `raw/`, or a `_CLAUDE.md` mentioning both, means the wiki format. A PARA vault with a `wiki/` and a `raw/` folder of its own would be detected as wiki; setup then offers a one-click switch back.
- **Folder Map.** The toolkit's skills read the `## Folder Map` table in `_CLAUDE.md` (`references/folder-map.md`); the wiki template's manual has one. Without it, the toolkit falls back to its wiki-style defaults, which match.
- **The drop gate** is a cron `script` in the profile's `scripts/` (Hermes runs scripts only from there). It runs from the vault (the job's `workdir`) and prints `{"wakeAgent": false}` when there is nothing to file. If Hermes changes the wake-gate contract (`cron/scheduler_prompt.py`), the contract fails at "an empty drop folder never wakes the model".
- **The morning brief is mirrored into the chat session** (`attach_to_session`). Hermes stores the copy as a user row starting `[Cron delivery:`; `data.transcript` hides those rows, and the notice shows the brief once. If Hermes changes that prefix, the brief appears twice, once as if the owner had sent it. `test_bridge` covers the filter.
- **Kanban boards** are recognized by `kanban-plugin:` in the properties block only. The column mapping is by keywords (Backlog, This Week, In Progress, Waiting On, Next Week, Done; unknown headings count as Backlog), and reading stops at `%%`.

## Adopted installs

`apps/desktop/src/store.ts` (`adopted`), `apps/desktop/python/provision.py --adopted`, `second_brain.adopted()` and `learning.ensure()` (both read `CHIEF_ADOPTED`), and `packaging/migrate/adopt.py`. Test map: the adopted section of `run_second_brain_contract.py`, `AdoptedInstallTests` in `test_provision_toolkit.py`.

- **The owner's skills win by name.** The app looks for a same-named skill anywhere in the profile's skills and its `skills.external_dirs`. A skill counts as the app's only if its frontmatter says `author: Chief Command Center`; anything else is the owner's and is never shadowed. Renaming that author line in a bundled skill makes the app treat its own skill as the owner's.
- **The toolkit is the owner's** when an external skills dir holds `obsidian-second-brain`. The always-loaded skill's `{{toolkit}}` then points there. If the owner deletes it later, the app reinstalls its own only when not adopted.
- **The old `command-center` plugin must stay off:** the app's bridge registers the same platform. `adopt.py` moves it aside and removes it from `plugins.enabled`.
- **The old launchers** (the guard task and Startup VBS that start this profile's gateway) are found by their reference to `profiles\<profile>\gateway-service`. `adopt.py --rollback` turns them back on.
- **Fleet Health runs the app's ledger** on the install's own report folder (`learningDir`) unless `ownLedger` is set. `learning.adopt_ledger()` points any job whose script is named like `learning_ledger` at the copy in `scripts/learning_ledger.py` and records the old script in `<learning>/ledger-switch.json`; `ownLedger: true` (CHIEF_OWN_LEDGER) restores it at the next start. The contract checks both directions.
- **`gateway.standalone: true`** on the chief profile (set by provisioning) is what lets the app run that profile's gateway at all. Without it, Hermes 2026.9.x refuses a named profile's own gateway unless a Hermes launcher for that profile is registered on the Windows account. Hermes calls the key a temporary shim, "removed once multiplexing gaps are fixed". When an upstream pin drops it, the compatibility suite's "gateway start, bridge, stop" fails (exit 78), and the app must move to running the host gateway from the default profile.

## The chief's name

`apps/web/lib/identity.ts`, `isChief` in the bridge's roster (`data.py`) and `apps/web/lib/types.ts`. Test map: `apps/web/tests/last-chief.test.ts`, and the sample chief "Nova" throughout the tests.

- **Nothing names the chief in code.** The chief is the profile `chief` (`isChief` on its roster entry); every word on screen uses its own title through `useAssistantName()`, falling back to "Chief". Tests use a deliberately non-default name (Nova) so a hard-coded name fails them. The owner's own chief's name is on the private denylist (`.privacy-denylist`, and the CI secret `PRIVACY_DENYLIST`), so `npm run privacy` fails if it comes back.
- **The last-known chief** (shown asleep while the gateway is down) lives under `chief-last-known`. Earlier versions used another `chief-last-…` key; `readLastChief()` moves it over once and recognises the record by its id (`chief`), not by a flag name.
- **Phone alerts are tagged `chief-reply`.** Alerts shown before the update carried the old tag, so the app doesn't close those automatically when the conversation is opened; that affects only alerts already on a phone at update time.

## Phone access (Tailscale Serve)

`apps/desktop/src/tailscale.ts`, the `phone:*` IPC in `apps/desktop/src/main.ts`, `apps/web/components/phone/`, `apps/web/lib/tailnet-guard.ts`, `apps/web/proxy.ts`. Test map: `apps/desktop/tests/tailscale.test.ts`, `apps/web/tests/phone-settings.test.tsx`, `apps/web/tests/phone-this-device.test.tsx`, `apps/web/tests/tailnet-guard.test.ts`.

- **The app owns exactly one Serve entry.** It reads `tailscale serve status --json`, marks the HTTPS entry whose `/` handler proxies to `127.0.0.1:<ui port>` as its own, and changes only that one (`serve --bg --yes --https=<port> http://127.0.0.1:<ui>`, and the same with `off`). It never runs `serve reset`: the owner may serve other things (another port on the same PC). Serve's HTTPS ports are 443, 8443 and 10000; when 443 is taken it uses the next free one.
- **Serve waits on a consent link** when the tailnet hasn't allowed Serve or HTTPS yet. `enableServe` returns the first `https://login.tailscale.com/…` link it prints and ends the wait (20 s at most). If Tailscale changes that output, Turn on reports "didn't answer in time" instead of offering the link.
- **The CLI's JSON shapes** (`status --json`: `BackendState`, `Self.DNSName`, `Self.UserID` → `User[id].LoginName`, `CertDomains`; `serve status --json`: `Web["host:port"].Handlers["/"].Proxy`) are parsed in `parseStatus` / `parseServe`. A change there shows as "isn't answering" or a step stuck at to-do.
- **"Only you" is `CHIEF_DASHBOARD_TAILSCALE_USER`** in the desktop store's `webEnv`, which the dashboard server reads at start: changing it restarts that server (about a second). An empty value lets every login on the tailnet in (the behaviour before this page), so turning phone access on the first time sets it to the PC owner's login.
- **The dashboard port can move** (3000 busy at start, `choosePorts`). `phoneServe` in the store remembers the Serve port and the ui port it pointed at, so the page can say the address points nowhere and offer Fix it.
- **On the phone, Settings → Phone** is the page opened through Serve (a non-loopback host). Android's install button needs `beforeinstallprompt`, captured by `lib/install-prompt.ts`, which `command-shell.tsx` imports so it listens from the first moment. iPhone allows Web Push only from the Home Screen app, so alerts stay disabled in Safari with a reason.
- **The bridge's push routes** `push/subscriptions` (a count only), `push/test` and `push/unsubscribe` are on the proxy allow-list for this page.

## Update history

`apps/desktop/src/release-history.ts`, `onVerified` in `apps/desktop/src/updater.ts`, `apps/web/lib/server/update-history.ts`, `apps/web/components/updates/update-history.tsx`. Test map: `apps/desktop/tests/release-history.test.ts`, `apps/web/tests/update-history.test.tsx`.

- **Every release description is kept as signed**, in `<appDir>/release-history/<version>.json` + `.sig`, verified before writing and again when the desktop reads it. The dashboard server reads the same files (it trusts the app's own folder and doesn't re-verify), so the phone sees the list too.
- **GitHub feeds sync the whole list** with `GET /releases?per_page=100`, then the two small assets of each release not kept yet. A folder feed keeps only what its checks have seen. Over 100 releases, the oldest stop arriving (add paging then).
- **Install dates** come from `update-history.json`, written on the first start of each version (`recordInstall` in `boot()`), from 0.1.13 on. Earlier installs show only their release dates.
- **One card at a time:** while a newer version is offered (even after Later), What's new stays hidden, and notes for a version a newer update replaces are marked seen instead of waiting (`newer` from `useUpdates()` in `command-shell.tsx`).
- **What's new** shows the running version's notes once per device (`chief-whats-new-seen` in localStorage), for 14 days after an update that replaced an older version, and only when its notes are kept.

## Installing an update

`prepare()` and `restart()` in `apps/desktop/src/updater.ts`; `apps/desktop/src/update-helper.ts` (the helper's copy, job, stage, hand-off, result) and `install-package.ts` (WMI launch, the fallback installer); `readChiefLook`, the updater's deps and `markReady` in `main.ts`; `bringToFront` and `announceUpdate` in `window.ts`; the helper itself in `apps/desktop/updater-helper/` (built by `apps/desktop/scripts/build-updater.mjs`). Test map: `apps/desktop/tests/updater.test.ts`, `update-helper.test.ts`, `install-package.test.ts`; `apps/web/tests/update-card.test.tsx`, `chief-look.test.tsx`.

- **Prepare, then restart.** A release is downloaded, backed up for (when it brings a different Hermes) and staged by Windows while Chief runs (`ChiefUpdater.exe stage`, a hidden child); the restart only registers the staged package. A staging failure isn't an error: the restart then installs the whole package, with progress in the same window. Windows' own maintenance clears a staged package nobody registers; nothing in the app removes one.
- **One prepare and one restart at a time.** Both keep their running promise and hand it to any second call, so a double click, the card's "restart when Chief's done" retry, the same card in Settings or the automatic prepare after a check can't stage or hand Windows the package twice (0.1.13 was installed twice, 34 s apart, before this). A check never knocks a release that is downloading, preparing, ready or restarting back to "available".
- **The helper runs from a copy outside the package** (`<appDir>\updater\ChiefUpdater-<version>.exe`): the copy inside is replaced by the very install it performs. `apply` is started through WMI (`Win32_Process.Create` with `ShowWindow`), so it has no package identity and isn't in the app's job: Windows shuts every process of the package down to replace it.
- **Two installers never run at once.** The app quits only after the helper writes `shown-<version>`; a helper that doesn't show its window within 10 s is killed (by the pid WMI reported) before the fallback runs. The fallback is the old `Add-AppxPackage` script, run as `conhost.exe --headless` with `ShowWindow = 0`: on Windows 11 a console started any other way opens in Windows Terminal, which `-WindowStyle Hidden` can't hide (that window was the "looks crashed" report).
- **Smart App Control can block the helper.** Testers trust our certificate only in `TrustedPeople`, which covers the MSIX, not a standalone exe, so on a PC with Smart App Control on, the copied helper may not start. The fallback covers it; the update then takes about a minute with no window but the card's "reopens by itself" line.
- **Register only once the package is quiet.** The helper waits for the app's pid to exit and then for no process to run from the old install folder (20 s, then forces). Registering while the old desktop container is still alive is a known MSIX failure (`0x80070020`, unlaunchable until sign-out); if activation fails that way, the helper says Windows needs a restart instead of looping.
- **The update window closes when the reopened app is up**: the app writes `ready-<its version>` in `<appDir>\updater` on its first page load (the boot page). A failed install reopens the old version, so the helper waits for `ready-<from>` then. Stale markers are removed before each hand-off.
- **Failures reach the next start.** The helper (and the fallback script) write `update-result.json`; the next start reads it once, logs it and shows "The update to X didn't finish: … You're still on Y" with Try again.
- **The window shows Chief's own face and colour**: `window.__chiefLook()` (`components/chief-look.tsx`) rasterizes a still, idle copy of the face kept off-screen (computed paint inlined, `lib/face-snapshot.ts`), read by `readChiefLook` at the start of `stopChief`, before the page dims. No face (a photo that won't load, an older page) falls back to the app icon.
- **The reopened window must be raised.** The helper activates the app through `IApplicationActivationManager` after `AllowSetForegroundWindow`, which normally brings it to the front; the fallback relaunches it as a hidden background process, and Windows' focus-stealing protection keeps that window behind the others. The first start after an update (`lastVersion` older than this version) still raises it with a brief always-on-top, flashes the taskbar button if focus is withheld, and shows a "Chief updated to …" notification once Chief is up.
- **`logs\update-install.log`** has the staging and helper lines (`staging …`, `apply 0.1.30 -> 0.1.31: <step>`), or the fallback installer's, then the app's own: `result …`, `reopened <version>`, and `ready <version>; window shown/hidden`. A graphics-process crash (a blank window) goes to `logs\desktop.log`.
- **An installed app updates with the code it already has.** The release that brings a change to this flow still installs the old way; the new flow shows from the update after it.
- **A saved update key can block a public repository.** GitHub answers 401 to an expired or revoked token even where
  no token is needed, and testers kept the keys they were given while the releases repository was private (before
  0.1.21). From 0.1.32 a refused key is retried without it (`githubApi.call`); when that works the key is dropped for
  the session, `keyRefused()` is true, and Settings says so beside **Remove key**. A private repository still reports
  the refusal. Apps before 0.1.32 can't do this: a tester stuck there pastes a fresh key or installs from the kit.
- **Without a key, files come by their download links, not the API.** GitHub allows 60 API calls an hour per network
  without a key; `/releases/assets/<id>` counts, `browser_download_url` doesn't. Before 0.1.32 the history sync fetched
  two assets per release it hadn't kept, so an app far behind spent its hour in one check. With a key the API path
  stays (a private repository's assets need it). A check is now one API call.
- **A version chosen from the history** (`installVersion`) is kept against the daily check (`chosen`): the check would
  otherwise offer the latest instead. It downloads by tag (`source.select`), so it needs a GitHub source; its
  description comes from the kept, verified history. `older` marks a state whose version is older than the running one.
- **A face's body never moves with the eyes' jumps.** Busy eyes snap between holds (`scanGaze`, 60 ms); the head,
  lean and roll follow `headGaze` (the eyes' last 0.6 s through a raised-cosine window). Driving the body from
  `scanGaze` made a Bubble twitch. A mood change blends over `MOOD_BLEND_S` (`blendFor` in `useRig`, noticed by
  whichever draws first), and the rig's redraw on a mood change uses `clockTime()`, never `t = 0`: drawing at 0 showed
  the pose from the clock's start for one frame. `tests/face-motion.test.ts` measures per-frame steps.
- **Chief's ring is the voice's.** Thinking and working breathe the glow (`pr-breathe`); the ring and the orbiting
  dots stay off then (the orbit is only for the celebration moment). `tests/face-motion.test.ts` reads the CSS.
- **Early updates are GitHub prereleases.** Without Early updates the source reads `/releases/latest`, which GitHub never points at a prerelease; with it, `/releases?per_page=20` and the highest version carrying a `release.json`, drafts never (`newestRelease`). `release.mjs --channel early` publishes as a prerelease and skips the tester kit and `afterRelease`; `--promote` flips the same release to latest and runs them. A version is never rebuilt between the two.

## The message box hint

`apps/web/components/chat/composer.tsx`, `.composer-hint` in `apps/web/app/globals.css`. Test map: `apps/web/tests/composer-hint.test.tsx`.

- **The hint is an overlay, not the textarea's placeholder.** A native placeholder that wraps (long hints like "Add to what <name> is doing…" beside the Stop and Send-after buttons) made the box two lines tall, misaligned it with its buttons, and could be cut off mid-line when the buttons slid in after the height was measured. The overlay copies the field's padding (`px-1.5 py-3`), line height (`leading-6`) and font size (the `.composer-hint` rule beside the textarea's), stays on one line with "…", and the field carries the full hint as its label and hover title. Changing the field's padding, line height or font size means changing the hint's too.
- **The box re-measures on width changes** (ResizeObserver), not only on typing.

## Releases and testers

`scripts/release.mjs`, `scripts/tester-kit.mjs`, `packaging/tester/`, `apps/desktop/electron-builder.config.cjs` and `builtInFeed()` in `apps/desktop/src/release-source.ts`. Test map: the "update source a build carries" tests in `apps/desktop/tests/release-source.test.ts`; `install-chief.ps1 -CheckOnly` on an unzipped kit.

- **A release build carries its update source.** `release.mjs` sets `CHIEF_UPDATE_FEED=github:<releasesRepo>`, and electron-builder writes it into the packaged `package.json` as `chiefUpdateFeed` (`extraMetadata`). A source saved in Settings wins; clearing it falls back to the built-in one. A build made without `release.mjs` (plain `npm run dist:msix`) has none, and its testers would have to type the source.
- **The installer must stay Windows PowerShell 5.1 and plain ASCII.** A tester's PC runs `install-chief.ps1` with 5.1, which reads a BOM-less file in the system code page: one curly quote or arrow breaks the parse. `Install Chief.cmd` needs CRLF line endings (`.gitattributes`).
- **The kit holds the public `.cer`, never the `.pfx`.** `tester-kit.mjs` refuses a `testerCert` that isn't a `.cer`. The update key is never in the kit: each person's key goes separately.
- **Testing the installer on the owner's PC:** use `-CheckOnly`. A full run would re-register the installed app with `-ForceApplicationShutdown`, which closes the live Chief.

## Desktop and dashboard hardening

`apps/desktop/src/guards.ts`, `boot-protocol.ts`, `session.ts`, `electron-builder.config.cjs` (`electronFuses`), `apps/web/proxy.ts`, `apps/web/lib/loopback-session.ts`, `securityHeaders` in `apps/web/next.config.ts`. Test map: `apps/desktop/tests/guards.test.ts`, `apps/web/tests/loopback-session.test.ts`, `apps/web/tests/tailnet-guard.test.ts`, `apps/web/tests/backup-routes.test.ts` (phone limits).

- **Origins are parsed, never prefix-matched.** A window the dashboard opens inherits the preload (the whole `chiefDesktop` API), so `windowOpenDecision`, `navigateDecision` and the permission handlers compare `new URL(url).origin` exactly. Every IPC channel goes through `handle()` in `main.ts`, which checks the sender frame.
- **The boot page has its own scheme** (`chief-boot://app/boot.html`). With the `grantFileProtocolExtraPrivileges` fuse off, a `file://` page can't read inside `app.asar` (found by booting an unpacked fused build: ERR_FILE_NOT_FOUND and a hung window). The main process serves it. Fuses only exist in a packaged build: check a change to them with `electron-builder --win dir` and `npx @electron/fuses read --app <exe>`, then boot that build on a throwaway data folder.
- **The loopback session.** With `CHIEF_SESSION_SECRET` set (the desktop app sets it each launch), the proxy (`proxy.ts`) admits a direct-loopback request only with the `chief_session_<port>` cookie the app sets on its window; `/api/healthz` is the only exception (the readiness probe). Anything the desktop app itself fetches from the dashboard must send the cookie (`finishInDashboard` does). A browser on the PC gets in through the tray's Open in browser (a 15-second HMAC ticket, `TICKET_TTL_MS`). Without the variable (dev servers) nothing changes. `NextRequest.nextUrl` says `localhost` for `127.0.0.1`, so the ticket redirect is built from the Host header, or the cookie lands in the wrong jar.
- **Running the unpackaged app beside the installed one** needs its own `--user-data-dir`: both are `@chief/desktop`, so they share Electron's single-instance lock, and the second launch only asks the installed app to show its window.
- **The CSP** allows inline scripts (Next's bootstrap) but limits connections, pictures, media, fonts and frames to the dashboard itself. A feature that loads anything from another host (a CDN, an external image) needs a deliberate change in `securityHeaders`. Next's config loader doesn't resolve local imports, which is why the headers live in `next.config.ts`.

## Live updates

`hermes/plugins/chief-dashboard-bridge/changes.py`, `outbox.py`, `_sse` and the long-poll in `server.py`; `apps/web/lib/live.ts`, `apps/web/lib/poll.ts`, the `events` branch of `apps/web/app/api/bridge/[...path]/route.ts`. Test map: `hermes/tests/test_changes.py`, `apps/web/tests/live.test.ts`, `run_chat_controls_contract.py` (everything that rides on the long-poll), the capture tool's `chk-idle-requests`.

- **One change signal.** Long-polls and `/events` wake on `changes.bump()`. Its sources are the outbox, questions (asked or retired), live steps and broadcasts. A watcher also reads `PRAGMA data_version` on the chief's `state.db` and the install's `kanban.db`, and compares the in-memory working sessions and the main chat's pending approval, every 250 ms. A change with no signal still shows within the 2 s fallback re-check. A new kind of change the dashboard shows needs a bump, or it waits for the fallback.
- **The outbox is read incrementally** and compacted past 2 MB (30 days, never fewer than 500 rows). A scheduled job run by a separate Hermes process can append while the file is compacted, so compaction gives up if the file grew meanwhile. An `after` id that isn't there returns nothing: the desktop notifier pages with it.
- **The page's live channel** is one EventSource. Pollers pass `{ wake: liveWake }` and an interval built with `liveInterval(fast, relaxed)`. While the channel is up, the snapshot refreshes on change (every 30 s otherwise) and the ping every 15 s. When it drops, they go back to 2.5 s and the channel retries with backoff (2 s doubling to 30 s), so a down gateway isn't hammered. "Stale" thresholds in the status sheet follow the channel (`useLiveConnected`). Measured: idle bridge requests went from 30 to 6 per 30 s.

## Window, palette and shortcuts

`apps/desktop/src/main.ts` (`titleBarOverlay`, `setJumpList`, `runAction`), `apps/desktop/src/guards.ts` (`DESKTOP_ACTIONS`), `apps/web/lib/shortcuts.ts`, `apps/web/components/command-palette.tsx`, `apps/web/app/globals.css` (`.app-drag`, `.titlebar-clear`, view transitions). Test map: `apps/web/tests/command-palette.test.tsx`, `apps/desktop/tests/guards.test.ts`.

- **The window draws under Windows' caption buttons** (`titleBarStyle: "hidden"` + `titleBarOverlay`, 60 px tall). Anything at the top right must keep clear: headers use `titlebar-clear`, which reads the overlay's width from `env(titlebar-area-*)`. A full-screen layer (onboarding) needs its own `app-drag` strip, or the window can't be moved. Children of a drag region are clickable only because `.app-drag` sets `no-drag` on interactive elements; a custom clickable `div` inside a header needs `no-drag` too.
- **Jump-list tasks relaunch the app** with `--action=<id>`; only ids in `DESKTOP_ACTIONS` are accepted. A launch that starts the app keeps its action until the dashboard asks (`desktop:takeAction` when the shell mounts). Not yet tried in the MSIX package: Windows may not let a task start the packaged exe by path; if it doesn't, the tray menu still has the same items.
- **Single-key shortcuts** ("/", "?") fire only when focus isn't in a text field (`isTyping`). A new shortcut goes in `SHORTCUTS` so the "?" sheet and the palette show it.
- **Surface switches run in a transition** (`startTransition` + `<ViewTransition>`). A transition waits for a lazily loaded surface; if that takes over 4 s (the dev server compiling it), the browser aborts the animation and React logs a recoverable TimeoutError, though the switch still happens. The built app prefetches surfaces at idle. The browser draws no frames while the window is hidden, so a switch made then lands when it is shown.

## Supervision, start-up and logs

`apps/desktop/src/supervisor.ts`, `boot.ts`, `runtime.ts` (`provisionKey`, `pycacheDir`), `logger.ts`, `diagnostics.ts`; `apps/web/lib/server/backup.ts` (the backup lock). Test map: `apps/desktop/tests/shell.test.ts` (Supervisor), `boot.test.ts`, `logger.test.ts`, `diagnostics.test.ts`; `apps/web/tests/backup-routes.test.ts`.

- **A child the supervisor ends itself** (not ready in time, or failing health checks) is recorded by its handle (a `utilityProcess` has no pid until its 'spawn' event), so its exit isn't a second crash. A new way of ending a child must go through `end()`, or its exit restarts it again.
- **Health checks** call `/health` (gateway) and `/api/healthz` (dashboard) every 30 s with a 5 s timeout; three failures in a row restart the child. A slow machine that can't answer `/health` in 5 s while busy would be restarted: raise the timeout before lowering the interval.
- **Provisioning is skipped** while `provisionKey()` is unchanged (app version, Hermes build, bridge port, adoption, Hermes root, and the plugin files' names, sizes and times) and the profile's own copy of the bridge plugin still has the packaged copy's digest (`pluginDigest`: the agent's file tools can reach that copy). Something new that provisioning depends on must go into the key, or it won't run when that changes.
- **`PYTHONPYCACHEPREFIX`** points at `<data>\pycache` for every bundled Python. Deleting that folder is safe (the next start compiles again, about 6 s longer).
- **The log redacts** the token and session secret by value (`log.addSecret`), plus `Bearer …`, `token=`, `key=`, `open=` and similar. A new secret must be added with `addSecret` as soon as it exists.
- **The backup lock** (`<app data>\backup-running.json`) holds the engine's pid; a pid that is gone, or a record older than 6 hours, is cleared. Windows can reuse a pid, so a stale record within 6 hours can at worst make the dashboard say a backup is running until the record expires.

## Bridge routes and Hermes names

`hermes/plugins/chief-dashboard-bridge/routes.py` (the route table), `hermes_api.py` (the Hermes names the bridge uses), `apps/web/lib/proxy-policy.ts` (the proxy's allow-list). Test map: `hermes/tests/test_routes.py`, `test_hermes_api.py`; the upstream suite's "Hermes names the bridge uses".

- **A new bridge route** goes in `routes.py` with its body limit (1 MB unless it needs more) and `dashboard=True` only if the page calls it; then add it to `proxy-policy.ts`. `test_routes.py` fails until both agree. Routes the page never calls (`/outbox/notify`) stay off the proxy.
- **A new Hermes import** in the plugin goes in `hermes_api.CAPABILITIES` under the feature that needs it, or `test_hermes_api.py` fails. Code that must not fail quietly reads the name with `hermes_api.get()` (approvals do): a missing name is logged once and shows in Status.
- **A route with an id in the middle** (`/look/{id}/pet`) is written with `{id}` in `routes.py` and as `"POST look/:id/pet"` in `proxy-policy.ts`'s `bridgeTemplates`; `test_routes.py` compares the two lists. A `raw=True` route (the photo upload, `PUT /look/{id}/avatar`) gets its body as bytes; the dashboard proxy must also export that method.
- **Bot looks write through Hermes's `_configure_ui_meta`** (`looks.py`), whose body uses `tui_gateway.server`'s globals (`json`, the ui_meta lock) and only works once that module rebinds it. The gateway doesn't load the TUI server, so `looks._configure_fn` runs the same code over its own module plus those two names (or uses the server's bound copy when it is loaded). If Hermes adds another server global to that body, every save fails as "Hermes didn't save the look"; `run_looks_contract.py` catches it. `persona.rename` still writes `profile.yaml` directly (no revision bump), so a rename racing a look save can drop one of them.
- **The legacy Discord paths** stay until an install's diagnostics show it doesn't use them: `/health` lists any used since the gateway started (`legacy`), and the bridge log has a warning the first time.
- **Python style** is `ruff format` (line length 160, each file keeps its line endings) and `ruff check`; types are checked with pyright (basic). All three run in `npm run check`.

## Releases, keys and the payload record

`scripts/release.mjs`, `packaging/release/release-tool.mjs`, `packaging/payload/provenance.py`, `apps/desktop/src/release-key.ts`, `apps/desktop/src/updater.ts` (`prune`, `rollback`), `scripts/licenses.mjs`. Test map: `apps/desktop/tests/updater*.test.ts`, `hermes/tests/test_payload_provenance.py`.

- **A release is a draft until the version is pushed.** A failure before the push deletes the draft and restores the version files; after the push the draft is kept and the error says how to finish (`release-tool undraft`). `drop-draft` refuses to delete a published release.
- **The payload must have a provenance record** or the release stops. `stage.py` writes it; a payload built before it existed gets one with `python packaging/payload/provenance.py --payload <dir> --write` (check first that its source has the current patches: `git apply --check -R` each patch in the prepared source). Editing a file inside the payload after the build fails the check on purpose.
- **Release keys rotate through `RELEASE_KEYS`.** `release.mjs` reads the list from `release-key.ts` by pattern (`{ id: "…", publicKey: "…" }` on one line), so keep that shape. An installed app trusts only the keys of its own version: a new key must ship in a release signed with an old one before anything is signed with it.
- **`updates\` keeps two packages:** the newest download and the installed version's own, plus the one `engine-return.json` goes back to (see "Going back across a Hermes upgrade"). "Go back" needs the installed version's; never prune at start-up (that would delete it).
- **Licences:** a new dependency whose licence isn't on the allow-list (or that has no licence metadata) fails the release; add a reviewed entry to `REVIEWED` in `scripts/licenses.mjs` only after reading its licence.
- **The dashboard pins its own root** (`outputFileTracingRoot` and `turbopack.root` in `apps/web/next.config.ts`). The repository root has a `package-lock.json` (Python tooling), and without the pin Next takes the repository as the workspace and nests the server at `.next/standalone/apps/web/server.js`, which the desktop app and the release can't find. After changing either setting, delete `apps/web/.next` before building: a cached build keeps the old root.
- **No links in the standalone build.** Turbopack can write a symbolic link into `.next/standalone/.next/node_modules` (a hashed package alias pointing into this checkout). MakeAppx refuses links ("You can't add folders or devices to the package"), and the target wouldn't exist on another PC; `apps/web/scripts/standalone.mjs` replaces each link with a copy.
- **A z-index inside a pane must stay inside it.** Sheets over the whole app sit at `LAYER.sheet` (60) and are portaled to the body, so anything in a pane with a higher z-index (the orbit's front seats and its "+N" badge use 60 and 70) paints over an open sheet unless its container is `isolate`. Give such a container `isolate`. (The offline dimming filter hides the bug, because a filter also isolates, so test it online.)
- **The chat platform must implement Hermes's media senders** (`send_image_file`, `send_document`, `send_video`, `send_voice` in `adapter.py`). Hermes's defaults post "Couldn't deliver the … attachment", and a new media method upstream would do the same until it is added here.
- **Windows logos live in `apps/desktop/build/appx/`.** electron-builder takes the package's Start menu, taskbar and tile images from there and silently falls back to its own sample logos for any that are missing. The `.targetsize-*` files make it run makepri (the package then carries `resources.pri`). Regenerate them with `node apps/web/scripts/gen-pwa-icons.mjs`, never by hand.
- **Settings → Tools leans on Hermes's tool-picker internals** (`_visible_providers`, `_is_provider_active`, `apply_provider_selection`, the image model catalogs, `tools.web_tools._get_search_backend`), listed under "images and web search" in `hermes_api.py`. Hermes's own dashboard uses the same functions (`hermes_cli/web_routers/tools.py`), so read that file first when an upgrade breaks the page. Row names are the ids the app sends back (`"Exa · Free (keyless)"`): a renamed row only drops out of the recommended list.
- **A drag strip takes clicks from whatever is drawn over it** in the desktop app (Electron adds `app-drag` regions and subtracts `no-drag` ones in page order, regardless of z-index). Controls inside an `app-drag` header are covered by the rule in `globals.css`; controls floating over a separate strip need `app-no-drag` on their container, and content that scrolls under one needs `app-clickable`. Browsers ignore drag regions, so only the desktop app shows the bug; `tests/drag-regions.test.ts` guards it. A synthetic `WM_NCHITTEST` can't confirm a fix: it doesn't see Electron 44's drag regions.
- **Anything at the window's top-right corner sits under Windows' minimize, maximize and close** in the desktop app (Window Controls Overlay, 60px tall, `--wco` wide). Headers there use `titlebar-clear`; `Sheet` adds it for right-hand panels over the whole window. Browsers have no overlay (`--wco` is 0), so only the desktop app shows the bug. To check a fix, use a real click in an Electron window with the app's `titleBarOverlay`: synthetic hit tests don't see it.
- **Patches must keep LF line endings.** GitHub's Windows runners check out with `core.autocrlf=true`, which turned `hermes/patches/*.patch` into CRLF and made `git apply` refuse them (the Hermes compatibility workflow failed on every push until this was found). `.gitattributes` marks `*.patch -text`, and `prepare_source.py` clones upstream with `core.autocrlf=false`.
- **`stage.py` needs a Python 3.14 host.** Upstream's bytecode check names the expected `.pyc` files with the host interpreter's tag, and the payload's Python is 3.14, so an older host reports every module as uncompiled at the end of the build. `stage.py` now refuses an older Python up front, and the workflows that build the payload use 3.14.
- **An update must name the drive Chief is on.** Windows stages a package on its default app drive unless `Add-AppxPackage -Volume` says otherwise, so both `install-chief.ps1` and the updater (`install-package.ts`) find the app volume holding the current install and pass it. Checked with `-Plan` and a parser test; a real install on a second drive can't be tried on a PC whose own Chief is installed (same package identity), so try it on another PC before relying on it.
- **The first turn after a fresh gateway start can wait** on GitHub's Windows runner ("Another Hermes process is using this session") while the setup's own Hermes commands let go of the session. The chat-controls contract sends a warm-up message and waits for its answer before the timed checks; until it did, whichever check sent first failed there (the bridge-token probe for a long time, which looked like a stuck terminal). If the probe ever gets no answer on CI with the turn still running, it is reported as skipped with the step, after stopping that turn.
- **Never toggle a `filter` on the whole phone view.** The outage dim used one over a subtree holding a canvas, masks and a backdrop-filter; turning it on and off blanked frames on phone browsers. The phone dims with an opacity overlay (`command-shell.tsx`); the link counts no failures while hidden and gets `RESUME_GRACE_MS` on return.
- **The service worker caches only `/_next/static/`**, cache-first: those files are named for their content, so a kept copy is never stale. Never let it cache pages or `/api/`: an update would then show the old app. Its cache is `chief-code-v1` (bump the name to drop every kept file).
- **The bridge proxy's time limit is for the answer to start** (`app/api/bridge/[...path]/route.ts`): a limit over the whole body cut big answers to phones off half-way. A new slow route needs its own budget there (the report summary has a minute).
- **Drain every pipe a child process writes to.** `runJsonTool` (`apps/desktop/src/python.ts`) read only stdout; the backup engine reports progress on stderr four times a second, so on a large setup the pipe filled and the 0.1.25 backup before the first start blocked forever (0 % CPU, no I/O, the app stuck at "Backing up"). A child spawned with `pipe` must have both stdout and stderr read or sent to a log; `tests/python.test.ts` writes 40,000 stderr lines.
- **Never put the payload's `venv\Scripts` on a PATH.** Its `pyvenv.cfg` names the release PC's folder, and every launcher in that folder starts the venv's `python.exe`, which fails with exit 103 anywhere else (it works on the release PC, so local runs hide it). Hermes itself puts it first on every Hermes process's PATH at start (`pm/environments.py`), so the app's patch 0004 puts the interpreter's own folder first instead when the venv's `home` is gone; the bundled packages come from the PYTHONPATH Hermes sets. The app's own processes run the base Python with PYTHONPATH. A copy of the venv's launchers elsewhere (0.1.22 to 0.1.24) doesn't help: inside an installed MSIX app they can't start its Python ("Access is denied", exit 101). Test a Python change with the payload folder renamed, so the folder its venv names is really gone (`subst` leaves it in place and proves nothing), and ideally in an installed package. Running Hermes from a payload writes `hermes-agent/.hermes/bin` shims into it; provenance leaves that folder out.
- **Background work comes from Hermes's async delegation registry** (`tools.async_delegation.list_async_delegations`, listed in `hermes_api.py`), matched to the chat by `session_key`. An upgrade that renames record fields (`goal`, `goals`, `task_indexes`, `children_activity`, `dispatched_at`) silently empties the card: the chat-controls contract's "background tasks show" check catches it.
- **Taking a message back** (`server.take_back`): Hermes's `/undo` removes the newest *owner* turn, which isn't always the newest user row (background results and scheduled jobs are user rows too, and two unanswered messages count as one). The bridge asks Hermes's own `plan_user_turn_rewind` which row that is and refuses any other; never work it out from the transcript. Its "↩️ Undid…" answer is dropped by its English words (`chat_state._BUSY`).
- **A denial's reason** goes on the pending entry, under Hermes's approval lock, while `resolve_gateway_approval_card` answers it (`data._deny_reason`). That resolver takes no reason, and the one behind `/deny <reason>` skips the check of who is answering: never switch to it to pass a reason.
- **The backup model** is the first of `fallback_providers`; the older `fallback_model` is read after it, so saving folds it in and clears it (`providers.set_backup`).
- **Background results are recognised by Hermes's wording** (`lib/background-report.ts`: `[ASYNC DELEGATION BATCH COMPLETE`, `--- ✓ TASK n/m: … (status=…) ---`, `[IMPORTANT: Background process …`). After a Hermes upgrade, regenerate `apps/web/tests/fixtures/background-reports.json` with Hermes's `format_process_notification` (see the test) and run the tests: a changed format would otherwise show raw text again.
- **The connection dot's freshness rules live in `lib/health-store.ts` (`summarizeHealth`)**: an open request counts as connected only while it is younger than the resource's window, the 15-second grace after returning to the app counts from that moment, and one failure is a blip. A resource that polls by long-poll must call `pending()` before each request (as the chat does), or its window has to cover the whole hold plus slow networks. `lib/poll.ts` aborts a request left open across a background stint; a `run` must treat an aborted signal as "not a failure". A polled resource's window must come from the interval it really uses, `staleWindow(interval)`, including its hidden-tab or live-channel schedule: a hand-set constant shorter than the interval is a yellow dot with nothing wrong ("Today stale 48s").
- **Hermes's own chat texts are recognised by their wording** (`chat_state.py`: `approval_announcement` reads `EA_HEADER_TEXT` from `gateway.platforms.base_exec_approval` through `hermes_api`, with a copy as fallback; `unwrap_cron_failure` matches the "⚠️ Cron '<name>' failed: <error>. …" line from `cron/scheduler_failure_copy.py` and the "failed N runs in a row" sentence from `cron/scheduler.py`). A rewording upstream shows the approval twice (the chat-controls contract fails at "its announcement is not shown as a notice") or turns a failure card back into Hermes's text (`test_chat_state.py` CronFailureTests cover the three shapes, bare and inside the "Cronjob Response" envelope). The card's Run again and Pause assume the job belongs to the `chief` profile, whose gateway posts the notice.
- **The long-poll's "I track this" keys must survive a blank value.** `/transcript?wait=` breaks on a change only for keys the caller sent (`clarify`, `notice`, `bg`, `draft`); a caller with none yet sends the key blank. `server.py` parses the query with `keep_blank_values=True`; with Python's default the blank was dropped, read as "not tracked", and a conversation's first question, notice or draft frame never woke a waiting poll (found while adding drafts; `test_bridge.py` "blank query values reach the long-poll"). A new helper that reads `req.q(name)` must treat "" as a value, not as absence.
- **Replies stream as Hermes draft frames** (`adapter.supports_draft_streaming` / `send_draft`, kept in `chat_state.record_draft`; `streaming.enabled` set by provisioning, Hermes's stream consumer in `gateway/stream_consumer_transport.py`). `send_draft` must never fail: a refused frame makes Hermes fall back to real partial sends (`send` + `edit_message`), which would land in the outbox as notices. The draft stays until the turn ends (`live_transcript` clears it once `generating` is false; clearing at the final send flashed "thinking" before the stored row landed), and the chat drops a draft once a reply has landed for it (`settledDraft` in `chief-chat.tsx`), never by comparing text: a repeated reply would match an older one. The cursor glyph is stripped by name (`▉`, Hermes's default `streaming.cursor`). The chat-controls contract fails at "the reply streams as a draft" if Hermes stops probing the adapter.
- **Retry after a failed start runs the whole sequence again against children that may still be running.** `choosePorts` must treat a port this run's own supervisor holds as ours (`decidePorts` in `ports.ts`), `claimGateway` must not end the gateway this run's supervisor is starting or running (`isOrphan` in `gateway.ts`: the rule goes by the supervisor's state, not the pid; since 0.1.49 the supervisor's child is the payload's Python itself, `python -s <launcher>`, rather than the launcher stub), and a supervisor that recovers on its own re-runs the boot (`recoversBoot` in `boot.ts`). A new step that starts something must survive being run twice. Test map: `tests/boot-seams.test.ts`, `tests/boot.test.ts` "a start that recovers".
- **Nothing in the main process may block.** `killTree`, `requestScopedStop` (`gateway.ts`) and `zipFolder` (`diagnostics.ts`) are asynchronous; a `spawnSync` of a slow helper froze the window for its whole wait. The one left is `installPackage`, which hands the package to Windows and quits.
- **The design-rules test reads every component** (`tests/design-rules.test.ts`): a text field must use `field()`/`Input`/`Textarea`/`Select` unless its file is on the bare-field list (a field drawn inside a framed search box or the composer), a button must carry `press`, `btn(` or a role (or be a text link, by `underline`), and no `rounded-[…]`. A new one-off style fails the test; the answer is a primitive or a token, or a reviewed entry on the allow-list. The parser tracks braces so an arrow function inside a prop doesn't end the tag early (the first measurement didn't, and counted 105 offenders where there were 18).
- **Each surface sits in a `SurfaceErrorBoundary`** (`components/ui/error-boundary.tsx`, mounted in `command-shell.tsx`). A new surface must be wrapped too, or its crash goes to the app's error page and takes the chat with it. The boundary catches render errors only; an error inside an event handler or a promise still needs its own `try`.


## Upstream Hermes: next forms, drift and retries

`hermes/pin.json`, `hermes/patches/`, `packaging/payload/prepare_source.py` (`apply_queue`), `packaging/upstream/{candidate,drift,update_pin,upgrade_notes}.py`, `.github/workflows/upstream.yml`, `.github/workflows/upstream-drift.yml`. Test map: `hermes/tests/test_upstream_tooling.py`, `test_hermes_api.py`.

- **A patch upstream's newer code no longer fits gets a `next` form, not an edit.** The current file keeps building the current pin; the new form goes beside it as `<name>.next.patch` (or a list of forms when upstream's release candidate and main differ, like 0004's `.next` and `.rc`), listed under `"next"` in the entry. `prepare_source.py` tries the entry's own file first, then each form. When the pin moves, `update_pin.py --applied` writes the form that applied over the entry's file and deletes every form; the provenance check only ever hashes the entry's own file. `test_upstream_tooling.py` fails on a listed form that's missing or a patch file nobody lists.
- **The nightly drift check reads Hermes, it doesn't import it.** `drift.py` parses each module the bridge uses with `ast`, so a name made at import time is invisible to it: a module that defines `__getattr__`, star-imports or passes `globals()` to a call (Hermes's `*_registry` modules do `_registry.export(globals())`) is taken on trust. The real import check is the compatibility suite's "Hermes names the bridge uses".
- **A Hermes rename is spanned with `"new|old"`** in `hermes_api.CAPABILITIES` and `hermes_api.get(module, "new|old")`: one bridge works on both sides of the rename, and the old half can go once the pin is past it. Hermes 2026.10 renamed `_STT_MODEL_CONFIG_KEY` to `STT_MODEL_CONFIG_KEY` this way.
- **A blocked upgrade retries itself when our side changes.** Every candidate PR and blocked issue carries `<!-- attempt:<key> -->`, a digest of the patches, the bridge plugin, the contracts, the suite and the payload builder (`candidate.attempt_key`); the daily poll skips a tag only when something with today's key exists (or a PR for it is open or merged). Closing the issue by hand doesn't retry it; changing one of those inputs does. Older blocked issues for the tag are closed when a new attempt reports.
- **A forced run never downgrades.** The pin can sit on upstream main past its base tag, so a stable tag that isn't a descendant of the pinned commit would drop commits the app ships. `candidate.py` reports `contains_pin`, and a forced run only builds a tag that is newer or contains the pin.

## Connections

- **Plugin tools are deferred.** Hermes hides plugin tools (the bridge's `connections`, `fleet_*`, `set_bot_look`)
  behind its tool search: a model calls them through `tool_call`, never by name. A test model that calls one directly
  gets "Tool does not exist". A single deferred call's result row is the tool's own JSON, so cards still parse.
- **`manage_connections` only draws its own card for clients that set `agent.connection_callback`.** The messaging
  gateway doesn't, so it returns connect links; the bridge renders those as Connect cards instead of patching Hermes.
- **Composio connect links are single-use.** Fetch one per click; never cache or reuse a link.
- **The Chief Google app allows 100 users for its whole life** until Google verifies it. Don't spend them on test runs
  (use one test account). A project left in *Testing* breaks every bot's Gmail after 7 days: it must be *In production*.
- **The skill rewrites `google_token.json` on each refresh** with only google-auth's fields, so the account's address
  lives beside it in `google_account.json`. The token's `scopes` must be exactly the granted ones and `expiry` must be
  written, or google-auth refuses to refresh.
- **Loopback sign-ins finish on the PC.** Google on this PC and Direct work tools redirect to `127.0.0.1`; from a phone
  the card says "Finish on your PC" instead of opening a page that can't complete. Quick links work anywhere.
- **The mail guard runs only where the bridge plugin loads** (the chief's processes). Never hand a mail connection to a
  worker profile until the guard is installed there too, or its sends won't ask.
- **The google-workspace SKILL.md documents `setup.py` flags that don't exist** (`--services`, `--format`). The
  connections prompt section steers the chief to `google_api.py` and away from setup.
- **The bridge answers before Hermes attaches the chat.** On a busy PC the gap was 17 s. A send waits through the
  start-up minute (`_attached_adapter`, at most 45 s) and otherwise answers 503 so the dashboard's outbox retries;
  never answer it 200 with `ok: false`, which the dashboard treats as final.
- **Since Hermes 0.22, `managed_client()` makes a Nous guest identity** for any hosted connector action. Status reads
  must never go through it (`_quick_status` checks `guest_identity_pending()` and uses its own `ConnectorClient`):
  opening the page would sign the owner up. Only a connect may, attributed `DESKTOP_PAGE`.
- **A second account of a service needs a name.** Without one, connecting a service that already has an account just
  reports it connected. Names are `^[a-z0-9][a-z0-9-]{0,31}$`; a reconnect retires the old account (`disabled`), which
  stays in the portal's list and must be left out.
- **A catalog entry that pins its OAuth client to `${VARS}`** (Asana) needs a developer app: never offered directly.

## Security (2026-10-13)

- **Phone requests are pinned to `CHIEF_PHONE_HOST`** (the PC's Tailscale name, set by the desktop from `phoneServe`).
  Headers alone prove nothing: a local program can send every header Serve sends. Never widen the remote branch of
  `proxy.ts` to another Host, and never treat an empty allow-list as "everyone".
- **Quick replies never carry approval commands** (`question.tsx` `APPROVAL_COMMANDS`): notice text can be written by
  a bot or a scheduled job.
- **The mail guard's exact call follows an invisible mark (U+2063)** stripped from every other part, so message text
  can't move where the sheet thinks the call starts. An unsure call's rule key carries its own fingerprint, so
  "Always allow" can never widen to other calls.
- **Phones need a device cookie** (`chief_device`, lib/server/phone-devices.ts) on top of the pinned host and the
  Tailscale login: Serve's headers alone can be forged by a local program. `/pair` is the only path an unpaired phone
  reaches. Pairing codes live in the dashboard server's memory: a restart drops them (make a new one).
  `/pair` sets its own `<meta name="referrer" content="same-origin">`: under the app-wide `no-referrer` a browser
  posts a plain form with `Origin: null`, which the origin check refuses.
- **Fleet and routine approvals are fingerprinted** (`chief:fleet-mint:<hash>`, `chief:routine:<hash>`): "always" would
  only trust that exact request, so the sheet doesn't offer it. The fleet tools refuse unless `fleet.guard` was set by
  a successfully registered hook.
- **The upstream workflow's build job must never get a write token or secrets**; the publish job re-applies the patch
  queue itself (git only) instead of trusting the build's `applied.json`.
- **Hermes imports the bridge plugin more than once per gateway.** A later copy starts with empty module globals and
  must still register the Command Center platform (its registry entry carries `COMMAND_CENTER_ALLOW_ALL_USERS`;
  without it every dashboard message is "Unauthorized user"). The token is kept in a `sys.modules` holder
  (bridge_token.py). The smoke test doesn't reach the second import: check `Unauthorized user` in the chief's
  errors.log after a release.
- **The shell's own confirmation dialogs are the ask** (owner-confirm.ts): the dashboard no longer asks first for
  installing a version, going back, a new update source or phone access. A cancelled action returns `cancelled: true`;
  the page must treat it as "nothing happened", never as an error.
- **The update helper re-hashes the package and holds it open** (`LockedPackage`, read sharing only) through stage or
  add, and passes `ForceUpdateFromAnyVersion` only for `mode: "rollback"`. A job without `packageSha256` installs
  nothing. A same-version reinstall through the helper isn't possible (there is no such flow).
- **`bridgeHealth` needs `/health/proof`** before it sends the token: a bridge plugin older than the app (an external
  gateway on an old plugin) reads as "something that isn't Chief's gateway".
- **The dashboard's session cookie is `<id>.<hmac>`**, never the secret; the desktop app derives it the same way
  (session.ts `sessionCookieValue`). A ticket is single-use: opening the same link twice shows the "Open Chief from its
  desktop app" page.
- **Phone access pauses on quit** (`pauseServe` removes the Serve entry; `resumeServe` adds it back once the dashboard
  answers). If Tailscale isn't running at the next start, Settings → Phone shows it off until it's turned on again.
- **Payload provenance refuses a dirty or unknown build** unless its tree digest is in
  `packaging/payload/accepted-trees.json`; `stage.py` refuses a Hermes checkout that isn't the pin plus one patch
  commit, before it builds.
- **A clean clone to build from has CRLF text** with Git for Windows' default (`core.autocrlf=true` in its system
  config), while this repository has LF: the 0.22.5 payload recorded the CRLF `selection.json` and the release refused
  it. The check takes the same text with either line ending (`provenance.text_digests`); patches are `-text`.
- **No `phoneServe` record means no phone access** (proxy.ts needs `CHIEF_PHONE_HOST`). `ensurePhoneHost` adopts a
  Serve entry that points at the dashboard's port; one pointing elsewhere is never adopted.
- **The phone's device cookie must stay `SameSite=Lax`**: Strict isn't sent when a phone opens Chief from its home
  screen or a notification, so a paired phone lands on `/pair` again. Changes are guarded by origin, not by the cookie.
- **Hermes puts every home's `bin` folder on the Windows user PATH** (`_expose_windows_user_bin`), throwaway test
  homes included. `smoke-electron.mjs` (scripts/user-path.mjs) and `compat.py` take theirs out at the end; a long PATH
  makes cmd.exe stop finding programs ("'tsc' is not recognized"), and `scripts/slim-env.mjs` drops missing folders.
- **Upstream's tag scheme changed in October 2026** (dates, then version numbers). `candidate.py` and `drift.py` decide
  "newer" by git history, never by comparing tag numbers; `TAG_RE` accepts exactly the two shapes.
- **A file's timestamp doesn't prove it's unchanged on Windows** (~15 ms clock steps). `data.load_yaml` keys on
  timestamp and size; anything that writes a YAML the bridge caches calls `data.forget_yaml(path)` after.
- **Running the payload's Git changes the payload** unless `tools/git-*/etc/{hosts,networks,protocols,services}` exist:
  Git for Windows copies the running PC's own there. stage.py writes neutral ones; `release.mjs` refuses a hosts file
  with more than loopback.
- **The bundled Git remakes `etc/mtab`** (a link to /proc/mounts) whenever its runtime starts: provenance leaves it out
  of the tree digest and stage.py removes the build's own.
- **Portable Git's first-run scripts never run from the payload**: `stage.py` does their parts itself (neutral network
  files, `dev/shm`, `dev/mqueue`) and removes `post-install.bat` and `etc/post-install`. Running them at build time
  isn't safe: on a PC with Git installed they resolve the installed Git as their root and copy this PC's hosts file in.

## Hermes 0.22 features (2026-10-18)

- **Reasoning effort per model lives under `agent.reasoning_overrides`, keyed by model names with dots.** Hermes's
  dotted-key writer would split them: the bridge rewrites the whole file (`atomic_config_replace`, comments kept).
- **A helper's task index is only in its live log's name** (`cache/delegation/live/<batch>/task-<n>.log`), and a split
  batch's units are `<batch>-<k>`: `chat_state._child_for` joins on both. Steering and stopping check that the helper
  belongs to the asking thread's conversation; `steer_subagent` without owner arguments is Hermes's in-process path.
- **A failed turn reaches the app only as text**: the card parses Hermes's own sentences ("Limit resets at 15:00 (in
  2h 05m)", "usage limit resets in ~9h", the exhausted-retries leads). If upstream rewords them the card quietly
  becomes an ordinary notice; the compatibility suite should keep a sample.
- **Routine pins are explicit model + provider.** Hermes's `pinned=True` reads the process's config, which is the
  chief's even for a bot's store. `failure_deliver: local` mutes alerts; the relay skips a muted bot routine's errors.
- **The app's look is one file on the bridge** (`chief_app_look.json`), applied before paint from this device's copy
  (the boot script in `app/layout.tsx`, which accepts only `--c-accent*` and `--night-accent*` tokens of three numbers). Every white overlay
  is `--c-ink` (white in dark, black in light): a new `rgb(255 255 255 / x)` or `bg-white/x` is a light-mode bug.
- **Local models need patch 0006** for the folder and the pinned catalog. Without it the page still works but models
  go under Hermes's root on the system drive. Model downloads aren't hash-checked by Hermes (the engine is). The
  server is started by the bridge when the gateway starts (`local_ai.boot_with_gateway`): the gateway alone doesn't,
  and the first message would fail while it boots.
- **The window buttons' room (`--wco`) is set from JavaScript** (`lib/window-controls.ts`): Chromium's
  `env(titlebar-area-*)` alone went stale or missing in the desktop app. A header in the top-right corner must keep
  its row inside its content box: overflowing flex items paint into the padding (where the buttons are) without
  counting as scroll overflow, so the chat header measures its descendants' right edges and folds (`useHeaderFold`).

## Polish pass (2026-10-26)

- **An error reaches the owner only as a sentence** (`friendlyError` / `plainFailure` in `lib/request.ts`): a server's
  own text is kept when it reads as one (a capital, a space, no stack trace), anything else becomes the caller's
  fallback. A new `catch` uses `friendlyError(e, "…")`, never `e.message`; the bridge's side is `util.owner_error`.
  A test that throws `new Error("network lost")` and expects that text on screen is testing the old behaviour.
- **Shadows that change with the mode are variables** (`--elev-1/3/4` on `:root` and the light block): Tailwind writes
  an `@theme` shadow's value straight into its utility, so `--shadow-e3: 0 …` can't follow light mode.
- **A part of the page that stays dark in light mode** (`.orbit-night`, the Fleet orbit) must redeclare the
  `--color-*` variables as well as the `--c-*` tokens: `@theme` colours are computed where they're declared, so
  changing `--c-canvas` alone inside it changes nothing.
- **AltGr is Ctrl+Alt on Windows** (Chromium reports both, and `getModifierState("AltGraph")` for plain Ctrl+Alt too).
  A Ctrl+Alt shortcut matches the letter itself (`e.key`), not `e.code`, or AltGr+N stops typing "ń".
- **The Team & Routines sheet is mounted once by the shell** (`TeamSheet`); `TeamButton` and `openTeam()` only send
  `OPEN_TEAM_EVENT`. A sheet that lives inside a pane's header isn't there when another tab or surface is showing.
- **Shortcuts stand down while a dialog is open** (any `[aria-modal="true"]`), except the palette closing itself.

## Hermes 0.22.5 (2026-10-28)

- **A bot's routine runs in the chief's gateway only because of patch 0007.** Since 0.22.5 an agent cron job for a
  profile the process doesn't own goes through `run_canonical_job`, which starts the install root's own gateway
  (`ensure_gateway_runtime` → `spawn_unmanaged_gateway(root, idle_exit=True)`, detached). The app runs only the
  chief's gateway (`gateway.standalone: true`) and its ticker visits every other profile, so without 0007 each bot
  routine starts a second gateway on the root profile. Chat controls checks for a root `gateway.pid` or
  `gateway-starts.log`. Upstream calls `gateway.standalone` a temporary shim; when it goes, the app has to run the
  root's multiplexer itself.
- **The transcript reads Hermes's `display_kind`** (`data._message_rows`): `hidden` rows are skipped, a `steer` row
  is unwrapped (`agent.conversation_compression._extract_steer_text_from_message`) and tagged `steered`, a
  `failed_turn` row is the failed-turn marker. Its reason comes from Hermes's English openings
  (`chat_state.failed_turn_reason`: "Gateway restarting:", "Gateway shutting down:" for a turn a stop cut off; "This
  turn did not complete", "An automated delivery was interrupted" for one that may have half-run). A reworded
  opening falls back to "Not answered".
- **A turn lost to a crash or a forced stop pauses the conversation.** Hermes's notice starts "⏸️ This conversation
  is paused:" (`chat_state.paused_conversation`; "did not finish when Hermes restarted" is the lost-turn kind). The
  card's Continue sends `/discard` (`server.control("discard")`), Start fresh `/new` (alias `/reset`). The phone gets
  the app's sentence, not Hermes's.
- **`/retry` writes the conversation again with new ids** (`replace_messages_in_transaction`: DELETE of the live rows,
  then INSERT; the copies keep their `message_uid`). Send again and Retry use it, and a reader paging by id would show
  every copy as new. The bridge answers a cursor whose row is gone, or taken back by a rewind or `/undo` (`active = 0`,
  `compacted = 0`), with the latest page and `reset` (`data._taken_back`); the long-poll also wakes when the head
  falls below the cursor. The chat swaps the thread and moves the speech floor past the copies by `uid`. Hermes
  deletes rows only in such rewrites or with a whole session (ids are AUTOINCREMENT, never reused).
- **Busy lines are matched on Hermes's English openings** (`chat_state._BUSY`, from `locales/en.yaml`
  `gateway.busy.*`, `session_ingress.pause_notice` and `discard.done`): acknowledgements, "your message is saved" and
  "Discarded N lost turn(s)" are hidden; refusals ("…was not processed", "…not accepting…", "Nothing to discard")
  still show. A reworded acknowledgement shows as a
  notice again (noisy, not harmful). Provisioning turns the steer echo off for our platform only
  (`display.platforms.command_center.busy_steer_ack_enabled`) and marks the one-time `/busy` tip seen.
- **A signature change is invisible to the names check.** `managed_client(*, creates_guest, …)` became required
  and every Quick connect failed. Test fakes of Hermes functions take the same keyword-only arguments as the real
  ones, so a test fails when the call does.
- **A Nous sign-in replaces the signed-in account** (`replace_account=True` in `_start_nous_device_code`): the bridge
  refuses to start one while signed in, and service rows offer it only when signed out. An expired code is an
  `error` with reason `timeout`; the session table lives in `hermes_cli.web_server_oauth`.
- **Nous plans with usage windows** carry `plan_usage` and `usage_levels`, and the row loses `usage` once a window
  is full and `limit` always. `lib/plan-usage.ts` copies the rules of `hermes_cli/model_picker_usage.py` (what a full
  allowance stops, the limit line); keep them in step when Hermes changes its own.
- **Hermes's quick-choice buttons** reach us through `adapter.send_choice_picker`: the newest offer per chat with
  Hermes's callback (`chat_state.record_choice`); a tap runs it on the gateway's loop (`run_coroutine_threadsafe`) and
  posts its answer. Hermes refuses a stale offer itself; the bridge forgets one after 30 minutes. The transcript
  long-poll wakes on `choice`.
- **History clean-up**: 0.22.5 defaults `sessions.auto_prune` off and asks in the chat when the disk is low;
  provisioning writes `true` when the owner hasn't chosen, which also ends the question.
- **The first terminal command copies Hermes's node, npm and Python out of the package** (0.22.5,
  `pm/user_facing.py`: inside the MSIX a program from elsewhere can't start the packaged ones). Into
  `<Hermes root>\tools`, about 280 MB and 2.5 minutes here, with a digest of every source file; until then the
  command, and its approval, wait. Once per install and again when an update moves those versions. The bridge has
  Hermes make them in the background at start (`terminal_tools.py`); the smoke test, on a fresh home each time,
  waits up to 5 minutes for its approval. The 0.1.48 release's first smoke run failed on exactly this.

## Dependency updates (2026-10-28)

- **npm 10 crashes updating Vite or Vitest while Vitest is behind its newest patch** ("Cannot read properties of null
  (reading 'edgesOut')", in npm's peer-set code, through Vitest's optional plugins). Update Vitest to its newest patch
  first (`npm update vitest`), then the rest. Asking for an older Vitest exactly (`vitest@5.0.3` while 5.0.5 is out)
  fails the same way.

## Hermes 0.23.1 (2026-11-10)

- **A refused turn is archived but its message stays on display**: `active = 0`, `compacted = 1`, `display_kind`
  `content_refused`, the notice in `display_metadata`. The live chat reads `data._shown` (live rows plus refused ones)
  and the long-poll's head counts them, or the head falls below a reader's cursor and the long-poll returns at once,
  over and over. Load earlier reads Hermes's display projection (`active = 1 OR compacted = 1`), never rows taken back.
  The refusal's answer is taken back too, so `_reply_texts` counts only shown rows and the answer arrives as a notice
  (`refusal`, in the app's words); Hermes's first "❌ …safety filter refused…" line is hidden. Hermes counts any HTTP
  400 in a chat of more than 50 messages as a context overflow, which skips the archive (`is_context_overflow_failure_result`):
  then the message stays an ordinary one and only the notice tells. The scripted model's REFUSEME on the e2e home's long
  chat goes that way.
- **Approval texts arrive with invisible characters escaped** (`agent/redact.py`): the mail guard's U+2063 mark is the six
  characters `⁣` on the sheet. `mail_guard._clean` strips both spellings from what it quotes.
- **A streamed reply's linked images are sent apart** (`send_image`, `send_animation`) and taken out of the text it sends;
  the stored row keeps them. The adapter accepts those sends without posting, and replies are compared without image
  tags (`chat_state._reply_key`), or the reply shows again as a notice.
- **Questions give up after 90 s** (`agent.clarify_timeout`; a stored 3600 is lowered by migration 53). Provisioning
  writes 1800 when the key is absent or 3600, before the gateway's migration runs.
- **A profile's routine runs live under its own home** (`cron/executions.db`), not in its cron store: `routines._store`
  enters both `profile_scope(home)` and `use_cron_store(home)`, or a bot's running routine is neither seen nor stopped.
- **An open conversation keeps its system prompt** until a refresh epoch says otherwise (`SessionDB.request_prompt_refresh`):
  the bridge asks after a personality is saved, provisioning after it changed skills or the plugin.
- **A chat switched to another model stays on it** through Settings → Models changes, until `/model reset`. The bridge
  reads the override from Hermes's `sessions/sessions.json` mirror (`data.model_override`) and sends the reset
  (`/model-reset`). In a very long chat Hermes asks before switching (a large-context warning), so `/model` alone
  may not pin it.
- **Network paths are refused before anything resolves them** (`data._network_path`): `Path.resolve()` or `is_file()` on
  `\\host\share\…` already makes Windows connect to the host with the owner's credentials.
- **The live channel skips a change made only of draft frames** (`changes.reasons`): the chat gets those through its
  long-poll, and every panel used to refetch on each one.
- **`llm-wiki` is an optional skill now**: new profiles don't have it, so the Second Brain skill routes sources to
  `obsidian-save` and names `llm-wiki` only where it is installed.
- **A skill lock (`skill_usage.set_locked`) refuses the owner's own edits too** (`tools/skill_manager_guards.py`
  refuses every mutating action, foreground turns included), so the app doesn't lock its skills.

## Review fixes (2026-11-10)

- **The gateway starts as `python -s <launcher>`**: the launcher stub can't pass `-s`, so the shell runs the Python the
  stub would. That Python must be the one the payload's manifest names. Never put `PYTHONNOUSERSITE` in the gateway's
  environment: the agent's terminal inherits it, and the owner's own Python would lose their packages.
- **Leftovers of a forced quit are ended at start** (`endLeftovers` in `main.ts`): the gateway only when this data
  folder's pid file names a live orphan running this payload's launcher as `gateway run`; a dashboard only when it is
  Electron's Node service (`--utility-sub-type=node.mojom.NodeService`) of this executable and `--user-data-dir`. If
  Electron renames those switches, nothing is found and the ports move as before.
- **`backupRunning` (desktop) reads the dashboard's `backup-running.json`**: keep the two formats in step.
- **A tool can turn `\b` in a Windows path into backspace bytes** (it did in `osb_vendor.py`); the privacy scan refuses
  control characters in tracked files.
- **`actions/cache/restore` doesn't stop the job's token from writing the cache**: untrusted jobs need `cache-mode: read`
  (or `none`). In an `if:`, an output a skipped step never set is null, and `null == '0'` is true.
- **Anyone can reuse the bots' titles**: their lookups filter by `app/github-actions` (issues) or by the candidate
  branch in this repository (PRs; #8 was opened from the owner's account).
- **Every restore rename is in the flushed journal before it happens**; recovery reads the disk, and journals from
  earlier versions are settled first. A rollback that can't finish keeps the journal (`rolling-back`), and the shell
  then never starts Chief on that folder (`boot.ts`, `restore.ts`).
- **Backups are written straight to `.partial`** (zipfile's no-seek layout, encrypted on the way); database copies go to
  `chief-backup-<pid>-*` beside the Hermes root, swept at start once their process has ended.
- **A backup's checksum is taken from the bytes that went in** (`archive._add`), never from a second read of the file: the
  app is running, and a file it rewrote between the two reads failed the whole backup's check.
- **Next.js applies `next.config.ts` headers before a route handler's**, and the handler's only where none is set. The
  page headers skip the file routes (`APP_HEADERS_SOURCE`), which send their own (`fileSecurityHeaders` in
  `lib/proxy-policy.ts`). A new route that serves files must be added to both, or it gets the page's CSP and framing.
- **Hermes escapes invisible characters in approval text** (`⁣` arrives as six characters): the mail guard's mark
  and the sheet's hidden-character check read both spellings (`mail_guard._MARK_SPELLINGS`, `lib/mail-approval.ts`,
  `lib/command-display.ts`).
- **A message is greyed as refused only after the chat re-reads the transcript** on the `refusal` notice: the live
  rows carry `refused` from `data._shown`, the notice itself doesn't.
- **Tests:** importing `next.config.ts` needs `next/constants` mocked; Vitest resolves `react-resizable-panels` to its
  edge-light (server) build, where panels never lay out, so a test of the split imports the browser build
  (`shell-start.test.tsx`); `server-only` resolves to `tests/shims/server-only.ts` (Next resolves it itself). A new
  module in `lib/server/` starts with `import "server-only"`.
- **Status colours are tuned for text on a /10 or /15 tint of themselves** (`tests/contrast.test.ts`, both looks,
  every surface). A heavier tint behind status text fails the test; so does a token change that drops below 4.5:1.
- **"Run now" starts at the scheduler's next tick** (up to a minute): the routines list re-reads itself every
  `RUN_WATCH_MS` for 90 s after it, and while any routine is running, so the running state shows and clears.
- **Hermes's notices are matched by their wording** (`chat_state.plain_notice`: refusal, unanswered, approval timed
  out). A reworded notice shows in Hermes's own words again; the chat-state tests hold the current wording.
- **A shell started from Chief's terminal carries the live gateway's environment**: `HERMES_HOME` is the live profile,
  `COMMAND_CENTER_HOME_CHANNEL` the owner's chat id, `CHIEF_DASHBOARD_PORT` the live bridge, and PATH starts with the
  live Hermes's Python 3.11 and the installed app's tools (inside WindowsApps, which nothing else may run: git there
  is "Access is denied"). `scripts/slim-env.mjs` strips all of it for `npm run check`, the smoke test and the
  release; a test run by hand from such a shell does not get that, so open a fresh terminal for it.

## A provider's whole model list (2026-12-01)

- **Hermes's OpenRouter list is hand-picked.** `provider_model_ids("openrouter")` is a curated manifest (about 65)
  intersected with the live catalog, so a new model never shows there however often it refreshes. The bridge reads
  OpenRouter's whole `/api/v1/models` itself (`providers._openrouter_listing`) with the private helpers Hermes filters
  its own list with (`_fetch_live_catalog_index`, `_openrouter_model_supports_tools`, `_chat_catalog_rows`,
  `_configured_relay_base_url`, listed in `hermes_api.py`). A rename fails the providers contract at "OpenRouter's
  whole catalog is read"; the picker then falls back to Hermes's short list. With `model.base_url` pointing OpenRouter
  at a relay, the relay's own list (Hermes's fetcher) is used instead, so no catalog request leaves for openrouter.ai.
- **Models that can't call tools are left out** (58 on OpenRouter today); the picker says how many. Hermes validates a
  chosen model against the provider's live `/models`, so any listed id is accepted.
- **The whole list is kept an hour per provider** in the bridge (`_all_cache`); a new or removed key forgets it, and a
  failed refresh keeps the last good list. Pinning a bot or its helpers checks `providers.offers` (Hermes's picks or
  the whole list), not only `connected_models`.

## 0.1.53 update checks

A queued delivery can still succeed or fail. Test both transitions and stop polling when the result arrives. Backup source filtering must exclude only nested output folders. Test a common parent and reject equality. Select the installation path before a boot attempt changes the store. A protected upgrade must remain protected on restart, including after a failed attempt. Keep an encrypted recovery point and the matching prior installer before replacing a working setup.

## Going back across a Hermes upgrade (2026-12-13)

- An older version can't read data a newer Hermes migrated, and its desktop refuses a later `lastVersion` in desktop.json. Going back must put **both** back before the older package starts: the first start's pre-update backup (`engine-return.json`, never a retry's) and the older desktop.json, without `bootAttempts`. `engine-return.ts` does both with Chief stopped, and the updater undoes them if Windows refuses the package.
- A restore swaps the whole Hermes root, and a backup leaves out `cache/` (chat uploads live in `cache/inbound`), logs, `node_modules` and other caches. Going back on the same PC uses `apply --keep-local`, which carries those folders from the newer root into the restored one. It never carries files (a newer engine's `-wal` beside the older `state.db` would corrupt it) or `runtime/`.
- Restore that backup with `--parts setup` and **no** `--app-dir`. The pre-update backup's app part is a one-file snapshot (settings.json), and staging it over the real app folder would replace that whole folder.
- Hermes 1.0 runs a second plugin discovery a few seconds after the gateway starts (with the embedded kanban dispatcher). Its loader drops the bridge package and every submodule from `sys.modules` and imports them again. The bridge's `__init__` puts the serving copy's modules back and hands `register` to it (`test_plugin_reload.py`). Without that, an import inside a function of the serving copy (`from .chat_state import ...`) reached the fresh copy, and reply drafts went to a store the server never read.
- A patch that makes the gateway refuse to start outside one launcher must match the launcher the release actually ships. The 1.0.3 queue Codex wrote for the managed controller (`app-owned-startup`, `canonical-windows-owner`) refuses the ordinary desktop's `gateway run`.
- A new Hermes pin needs the npm tooling rebuilt on its stage (packaging/payload/npm-tools.md: new SOURCE_* values in build_npm_tools.py, then TOOLING_TREE in provenance.py), or scripts/release.mjs refuses the payload with "expected the reviewed Windows tooling build". Shipping the bare stage would bring back the glob and minimatch the tooling replaces.
- A release checkout must keep the committed bytes: Git for Windows' default core.autocrlf=true turns the LF files into CRLF, so the package differs from the repository and pins measured from it (0.1.57 was built that way). scripts/release.mjs now refuses such a checkout (scripts/line-endings.mjs); fix it with `git config core.autocrlf false`, then `git rm -r -q --cached . && git reset -q --hard`.
- `restore.apply` decides "Chief is still running" with `still_the_gateway`: alive, python.exe/pythonw.exe/hermes.exe, and started no later than 60 s after gateway.pid was written (the rule of gateway.ts `stillTheGateway`; change both together). A process Windows won't describe counts as running.
- The engine's `fault` (`backup/chief_backup/__main__.py`) stays module file name, line and function only; `engineFault` in restore.ts drops anything else before the log.
- `Updater.prune` runs after every download. It must keep the package that `engine-return.json` goes back to (`returnVersion` in main.ts, while `returnFor` matches). 0.1.57 didn't, so its download of 0.1.58 deleted the 0.1.56 package. `rollbackOptions` therefore still offers the recorded version without its package (`download: true`), and `rollback` downloads it by tag (`source.select`) before the backup. The restart then goes through `returnData` because the version is older than the running one.
- `desktop.json.before-return` is JSON `{desktop, bak}` where null means the file didn't exist; undo and the failed-settings path rely on null meaning "remove it".
- **A full disk on the way back:** no byte may be written once `apply` has begun to move folders, except through the rollback. `applyEngineReturn` writes `desktop.json(.bak).return` (the older settings) and `.newer` (copies of the current ones) before `apply`; after it, putting either set in place is a rename. `apply` writes `restore-journal.rollback.json` (the journal with state "rolling-back") just before "applied", and `rollback` renames it into place instead of writing; `rollback`/`recover` write the journal only when `_settle` added to it (an older version's journal). `_carry_machine_local`, `_remap` and the last journal writes are inside apply's try, and `_remap` writes config files through a temporary file. A new write after the swap breaks all of this: keep it before `apply`, or make it a rename (tests: `backup/tests/test_disk_full.py`, `apps/desktop/tests/disk-full.test.ts`; at 0.1.58's first cut a full disk at the hand-off left 0.1.56's data and settings under 0.1.58).
- A download that hits ENOSPC deletes its `.part` (it holds the space the owner must free); other failures keep it to resume.
- **An interrupted engine return is undone at the next start of the version that began it (0.1.58 on).** `settleReturnAtStart` (engine-return.ts) runs in main.ts before `new Store`; with no `appDir\engine-return\restore-journal.json` it is one `existsSync` and nothing else (a test spies on fs and the engine), and a staged or rolled-back journal is only read. A journal that is swapping, rolling back, or applied with the older version never having run on it (a `.return` copy still there, or desktop.json still byte-for-byte the older text) is undone: the settings first, by renames (`desktop.json.before-return` → `desktop.json.undoing`, what the return had put in place → `<file>.undone-<time>`, `.newer` → the file), then in boot's prepare step, before the restore recovery, provisioning, migration or the gateway, the engine's `undo` puts the data back by renames only and sets the journal aside as `restore-journal.undone-<time>.json`. Nothing is deleted at the start: the restored copy stays beside the data as `<root>.rolled-back-<time>`, and the next Go back's `recover` (and `removeCopies`) clears it all. The owner sees "Going back to 0.1.56 didn't finish, so Chief put your data back as it was."
- **The start never guesses.** It acts only on a journal whose `app_version` is this version, whose target is the Hermes root the settings name, whose folders carry the names a swap makes (`<root>.before-restore-<time>`, `.rolled-back-` with the same time, `.<root>.chief-restore`), whose data is where it says, and whose settings record (`by`) is this version's; the engine checks the same before it moves anything. Anything else (a journal from an older version or another one, half-written or unparsable, an unknown state, folders missing or not matching, the rollback copy of an applied journal missing) shows the plain boot error with Try again, starts nothing and changes nothing on disk; the boot counter isn't saved either. A file held open (a rename refused) is the same error with "a file in it is still open"; Try again goes on from where it stopped. Crash tests (`apps/desktop/tests/engine-return-crash.test.ts`) kill the app after every rename of the swap, after the swap, between the settings renames, after the hand-off, and after every rename of the start's own recovery, then start again: every sequence ends with 0.1.58's data and settings.
- **What is still open.** 0.1.57 has the gap: its boot recovers only `appDir\restore`, so an engine return interrupted under 0.1.57 is put right only by its next Go back; it is closed once 0.1.58 runs. 0.1.56 has no engine-return code and ignores `appDir\engine-return` entirely. The app dying after the hand-off but before the commit, when the older version then starts: that version runs on the data it was given (its first start saves its settings, so 0.1.58 later sees the change and leaves it alone; the journal stays until the next Go back). A journal written by 0.1.58 before this change (no `app_version`) is refused, not undone. When an undo after a refused hand-off fails (a held file), the updater no longer starts Chief on a folder only partly put back: it says to restart the app, which finishes it.
- The update card's going-back backup text depends on `preparing.older` and `current` from the shell; an older shell doesn't send them, so the card falls back to the forward text.
- The updater's error state doesn't say which action failed. The web tells a failed go-back from a failed update by remembering the go-back it started (`update-card.tsx` `startGoBack`) or by finding the error's release in `rollbackOptions()`. If the desktop adds an `action` field, switch to it.
- `restore.apply` swaps folders with `_replace_patiently`: a PermissionError (a file still open in the unpacked folder) is retried for about 181 s in all (`_RENAME_WAITS`), silently. The app ends an engine call after 10 minutes without output (`IDLE_MS`, python.ts); keep the waits well under that.

## What the package carries, and tests under load (2026-12-21)

- **Hermes's build leaves its download cache in the payload**, as the folder `uv-cache` before 1.0 and as the single file
  `uv-cache.hpkg` since. The package filter names both (`scripts/tests/package-size.test.mjs`). A later Hermes may rename
  it again: the release's 10% growth limit is what catches that. Hermes runs without it (`pm/packages.py` downloads).
- **Checks run side by side**, so a test that asserts "answered within 0.2 s" fails on a busy PC. Assert the thing itself
  (the wait was never entered: `LivePathTests.never_holds`), or leave a margin close to the full timeout.
- **The contract that runs two threads at once** needs model turns long enough to overlap on a slow runner: the fake
  model's `LONGWORK` marker holds each step three times as long.
- **A test's work folder needs a short name.** The fresh-install check restores an archived helper about 200 characters
  below its work folder, and Windows stops at 259 (long paths are off by default). The release's folder carries its
  process id, so the check passed or failed with the number of digits in it. The symptom is a `FileNotFoundError` for a
  file being *written*, then follow-on failures in the later phases.

## One accent for everything (2026-12-21)

- **Colours are defined in `globals.css` only.** `workspace.css` once redefined them with its own teal, so the accent
  picker changed half the app; `tests/contrast.test.ts` fails if it defines a token or a colour again.
- **The start page, the title bar, the update window and the pairing page repeat the canvas and accent by hand** (they run
  without the stylesheet): `apps/desktop/static/boot.html`, `guards.ts windowColors`, `updater-helper/PopupWindow.xaml(.cs)`,
  `app/pair/route.ts`, `app/global-error.tsx`, `lib/app-look.ts CANVAS_HEX`, `lib/color.ts`. Change them together.
- **The Fleet's sky is dark in light mode**, so it needs the dark accent there: `lib/app-look.ts pageTokens` also sets
  `--night-accent*`, which `.orbit-night` reads.
- **Streamdown's own `dark:` classes never apply** (Tailwind doesn't scan its package, and they'd follow Windows, not the
  app). Code colours come from the `--shiki-dark` rule in `globals.css`.

## Home (2026-12-21)

- **Its id is still `today`** (saved place, notifications, jump list, feature flag, bridge routes). Only the label changed;
  renaming the id would lose people's saved place and break links from older phones.
- **"Nothing needs you" is a claim.** `lib/use-home-now.ts` says `stale` whenever the bridge or the thread list didn't
  answer; keep any new source of "needs you" inside that rule.
- **A streamed reply makes a live change every frame.** Anything it also touches wakes through `liveWakeEvery`
  (`lib/live.ts`), never plain `liveWake`; the chat's own long-poll is the exception and must not be delayed.

## Starting up (2026-12-21)

- **The package's compiled Python is `unchecked-hash`:** Python never compares it with the source. Changing a `.py` inside
  a packed app (never in the payload, whose caches are left out) does nothing until its `__pycache__` goes too.
- **`PYTHONPYCACHEPREFIX` hides the package's compiled files.** With it set, Python looks only there, so
  `runtime.ts pycacheEnv` sets it only for a build without `payload/bytecode.json`.
- **The page can be open before Chief is** (`boot.ts openEarly`): the boot is still running and the version isn't counted
  healthy yet. Anything that reloads the window at the end of a boot would throw away what the owner has started typing.

## Tool switches (2026-12-22)

- **"On" isn't "available".** Hermes drops a tool whose `check_fn` fails from every conversation and says nothing. A page
  that shows only the switch would show computer use as on while no chat has it (`abilities.py` reports both).
- **A Hermes upgrade can take computer use away.** The driver is pinned in Hermes's `pm/lock.json`, and an older installed
  one doesn't count. The row then reads "needs a newer version" (`installed_package(..., allow_outdated=True)`).
- **Never write a short `platform_toolsets.command_center`.** The list replaces Hermes's own: `[hermes-command_center,
  kanban, video]` leaves only the board and video. Switches use `agent.disabled_toolsets`; only a toolset Hermes leaves off
  by default needs the list, saved whole by `_save_platform_tools`.
- **That writer drops `no_mcp`**, which would bring back MCP servers someone turned off; `abilities.py` puts it back.
- **The browser goes with the terminal** (`browser_exec` runs code on the PC, `tools/schemas.py`), and code can do what the
  terminal does, so those two toolsets share one switch.
- **Switching computer use off doesn't stop a command from moving the mouse.** The page says so.
- **A finished set-up may not reach a conversation that is already open**: Hermes holds back a tool that is new only
  because its check now passes. A new conversation has it.
- `hermes/tests/contract/run_abilities_contract.py` runs every switch against the real Hermes, in the compatibility suite.
