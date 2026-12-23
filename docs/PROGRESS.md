# Progress

## 2026-12-22 · Unreleased: es-toolkit advisory cleared

The dependency scan failed on a newly published advisory for `es-toolkit` (CVE-2026-144776), which the diagram library in chat brings along. Chief was not exposed: the flaw is in its `template` function, and the diagram library never uses it. Updated from 1.52.0 to 1.54.0.

## 2026-12-22 · Unreleased: no teal outline on the message box

Clicking into the message box drew a teal oval around it and a teal rectangle inside that. Both are gone: the cursor and a slightly lighter border show where you are. Buttons still get their outline from the keyboard, and Windows' high-contrast mode still outlines the box.

## 2026-12-22 · Unreleased: switches for what the chief can do

Settings → Tools now opens with "What <your assistant> can do": fourteen abilities in plain words, each with a switch.

- **On and working are shown separately.** Hermes hides a tool it can't run without saying so. A row that is switched on but can't work says why and has the button that fixes it: Set up, Update, Choose one, Models, Voice.
- **Computer use can be set up from the app.** It was on by default all along, but its driver wasn't installed, or was too old after a Hermes upgrade. Set up downloads the version this Hermes needs and shows the progress; the browser's Chromium works the same way.
- **A change counts from the next message**, in open conversations too. Off also holds in routines.
- **What the app relies on has no switch:** questions, memory, skills, to-do lists, the board, connections, the team. Approvals don't change.
- The assistant now knows about the page: when a tool is missing it says so and points there, instead of moving your mouse with scripts.

## 2026-12-21 · Unreleased: a backup that ran out of memory says so

When another program used up the PC's memory, the update card said "Something went wrong (MemoryError)..". It now says that the PC ran out of memory and to close programs that use a lot of it.

## 2026-12-21 · Unreleased: dependency advisories cleared

GitHub's dependency scan failed on newly published advisories for five packages. One of them ships: `parse5`, which reads the HTML in chat messages. A crafted message could freeze the chat, and two broken emoji halves in a row made it throw. It is now 8.1.1, through `hast-util-raw` 9.2 and `hast-util-from-html` 2.1, which are made for it (no override: `hast-util-raw` relies on parse5's internal state numbers). The rest are build and test tools: `vite` 8.3.7, `http-cache-semantics` 4.3.0, `semver` 5.7.3 / 6.3.2 / 7.8.6 and `plist` 5.0.1, the last two with an `overrides` entry in `apps/desktop` because electron-builder 26 still asks for the old ones. OSV: 0 of 1,099 npm packages flagged. A pillow advisory without a fix (an `ImageMath` crash; nothing here uses it) is passed over until 2027-01-20, in `osv-scanner.toml`: when pillow releases one, move the pin and the payload to it.

## 2026-12-21 · Hermes 1.0.8

The app moves from Hermes 1.0.3 to **1.0.8**. Patches 0007 and 0008 were refreshed, the bundled npm fix was rebuilt for Node 26.15.1, and the compatibility suite passes on the new payload.

## 2026-12-21 · A backup no longer fails because Chief is running

A file that Chief rewrote between being saved and being checksummed failed the whole backup ("failed its own check"). Both now come from one read.

## 2026-12-21 · Three things Hermes could do and the app couldn't

- **Edit and send again:** the pencil under your last message takes it back into the message box, with the answer it got. It asks first and says that anything already done stays done. It's Hermes's `/undo`, and only for the message Hermes itself would remove: a stale screen can't take back the wrong one.
- **Deny and say why:** a denial can carry a sentence ("use the other folder"), which the chief reads and can act on. Plain Deny is still one tap.
- **A backup model:** Settings → Models & keys → "If it isn't available, use": who answers when a limit is reached or a provider is down. Off until you choose one, because your messages then go to that provider. The chat says when it was used.

Left out on purpose: a context meter and a "tidy up" button (Hermes tidies by itself), and helpers resuming after a restart (it spends tokens with nobody watching).

## 2026-12-21 · Removed: the managed transfer controller

About 9,000 lines that never shipped (a second updater for moving one install between engines, inactive since it was written) are gone, with their tests. They are kept under the tag `archive/managed-transfer`. The ordinary updater and Go back are unchanged.

## 2026-12-21 · Unreleased (0.1.64, stage 4: a lighter dashboard, a quicker start)

- **The window opens on the dashboard while Chief is still starting** (on a version that has started well before): things as they were last time, with "Nova is starting" at the top, instead of the start screen for the half minute Hermes takes to load. If Chief doesn't start, the start screen comes back with the reason and Try again. Until its first answer the chat says "Starting…" and a message you send waits for it. In a test app the second start showed the dashboard in 1.4 seconds.
- **The first start after an update no longer compiles Hermes again.** The package now carries its Python compiled (`apps/desktop/build/bytecode.cjs`); before, that first start took about a minute instead of half. The old compiled copies in the app's data folder are removed.
- The Fleet asks much less of the PC: its light rays are drawn at the screen's own pixels at most (about 1 million, not 8), faces and the orbit run at 30 frames a second while everyone is idle and 60 while someone works or the cursor moves, and beams no longer force a page layout each frame.
- Dragging the split between a page and the chat no longer renders the whole app at every step.
- Home's tasks load faster from a large notes folder: the files are looked at 32 at a time.
- An approval is no longer asked about on every change while the chat is already delivering it.
- Fixed: on a phone, the Fleet's bots all sat in the top left corner when the page opened without focus.

## 2026-12-21 · Unreleased (0.1.64, stage 3: Home)

**Today is now Home**, and it opens with what matters: **Needs you** (approvals, then questions, then a blocked helper or a routine that didn't finish, then Fleet Health's suggestions) and **In progress** (the chief's threads, helpers at work, running routines). Each row opens the thing itself. What stopped can be dismissed on this device and comes back only if it happens again; an approval or question stays until it's answered. The day's tasks follow as before. Home works without a Second Brain, and when the chief isn't answering it says the list may be out of date rather than "nothing needs you".

Home is first in the navigation, with a count of what needs you. The shortcuts follow the order: **Ctrl+1 is Home and Ctrl+2 is Fleet** (they were the other way round); Ctrl+3 is still Vault.

The thread list is read once for the whole page (`lib/threads-store.ts`), and a streamed reply refreshes the lists at most once a second instead of on every change.

## 2026-12-21 · Unreleased (0.1.64, stage 2: one look)

One colour now runs the whole app. The accent you pick in Settings → General reaches everything: navigation, buttons, toggles, focus rings, Home, the Fleet's rings and beams, and the Vault; before, half the app stayed teal whatever you chose. The default is **Chief teal** on navy, and red is kept for what is late, failed or blocked. "Red" is still there to pick as an accent.

Code in chat is readable in dark mode again (it was drawn in the light theme's near-black). The start page, title bar, update window and phone pairing page match the app's navy.

## 2026-12-21 · Unreleased (0.1.64, stage 1: release health)

The download is about 600 MB smaller: Hermes's build cache (`uv-cache.hpkg`) had been shipping inside every package since 0.1.57 and is left out again. A release now stops if its package is more than 10% larger than the last one (`--allow-growth` when that's meant).

A retry, a stop or a message for later that the gateway was too busy to confirm is now called unconfirmed, not failed: it may still arrive, and "failed" invited sending it twice.

`npm run check` runs its independent checks side by side and reports every failure, not just the first. Three bridge tests no longer depend on how fast the PC is, the two-threads contract gives its turns time to overlap, and the encrypted-backup test prints the job's own error when it fails. The plan for this round is `docs/PLAN-2026-12-21-home-look-speed-hermes-108.md`.


## 2026-12-14 · Unreleased (0.1.63)

Role-pack helpers now have an owner-confirmed None / Read / Write Second Brain access control in their helper drawer (`POST /fleet/vault` -> `role_packs.set_vault_access`), requiring an explicit confirmation click stating plainly what the helper will be able to do and keeping `vault_guard` and `terminal` lock-out immediately synchronized both ways (lowering takes effect at once; no LLM tool can change access; pre-0.1.59 helpers stay untouched). Setting up Second Brain when helpers were minted earlier never auto-grants access: it shows one confirmation card listing each waiting helper with changeable per-helper levels and a **Not now** option.

New helpers can now optionally choose a connected `provider`, `model`, `reasoning_effort`, and bounded first-job `turn_budget` at mint time (default remains exact same model, provider, and effort as Chief; role packs show `suggestedEffort` as a hint only and never silently pick a different model). Invalid, unconnected, or unsupported choices block before the Approve sheet opens, the structured `fleet-mint` approval card shows the model, effort, plain-words provider connection note (never keys), and turn budget, and minting applies them atomically with full rollback on failure while leaving existing helpers untouched on update.

Helper minting now validates `fleet_mint` drafts in `pre_tool_call` before the approval sheet opens — checking id/duplicates, single-line header fields, role type, routing, 2–5 acceptance checks, operator schedule, a 6,000-character SOUL ceiling, role runbook citation, and affirmative SOUL contradictions against disabled tools or Second Brain access — so Chief fixes bad drafts first while every valid mint still requires the owner's Approve click.

`FleetInvite` and `TeamSheet` now share a 5-role-pack starter picker (Researcher, Writer, Builder, Operator, Reviewer — removing the non-existent "A planner") whose prompts frame the `fleet-builder` interview. `ApprovalSheet` now renders `fleet-mint` approvals in structured sections (role type, `For`/`Not for` routing, Second Brain access badge and plain explanation replacing raw `[x]`, omitted tools with the read-only terminal lock-out note, role skills, scheduled results/routine, first job with numbered checks, and a collapsible verbatim SOUL), falling back verbatim for legacy or malformed payloads while keeping explicit owner approval unchanged.

Fleet Health now shows a **New helpers** probation section (probation badge, age, days to first done, rework, and per-role-skill load status), gives `kind: "helper"` flags tailored **Ask Chief** remediation prompts and working **Show changes** skill jumps (with `learning_ledger.py` emitting full `<scope>/<skill>` keys matching `skills[].key` and `flag-acks.json`), and replaces the stark empty `Desks (0)` list on fresh installs with a calm explanation.

Fresh-install onboarding now offers **Models on this PC** (Hermes's one-click managed local models) directly inside model setup, keeps a calm **Connect a model** guardrail bar in Chat after **Set up later** until a model is ready, swaps empty-chat prompts to fresh-install suggestions when no helpers exist yet, and offers a **Personalize my Second Brain** 3-question kickoff prompt after creating a new Second Brain so Chief can seed `CRITICAL_FACTS.md` instead of leaving blank placeholders.

Newly minted role-pack helpers stay non-standalone (so Chief's gateway continues to tick their routines via `profiles_to_serve()` and dispatch their subsequent kanban cards), and app updates (`provision.py` `tend_helpers()`) make no new config writes to existing helpers beyond the 0.1.62 guard copy sync and unset 90-day curator window. First cards now carry a bounded 8-turn goal budget and subscribe Chief's Command Center chat (`command_center`, `notify+wake`) so you hear when a new helper finishes or blocks, proven in `run_mint_e2e_contract.py` with `with_helper_gateway_isolation` strictly scoped to the contract's `phase_first_card` `HelperGateway` run and restored byte-for-byte in `finally`.

## 2026-12-14 · Unreleased (Item 7)

The mint end-to-end compatibility check (`run_mint_e2e_contract.py`, run by `compat.py --only mint`) now executes a minted researcher helper's first kanban card end to end against a local loopback test model instead of marking it complete directly in SQLite. `compat.py` runs the contract inside a `JOB_OBJECT_LIMIT_BREAKAWAY_OK` Windows Job Object when the host permits breakaway, and the contract starts a scoped foreground `--sessions-only` helper gateway (with a documented test-only in-process `AIAgent` fallback if an enclosing job still blocks gateway startup) so `kanban_worker_client` no longer fails with `windows_breakaway_unavailable`.

## 2026-12-14 · Unreleased (Batch 2)

Extended the read-only Second Brain write guard (`vault_guard.py`) to block MCP tools (`mcp_*`), other plugins' tools, computer control, and unknown tools for read-only helpers, including inside deferred `tool_call` batches, while keeping built-in read/working tools working and leaving write-enabled, no-vault, chief, and older helpers untouched. Documented the threat model and remaining limits in `docs/PLAN-2026-12-14-read-only-plugin-guard.md`.

Closed the remaining background animation leaks so an unfocused or hidden Chief window stays truly idle: idle Blobatar faces, companion pet sprites, presence halos/rings (including while waiting on an approval), chat and fleet Tailwind pulse/ping/spin indicators, the streaming cursor blink, beam core pulses, and voice/mic meters now all hold still in the background and resume on focus, while busy faces (thinking, working, speaking, listening, celebrating) keep moving and idle faces no longer piggyback on a busy neighbour's frames. Added static and runtime tests guarding every infinite CSS animation, imported face animation, Tailwind `animate-*` class, SVG `<animate>`, and `requestAnimationFrame` site in the web app.

Tightened Fleet Health proposal scoping and hash checks: `fleet-lessons-distill` now explicitly specifies `skills[].scope` (`shared`, `chief`, or helper id) and full relative `skills[].skill` paths in its output schema, `learning_ledger.py` extracts `proposal_hash()` matching `apps/web/lib/server/fleet.ts` strictly on non-string `scope`/`why` values, and unit tests lock down multi-copy skill isolation, field-mutation ID invalidation, duplicate-ID conflicts, and coexistence with existing and retired legacy decisions.

## 2026-12-14 · Unreleased (Batch 1)

Tidied Settings → Backup & updates → Updates: on a normal install it now shows only the update status row, Get updates ready in the background, and Early updates. Update source and Update key sit behind a closed Advanced fold that appears only when a key is still saved or a custom update source is set, so existing installs keep working and can still remove an old key or return to the default source.

The Team & Routines sheet now lists active specialists, showing each role-pack helper's role type, born date, and probation status ("First job pending" or "Passed") alongside the same details in the helper drawer. Older helpers without a mint record stay clean with no empty labels or badges.

Cleaned up the bundled Second Brain vault template so every folder in the Organized Folder Map is created on setup (`40 Knowledge/decisions`, `30 Resources/Research`, `30 Resources/Boards`, `Journal/Logs`), with automated checks keeping bundled templates and skills free of dead paths, retired model names, and placeholder desks while preserving owner-edited copies on update.

Refreshed the roadmap and updated the architecture and self-improvement docs to cover helper minting, role packs, probation, learning, helper results, and the read-only Second Brain write guard as shipped.

## 2026-12-14 · 0.1.61

Chief costs next to nothing while its window is in the background, and tools that look at the window from the background see it. Chief kept drawing about 60 frames a second behind other windows: the team's light rays (a full-pane shader), the faces' blinking and the team's slow orbit, and the chief's orbiting dots, which spin even when they're hidden. Measured on a throwaway copy on the Fleet view, the window in the background took about a third of a CPU core in the GPU process and a quarter in the page; now both are near zero (0.001 and 0.003 of a core), and the page uses about 45 MB less memory. All of it holds still while another window is in front, and starts again when Chief comes back to the front; a face that is busy (thinking, working, speaking) keeps moving. A window that opened behind another one (as after an update) counts as in the background from the start.

On Windows, Chromium now draws into the window itself instead of DirectComposition, so a program that captures the window the classic way gets the page rather than a black rectangle. Frame pacing, idle CPU and memory measured the same, and the window controls and resizing draw as before. Tools that read the window through UI Automation already could: the page's tree is built the first time one asks, and it is there about half a second later. Any action such a tool takes in the window (pressing a button, choosing a tab) brings Chief to the front, as Chromium focuses what it presses.

The fleet-builder skill no longer tells the chief that the owner can add any tool back in a new helper's drawer: a read-only helper can't get the terminal back.

## 2026-12-14 · 0.1.60

Helpers set to read-only can no longer change your Second Brain, even from the terminal or by running code. Until now only their file tools were stopped there; a read-only helper started without the terminal, but once the terminal was added back, or with code execution (researchers and operators keep it), nothing stopped a write. Now:

- A read-only helper doesn't get the terminal. Its drawer says why ("This helper can only read your Second Brain, so it can't have the terminal: a command there could change your notes.") instead of offering to add it back, and the approval sheet for a new read-only helper says the terminal stays out. A terminal added back earlier, or by hand, is blocked when the helper tries to use it.
- Code it runs can read files but not write them. Before each piece of code runs, the helper's Python process gives up the right to write: Windows itself then refuses every write it makes, whether from Python, from a library or from a program it starts, anywhere on the PC, and that can't be undone for the life of the process. The helper saves files through its file tools instead, which still refuse the Second Brain. Where Windows can't do this (code running on another machine), the owner is asked before each piece of code runs.
- It can't switch the guard off by editing its own copy of the guard, its settings or the record of its access.

A helper ticked for read and write access, the chief and builders work exactly as before, and nothing changes for helpers made before 0.1.59 (they have no record of an access level). No approval rule changes and nothing gains access. The update copies the new guard into each helper that runs the app's guards (as every update does); it changes no settings. How it's proven: `run_mint_e2e_contract.py` now tries real writes through Hermes's own tool calls on a fresh install: the read-only researcher's terminal (put back by hand) and its code (Python's own writes, a Windows command, a second Python, the code's own terminal) all fail and leave the Second Brain untouched while it still reads a note, and the writer, ticked for write access and given the terminal and code back, writes there by each route. `test_code_guard.py` checks the same in a real child process, with a control run that shows each write lands without the guard.

## 2026-12-14 · 0.1.59

Chief keeps drawing when its window is covered or the screen is off. Windows told Chromium the window was hidden whenever other windows covered it, or when the display went to sleep (on a remote session's virtual screen, after its power timeout), and Chromium then parked the page: nothing was painted, and screen readers and tools that read windows timed out. The app now turns that off on Windows (`CalculateNativeWinOcclusion`). A minimised window, or one hidden to the tray, is still throttled as before. To keep the cost down, the decorative animations (the chat's aurora, the team's starfield, the shimmer on "thinking" and loading placeholders) hold still while the window isn't in front. The app log now notes when the window stops or starts answering (`window.unresponsive`, `window.responsive`), when accessibility support turns on or off, and when the page is hidden or shown (`window.visibility`).

New helpers are set up to succeed from the moment they're minted. The chief's interview now asks for a role type (researcher, writer, builder, operator or reviewer), what the helper is for and not for, two to five checks for when its work is done, and a first real task. The approval sheet shows all of it: the role, the routing lines, its Second Brain access, the tools its role leaves out, where its scheduled results go, the first job and its checks. One approval covers everything the sheet shows. Minting still needs the owner's approval, and approval rules don't change.

What a new helper gets: its role's runbook skills, pinned so the curator never puts them away; its role's tool preset, which leaves out tools the role never uses (computer control for everyone, and, for example, the terminal for a writer); the owner can add any of them back in the helper's drawer. It gets read access to the Second Brain (a builder gets none), and write access only when the owner ticks it on the sheet for a note-writing helper. A read-only helper can't write into the Second Brain folder with its file tools, and it starts without the terminal, which could; adding the terminal back in its drawer says so plainly ("With the terminal, this helper can change files in your Second Brain."). A helper the owner ticked for write access keeps its role's tools as they are. The shared skills it reads are locked in its scope so its own background review can't rewrite the chief's copies. The bridge runs in the helper's own processes in worker mode: the mail and routine guards and a skill-use observer, nothing else. Its curator window is 90 days. Its first card goes on the board in goal mode with the checks, and it is on probation until that card is done. An operator can be born with a scheduled check. A helper's scheduled results go to the chief, which checks them through a new hourly `Fleet: helper results` job (it doesn't wake the model when nothing came in) and tells the owner what matters; its failures go straight to the owner.

Fleet Health records which skill each run loaded and which version (`skill-events.jsonl`, joined to the ledger's versions), and lists each helper from its first 60 days: its first job, days to its first finished card, rework, and whether it used its role skills. New flags say when a helper hasn't finished its first job after a week, when a role skill was never loaded in two weeks, and when one is gone. The weekly distill reads these and can propose a `template` change, a lesson about how bots are set up, which Fleet Health follows to the chief's fleet-builder skill. The fleet-builder, fleet-ops and distill skills are updated for all of this. The drawer shows a helper's role, birth, first job, Second Brain access and kept skills.

Every mint writes a record (`<root>/fleet/records/<id>.json`): when, the owner's approval, the SOUL's hash, the template and pack versions, the checks, the first card, and every file and setting it wrote. Retire and restore carry it; a failed mint leaves nothing behind.

**What an update does to existing helpers (migration note).** Helpers minted before this version keep working as they are. Provisioning changes two things, both covered by tests: the chief and every helper whose config doesn't set `curator.archive_after_days` get 90 (Hermes's default is 30, so the curator only ever keeps skills longer), and a helper that runs the bridge in worker mode gets the current copy. Nothing else: an existing helper keeps its tools, its Second Brain sharing (the whole toolkit, as before), its skills and its routines' delivery. The app's guards in its own runs, which make a scheduled job that sends mail wait for the owner, are the owner's choice in its drawer ("Turn on the app's guards"). The chief gains the `Fleet: helper results` job (an adopted install only when it mints its first role-pack helper; until then it arms nothing new), and its weekly distill prompt gains the helpers only if it is still exactly the one the app wrote.

How it's proven: `hermes/tests/contract/run_mint_e2e_contract.py` runs in the compatibility suite (the Hermes CI workflow, upstream candidates) and before every release. On the release's own payload, with no model and no network, it provisions a fresh install, mints one helper of each role type through the approval hook, completes a first card, and checks routing, records, Fleet Health events, skills and tools per role, worker hooks, pins and the 90-day window, a proposal's round trip, Second Brain levels, where scheduled results go, and that nothing is written outside the sandbox. It fails on 0.1.58 (13 failed checks) and passes now.

## 2026-12-13 · 0.1.58

Going back to the version before a Hermes upgrade shows each step on the update card with its percent ("Unpacking the backup from before the update…", "Putting your data from before the update back…"). The backup taken before going back says it is for going back and that the current setup is kept, instead of the forward update's wording. A failed go-back shows its reason once, in the Go back row, and its Try again goes back again instead of starting a forward update.

A leftover gateway.pid whose number Windows gave to another program no longer stops going back with "Chief is still running"; a live gateway still does. When the backup engine fails unexpectedly, the app log names the exception and where it happened (`engine.failed`) while the owner still sees a plain message. Undoing a return that Windows refused removes the older settings file when there was none before. After going back, the app log says where the safety backup of the newer data is. Putting the backup in place waits up to about three minutes while another program (a virus scanner, say) still has a file in the unpacked folder open, instead of failing on the first try. Go back to 0.1.56 stays offered after 0.1.57 deleted the kept 0.1.56 package while downloading this update: going back then downloads that package first from its own release and verifies it against the signed description, and an update download no longer deletes the package that the engine-return record goes back to.

A full disk never leaves going back half done. A download that fills the disk (the 0.1.56 package, or an ordinary update) deletes its partial file instead of keeping it to resume, and says "The disk filled up during the download, so the partial download was deleted. Free some space and try again." Putting the data from before the update back writes every byte it needs (the older settings, a copy of the newer ones, the journal a rollback needs) before any folder moves; after the swap, only renames are left, so the restore can always be undone, even on a disk with no room left. The steps after the swap (carrying this PC's own folders across, rewriting config files) are inside the rollback now, and config files are rewritten whole or not at all. A full disk while handing the package to Windows says so plainly and puts the newer data and settings back. Tests fill the disk part-way through every write on the way back (`backup/tests/test_disk_full.py`, `apps/desktop/tests/disk-full.test.ts`): the data ends as exactly the 0.1.56 data or the untouched 0.1.58 data, and nothing staged or half-written is left.

A crash or power cut part-way through going back no longer leaves Chief to start on half-swapped data. The next start of 0.1.58 sees the unfinished journal before it reads its settings, puts the settings back by renaming, and, before anything touches the Hermes root, puts the data back by renaming (nothing is deleted at start-up; the leftovers beside the data go at the next Go back). The owner sees "Going back to 0.1.56 didn't finish, so Chief put your data back as it was." A journal that doesn't fit exactly (another version's, damaged, folders not where it says) or a file still held open shows the plain boot error with Try again, starts nothing and changes nothing. With no journal the start does one existence check. Tests kill the app after every rename of the swap and of the recovery itself, then start again. 0.1.57 still has this gap (it recovers only ordinary restores); it is closed once 0.1.58 runs.

A reply being written now lays out exactly like the finished reply, with the cursor right after the last word, so nothing jumps when the stored reply arrives. Every button in Settings → Backup & updates is at least 44 px tall with a mouse too. A release is refused from a checkout that converts line endings, so the package carries the repository's bytes (0.1.57 was built from such a checkout).

## 2026-12-13 · 0.1.57 (Hermes 1.0.3)

Hermes moves from 0.23.1 to 1.0.3 through the ordinary release path. The patch queue was refreshed for 1.0.3. 0001 (breakaway `gateway start`) is dropped because the app supervises `gateway run` itself. The two patches written for the managed transfer controller are left out (`app-owned-startup` and `canonical-windows-owner`): they let the gateway start only inside that controller's private workspace, and the controller stays merged but off.

The bridge passes the full compatibility suite on 1.0.3. Hermes 1.0 imports plugins a second time while the gateway runs; the bridge now keeps one copy, so replies stream as they're written again. The usage contract records calls through Hermes's new storage interface.

Going back across the engine change now works from the app. The first start on a new Hermes already backs up the whole setup before Hermes migrates anything. It now also records that backup and the previous version's desktop settings (`engine-return.json`, the first attempt's backup only). Settings → Go back to 0.1.56 makes a safety backup of the current setup and stops Chief. It then puts the pre-update setup and the 0.1.56 settings back, and hands Windows the kept 0.1.56 package. 0.1.56 starts on exactly the data it left. Photos sent in chat, logs and other folders a backup leaves out stay on this PC across the return. If Windows refuses the package, the restore is undone and 0.1.57 starts again on its own data. Conversations newer than the update stay in the safety backup.

## 2026-12-12 · 0.1.54

The dashboard now uses native approval cards with the existing exact-command sheet. An engine change backs up the prior installation before provisioning can open its session database. Recovery across engines requires the previous data copy. The renderer and Windows packaging tools use patched dependencies. See [the tool distribution notes](../packaging/payload/npm-tools.md) for the npm file selection check and reproducible build.

## 2026-09-30

**Phase 0: feasibility.**

- The Hermes payload builds with upstream's own builder (`packaging/payload/stage.py`) from `hermes/pin.json` plus the patch queue. The tools are Python 3.14, uv, Node, npm, ripgrep, ffmpeg and Git, and the Python extras come from an explicit list, so no compiler is needed. It is about 2.9 GB before trimming the offline uv cache (0.9 GB).
- An install stamp makes the app the payload's steward: `hermes update` answers "managed by chief-command-center" and refuses.
- The payload's gateway runs the bridge on a throwaway home: `/health` ok, voice available, long-poll on.
- Hermes allows one gateway per lock directory. A second install on the same PC must use its own `HERMES_GATEWAY_LOCK_DIR`, or it attaches to the other gateway and exits.
- A machine-wide `HERMES_HOME` left by older installers must never leak into app processes.

**Phase 1: this repository.**

- Imported the dashboard as `apps/web` and the plugins under `hermes/plugins`.
- Every personal default is gone. Names come from the chief's profile and `CHIEF_OWNER_NAME`, and paths and optional integrations from `app-config.ts`. Fleet Health and Today (Ops) are optional connectors that are off unless configured.
- The chat platform, previously a separate plugin, now registers from the bridge. Its session key uses `COMMAND_CENTER_HOME_CHANNEL` (default `owner`).
- Phone alerts are implemented in-process: RFC 8291 encryption and RFC 8292 VAPID on `cryptography`. The encryption matches the RFC example and a reference library byte for byte, and the old helper process is gone.
- Fixed: a long-poll on an empty conversation answered at once instead of holding (fresh installs).
- Privacy scan added, locally and in CI.
- Tests: web 220 passed (4 live skipped), Python 56 passed, privacy scan clean.

**Phase 2: connecting a model.**

- Added `providers.py` in the bridge (contract `chief.providers.v1`). It takes the provider catalog from Hermes's own model inventory and saves keys through Hermes's credential lifecycle. Model choice goes through Hermes's dashboard handler, which includes the expensive-model guard. Custom and local endpoints use Hermes's endpoint probe and save, and the test message uses `call_llm`.
- Added the `/setup/*` bridge routes and proxy permissions.
- Added onboarding: "Connect a model" appears only while the chief has no working model; "Set up later" is available. A Settings → Connection row shows the model and a Change button.
- Today and Vault show a calm "Your Second Brain isn't set up yet" state instead of an error when nothing is configured.
- Contract run against the real Hermes payload: 20 checks passed. Covered: catalog, key storage in the profile `.env` without echo, refusals, and an unreachable endpoint. Also covered: a keyless local endpoint end to end (probe, save, ready, test reply, no Authorization header), and a made-up key against a real provider reported as rejected.
- Browser end to end on a fresh home with the bundled gateway: onboarding, then a local model, "Connected", then the first chat message answered by the chief.
- Found for the supervisor phase: on a fresh home Hermes picks up ambient credentials (the `gh` CLI login appeared as GitHub Copilot). New installs will run the gateway with a curated PATH and environment.
- Tests: web 227 passed (4 live skipped), Python 56 passed, privacy scan clean.

**Phase 3: editing SOUL and memory in the app.**

- Added `persona.py` in the bridge (contract `chief.persona.v1`), for any profile.
  - SOUL: stale-write conflicts are detected and offered as a choice. Hermes's own scan is shown as warnings; a user's own SOUL still loads, as in Hermes. The truncation limit is shown, and there is version history (every save keeps the previous text; hand-made `SOUL.md.bak*` files are listed too) with view and restore.
  - Memory: goes through Hermes's `MemoryStore.apply_batch`, so its lock, strict injection/exfiltration scan and limits apply. Each edit is pinned to the exact entry shown, so an entry the agent changed meanwhile is a conflict with refreshed entries. Deleting every entry is allowed.
- The editor is in Settings ("Chief's identity and memory") and behind the Look drawer's **Edit** button for every bot. It has three tabs: Identity, the bot's notes, and About you, plus a live character meter.
- Contract run against the real Hermes payload: 19 checks passed. In the browser on a fresh home, an added note landed in `MEMORY.md` through Hermes (its lock file beside it).
- The DeepSeek pricing chip now shows only when the chief runs on DeepSeek. That is still true for the existing install, so it is unchanged there.
- To do in Phase 4: a fresh home's SOUL is Hermes's stock "You are Hermes Agent…"; new installs should get a Chief SOUL during onboarding.
- Tests: web 233 passed (4 live skipped), Python 56 passed, privacy scan clean.

**Phase 4: the Second Brain.**

- Template (`hermes/plugins/chief-dashboard-bridge/second_brain/template/`, moved from `templates/` so it ships with the bridge): PARA folders, Inbox, `Journal/Daily` and `Journal/Weekly`, the upstream llm-wiki layout under `40 Knowledge` (`SCHEMA.md`, `index.md`, `log.md`, `raw/`), seven note templates, two Obsidian Bases views, `Home.md`, and `AGENTS.md` as the operating manual (archive, never delete; capture to Inbox; raw sources immutable; log every change; ask before big moves; Obsidian Tasks date syntax).
- Added `second_brain.py` in the bridge (contract `chief.second_brain.v1`):
  - `inspect` reports what a folder holds (notes, folders, Obsidian vault, one of ours) and exactly what each choice would create. It refuses drive roots, system folders and Chief's own data.
  - `setup` writes create-only (an existing file is never replaced). It sets `OBSIDIAN_VAULT_PATH` and `WIKI_PATH` in the profile `.env` through Hermes's own `save_env_value`, and installs a `second-brain` skill rendered with the folder's path. Hermes lists that skill alongside the upstream `obsidian`, `llm-wiki` and `weekly-review-planning` skills.
  - Modes: `new` (full layout), `keep` (only `AGENTS.md`, Inbox, Knowledge and Templates; the chief then drafts the "Where things go" section for the owner to review) and `reorganize` (the same files now; the chief proposes a move plan in chat and moves nothing without approval).
  - `seed_soul` gives a fresh profile Chief's neutral default SOUL. It replaces only Hermes's untouched stock text (or its legacy scaffolds) and keeps the old text in SOUL history.
- Built-in Today: `lib/server/today-index.ts` reads open tasks from the vault's Markdown in the Ops API's shapes. Boards are project/area notes or top-level folders, and columns come from dates, `[/]` and `#waiting`. Ranking puts overdue, due today, in progress, top priority and due soon first. Templates, Archive, Attachments, Bases and raw sources are skipped, and a file is re-read only when its mtime changes. "Hand off to Chief" composes a chat message naming the exact file and line; the app never writes the vault. An install that sets `CHIEF_OPS_URL` keeps using its Ops service, unchanged.
- The web server finds the Second Brain as `CHIEF_VAULT_PATH`, else the folder Chief was set up with (read from the bridge, cached 15 s, cleared on setup). Vault and Today both use it.
- UI: onboarding step 2 "Your Second Brain" (skippable). It has a folder field with the real Documents folder (OneDrive-aware) as default, a Browse button when the desktop shell provides one, a preview of what will be created, and the three plainly described choices for a folder with notes, including "Use a different folder" and "What's the difference?". There is also a Settings → Second Brain group (Change / Set up), a "Set up my Second Brain" button on Today and Vault, and "Ask Chief to describe my folders / for a move plan" after setup. Vault opens `Home.md` when present.
- Behavior change on the existing adopted install: none. It sets `CHIEF_OPS_URL`, so Today still reads SecondBrainOps; the proxy test that expected "no call at all without Ops" now expects only the bridge lookup.
- Evidence:
  - Second Brain contract against the real Hermes payload: 33 checks passed. Covered: path refusals, new/keep/re-run create-only, placeholders, `.env` paths, skill frontmatter, a synthetic Obsidian vault in keep mode, and SOUL seeding (custom SOUL untouched, stock replaced, history kept, idempotent).
  - Browser end to end on the throwaway e2e home: Today → "Set up my Second Brain" → Create. Today then showed the template's tasks immediately. "Mark complete" put `Please mark this task done… (00 Inbox/Welcome.md, line 17)…` into chat.
  - Editing the files as the agent would updated Today within one poll: the ticked task left, and a new overdue daily-note task ranked first. Vault browsed the folder and opened Home.
  - `hermes skills list` showed `second-brain` enabled, and the `.env` held both paths.
- Not yet verified: a real agent round-trip (capture → Inbox, daily note, tick a task). The e2e model is a stub that cannot call tools; this needs a real provider and is in the Phase 13 acceptance sweep.
- Tests: web 247 passed (4 live skipped), Python 56 passed, privacy scan clean.

**Phase 5: voice defaults and Check my system.**

- Spoken replies: Hermes's own default for a new profile is already Edge with `en-US-AriaNeural` (no key), so nothing is written for new installs and existing voice choices are untouched.
- Voice typing (Q3 option 3): added `speech_model.py` in the bridge (contract `chief.speech_model.v1`).
  - It manages Systran's faster-whisper `base` (148 MB, default) and `tiny` (78 MB), pinned to a commit with a SHA-256 for every file.
  - Downloads are resumable (Range), cancellable, and verified; a corrupt file is discarded.
  - On completion it sets `stt.provider: local` and `stt.local.model: <folder>`, so Hermes loads from disk.
  - Models live in `<chief home>/models/`.
- No silent downloads: with local STT and no model on disk, `/transcribe` answers `model_missing` before Hermes's first-use Hub download can start. A model already in the Hugging Face cache (an existing install) still counts as ready.
- Check my system (`components/voice/check-my-system.tsx`), step 3 of onboarding (skippable) and in Settings → Voice ("Run", with the last result on this device):
  - Microphone: a device picker, saved per device and now used by the mic button too; access; a live level; silence after 4 s.
  - Speakers: a test phrase through `/speak`, then "Did you hear it?".
  - Voice typing: consent with the size and source, progress, Cancel/Resume, and a smaller-model option. After that, "Say a short phrase" goes through `/transcribe`, which never reaches the conversation.
  - Error states for denied, missing and busy mics (with the Windows `ms-settings:privacy-microphone` link), unsupported browser, playback blocked or voice service failing, no speech, and a missing model. Voice problems never block text chat.
- Evidence:
  - Speech-model contract against the real Hermes payload: 20 checks passed. Covered: the guard refuses instead of downloading; checksum mismatch; cancel then resume with a Range request; a server that ignores Range; idempotent re-download; Hermes config; delete.
  - With the network on, the real `tiny` model downloaded and verified (78 MB). Edge spoke "Please remind me to call the plumber tomorrow morning." with no key, and the local model transcribed it word for word, offline. This answers the no-key STT checkpoint.
  - Browser, on the e2e gateway with an empty Hugging Face cache: status "not ready", then Download in Settings → Check my system. The 148 MB model was verified, and `config.yaml` then had `stt.provider: local`. "Play a test phrase" reached "Did you hear it?".
  - Through the app's own proxy, Edge audio for "Add oat milk to my shopping list for Saturday." came back from the gateway's local model exactly (2.8 s).
  - The in-app browser blocks microphones, so the live mic check showed the denied state with the settings link. A real microphone test waits for the desktop shell (Phase 7) and the phone.
- Unit tests: nine for Check my system (every error state, consent, progress, cancel/resume, smaller model, Not now, no-speech, missing model) and one for the three-step onboarding (model required; Second Brain and Check my system skippable; SOUL seeded once; nothing downloads without a tap).
- Tests: web 257 passed (4 live skipped), Python 56 passed, privacy scan clean.

**Phase 6: backup and restore.**

- Engine `backup/chief_backup` (Python, runs on the payload's Python; see `backup/README.md`).
  - Parts: setup (the Hermes root, every profile, plus the app's shared settings) and Second Brain.
  - Never included: caches, logs, locks, the speech model, launchers, install records.
  - SQLite is copied with the online backup API. Every file is SHA-256'd into the manifest and verified before the file is renamed into place.
  - Secrets go in only when encrypted: scrypt plus a passphrase check value, then AES-256-GCM chunks bound to their index and a final flag. Unencrypted backups keep settings like paths and ports and list the key names left out.
  - Restore steps: inspect (a newer app's backup is refused), stage (next to each target; unsafe paths refused; every hash verified), apply (refused while a gateway runs), finish, rollback, recover.
  - Apply takes a local safety backup, then does a journaled swap.
  - It remaps OBSIDIAN_VAULT_PATH, WIKI_PATH, the Second Brain record and the skill; other old paths are listed for review.
  - It carries over secrets a backup left out when this PC has them, and carries machine-local pieces (speech model, launchers) across a same-PC restore and back on rollback.
- Web:
  - `lib/server/app-settings.ts` holds shared app settings in `CHIEF_APP_DATA/settings.json`.
  - `lib/server/backup.ts` runs the engine (passphrase on stdin; one job at a time; progress) and the weekly schedule. The schedule runs from `instrumentation.ts` and does nothing until a folder is chosen.
  - `/api/backup/*` covers status, list, settings, run, inspect, and restore stage/discard/finish; every write is origin-checked.
- UI:
  - Settings → Backup & restore: last backup and a 30-day reminder; the folder the owner chooses (a suggestion is shown, applied only on click; Browse in the desktop app); weekly, keeping N; Everything / Setup / Second Brain; optional passphrase (the "can't be recovered" warning is shown); Back up now with progress; the folder's backups with Restore.
  - Restore flow: file, passphrase, preview (date, versions, bots, notes, size), parts, where the Second Brain goes, verified staging. The desktop app then applies it; a browser says so.
  - Onboarding's first screen has "New PC? Restore from a backup".
- Also fixed: fields with a Browse button now keep the button outside their `<label>`, in Second Brain setup, backup and restore. Labels had given those buttons a wrong accessible name and could activate the input.
- Evidence:
  - Engine: 20 tests pass on Python 3.13 and on the payload's 3.14. Covered:
    - What's excluded, and secrets only when encrypted.
    - Tamper and truncation detection.
    - Round trip to a new PC with other paths, with remapping, a review list and missing keys.
    - Same-PC restore with a safety backup, secret carry-over, machine-local carry-over and rollback.
    - Second Brain only into a new folder (a non-empty other folder is refused).
    - An encrypted restore, and a wrong passphrase.
    - A corrupted file changes nothing; a newer app's backup is refused; zip-slip is refused.
    - Refused while the gateway runs.
    - Failure mid-swap rolls back, and a process killed mid-swap (`os._exit`) is recovered at the next start.
    - Disk full leaves no partial file, and a backup taken during continuous SQLite writes passes `integrity_check`.
    - Retention never removes manual backups, and the CLI keeps passphrases off argv.
  - Web: two route tests drive the real engine: no schedule without a folder, 403 on a foreign origin, manual and encrypted backups (the passphrase never lands in settings), a wrong passphrase, the weekly run a week later, "off", and restore staging and discard. Four UI tests cover the panel and restore flow.
  - Live on the e2e home with its gateway running:
    - Backup: Settings → folder → Back up now gave 1.3 MB, 414 files and 5 databases, with auth and alert keys left out.
    - Restore: the SOUL was changed, the restore was staged from the UI, and the gateway was stopped with me standing in for Phase 7's supervisor. Apply, then rollback (live), then re-apply with the carry-over fix. After the gateway restarted: health ok, model ready, voice typing ready, and a chat message answered. Finish removed the old folders and kept this PC's backup folder setting.
- Not yet done: applying a restore from the app itself (Phase 7 supervisor, `window.chiefDesktop.applyRestore`); restore under another Windows user in Windows Sandbox (with the Phase 8 package); real disk-full (simulated in tests).
- Tests: web 263 passed (4 live skipped), Python 56 + 20 passed, privacy scan clean.

**Phase 7: the desktop shell (unpackaged, throwaway data).**

- `apps/desktop` (Electron 44, TypeScript; see its README) is the only supervisor.
  - Single instance, with `--hidden` and `--quit`, and a boot screen showing each step with Try again and Open logs.
  - First-run provisioning through Hermes's own config code (`python/provision.py`: bundled plugin sync, enable, port and platform env; idempotent).
  - The gateway runs in the foreground with an explicit HERMES_HOME and its own lock folder, supervised with 1/5/30 s backoff and a crash-loop limit (5 in 10 minutes).
  - A gateway run by another launcher gets Take over / Use it as is; our own orphans are ended.
  - The Next standalone server runs under Electron's Node (`utilityProcess`).
  - Child processes get a curated environment (no ambient keys, tokens or HERMES_*; PATH = payload tools + system).
  - Ports: saved, with free-port fallback.
  - The bridge token is sealed with DPAPI (`safeStorage`).
  - Tray, hide-on-close, graceful quit with an active-work prompt, and native notifications while hidden.
  - `window.chiefDesktop` exposes folder/file pickers and applyRestore (stop, apply, start, health check, then finish or roll back).
- `apps/web`: `npm run build:standalone` builds and copies static assets next to `server.js`. The output was checked for leaked values: no `.env` files, and no dev token.
- Evidence:
  - 18 unit tests: supervisor backoff, crash-loop limit and window, stale exits, intentional stops, launch/ready failures; environment allow-list (drops OPENAI/GH/ANTHROPIC/HERMES_HOME/NODE_OPTIONS; keeps proxies); ports; active-work reasons; notifier (history never announced; replies and approvals only while hidden); restore sequence (success, rollback when Chief doesn't come back, refused apply); gateway ownership; DPAPI token; settings.
  - The real app, on a throwaway data folder, with this PC's live install still running on 3000/7790:
    - Boot: it picked 3001/7792, provisioned a fresh profile and started both processes (gateway in about 5 s, dashboard in 162 ms).
    - Onboarding: the full three steps in the browser against the app-managed runtime (local test model, a new Second Brain, system check skipped). Today then showed the template's tasks.
    - The default Chief SOUL replaced the stock one, which was kept in history, and the install used its own gateway lock folder.
    - Chat round trip.
    - Killing the gateway: the supervisor restarted it after 1 s, and it was healthy again.
    - A second launch exited in 1 s with no second gateway.
    - Hard-killing Electron's main process left no orphaned gateway or server.
    - Relaunch reused the saved ports.
    - `--quit`: Hermes logged "Gateway stopped", the pid file was removed, and the app exited in 5 s.
- Not verified yet, because they need hands on the desktop or come with packaging: clicking the tray and the busy-quit dialog, the Windows notification appearing, applyRestore from the real window, the microphone in the Electron window, start at sign-in (registered only when packaged). These are on the Phase 8/13 checklist.
- Test note: the in-app browser used for checks pauses `requestAnimationFrame` while its pane is hidden, which holds onboarding's step animation until it paints. Not an app bug; a visible window always paints.
- Tests: web 263 passed (4 live skipped), desktop 18, Python 56 + 20, privacy scan clean.

**Incident, 2026-09-30 ~15:53: a test stopped the live install's gateway.**

- What happened: the first version of the compatibility suite (below) stopped its throwaway gateway with `hermes -p chief gateway stop`. On Windows that command isn't scoped to `HERMES_HOME`. It ends the per-user scheduled task named after the profile (`Hermes_Gateway_chief`) and sweeps gateway processes. It stopped the live install's gateway and an unrelated test gateway.
- Impact: the live install's guard restarted its gateway at 15:54:18, about 1–2 minutes of downtime. It had been idle since 11:18, so no turn was cut off. Cron jobs due in that window may have run late.
- Fix: nothing in this repo calls `gateway stop` any more. The desktop shell and the compatibility suite write Hermes's own planned-stop marker in their own profile home for their own gateway pid (waiting for `gateway.pid`, which appears after `/health`). Only then, if needed, do they end their own process tree. Takeover of another launcher's gateway uses the same scoped marker.
- Verified: a clean drain ("Gateway stopped", exit 0) on a throwaway home, twice, with the live install as control. Its `gateway-starts.log` count stayed at 40 and it stayed healthy. Written up in `docs/FRAGILE_SEAMS.md`.

**Phase 8: packaging (partly done; needs your go-ahead for the rest).**

- `apps/desktop/electron-builder.config.cjs` builds an MSIX: Electron app plus resources (the Hermes payload without its offline uv cache, the dashboard standalone server, bundled plugins, backup engine, provisioning script).
  - Signing is an allow-list (`build/sign.cjs`): only the app's own executable and the package are signed. Every payload binary stays as its publisher shipped it, as SignPath will require.
  - The test certificate is made with OpenSSL (`packaging/msix/make-test-cert.sh`) into a `.pfx` outside the repo. Nothing is added to a Windows certificate store.
- The shell now runs the payload's own Python with its site-packages on PYTHONPATH (upstream's approach), not the venv's `python.exe`, whose `pyvenv.cfg` names the build folder and would break once installed.
- Built: `Chief Command Center 0.1.0.appx`, 836 MB (from about 1.9 GB of payload). The app executable carries the test signature.
- Blocked: electron-builder's bundled `signtool` (2017) can't sign an MSIX on this Windows 11 PC ("A required function is not present"). A current `signtool` from Microsoft's SDK build tools on nuget.org is needed; that download is waiting for your OK. An unsigned MSIX can't be installed at all.
- Blocked: the clean-install test (Acceptance 1) needs Windows Sandbox (not enabled here), or this PC trusting the test certificate. Both are admin/security changes for you to make.
- Found and noted: electron-builder prints the certificate password in its failure output. The local log was deleted, and the test certificate will be regenerated before any build is shared.

**Phase 10: updater and signed release manifest (code and tests; the install hand-off needs the packaged app).**

- `packaging/release/release-tool.mjs`: `keygen` (Ed25519, private key refused inside the repo), `make` and `verify`.
  - `make` writes `release.json`: version, package size and SHA-256, Electron, the Hermes pin and patch hashes, plugin versions, and data schema and minimum reader. It signs over the exact bytes into `release.json.sig`.
  - The closed-phase public key is pinned in `apps/desktop/src/release-key.ts`. It is to be replaced by your offline key before going public.
- `apps/desktop/src/updater.ts`:
  - Check: a folder feed. A failed check says why and never claims "up to date".
  - Signature check: verified against the pinned key before anything is downloaded.
  - Download: with resume, SHA-256 verified; a mismatch or an oversize file is deleted. Disk space is checked first.
  - Install: never interrupts a turn unless the owner picks "Install now". A backup comes first and a failed backup stops the install. Then Chief is stopped, and the hand-off to Windows is `Add-AppxPackage` plus relaunch, via `-EncodedCommand`.
- First start of a new version: a local backup before Hermes starts (`chief_backup --kind pre-update --local`), and `lastVersion`/`dataSchema` are recorded. An older app refuses data with a newer schema and points to the pre-update backup.
- UI: the "Update available — install?" card (versions, size, notes; Install / Later / Skip this version; busy choices: wait, Install now, Later) floats over the dashboard and sits in Settings → Updates with the update source. It is shown only in the desktop app.
- Tests: updater 10 cases (success, up to date, skip, offline, bad signature, tampered manifest, truncated then resumed, checksum mismatch deleted, oversize, disk full, busy policy, failed backup, failed Windows install); update card 5.
- Not yet shown: the real Windows install and relaunch, and locked-file or interrupted-apply behavior. These need the signed package installed (see Phase 8).

**Phase 11: upstream tracking (tooling and workflow; no upstream release newer than the pin yet).**

- Adjusted from the plan: no public fork while the repo is closed. A GitHub fork of a public repo is public, so this repo's `hermes/pin.json` plus `hermes/patches/` act as the fork.
- Tools:
  - `packaging/upstream/candidate.py`: the latest upstream stable release versus the pin.
  - `prepare_source.py --commit`: a candidate plus the patch queue; a failing patch exits 3 and is named.
  - `packaging/upstream/compat.py`: the compatibility suite on a built payload. It covers plugin import (with private Hermes names listed for review), the providers, persona, Second Brain and speech-model contracts, the bridge unit tests on the payload interpreter, and a gateway smoke on a free port with its own lock (health, snapshot, transcript, setup, voice, persona, token enforcement, scoped graceful stop).
  - `update_pin.py`.
- `.github/workflows/upstream.yml`: a daily poll. A newer release that no PR or issue covers yet is patched, built on Windows, and run through the suite. It passes as a candidate PR moving the pin, or fails as a "Blocked Hermes upgrade" issue that keeps the last good pin.
- Evidence: the suite passed 8/8 on the current payload. The one private name used is `hermes_cli.default_soul._normalize_soul`, listed for review. `candidate.py` reports v2026.9.24 = the pinned base, so nothing is newer.
- Tests: web 268 passed (4 live skipped), desktop 28, Python 56 + 20, privacy scan clean.


**Phase 9: migration, read-only preflight only.**

- `packaging/migrate/preflight.py` reads an existing install and changes nothing. It covers profiles and databases, backup size against free space, scheduled tasks, Startup items and processes, ports, plugin copies the bundled ones would replace, and absolute paths in config and routines. The report names personal paths, so the tool refuses to write it inside the repo.
- Run against the existing install (report kept outside the repo):
  - 15 profiles; the live gateway is up.
  - One guard task and four Startup items to hand over.
  - About 2.2 GB to back up. E: has room; C: is tight at about 11 GB free.
  - A 12.4 GB `crash-dumps` folder, now always left out of backups (machine-local diagnostics; not touched).
- The migration itself waits for a time the owner picks. It starts with a full backup and changes supervision only with consent.

**Phase 8 continued (2026-09-30, with the owner's go-ahead for the SDK tools).**

- Signing uses `signtool` from Microsoft's `Microsoft.Windows.SDK.BuildTools` 10.0.28000.2705 (nuget.org, Microsoft-signed), via `SIGNTOOL_PATH`. The hook builds its own arguments: one timestamped SHA-256 signature, on the app executable and the package only. Its errors never echo the command line.
- The test certificate was regenerated, because the old password had reached a local log. The new build log contains no password.
- `apps/desktop/build/appxmanifest.xml`: file and registry write virtualization are off (`unvirtualizedResources`), so the app's data lives in the real `%LOCALAPPDATA%\ChiefCommandCenter` and survives an uninstall (PLAN §5). Upstream Hermes Desktop does the same.
- Built `Chief Command Center 0.1.0.appx` (835 MB). The signature verifies apart from the untrusted test root, which is the owner's one-time trust step.
- Held by the owner: migrating the existing install (Phase 9) and going public (Phase 12). The installed app is used as a separate fresh build for testing.
- Installed on this PC (the owner trusted the test certificate).
  - The first install found electron-builder had dropped the standalone server's `.next` and `node_modules` (it skips them inside a resource folder silently); they are now listed explicitly. The payload was checked file by file: complete.
  - `--quit` stopped the installed app cleanly ("Gateway stopped").
  - Remove and reinstall kept the app's data (write virtualization off works).
  - The installed app runs: dashboard 200 on 3001, and its own gateway healthy on 7791 with `profile: chief`, waiting for a model (onboarding).
  - The existing install was untouched throughout: 401 on 7790, its gateway start count unchanged at 40, no new log lines.

**First-use fixes: chat controls, fleet management, models and keys (2026-09-30, plan `PLAN-2026-09-30-fleet-and-chat-controls.md`).**

- Two UI fixes. The message box no longer shows a red focus ring. The ElevenLabs key box opens only when you click it.
- Chat controls, through Hermes's own gateway commands:
  - **Stop** button (and Esc) ends the chief's current turn (`/stop`).
  - While the chief works, **Enter adds to the current work** (Hermes's steer mode, set at provisioning only if the owner hasn't chosen a mode). The text lands after the chief's next tool call.
  - **Send after** (Alt+Enter, or the clock button) holds a message until the turn ends. Held messages show as chips with "Add now" and "Remove".
  - Messages added mid-turn are marked "Added while working" in the thread.
  - In the first minute after start, the bridge waits up to 15 s for the chat adapter instead of failing a send.
  - Contract: `run_chat_controls_contract.py`, 16 checks on a real gateway with a scripted model. Covered: stop mid-tool, steer lands mid-turn, queue runs after.
- Fleet management for every chief (`fleet.py`, contract `chief.fleet.v1`):
  - The chief has tools for its team: `fleet_roster`, `fleet_models`, `fleet_mint`, `fleet_set_model`, `fleet_retire` and `fleet_restore`. Bundled skills `fleet-builder` and `fleet-ops` carry the doctrine: interview the owner, draft a SOUL, get it signed before minting, hand work over through kanban.
  - A mint refuses without the owner's sign-off. The new bot gets the chief's model and its own working folder, and is placed on the team.
  - Retire refuses while the bot is working. It archives the profile with Hermes's `export_profile` (no keys in the archive), then removes it. Restore brings it back; "Remove for good" deletes the archive after a second confirmation.
  - Hermes's `delete_profile` and command wrappers are never used: they act on names machine-wide (`FRAGILE_SEAMS.md`).
- In the app:
  - Each bot's Look drawer, under Job, has a **Model** dropdown listing every model of every connected provider. Expensive models ask first.
  - Workers have **Retire…** with a confirmation.
  - Fleet has a **Team** sheet. It holds "Propose a specialist" (sends the request to the chief) and the retired bots, with Restore and Remove.
  - Settings has **Models & keys**:
    - It lists the connected providers and marks the one the chief uses.
    - **Add or replace a key**, or add a local endpoint, without switching the chief's model.
    - A saved key can be removed, except the chief's own. A sign-in Hermes finds elsewhere on the PC (for example GitHub Copilot through the GitHub CLI) is labelled as such and isn't offered for removal.
- Evidence:
  - The compatibility suite passed 10/10 on the payload, now including the fleet contract (about 40 checks) and chat controls.
  - Checked in the browser against a throwaway gateway: mint, model dropdown, retire, Team sheet, restore, Models & keys.
  - Tests: web 279 passed (4 live skipped), desktop 28, Python 57 + 20, privacy scan clean.
  - The existing install was untouched: same process on 7790, gateway start count still 40.
- Built `Chief Command Center 0.1.1.appx` (about 896 MB). The signature verifies (SHA-256, timestamped), and the build log contains no password. The package was checked for the fleet plugin, both skills, the Models & keys UI and the standalone server's `next`. The owner installs it themselves, as a fresh build.

**Hotfix: nothing the gateway sends is hidden (2026-09-30, plan `PLAN-2026-09-30-second-brain-fleet-health.md` §3.0).**

- The bug: the owner saw Chief "thinking" for over 15 minutes.
  - Chief's turn had finished in 17 s. It ended by asking a multiple-choice question with Hermes's `clarify` tool, then waited (up to an hour) for the answer.
  - The question went to the adapter outbox, which no dashboard shows. So did Hermes's "⏳ Working" notices and its "no home channel" notice.
- The chief's questions now show as a card in the chat.
  - Tap a choice, pick several and Send (multi-select), or "Something else…" to answer in your own words.
  - Typing in the message box answers it too. The box says "Answer Chief…", and the header says "Has a question for you".
  - The phone gets a push, and voice mode reads the question out.
  - Answered questions stay in the thread as the question and its answer.
  - Bridge: the open question comes with the transcript long-poll, and `POST /clarify` answers it through Hermes's own resolver.
- Notices (scheduled-job results and gateway notices) show in the thread in time order, labelled. A busy notice is never shown and never pushes to the phone.
- Live steps: the thinking row says what Chief is doing ("Checking the team…", "Reading your Second Brain…"), from Hermes's per-tool status hook, with a fallback to the database.
- The owner's chat is the home channel (provisioning and the adapter default), so scheduled jobs have a place to deliver.
- A new profile's config gets Hermes's schema version before anything else is written, so the first-start migration no longer skips.
- Evidence:
  - The real-gateway contract passes 28/28, now including questions (a choice, a stale id refused, a typed answer, the question and answer kept) and live steps.
  - The web UI was checked in the browser on desktop and phone against a throwaway gateway.
  - Tests: web 287, desktop 28, Python 68 + 20, privacy clean.

**Second Brain first, and Second Brain parity (plan §3.1, §3.2).**

- **Bundled toolkit.** The public `obsidian-second-brain` toolkit v0.17.0 (MIT, Eugeniu Ghelbur) is vendored, with LICENSE, NOTICE and `vendor.json`, and built with its own Hermes build.
  - Provisioning installs it into the chief's profile: 36 skills plus the four routine blueprints. A file the owner edited is never overwritten.
  - Its helper scripts run on the app's own Python. `uv` would download packages, so it is never used.
  - The research skills (paid keys, large downloads) are left out.
- **Vault template v2.**
  - `AGENTS.md` gains a Folder Map (every kind of note to an app folder), the rules for notes agents write, and "search before you create, verify after you write".
  - The toolkit's files are added: `_CLAUDE.md` (a pointer to `AGENTS.md`), `CRITICAL_FACTS.md`, `index.md` and `log.md`.
  - Templates carry `date`, `tags`, `ai-first` and a "For future agent" section.
  - Today and Vault are unchanged.
- **Second Brain first.**
  - The `second-brain` skill is pinned into every conversation (`skills.auto_load`) with `CRITICAL_FACTS.md` inside it. It says to look in the Second Brain before answering from memory, and maps requests to the toolkit's skills.
  - A new `second-brain-writes` skill is the write gate: rules first, search, the Folder Map, properties, ask before big changes, log, read back and report. "Settled in chat but not written" counts as a failed write.
  - The default SOUL has a "Your Second Brain" section. An unedited earlier default is replaced; an edited SOUL is kept.
- **Routines.** Setting up the Second Brain arms morning note, nightly tidy, weekly review and health check as cron jobs that report to the app. Settings, then Second Brain, lists them with an on/off switch and a time.
- **Bots.** Minted bots get the same skills, auto-loaded, plus the folder and the chief's toolkit.
- **Upgrade.** A Second Brain set up by 0.1.1 is brought up to date when the bridge starts. Files are created only if missing, the Folder Map is appended to an app-made `AGENTS.md`, and the change is logged in the vault.
- **Evidence:**
  - The Second Brain contract passes on the payload. It covers setup v2, both skills, auto-load, routines (created, off, moved, recreated idempotently), the facts sync, upgrade from v1, sharing with a bot, and the SOUL refresh.
  - A rewritten toolkit script ran a real health scan on the app's Python.
  - Tests: web 289, desktop 28, Python 73 + 20, privacy clean.

**Fleet Health and self-improvement parity (plan §3.3).**

- The learning ledger is ported into the app (`hermes/plugins/chief-dashboard-bridge/ledger/learning_ledger.py`, standard library) with its 10 tests. It finds the Hermes root from the environment or from where it runs. The owner's and the chief's names are gone; proposal statuses say "the chief".
- `learning.py` arms three jobs in the chief's profile:
  - `Fleet: learning ledger`, every 30 minutes, script only;
  - `Fleet: lessons distill (weekly)`, the new generic `fleet-lessons-distill` skill: up to five proposals, never applied, plus a week's entry in `learning/LEARNINGS.md`;
  - `Fleet: roster review (monthly)`, a new section in `fleet-ops`.
  The bridge runs a first report at start, so Fleet Health has data at once.
- Fleet Health is on by default. The desktop app passes the report folder, the ledger and its Python to the dashboard, and the folder to the gateway, which pushes new flags to the phone.
- The chief gets twice Hermes's default memory (4400 / 2750 characters), as in the original install, unless the owner chose otherwise.
- `docs/SELF-IMPROVEMENT.md` compares every self-improvement piece in the original install with the app, and lists the original's one-person integrations that aren't bundled.
- Evidence:
  - The Fleet Health contract passes 9/9 on the payload: jobs armed once, a first report, a skill edit recorded, and the copied script run the way the cron job runs it. It is in the compatibility suite.
  - Tests: web 289, desktop 28, Python 83 + 20, privacy clean.

**End-to-end check on a throwaway gateway, and what it turned up.**

- **Upgrade from the old template.** A home set up under template 1 was upgraded at bridge start:
  - the new vault files and the Folder Map were added;
  - the unedited old default SOUL was refreshed;
  - the four routines and three Fleet jobs were armed;
  - a first Fleet Health report was written.
- **A fresh conversation's prompt**, captured at the scripted model, carries:
  - the SOUL's "Your Second Brain" section;
  - the auto-loaded `second-brain` skill (folder path, "Look here first", the critical facts, the write-gate rule).
  The system prompt grew from about 14.5k to 24.1k characters, mostly cached after the first turn.
- **Hermes's scheduler ran the ledger job** on its own (`status ok`), and a routine switched off in Settings paused its cron job.
- **Found and fixed: command confirmations.** Hermes asks before commands like `/new`, with a text fallback ("reply `/approve`, `/always`, or `/cancel`"). The newest such notice now shows those answers as buttons.
- **Found and fixed: stuck command bubbles.** A typed slash command is never a stored message, so it no longer leaves a "Sent" bubble waiting forever.
- **Found and fixed: unrelated crashes.** Fleet Health's runtime section counts only the app's own processes (Python, Hermes, Node, the app), not every program that crashed on the PC.
- **Polish:** the routine rows were restacked for the narrow Settings sheet.
- **Evidence:**
  - Compatibility suite 11/11 on the payload.
  - Tests: web 291, desktop 28, Python 83 + 20, privacy clean.
- Built `Chief Command Center 0.1.3.appx` (about 896 MB). The signature verifies, and the build log holds no password. The package was checked for the toolkit (`resources/vendor`), the ledger, the write gate, the distill skill, the command buttons and the crash filter. It installs over 0.1.1 or 0.1.2 with data kept; the bridge upgrades the Second Brain and arms the jobs at first start.

## 2026-10-01

**Threads with Chief, Team & Routines, a calmer Settings, names, and usage (plan `PLAN-2026-10-01-threads-routines-settings-usage.md`).**

- **Threads.** The chat header has a thread switcher. Each thread is a second chat id on the Command Center platform (`owner.t-<hex>`), so Hermes gives it its own session; memory, skills and the Second Brain are shared.
  - The menu shows each thread's state (working, a question waiting, unread) and offers New thread, Rename, Fresh start and Archive.
  - Sending, stop, steer, queue, questions and approvals all carry the thread. Replies push to the phone with the thread, and tapping the alert opens it.
- **Fresh start, history kept.** A fresh start sends Hermes's `/new` in that thread and answers its confirmation for the owner (the app asks first). The earlier conversation is listed under "Earlier in this thread" and opens read-only. It is refused while the thread is working.
- **Team & Routines.** The Team button became Team & Routines, with a Routines tab (bridge contract `chief.routines.v1`):
  - every routine for the chief and every bot, the app's own listed apart;
  - New routine: what it does, when (daily, weekdays, weekly with days, every N hours, or custom), who runs it, which thread it reports to;
  - edit, switch off, run now, delete (confirmed). The app's own routines can be retimed, moved or switched off, but not rewritten or deleted;
  - the last run's result, why it failed, and the latest report.
  Settings → Second Brain links to it.
- **Found and fixed: a bot's routine never ran.** Hermes blocks a job whose delivery platform its own profile doesn't serve, and bots don't serve the Command Center. A bot's routine is now saved as `local`. The bridge relays each new run's answer into the chosen thread, labelled with the bot ("Routine: Sam check-in (Sam)"); silent runs are skipped.
- **Settings** is one centred window. On desktop it has a category sidebar (General, Models & keys, Voice, Second Brain, Notifications, Usage, Backup & updates, About). On the phone it is a category list that drills into each page. It remembers the last category.
- **Names.** Chief and every bot can be renamed (name and role) from the pencil on the Look drawer, and Chief also from Settings → General. The SOUL's opening "You are …" follows unless unticked; the earlier SOUL stays in history.
- **Usage** (bridge contract `chief.usage.v1`):
  - a strip under the galaxy, switched on from the Fleet header: today, the month against the budget, and the top spenders;
  - Settings → Usage: period, spend, tokens, cache share, spend per day (with a table for screen readers), and breakdowns by bot and by model;
  - a monthly budget. The strip turns amber at 80 %, and one phone notification is sent per month at 100 %. Nothing is stopped. Sessions without a known price are counted as unpriced, not as free.
- **Polish found in the browser:**
  - bot faces in the galaxy no longer draw over Settings (the galaxy is its own stacking context);
  - the phone Fleet header keeps its controls on one line;
  - "Load earlier" no longer shows in a conversation with nothing earlier;
  - built-in routine names are capitalized and grouped ("Fleet Health", "Second Brain");
  - times are 24-hour, like the schedules.
- **Evidence:**
  - Chat-controls contract on the payload, all passing. It covers two threads working at once with separate transcripts; a question belonging to its thread; a fresh start with the earlier conversation readable; rename, archive and refusals; a bot's routine reporting into the main thread; and the chief's routine reporting into its thread only.
  - Routines contract on the payload, 24 checks passing, added to the compatibility suite.
  - Browser, on the throwaway gateway (7795):
    - created "Sam check-in" for Sam and ran it; its report arrived in the chat as a scheduled job;
    - a new thread answered separately and kept its title;
    - renamed Sam to Ada, with the profile title and the SOUL updated;
    - Settings window, Usage page and strip checked at desktop and phone sizes.
  - Compatibility suite 12/12 on the payload.
  - Tests: web 316, desktop 28, Python 88 + 20, privacy clean.
- Built `Chief Command Center 0.1.4.appx` (about 896 MB). The signature verifies, the build log holds no password, and the package holds the new bridge modules (threads, routines, usage) and the new app. It installs over 0.1.3 with data kept.
- **0.1.5:** the thread switcher moved from beside the name to the right of the chat header, next to the voice button. Its menu opens right-aligned. A long thread title truncates rather than the name or the status line (on the phone, the pill gives way first).
- **0.1.6:** the thread menu was cut off when the chat pane was narrow. It now sizes and places itself inside the pane's visible area. The pill keeps a minimum width, and a narrow pane's header tightens its spacing and drops the full-screen button (also in Settings), so nothing is pushed out.

**Two Second Brain formats; an existing vault is used as it is; Today reads Kanban boards (plan `PLAN-2026-10-01-second-brain-formats.md`).**

- **Setup asks for the format first,** then whether to start a new folder or use an existing one:
  - **Organized:** PARA folders, `📅` tasks in notes, rules in `AGENTS.md`;
  - **Agent-first wiki:** the toolkit's wiki-style layout. `raw/` sources, `wiki/` pages, Kanban `boards/` with task notes, a `drop/` folder, and the operating manual and write-gate in `_CLAUDE.md`.
  The same flow runs in onboarding and Settings. Settings → Second Brain shows the format and the rules file Chief follows.
- **A folder with its own rules file is used as it is** (`_CLAUDE.md`, or an `AGENTS.md` the app didn't write). Nothing is added, its format is detected and preselected, and a folder in the other format is pointed out with a one-click switch. Its routines are offered but left off. Chief's first task is to read its rules and say how he'll work with it.
- **Chief follows the format.** The always-loaded `second-brain` skill and the write gate come in two variants, and both name the vault's actual rules file. The wiki variant brings the full write-gate: sources first, fan-out, board ↔ task note, verify, `write-gate: PASS | PARTIAL`. The default SOUL now says "the folder's rules file". `WIKI_PATH` is set only for Organized.
- **New built-in routines for the wiki format**, written generically:
  - **Drop folder,** every 30 minutes. A script gate checks `drop/` first, so an empty folder never calls the model. It files one file per run with local readers only; anything that would need a download or a paid service is quarantined with a reason.
  - **Morning brief,** weekdays at 08:30, with up to five numbered questions. It is copied into the chat session, so Chief knows the questions when the owner answers. The chat hides that copy and shows the brief once, as a scheduled notice.
  - **Current Analysis,** as the last step of the nightly routine.
  Existing routines follow a folder or format change (prompt, skills, folder), and keep their times.
- **Today reads Kanban boards:**
  - columns from the headings;
  - `@{date}` due dates and 🔴🟡🟢 priorities;
  - the card's task note, plus its notes and blockers;
  - Done and cancelled cards.
  For the wiki format it reads boards only; `raw/`, `drop/` and templates are never task sources. Done, move and block from Today ask Chief to update the board and the task note together.
- **Earlier installs upgrade quietly:** a Second Brain set up before formats existed learns its format and rules file from the folder.
- **Evidence:**
  - Second Brain contract on the payload, all passing:
    - PARA as before;
    - a new wiki vault (layout, manual, boards, skills, six routines, the drop gate silent when empty and naming a waiting file);
    - an adopted wiki vault and an owner's own `AGENTS.md` vault, both byte-identical after setup;
    - switching back to PARA removes the wiki-only routines;
    - an earlier install upgrading to the right format.
  - A scratch copy of a real agent-first vault (782 files), set up in the browser:
    - "This folder has its own rules", nothing added (identical fingerprint before and after);
    - Chief's skill pointing at its `_CLAUDE.md`;
    - Today showing 44 open, 22 overdue and 1 waiting, the same as the vault's existing task service, board by board.
    The copy was deleted afterwards.
  - Browser: a new Agent-first wiki created from Settings, with Today showing its starter cards and Settings its six routines.
  - The brief, run on the throwaway gateway, reached the chat session and showed once, as a scheduled notice.
  - Compatibility suite 12/12 on the payload.
  - Tests: web 326, desktop 28, Python 89 + 20, privacy clean.
- Built `Chief Command Center 0.1.7.appx`. The signature verifies, the build log holds no password, and the package carries the wiki template, its five skills and the drop gate. It installs over 0.1.6 with data kept; an existing Second Brain learns its format at first start.

**Adopting an existing install (PLAN §5 "Existing install", the migration).**

- **The app can take over an existing Hermes install in place.** Its profiles, conversations, memory, SOUL, skills, routines, bots and absolute paths keep working; nothing is copied or moved. New desktop settings carry it: `adopted`, `learningDir`, `learningTool` (the install's own Fleet Health) and `backupDir` (keeps backups off a full system drive).
- **In an adopted install the app adds nothing beside the owner's own:**
  - provisioning keeps the install's own copy of the Second Brain toolkit (no profile copy shadowing it);
  - a bundled skill whose name the owner already uses anywhere is not installed (this now applies to every install);
  - the vault is recorded as using its own rules, with the app's routines off and not created, and no generic brief, drop or analysis skills;
  - the owner's write gate and `.env` settings are left alone;
  - Fleet Health arms no jobs;
  - bots keep their own setup.
  Turning one routine on later creates just that one, with its skill.
- **`packaging/migrate/adopt.py`** does the handover, journaled, with `--plan`, `--apply`, `--verify` and `--rollback`:
  - it refuses while Chief is working;
  - stops the app, disables the gateway's scheduled task and Startup item, and stops the old dashboard and the old gateway (planned-stop marker, scoped to its pid);
  - backs up the install;
  - moves the old `command-center` plugin aside and hands the bridge token over;
  - points the app at the install on the same ports, and starts it.
  Rollback restores the profile files the app changed from the backup, puts the plugin and launchers back, and restarts the old dashboard with its exact command line.
- **Evidence:**
  - Dress rehearsal on a full copy of a real install and its vault (2.7 GB, on another drive), running what the app runs at start. Only the bridge plugin, the `fleet-builder` and `second-brain` skills, `second_brain.json`, and three config values (the `fleet` toolset, auto-loading `second-brain`, steer while busy) changed. The 17 cron jobs, the SOUL and the vault (byte for byte) were unchanged; a second start changed nothing.
  - `--plan` on the live install read it correctly and changed nothing.
  - The Second Brain contract's new adopted section and two provisioning tests pass.
- Built `Chief Command Center 0.1.8.appx`. The signature verifies, the build log holds no password, and the package carries the adoption code (provision `--adopted`).

**The handover, done on the owner's install (2026-10-01).**

- `adopt.py --apply` ran with Chief idle:
  - backup to another drive;
  - launchers handed over;
  - old dashboard and gateway stopped;
  - old `command-center` plugin moved aside;
  - token handed over;
  - app pointed at the install.
  A dangling link in a language-server folder failed the first backup copy. That folder is now excluded, and `--resume` continues a part-done run from its journal.
- **Found and fixed: a fresh install's gateway was refused on a clean PC.** Hermes refuses a named profile's own gateway ("does not get a gateway of its own", exit 78) unless a Hermes launcher for that profile is registered on the Windows account. That check is per user, not per install, so the app had only worked on PCs where an older Hermes launcher existed. Provisioning now sets Hermes's documented opt-out, `gateway.standalone: true`, on the chief profile. Reproduced on a fresh home without it (exit 78), and the compatibility suite passes 12/12 with it.
- **Also found:** the packaged payload can't be run from outside the app (WindowsApps), so `adopt.py` takes `--payload-dir` (a build payload of the same commit). Windows reports a disabled task's state as `1`.
- **`--verify`, all passing:**
  - the app's gateway on the old port with the same token, running the app's Hermes;
  - chat bound, the team of 14 on the roster, history there;
  - the Second Brain used as it is;
  - no app routines added, and all 17 of the owner's on;
  - the dashboard on the old port, with Today at 44 open and 22 overdue from the boards;
  - Fleet Health reading the install's own ledger;
  - the old launchers off.

**Updates for a few testers: a private releases repository and a key per person (`docs/DISTRIBUTION.md`).**

- **Two release sources.** The updater now reads from either a folder or a private GitHub repository that holds only releases (`apps/desktop/src/release-source.ts`). A GitHub source:
  - finds the latest release's files;
  - downloads them through GitHub's redirect without passing the key on to the download host;
  - resumes partial downloads.

  Every release is still verified against the pinned Ed25519 key and the package against its signed digest, so a leaked key can't deliver a forged update.
- **The key** is a fine-grained, read-only token for that one repository, one per tester. It is pasted once in Settings → Backup & updates, sealed with Windows DPAPI in the app's secrets, and never shown again. A refused, expired or missing key gets a plain message saying what to do.
- **Downloads** go beside the backups when those were moved off a full system drive.
- **`release-tool.mjs publish`** uploads a made release (manifest, signature, package) to the releases repository as the latest release, with the `gh` login.
- **The releases repository was created,** private, and holds no source.
- **Tests:** desktop 33 (parsing; reading through the redirect without the key; refused, missing and empty-release messages; resume; a full check, download and verify from a fake GitHub), and the Settings key field.
- **Found and fixed: every update started with a minutes-long backup.** On the owner's install it was 2.5 GB and about six minutes, on each update. The backup before a new version guards against Hermes migrating the data, which can only happen when the bundled Hermes changes. The app now records the Hermes build that last opened the data (the payload's install stamp) and takes that backup only when the build differs. It keeps the two newest backups of that kind.
- **0.1.9 published** to the releases repository. With the app's own code against GitHub: the latest release found, its manifest verified against the pinned key, and the end of the package downloaded as a resumed range through GitHub's redirect.
- Built and published `0.1.10` (signature verified, no password in the logs) as the latest release in the releases repository; the owner's 0.1.9 offers it once its update key is set.

**The first in-app update, and what it turned up (0.1.11).**

- **Found and fixed: an in-app install could leave the app closed.**
  - 0.1.10 was downloaded from the releases repository with a key, and its backup ran. Then the app stopped Chief and handed the package to Windows, but the package wasn't installed and the app wasn't reopened.
  - The installer had been started as the app's own child process. Windows shuts the app's processes down to replace the package, and that took the installer with it.
  - The installer is now started through WMI (`Win32_Process.Create`), so it runs as its own process, confirmed under `WmiPrvSE.exe`.
  - It logs to `logs\update-install.log`, and in a `finally` it always reopens the app, updated or not.
  - The same package installed by hand without trouble.
- **The backup before installing is skipped when the release carries the same upstream Hermes** (`release.hermes.commit`). Different app patches on the same Hermes are still backed up at first start.
- **Settings → About shows the Hermes build** from the payload's install stamp ("2026.9.24 · upstream 41cd311 · 3 app patches"). The desktop app passes it, and the bridge reports it for development builds. A new row explains Hermes updates: Hermes is built into the app and never updates itself; a newer Hermes arrives as an app update after the compatibility suite passes, with a backup before its first start. About also finds an adopted install's own toolkit version.
- **The floating update card** has its own surface and sits at the top right, clear of the message box. Before, its "installing" line was drawn as bare text over the composer.
- Built 0.1.11 (signature verified, no password in the logs), installed it on the owner's PC by hand (0.1.10's own installer still had the flaw), checked About and Chief, then published it as the latest release.

**One-command releases and working notes (2026-10-01).**

- `npm run release -- --notes "…"` (`scripts/release.mjs`) does the whole release: checks, version bump, dashboard and signed MSIX builds, signature and password-in-log checks, signed manifest, commit and push, publish to the releases repository. `npm run release:plan` checks the setup without changing anything. Machine paths live in the git-ignored `release.local.json`.
- It refuses a payload whose Hermes (its install stamp) differs from `hermes/pin.json`, since the manifest describes Hermes from the pin while the package carries the payload.
- `CLAUDE.md` holds the rules, the release steps and the Hermes upgrade path for anyone (or any agent) working in the repo; this PC's specifics go in the git-ignored `CLAUDE.local.md`.

**Settings scrolls, usage follows the model, and a setup zip for testers (2026-10-01).**

- **Found: Chief "thinking" for a long time.** A one-word test sat for over 15 minutes. DeepSeek had an open incident: it accepted requests and sent only keep-alives. Hermes waits 600 s for a first token before retrying, up to 3 times. No app bug; switching Chief's model in the picker took effect on the next message. (Chief has no fallback model configured.)
- **Fixed: Settings couldn't be scrolled.**
  - The page's scroll area sat in a flex row whose height was never bounded (`flex-1` inside a block parent), so it never overflowed. Its `overscroll-behavior: contain` stopped the wheel reaching the Sheet's outer scroller.
  - The window's root is now `h-full`, the pattern the Look drawer uses. Desktop and phone both scroll the page under a fixed title and category list.
  - A click inside the page now focuses it, so Page Down, End and the arrow keys scroll it too, without a focus ring (`data-scroll-region`). A new category starts at the top, and the phone header gets a divider once the page has moved.
  - Checked in the browser at 1024×768 and 375×812 against a throwaway gateway.
- **Fixed: usage stayed under DeepSeek after switching Chief's model.**
  - The picker switches the live conversation, but Hermes's `sessions` row keeps the model the session started on. The usage page bucketed the whole conversation by it.
  - Usage now reads Hermes's per-model ledger (`session_model_usage`), which records each call under the model it used. Remainders beyond the ledger stay with the session's model. Rows are dated by their last call instead of the session's start, so a long conversation's recent spend no longer lands on (or before) its first day.
  - "By model" shows each model with its provider ("glm-5.3-flash · Z.AI / GLM").
  - The picker now says "Saved. It answers with this model from the next message." instead of "from the next conversation".
  - New contract `run_usage_contract.py` (in the compatibility suite) drives a mid-conversation switch through the real Hermes session store: 7 checks passed on the shipped payload.
- **Sharing with testers:**
  - Every release writes `Chief-Command-Center-setup-<version>.zip` (`npm run tester-kit` makes one for any build). It holds `Install Chief.cmd`, which checks the package's signature against the bundled certificate, trusts that certificate after one administrator prompt, installs or updates the app, and opens it.
  - Release builds now carry their update source, so a tester only pastes their key. `install-chief.ps1 -CheckOnly` checks a kit without changing anything: a good kit passed, and a mismatched certificate was refused.
- Tests: Python usage 5 (3 new: a switch, last-call dating, the remainder), desktop 35 (2 new: the built-in update source).
- **Released 0.1.12** with `release.mjs` (signature verified, no password in the logs) as the latest release, and its setup zip (844 MB). Found: in PowerShell, `npm run release -- --notes …` loses its flags in npm's wrapper; CLAUDE.md and DISTRIBUTION.md now say to run `node scripts/release.mjs` there.

**Settings → Phone, and the update history (2026-10-01).**

- **Found: phone access only worked by hand.** The owner's phone reached the app through a Tailscale Serve entry set up under the old install; the app never set one up. A new user would need about seven manual steps, including editing `desktop.json` to restrict who could open it. With no allow-list (the default), any login on the tailnet could open the dashboard. If port 3000 was busy at start, the dashboard moved and the phone's address pointed nowhere, silently.
- **Settings → Phone on the PC** is a guided setup that checks each step live (on focus, and every few seconds until done):
  - Tailscale on this PC (installed, running, signed in; Get Tailscale opens its download page);
  - a secure address (HTTPS certificates on; opens Tailscale's DNS page);
  - phone access: Turn on adds one Serve entry for the dashboard's port, leaving other entries alone, and returns Tailscale's consent link when the tailnet hasn't allowed Serve yet. Turn off removes only that entry. A moved port gets a Fix it.
  - Then the address with a QR code, the five phone steps (Tailscale from Google Play or the App Store, the same account, scan, home screen, alerts), who can open it ("Only you", the default the first time it's turned on, or anyone on the tailnet), and phone alerts (how many devices get them, Send a test alert).
- **Settings → Phone on the phone:** a real Install app button on Android Chrome (`beforeinstallprompt`), the Share → Add to Home Screen steps on iPhone (alerts stay off until it's opened from there, as iPhone requires), and turning alerts on or off for this phone.
- **Update history.** The app keeps every release description it has seen, exactly as signed (verified before it's kept), and fetches the rest of the published list with the update key. It records when each version first started on this PC. A small **History** pill in Settings → Backup & updates (and About) opens a timeline: version, release date, install date here, a Hermes tag when the bundled Hermes changed, and the notes. The phone shows the same list. After an update, a **What's new** note beside the update card shows that version's notes once per device, for two weeks.
- Fixed on the way: the not-allowed page told people to edit `.env.local` (a developer file); it now points to Settings → Phone. Removed mentions of `npm run doctor`, which belonged to the old install.
- Checked in the browser at desktop and phone sizes (with the desktop functions stood in): each setup step, Turn on, the QR code, who can open it, the History timeline (side panel and bottom sheet), and What's new.
- Tests: desktop 48 (13 new: Tailscale parsing, port choice, consent link, only-our-entry; the release cache, forged and tampered entries, install records, GitHub sync without sending the key on), web 341 (13 new: the Phone page on the PC and the phone, the history list and reader, What's new; plus the new proxy routes).
- Released 0.1.13.

**No chief's name in the code (2026-10-01).**

- **Found:** 476 mentions of the owner's own chief's name in 78 files: code names (the roster flag, the chat component and its file, the presence component, a CSS variable and a color token), comments, tests and docs. None was text shown on screen: every visible name already came from the chief's own profile. Two were real bugs for anyone else:
  - the bridge recognised the chief's row in an optional roster-notes file only when it carried that one name;
  - Fleet Health read an older ledger's "waiting on <name>" status correctly only for that name. It now reads either status with any name as the chief.
- **Renamed** to the chief throughout, with a typecheck catching every use: `isChief` in the bridge's roster and the dashboard together, `ChiefChat` (`chief-chat.tsx`, moved with its history), `ChiefPresence`, `--chief`, `text-chief`, `chat_inject` (the built-in Today ignores it). Comments say "the chief" (and "it"), and the tests use a sample chief named Nova, so a hard-coded name would fail them.
- **Saved values move over:** the last-known chief is kept under `chief-last-known`, and the record an earlier version saved is moved there once (recognised by its id). Phone alerts are tagged `chief-reply`.
- **Guard:** the name is on the private denylist, so `npm run privacy` (part of `npm run check` and every release) fails if it reappears; checked with a planted word.
- The owner's own chief is still called by its own name: that comes from its Hermes profile and SOUL, not the code.
- Checked in the browser: the chat's styles, the chief's color in its presence and the chat aurora, Fleet with the chief at the centre; no element or text mentions the old name.
- Tests: web 344 (3 new: the old status with any name, moving the saved chief record), desktop 48, Python 94 + 21.
- Released 0.1.14.

**Updates reopen in front, one card at a time, and a steady message box (2026-10-01).**

- **"The app doesn't restart after the update."** The install log and processes showed it did (0.1.14 installed at 19:22:43; window, gateway and dashboard up within 10 s), but the installer relaunches it as a hidden background process, and Windows' focus-stealing protection keeps that window behind the others. The first start after an update now raises the window (a brief always-on-top), flashes the taskbar button if focus is still withheld, and shows a "Chief updated to …" notification once Chief is up. The install log records `reopened` and `ready … window shown`, and a graphics-process crash goes to `desktop.log`.
- **Fixed: the update was installed twice.** 0.1.13's installer ran twice, 34 s apart: a second Install (a double click, or the card's retry) could start while the first was still checking whether Chief was busy. The updater now runs one install at a time and hands a second request the first one's result.
- **The doubled cards.** "Update available (0.1.14)" and "Updated to 0.1.13" stacked over the chat. Now one card at a time: an offered update wins, and What's new for a version a newer update replaces is dropped rather than shown later.
- **The message box hint.** A long hint ("Add to what <name> is doing…", "Answer <name> in your own words…") wrapped once the Stop and Send-after buttons narrowed the box: the box grew to two lines out of line with its buttons, and could be cut off mid-line when the buttons slid in after the height was measured. The hint is now drawn over the box on its own padding, line height and font size, on one line with "…"; the full hint is the box's label and hover title. The box re-measures when its width changes.
- Checked in the browser at phone width: hint and box share top, left, font size, line height and padding at every chat text size (13–20), stay one line (48 px), and a long hint ends with "…" beside the buttons.
- Tests: web 347 (3 new: the hint overlay, What's new giving way to an offered update), desktop 49 (1 new: Install pressed twice installs once).
- Released 0.1.15.

**Usage counted by the day it happened (2026-10-01).**

- **Found: "today" showed about 50× the real use.** The provider's console showed 102 requests and 6.8 M tokens for the day; the chief's own log, 109 calls and 7.1 M tokens; the Usage page, 2,176 calls, 369 M tokens and $6.67. Since 0.1.12 each of Hermes's per-model rows was dated by its last call, but a row covers its conversation's whole life: the main conversation, open since 17 September, put all its use on today. (Hermes keeps only running totals, and its own insights date sessions by their start, which is wrong the other way.)
- **The bridge now keeps a usage journal** (`usage_journal.db` in the chief's profile). Every read, and every 5 minutes, it adds only what each running total grew since the last look, on the day of that row's latest call, so from the journal's first day each call counts on its own day (to within a few minutes). History before that is spread over each conversation's active days by when the chief replied, and the Usage page says from which day it is exact. Usage also survives Hermes pruning old sessions.
- Tests: Python usage 8 (3 new: a long conversation spread by its replies, only growth added afterwards, history kept through pruning and shrinking totals); the usage contract on the real Hermes adds "a later call adds only itself" and "a sync with nothing new adds nothing" (10 checks).

## 2026-10-02

**Architecture review, Phase 0: urgent fixes** (`docs/PLAN-2026-10-01-architecture-review.md`).

- **Fixed: the agent could approve its own commands.** The gateway kept the bridge token in its environment, and Hermes's child scrub doesn't know the name, so the agent's own terminal commands inherited it and could call `/approve` on their own pending prompt. The plugin now reads it once and removes it from the environment. Proven end to end on the real Hermes payload: a new fake-model step (`ENVCHECK`) runs a terminal command that reports whether the token is set; the chat controls contract fails without the fix ("TOKEN-SEEN") and passes with it.
- **Fixed: look-alike links got the desktop API.** The window compared origins by string prefix, so a link like the dashboard's address followed by `@` and another host (or a port with an extra digit) opened an in-app window with the preload. Origins are now compared exactly in the window-open, navigation and permission handlers, and only the boot page may load from a file.
- **Every desktop IPC call is checked:** it must come from the app's own window and a frame showing the dashboard (or the boot page for its two channels). Arguments are validated: Tailscale Serve ports, update sources (a GitHub repository or a local folder; network shares are refused, since Windows signs in to them automatically), dialog options and file filters. Settings shows a refused update source instead of failing silently.
- **Fixed: a failed update install left Chief stopped.** Chief is started again whenever the install fails after the stop, and the WMI launch now notices a non-zero `ReturnValue` instead of quitting with no installer running.
- **The bridge never serves Hermes's logs, sessions, memory, pairing or config files** (YAML, JSON, logs) through `/file`, even when a transcript names them. Only media paths from transcripts are remembered (bounded, locked), and `/profile` and `/avatar` accept only Hermes profile ids (`/profile/..` read the install root).
- **Leftovers removed:**
  - Today's live count from an Ops service reads in the service's own words (optional `label`, `unit`, `board_name`, `last_label`, `next_label`); nothing is hard-coded. An Ops service that sends none of these shows "Pulse · 12 in progress · last 9:00 · next 15:00".
  - Custom emoji written as `<:name:id>` show as `:name:`, with no request to a third-party CDN.
  - Settings no longer mentions Discord, and Motion names the platform's own setting.
  - The status sheet no longer claims port 7790.
  - The bridge plugin is versioned with the app (the release script bumps it).
- **The tester installer checks the certificate's fingerprint.** It sent and checked the certificate in the same zip, so a tampered folder could vouch for itself. It now requires an intact signature, asks for the first 8 characters of the fingerprint sent with each update key (`npm run tester-kit` prints it), and checks the signature again once the certificate is trusted.
- Tests: web 350 (3 new), desktop 58 (9 new guards, failed-install restart), Python 103 (6 new: token leaves the environment, Hermes folders, profile names) + 21; chat controls contract on the real payload: every check passes, the new one included.

**Architecture review, Phase 1: hardening in depth.**

- **Other programs on the PC can no longer use Chief through its dashboard.** Loopback is shared by every process and every signed-in Windows user, so "came from 127.0.0.1" proved nothing: any local program could send messages or approve commands through the dashboard. The desktop app now generates a secret at each start, gives it to the dashboard server and sets it as a cookie on its own window; the dashboard refuses loopback requests without it. To use Chief in a browser on the PC, right-click the tray icon → **Open in browser** (a 60-second signed link that the dashboard swaps for the cookie). Phones are unchanged (Tailscale identity). Development servers, which have no secret, are unchanged too.
- **The dashboard can't be framed** (over Tailscale, a site open on the phone could have framed it and tricked a tap on Allow), and a content security policy limits the page to its own server for connections, pictures, media, fonts and frames, so even injected markup in a reply can't send anything elsewhere. External links carry no referrer.
- **Electron fuses:** no RunAsNode, `NODE_OPTIONS` or `--inspect`; ASAR integrity on; the app loads only from `app.asar`; cookies are encrypted; `file://` pages get no extra privileges. Booting an unpacked build with the fuses showed that the boot page could no longer load from inside `app.asar`, so the main process now serves it under its own scheme (`chief-boot://`). That build was then checked end to end on a throwaway data folder: boot page, Try again, the dashboard, permissions, and 401 for requests without the cookie.
- **Permissions are denied by default.** The dashboard may use the microphone (audio only), notifications, clipboard writes and full screen; everything else (camera, location, devices, screen capture) is refused, as is any request from another page.
- **From a phone,** backups can be seen, started and scheduled, but choosing a folder, inspecting or staging a backup file and finishing a restore need Chief on the PC. Settings → Phone says plainly what "Anyone on your Tailscale network" allows.
- **Secrets stay where they are needed:** the backup engine, the learning ledger, provisioning and scoped stops no longer receive the bridge token or the session secret.
- **Smaller fixes:**
  - The window remembers its size and position between starts.
  - A sealed bridge token the app can no longer decrypt (a lost key store) is replaced instead of stopping the start at "Runtime".
  - The package leaves out the payload builder's leftover `.build-*` folders.
  - Chat no longer repeats a day separator when a row is dated out of order (a React key warning that could drop rows).
  - `adopt.py` quotes scheduled-task names as PowerShell literals.
- **Not changed:** the signtool password still goes on signtool's command line (signtool has no other way to take it). It is never logged, and the release script checks the build log for it.
- Tests: web 359 (new: loopback session and tickets, the desktop's tickets accepted by the dashboard, phone limits on backup routes, day separators), desktop 61 (new: permissions, the boot scheme, an unreadable token).

**Architecture review, Phase 2: platform.**

- **Next.js 16.3** (from 15.5):
  - Turbopack builds (39 s → 31 s), and `middleware.ts` becomes `proxy.ts` (Node runtime).
  - The production standalone server answers health checks and proxies the bridge as before.
- **Tailwind CSS 4.3** (from 3.4):
  - The theme lives in `@theme` at the top of `globals.css`. Colors still read the RGB-triplet tokens, so opacity modifiers keep working.
  - Shadows, easings and durations are defined once there; the generated mapping had pointed them at themselves.
  - `next/font` variables are renamed (`--font-inter`, `--font-geist-mono`) so `--font-sans` no longer refers to itself.
  - The scan source is set relative to the stylesheet, and the Discord-era colour aliases are gone.
- **Motion 13.** LazyMotion with on-demand features was tried and dropped: Next preloads the "lazy" chunk with the page, so it came out 9 KB larger (624 vs 615 KB gzip).
- **ESLint** (React Compiler-aware hooks rules, jsx-a11y, Next's rules) is now part of `npm run check`.
  - Fixed:
    - effects that used a health reporter without listing it (the reporter is now one stable object);
    - a complex dependency expression;
    - unused imports.
  - Three accessibility exceptions are justified in the code.
  - 123 compiler-readiness warnings (refs and state touched during render) are capped so none are added. Phase 4's split removes them, and then the React Compiler can be turned on.
- **Visual check.** The capture gallery (20 phone and desktop scenes) was compared pixel by pixel at each step. Next 16 is identical. Tailwind 4 differs by one pixel inside reply cards. Motion 13 is identical. Frame rate is unchanged (60 fps, no long tasks).
- **Measured for later:** the dashboard's first load is 615 KB of gzipped JavaScript. Phase 4's code splitting targets it.
- **Not changed:** Streamdown stays on 1.x, because 2.x fetches its highlighting assets from a CDN, which the new content security policy blocks.
- Tests: web 359, desktop 61, Python 103 + 21; lint has no errors.

**Architecture review, Phase 3: live data.**

- **The bridge wakes on changes instead of re-reading on a timer.** Before, each waiting long-poll re-read Hermes's files and database every half second, per client (the desktop window, the phone, the desktop notifier).
  - Now one change signal wakes them. Its sources are replies and notices, the chief's questions, live steps and broadcasts.
  - Commits to the chief's `state.db` and the install's `kanban.db` are seen through SQLite's `data_version`, and working sessions and the pending approval are compared in memory, every 250 ms.
  - Waiters still re-check every 2 s as a safety net.
- **The outbox file no longer grows forever**, nor is it re-read whole on most transcript responses. Only appended bytes are parsed, appends are locked, and past 2 MB it keeps 30 days (never fewer than 500 messages).
- **A live channel for the dashboard.** `/events` streams through the dashboard's server, and the page keeps one connection.
  - On each change, the snapshot, approvals and thread list refresh at once.
  - Their timers relax while the channel is up: snapshot every 30 s, link check every 15 s.
  - When the channel drops they return to the old rates, and it retries with backoff (2 s doubling to 30 s).
  - **Measured over 30 idle seconds:** requests to the bridge went from 30 to 6, and all API requests from 42 to 18.
- **Smaller changes:**
  - Today's three views share one walk of the vault, and Today checks once a minute while its phone tab is hidden.
  - The thread switcher and usage strip go through the shared poller (paused while hidden, no re-render on a quiet poll).
  - `/snapshot` no longer queries the database once per thread.
  - Usage re-syncs its journal at most every 15 s on reads.
  - Uploads stream through the dashboard's server instead of being buffered.
  - The bridge answers a broken request with a 500 instead of dropping it, times out idle connections, and supports `Range: bytes=-N`.
- **Changed from the plan:** TanStack Query was not adopted. The existing poller already allows one request per resource, refreshes on return and keeps unchanged data identical. With the live channel waking it, a query cache would add a dependency and touch every data hook without a visible gain.
- Tests: Python 109 (new: the change signal, its watcher, the incremental outbox, byte ranges), web 363 (new: the live channel, backoff, waking a poll); the chat controls contract passes on the real payload.

**Architecture review, Phase 4: front-end foundation.**

- **One set of building blocks** (`components/ui/`):
  - Button and IconButton, and text fields with a label, hint and error.
  - Card, Banner, EmptyState and Skeleton.
  - A ViewSwitch for switching between views, and a tooltip and an action menu (Base UI).
  - 24 primary buttons, 35 text fields and four local button components now use them.
- **Text fields show a visible focus ring.** It used to be a border going from 10 % to 16 % white.
- **Tokens:** four purpose-named fills replace ten white-alpha steps, plus a "micro" type step and a named layer scale for floating sheets and cards.
- **Dialogs behave the same everywhere:** focus goes in, Tab stays inside, focus returns on close, and the page behind is inert. This covers sheets over the app, voice mode, the image viewer and onboarding (toasts stay announced).
  - A test found that focus returned while the page was still inert and landed on the page body. That is fixed.
- **View switches are real radio groups** with arrow keys (Today's Ranked/Attention, Fleet's Crew/Health). They were tabs with no tab panels and no keyboard support.
- **Faster:**
  - The first load drops from 615 to 470 KB of gzipped JavaScript.
    - Settings, the Vault, Fleet Health, the look drawer, the Second Brain sheet, onboarding, voice mode and the WebGL orbit now load when first needed, and are fetched in idle time after the first screen.
    - KaTeX is left out. Math in replies stays readable as text, instead of being typeset by 75 KB of code the chat rarely uses.
  - Typing no longer re-renders the thread (measured: 4 keystrokes rendered it 4 times, now 0).
  - Scheduled-job and notice rows no longer redo their Markdown on every update.
  - Memory in the phone scenes is down slightly (21–24 MB).
- **Smaller files:**
  - Settings (1,465 lines), Today (895), the Vault (869) and Fleet Health (822) are split into folders of focused modules, and the shell's helpers into `components/shell/`.
  - Reading replies aloud is its own hook (`useReplySpeech`).
  - Behaviour is unchanged: same tests, same screens.
- **Not done in this phase:** the React Compiler stays off. Its lint rules still flag 122 places where components read or write refs during render, mostly in the chat's speech, scroll and outbox code. Rewriting those is risky for little gain now that the measured hot paths (thread rows, the draft, live updates) are already memoized. The warnings are capped so the number can only go down.
- Tests: web 370 (new: the modal hook, the view switch, fields, notice rows not re-rendering, typing not re-rendering the thread, readable math); every capture scene checked against the previous build.

**Architecture review, Phase 5: the visual and UX pass.**

- **The window's title bar is the app's own.** The app draws behind Windows' minimize, maximize and close buttons (dark, in the canvas colour), the headers are the drag area, and content keeps clear of the buttons. Snap layouts still work. During first run a strip at the top moves the window.
- **A command palette (Ctrl+K)** goes anywhere: Today, Fleet, the Vault, a thread, a bot, any Settings page, the Vault's notes as you type. It also runs actions: new thread, voice mode, check for updates, open the logs folder. Recently run commands come first, and anything else typed becomes "Ask Chief: …" (the text goes to the message box, never sent on its own).
- **Keyboard shortcuts** with a "?" sheet: Ctrl+1–3 switch surfaces, Ctrl+Alt+N starts a thread, Ctrl+Shift+V opens voice mode, Ctrl+, opens Settings, "/" focuses the message box. The header's icons have labelled tooltips with their shortcut.
- **The taskbar's jump list and the tray menu** have New thread, Voice mode and Today.
- **Desktop width is used:**
  - Today shows Waiting on, Due this week and Areas beside Do first when its pane is wide.
  - Fleet shows the crew and this session's activity (who was brought on, picked up work, finished) beside the orbit.
  - A fleet with fewer than two specialists invites you to have the chief bring one on, with suggestions that fill the message box.
- **One colour per chief.** The chief's own colour drives the ring around its face, its glow, the chat's aurora and the orbit's rays; crimson stays for "needs you" and "active". A chosen colour too dark to see on the dark canvas is lifted just enough (tested against every palette colour).
- **Chat reads like a person, not a log:**
  - Tool steps fold into one line in plain words ("2 steps · Ran a command · Read a file · 9 s") that opens to a timeline with each step's time; a failed step is tinted and shows its output.
  - Replies have Read aloud beside Copy; a message that failed to send has Retry now.
  - On the phone, the header is the face, the name, the state line and one menu (voice mode, connection status, Settings).
- **One visual language:**
  - Loading shows skeletons everywhere instead of "Loading…" or "…"; empty and out-of-reach states show the chief's face in a fitting pose (asleep when the vault can't be read, celebrating when the list is clear).
  - Today's list and the phone's Settings list are rows on the pane instead of boxed cards.
  - No all-caps labels, and backdrop blur only where it was budgeted; a test keeps both rules.
  - Settings has a search field ("microphone" finds Voice), and desktop surfaces swap with a short slide (a fade with reduced motion).
- **Measured on a production build:** first load 480 KB of gzipped JavaScript (470 after Phase 4; the new features first came to 532 until the palette was loaded on first use, the phone menu with the phone header, and the tooltip hand-rolled instead of pulling in a positioning library). Heap 13–24 MB in the phone scenes, 60 fps, no long tasks.
- **Also:** focus rings sit in the base style layer, so components can style their own; async test waits allow 4 s, so a busy machine's timing isn't a failure.
- Tests: web 389 (new: palette, recents and Vault search, shortcuts, settings search, Today's side lists, Fleet panel and invitation, colour contrast, tool timeline, reply actions, phone overflow, design rules), desktop 62 (jump-list arguments), Python 112 + 21. Checked in the unpackaged desktop app on throwaway data: the caption buttons, and a jump-list launch reaching the running window.

**Architecture review, Phase 6: reliability and observability.**

- **Chief comes back on its own, and says so.**
  - The app checks Chief's health every 30 s while it runs. A gateway that is up but stops answering three times in a row is restarted like a crash.
  - After it gives up (five crashes in ten minutes), it tries again every 10 minutes instead of waiting for you, and a Windows notification says so.
  - The window shows it at the top: "Chief's engine stopped. Restarting…", "Chief stopped. Trying again in 9 min." with **Try now**, and a short "Chief restarted and is back." Checked on throwaway data by killing the gateway process: restarted in about a second, banner and log as expected.
  - Fixed: when the app ended a child itself (one that never became ready), that child's exit could count as a second crash. Starting Chief twice at once (boot and Retry) no longer launches it twice.
- **Faster starts.** The dashboard server starts beside Chief instead of after it. Preparing Hermes is skipped when nothing it depends on changed, and an interrupted restore is looked for only when one was in progress. Compiled Python now goes to the app's data folder: the installed package is read-only and ships without it, so every start used to compile Hermes again. Measured on the unpackaged app, launch to dashboard: 4.5 s before, 3.7 s after (warm). The window paints at 0.35 s; the dashboard is up at 0.6 s and Chief at 2.1 s.
- **A log you can read** (`logs/main.jsonl`): each boot step with its duration, every supervisor event, refused calls and errors, as JSON lines rotated at 5 MB. The bridge token, the session secret and anything that looks like a credential are removed from every line. Crash dumps are kept on the PC (never uploaded), the bridge keeps its own rotating `chief-bridge.log`, and the gateway and dashboard logs rotate too.
- **Settings → About → Create diagnostics:** logs, crash reports and versions in one zip you save, look through and send yourself. The app sends nothing.
- **The window recovers:** a dashboard page that fails to load shows the start screen with Try again, and a window that keeps crashing stops reloading after three tries in five minutes and says so. Quitting says "Stopping Chief" when Chief takes a while to finish, and signing out of Windows stops Chief cleanly.
- **A backup survives a dashboard restart.** The engine's process is recorded while it runs, so a dashboard server that restarted mid-backup (a crash, or turning phone access on) shows the backup as still running and won't start a second one beside it.
- **Code:** `main.ts` (880 lines) is split into the start sequence (`boot.ts`, tested with injected dependencies), the window and tray, the page's calls, phone access, installing an update, the runtime's environments and a shared state module. There is one runner for the bundled Python tools and one version comparison in the dashboard.
- Tests: desktop 77 (new: supervisor health checks, slow retry, single start, an ended child's exit; the start sequence; the log and its redaction; diagnostics; the Python runner), web 393 (new: the engine banner, the inherited backup), Python 113 (the bridge's log file).

**Architecture review, Phase 7: bridge code health.**

- **The bridge says when Hermes moved something it needs.** `hermes_api.py` lists the 71 Hermes names the bridge uses, grouped into 11 features (approvals, questions, the chat platform, models and keys, voice…). The gateway checks them in the background at start; `/health` reports any missing feature and the status sheet names it ("Not working with this Hermes: approvals…"). Approvals read Hermes through it, so a renamed function is a logged warning and a clear error, never a silently empty approval list. The upstream compatibility suite runs the same check against a candidate Hermes; the pinned one has everything. A test fails when the plugin imports a Hermes name that isn't on the list.
- **One route table.** The bridge's 74 hand-written `if path == …` branches are now a table (`routes.py`): method, path, body limit, whether the dashboard may reach it, and the handler. Bodies are limited to 1 MB unless a route needs more (a send 80 MB, a voice note its own limit), where everything used to accept ~50 MB. A test fails when the table and the dashboard proxy's allow-list disagree; they agree today. An unused duplicate (`POST /settings`) is gone.
- **The legacy Discord paths are measured before they're removed.** An adopted install might still depend on them, so instead of deleting them blind, the bridge logs the first use of each and lists any in use on `/health` (and so in the diagnostics bundle). They go once no install reports them.
- **Python tooling:** Ruff (likely bugs, unused code, modern syntax) and pyright (basic) run in `npm run check` and CI, both clean, and the Python code is formatted with `ruff format`. Fixing what they found: a dead variable in restore, a callback typed for the wrong kind of future, a local variable named after a module, and a pattern (`d.get(k) if isinstance(d.get(k), dict) else {}`) replaced by small `subdict`/`sublist` helpers in 30 places.
- **Fixed:**
  - the usage contract read twice within the 15-second sync throttle added in Phase 3, so it had been failing since then (only the chat controls contract was run at the time);
  - a picture or video request with an impossible range (`bytes=-0`, a backwards `5-3`, or a start past the end) got an invalid partial response, or bytes it didn't ask for; it now gets the whole file, which HTTP allows (found by the new unit tests).
- Tests: Python 327 + 21 (208 new unit tests: the capability list, the route table, the bridge's log file, providers, persona, settings, routines, fleet, the Second Brain, the speech model, voice, outbox growth, byte ranges and several long-polls woken by one change) (new: the capability list, the route table, the bridge's log file, unit tests for providers, persona, settings, routines, fleet, the Second Brain, the speech model, voice, and live I/O); the compatibility suite passes on the real payload.

**Architecture review, Phase 8: CI and testing.**

- **The app end to end, in one command** (`npm run smoke`, and in the release script before the package is built): a throwaway data folder, the scripted model, boot, the dashboard, a chat round trip, an approval asked for and allowed, and a clean quit, driven through Playwright's Electron support. It checks that the installed Chief's gateway is the same process, still running, afterwards. First run: dashboard after 10 s, everything passed. The fake model gained an `APPROVEME` step (a recursive delete of a folder that doesn't exist, which Hermes asks to approve).
- **Hermes compatibility in CI:** a workflow builds the pinned, patched Hermes payload and runs the compatibility suite whenever the plugin, the patches, the pin or the payload builder change. Hermes upgrade PRs can run CI too, once a GitHub App is set up (`docs/DISTRIBUTION.md`).
- **CI hygiene:** every action pinned to a commit, read-only permissions, Python 3.14 like the payload, test dependencies pinned to the versions the payload ships, and the privacy history scan limited to the commits a push or pull request adds.
- **Dependencies:** Renovate proposes grouped updates (Electron, Next and React, Python tools, Actions) after 7 days (14 for majors, each on its own), never merged automatically. OSV-Scanner checks every lockfile for known vulnerabilities, with `npm audit` of what ships as a warning.
- **The capture gallery as a check:** `npm run gallery:baseline` before a change, `npm run gallery:check` after; it lists the scenes that changed and writes before/after/difference sheets. Galleries stay on this PC.
- **Found, for you to decide:** the very first commit (2026-09-30, the initial import) contains a personal name in a code comment; today's files are clean. Removing it from the history needs a history rewrite before the repository goes public.

**Architecture review, Phase 9: release and distribution.**

- **Releases can't end half-done.** The release script uploads everything as a draft (installed apps can't see it), then commits, tags `v<version>` and pushes in one step, then makes the draft live. Any failure before the push puts the version files back and deletes the draft. `--no-publish` no longer moves the committed version, and `--skip-checks` is refused unless nothing is published. (Checked by review and syntax; the publishing path runs only when a release is made.)
- **The payload is checked before it ships.** Its install stamp now records the digests of the patches and of the package selection, the commit that built it, and one digest over every file. The release checks all of them (about a minute for 3 GB) and stops if the payload isn't the one `hermes/pin.json` describes, or if a file in it changed after the build. `release.json` carries the tree digest. The current payload got its record after checking that its source contains all three patches.
- **Signing keys can rotate.** The app pins a list of release keys with ids and optional expiry dates, and each release names the key that signed it. Older releases, which name no key, still verify.
- **Going back:** after an update, Settings → Backup & updates offers "Go back to <previous version>" while that version's verified package is still on the PC (the app keeps it until the next update). It installs like an update, backup first. If a new version fails to start twice and never started, the start screen offers it too. Only two packages are kept in the updates folder, and download progress reaches the page four times a second at most.
- **Smaller package:** ffmpeg's player (158 MB) and its documentation (12 MB) are left out of the package; Hermes only falls back to the player in its command-line voice mode. `docs/PAYLOAD.md` measures the rest of the payload and lists what could go (about 130 MB of Python extras the app doesn't use, with what each one does) and the larger options, including shipping Hermes as its own package so app-only updates are about 7 times smaller.
- **Ready for going public:** third-party notices (478 packages and the 7 bundled programs, with where to get the source of the GPL ones) are generated with each release and open from Settings → About. A licence gate fails the release on anything outside the allow-list; CI checks the npm side. A CycloneDX bill of materials is published with each release, its digest under the release signature. An OpenSSF Scorecard workflow is ready for when the repository is public. `docs/PUBLIC-RELEASE.md` lists what's left, with the code-signing options compared.
- Tests: desktop 82 (new: key rotation, kept packages, going back, throttled progress), web 396 (new: Go back), Python 332 + 21 (new: payload provenance).

**Phone polish and attachments.**

- **No more "Couldn't deliver the image attachment" after an image arrived.** Hermes hands a reply's attachments to the platform after the text, and the chat platform had no way to take them, so Hermes's default warning showed even though the reply had already shown the image. The chat platform now takes images, files, video and audio. One the reply already showed stays hidden. One sent on its own, such as an image from a routine (scheduled jobs kept their attachments too, which used to be dropped), shows in the chat under the notice.
- **The fleet orbit's "+N" badge no longer shows through the Team & Routines sheet** on the phone.
- **The phone chat header has a presence dot** next to "Online": green when the chief is online and the connection is healthy, amber when degraded, red when offline. It is a little smaller than the connection dot elsewhere.

**A new app icon: the chief's face.**

- The icon is now the chief's faceted hexagon face, glowing on a deep teal-black tile. It's drawn once (`apps/web/scripts/gen-pwa-icons.mjs`) and rendered everywhere it appears: the home screen (with a full-bleed version for Android's launcher shapes and iPhone), Android's themed icon (new: a monochrome version tinted to the wallpaper), notifications, the browser tab, the desktop window, and the tray (now the face alone, which reads at 16px).
- **Windows had been showing electron-builder's sample logos** in the Start menu and taskbar, because the package carried no artwork of its own. It now has a full set, including unplated taskbar sizes from 16 to 256px.
- On iPhone, a home-screen icon changes only after it's removed and added again; Android picks up the new one by itself.

**Settings → Tools: making images and searching the web.**

- **How a person adds image generation now:** Settings → Tools → Making images lists the services Hermes offers (OpenAI, FAL, OpenRouter, xAI, a ChatGPT sign-in, and more under "More services"), each marked ready, "add key" or what it still needs. Picking one that needs a key opens a box for it (with where to get one); "Save and use" saves the key to the chief's profile and switches the chief to that service in one step. A model list follows, and **Make a test image** runs the real tool once and shows the picture. Before this, a saved OpenAI key alone did nothing for images: Hermes only uses the service named in its config, which nothing in the app could set.
- **Searching the web** works the same way. The free services (Exa, Parallel) need no key and take one tap; **Try a search** shows the first results. A search-only service (Brave Free, DuckDuckGo) takes searches and leaves reading pages with the service that can.
- Everything goes through Hermes's own rows, readiness checks and config writes (the ones `hermes tools` and Hermes's web dashboard use), so new services Hermes adds appear by themselves. A failed test says what happened in one plain line ("The service turned down the key. …").
- The chief now knows to point you to Settings → Tools when it can't make an image or search because nothing is set up.
- Tests: a new contract (`run_tools_contract.py`, 27 checks, part of the upgrade compatibility suite) against the real Hermes; web tests for the page and the proxy rules.

**Fixed: the Fleet screen's top buttons didn't respond in the desktop app.**

- Fleet / Today / Vault, Crew / Health, the usage button and Team & Routines sit over the strip the window is dragged by. In the desktop app a drag strip takes every click inside it, even under buttons drawn on top, unless those buttons are marked as clickable. These weren't (they float over the strip instead of sitting inside a header), so clicks there moved the window instead. Browsers ignore drag strips, which is why the phone and browser checks never showed it. Fleet Health's content and the first-run screen, which scroll under such a strip, are marked too; a test now fails if a free-standing strip comes without that.

**Fixed: right-hand panels couldn't be closed in the desktop app.**

- Team & Routines (and the other panels that slide in from the right: connection status, keyboard shortcuts) reach the window's top-right corner, where Windows draws minimize, maximize and close. The panel's own close button sat under them, so clicking it maximized the window instead. Their headers now keep clear of the window buttons, as the app's own headers already did. Checked with real clicks in an app-style window: before, the click resized the window and the panel stayed; after, the panel closes.

**Updates without a key.**

- The app now reads a public releases repository without a key (a saved key is still sent, for a private one), and the release history works the same way. Settings → Backup & updates marks the key as needed only for a private repository. Once the releases repository is public, new testers install from the zip and get updates with nothing to set up; they still check the certificate fingerprint, sent by message.
- Versions before 0.1.21 still need their key to reach 0.1.21, so the old keys stay valid until everyone has updated.

**Both repositories are public.**

- The source repository's history was rewritten to remove the owner's chief name from about 45 early commits (it was in names in code, identifiers and one file name), with today's files unchanged; the full-history privacy scan is clean. The releases repository is public too, so updates need no key (0.1.21). The privacy scan's history mode now skips submodule entries, which it couldn't read in a fresh clone.

**Install from the releases page.**

- Every published release now carries the setup zip (`Chief-Command-Center-setup-<version>.zip`) next to the package, so the install link is simply the latest release. 0.1.21's zip was attached by hand (its checksum on GitHub matches the local file). Both repositories' READMEs have the install steps and the certificate fingerprint to compare with; the releases README also explains how updates are verified.

**Install on another drive.**

- The installer (`Install Chief.cmd`, in the setup zip) asks which drive to install on when a PC has more than one fixed NTFS drive with at least 6 GB free, suggesting the Windows drive if it has room. Only the program (about 3 GB) goes there; chats, notes and settings stay in the user's folders (the app writes its data unvirtualized). A drive Windows doesn't keep apps on yet is set up in the same single administrator prompt that trusts the certificate. An update, from the installer or the in-app update card, stays on the drive Chief is on.
- `-Drive <letter>` answers the question ahead; `-Plan` says what the installer would do and changes nothing.
- `release.local.json` can name an `afterRelease` command, run on this PC after each published release (for kits kept outside the repository).

## 2026-10-03

**Fixed: the chief's own `python` failed on every PC but the release PC (exit 103).**

- The bundled Python's venv is built on the release PC, and its `pyvenv.cfg` names that PC's folder. The app put that venv's `Scripts` folder on the chief's PATH, so any `python …` the chief ran (and every command launcher in that folder) failed elsewhere with exit 103. The app's own processes were never affected (they start the base Python directly). A tester's chief reported it.
- The app now writes a twin of the venv in its data folder at each start: the same launchers, a `pyvenv.cfg` naming the installed Python, and a `.pth` that adds the bundled packages. It replaces the payload's `venv\Scripts` on the chief's PATH and is rebuilt when an update moves the install. Checked against the real payload mapped to another drive letter: `python` imports Hermes's packages and the launchers run, with nothing pointing at the build folder.

**Fixed: Fleet Health warned that skills were "being rewritten" when a bot was created.**

- A tester saw "19 edits in 7 days (19 in the last 48 hours)" on the `hermes-agent` skill of two new bots; nothing had been edited. The ledger counts files and took a file it had never seen as an edit, so minting a bot (which copies the bundled skill library, 19 files for that skill) read as 19 edits per bot. Her chief diagnosed it and patched her copy with a timestamp rule; it pointed out that comparing content would be cleaner, and that's what the fix does.
- A file new to the ledger whose exact content is already recorded for another file is stored as `copied`, never counted. An unedited copy going away (a retired bot) is `dropped`, not an edit either, and a bot minted again under the same name is still a copy. Rows already miscounted are relabelled on the next ledger run, so testers' false warnings clear by themselves (her chief's own relabelled rows use the same `copied` label). A genuinely new or changed skill file still counts.

**Fixed: the phone chat could slide sideways.** The chat's scroll area only said how to scroll up and down, which lets it scroll sideways too, so anything slightly too wide in a message let the whole conversation slide. It now scrolls up and down only; wide images, tables and long links stay inside their message (checked at phone width).

**Background work shows in the chat.**

- When the chief hands work to helpers (four research lanes, say), Hermes runs it in the background: the chief's turn ends at once and the results come back later as a message, so the chat used to look idle the whole time. Now the header says "Working in the background · 4 tasks", the chief's face shows it's busy, and a card above the message box lists each task's goal and current step in plain words ("Searching the web", "Reading a web page"), with how long it has been running. It updates as the steps change and goes away when the work is done. Tasks quiet for a long time show in amber.
- The bridge reads Hermes's own list of running delegations for the conversation (`list_async_delegations`), and the chat's long-poll wakes when a task starts, finishes or changes step. Checked against the real Hermes with the scripted model handing two tasks to helpers.

**Report a problem.**

- Settings → About → Report a problem (the palette finds it under "report", "bug" or "feedback"): the tester writes what happened and, optionally, what they expected. In the desktop app the diagnostics zip (logs, crash reports and versions, with keys and passwords blanked out) is saved straight to Downloads and Explorer opens on it; then their own e-mail app opens, addressed to the developer, with their words, the versions and the file name to attach. Nothing is sent by the app; they check it and send. On the phone the e-mail opens with the text only.
- The address comes from `reportEmail` in this PC's `release.local.json` and is built into each release (`chiefReportEmail`), never into the repository; without one, the section is hidden. The desktop shell now hands `mailto:` links to the system's mail app, and only ones with a real-looking address.
- The chief tells its owner about it when they mention a problem with the app.

**Background results are one tidy line, not a wall of text.**

- When background work finishes, Hermes hands the chief the results as a message in its conversation (`[ASYNC DELEGATION BATCH COMPLETE — …]`, `[IMPORTANT: Background process …]`): instructions for the chief, every task's raw findings and transcript paths. The chat showed it as a huge message from the owner that spilled out of its bubble. It's now one collapsed line ("3 background tasks · 2 issues", "Background command finished: npm run build") that opens to a row per task (goal, outcome, time) and each row to its findings, formatted; the chief's instructions and bookkeeping stay hidden. The chief's own reply follows as before. Compact chat keeps these lines.
- Parsed from the exact text Hermes writes (test samples made with Hermes's own formatter). The owner's own bubbles now wrap long words and paths too.

**The connection dot turns yellow only when something is wrong.**

- On the phone the dot often turned yellow ("Chat stale 45s") right after opening the app. While the app is in the background the phone freezes or drops the chat's open request; on return the app waited out that dead request's timeout, and the chat's 40-second window ran out first. Now coming back to the app (or back online) gives up a request left open meanwhile and sends a fresh one at once, the dot allows 15 seconds after returning to catch up, an open long-poll counts as connected (it is waiting for news), and it takes two failures in a row to call a section an error. The status sheet uses the same rules and says "connected, waiting for news" for an open request. The dot still turns yellow, and red, when the PC really stops answering.

**No more "Today stale 48s" with nothing wrong.**

- The dot also turned yellow for Today ("Today stale 48s") with nothing wrong. On the phone the Today tab, while another tab is showing, checks the vault once a minute, but was called stale after 16 seconds. Fleet and Approvals had milder versions of the same mismatch (a 2.5-second poll given 5 seconds, a slow answer counted against it). Every section's window now follows the schedule it really uses: two missed checks plus 10 seconds for a slow answer (once a minute: 2 min 10 s; every 8 s: 26 s). A Today refresh on its way counts as connected, so a slow vault read, or the moment the tab is shown again, isn't stale either. A section that stops answering is still flagged.

## 2026-10-04

**Fixed: Fleet Health reported skills "being rewritten" that only the app had written.**

- A tester's Fleet Health said "5 edits in 7 days" on Second Brain skills nobody had touched; their chief traced it to two causes. The Second Brain toolkit's skills named the app's Python by its full path, and the installed app's folder is named for its version, so every update rewrote them (nine files per update) and the ledger counted each as an edit. And the owner's critical facts were copied into the `second-brain` skill, so the skill was rewritten whenever the facts changed (in every bot too), and a hand edit to it was undone within a minute.
- The toolkit's skills now call plain `python`, with no path that moves between versions. The facts stay in `CRITICAL_FACTS.md` only: the chief is given the file at the start of every conversation (a prompt section the bridge adds, read live), and bots read it when a task is about the owner. The skill no longer changes when the facts do, and the once-a-minute re-render is gone.
- The ledger now reads the app's record of what it wrote, so the app's own writes are labelled "installed by the app", never counted; so is an update that only changed the install folder. Rows already miscounted are relabelled on the next ledger run, so testers' false warnings clear by themselves: the app's records, an install-folder-only change, and the old Second Brain renders (recognisable by the old template's facts heading; a hand edit to that file never survived long enough to be recorded).
- A skill the app writes says so at the top. If the owner or the chief edits one, it's theirs: the app no longer overwrites it, as with every other skill it installs.
- The churn warning now says who made the edits ("all by the background review after conversations"), since the fix differs. The tester's other flagged skill was genuine: the background review had doubled it in a day with rules stated twice, which is what the warning is for.
- Checked against the real Hermes: a provisioned profile's prompt carries the facts from the file, and a second start with the new path rewrites nothing.

**Fixed, properly this time: the chief's `python` (exit 103).**

- The 0.1.22 fix didn't work in an installed app, as a tester's chief showed with every route traced. Hermes itself puts the payload venv's `Scripts` first on PATH in every Hermes process (the chief, each bot, scheduled jobs), ahead of what the app set, so bare `python` still started the broken launcher. And the app's copy of the launchers couldn't start the installed app's Python either: Windows refuses ("Access is denied", exit 101) inside an MSIX install. The earlier check had mapped the payload to another drive, which can't show that.
- Hermes now gets a small patch (0004): when the venv's launchers can't work (the folder its `pyvenv.cfg` names is gone), the interpreter's own folder goes first on PATH instead, with the bundled packages on PYTHONPATH as before. Every Hermes process does this itself, bots included. The app no longer puts the venv's `Scripts` on any PATH, and the launcher copy (`python-env` in the data folder) is gone and cleaned up.

**Fixed: the first start after an update could hang at "Backing up" on a large setup.**

- The backup before a new Hermes's first start reports its progress four times a second on its error channel, which the app never read. Once Windows' pipe buffer filled (about ten minutes of progress), the backup stopped dead on its next write, and the app waited for it forever without starting Chief. The owner's 2.7 GB setup hit it on 0.1.25; smaller setups finish long before. The app now reads that channel as it comes, and the start-up screen shows the backup's percentage, so a long one visibly moves.

**Fixed: "Chat error" under the chief when nothing was wrong.**

- Two quick failures (the PC locking, a request cut off) left an error that only a reply cleared, while the bridge held a healthy request open for up to 25 seconds; sending a message fixed it at once. A request the bridge has held for a few seconds now counts as connected, a failure waits before retrying (1 s, 2 s, 4 s, up to 10 s) so "two in a row" means two separate ones, and the header says "error" only after two. An empty conversation now waits for news too, instead of asking again every 150 ms.

**Phone: no more black, white or cut-out flashes.**

- A tester's phone view went black or white for a moment and "cut out". The likeliest cause: while the PC seemed unreachable, the app dimmed itself with a filter over the whole view (the starfield canvas, the glass composer and all), and switching that on and off is a known cause of blank frames on phone browsers. It also switched far too often: a failure count that only one kind of answer reset, failures counted while the phone was in the background, and no grace period on coming back. Now the phone dims with a plain overlay, any answer resets the count, background failures don't count, and returning to the app gets 15 seconds to catch up.
- A reloaded page is dark from its first frame (it used to be white until the stylesheet arrived), and a phone no longer shows the desktop layout for a moment before its own.
- The chat no longer goes blank when the conversation's session changes for a moment; what's on screen stays until the new history arrives.
- A screen that breaks shows a dark "Something went wrong on this screen" with Try again, instead of a blank page; after an update, a page still holding the old build reloads itself once.

**The chief's eyes while it thinks or works: focused, not bouncing.**

- They used to bounce: on blob faces, the face library's "thinking" pose raised one eye and lowered the other and rocked between them; on the other faces, the eyes drifted on a slow wave and blinked every 1.45 seconds. Eyes that drift read as dazed; real attention is holds and quick jumps.
- Now both eyes stay level and a little narrowed in focus, and they move the way eyes do: holding, then jumping. Working, they read along a line in short jumps, sweep back, and now and then glance up as if weighing what they read; thinking, they look up to one side, hold, shift a little, sometimes switch sides. The head leans slightly toward where the eyes look instead of rocking, and blinking keeps its normal rhythm. The chief's own face aims its eyes this way through the same gaze driver that follows your cursor (the cursor and a working bot still come first).

**Report a problem from the reply itself.**

- Each of the chief's replies now has a small flag beside Copy and Read aloud (only where a report address is built into the release). It opens a short sheet: the chief writes a two-to-four sentence summary for the developer from the reply, the message before it and the recent errors in its own logs (keys, tokens and passwords blanked out); the tester can add a note; "Write the e-mail" opens their e-mail app with all of it, plus the diagnostics file on the desktop. Nothing is sent by the app. If the model can't be reached, the report goes with the facts alone.
- The bridge's `report/draft` (contract `chief.report.v1`, `report.py`) gathers the errors and asks the chief's own model for the summary.

**The status sheet says how fast the link to the PC is.**

- A tester's phone was "very up and down" while the PC app was fine. The PC app talks to the chief on the same machine; the phone goes through Tailscale, and when Tailscale can't connect directly it relays, which can take seconds per request. The status sheet now shows "Link to the PC: 850 ms, slow" (the median round trip of the app's own health checks, timed only while the app is on screen), and when it's slow, what to check in the Tailscale app. On the PC itself it reads "Link (on this PC)".

**The phone comes back instantly after Android closes it.**

- A tester's Android phone redrew the whole app from scratch every time she returned to it, and it took up to 30 seconds. Her link was fine (direct over her home Wi-Fi, 12 ms): Android discards a page in the background, so every return was a cold start. It downloaded the app's code again (1.6 MB in 19 requests), then waited for the team, the chat and Today. Meanwhile the PC's dashboard logged "failed to pipe response" 18 times an hour: its time limit covered whole answers, so a big answer to a phone was cut off half-way and asked for again.
- Now the phone keeps the chat's last 40 messages, the team and Today, and shows them the moment the app opens; the PC's answers then replace them quietly. The app's code stays on the phone (the service worker keeps the build's content-named files), so a cold start doesn't download it again. The dashboard's time limit is for an answer to start; once it's flowing it isn't cut off.
- The status sheet shows how long this start took, part by part ("This start: 2.1 s (app 1.0 s · team 1.9 s · chat 1.6 s · Today 2.1 s)"), so a slow start says which part.
- Kept on the device in the browser's local storage, like the app's other preferences: the phone's copy of the recent chat is what the app shows anyway, and it's replaced on every start.

**The design system, finished where it was half-used (2026-10-06).** The "live chat" round, Phase 4.

- **A crash in one screen stays in that screen.** The chat, Today, the Vault and Fleet Health each sit in their own error boundary: a broken view shows "Something went wrong on this screen" with Try again (which remounts only that view) and Reload, and the rest of the app keeps working. Before, the one boundary was the app's own error page, so a Vault crash replaced the chat too. The error page and the boundaries share one view.
- **The desktop's Fleet / Today / Vault switch is a real tab list.** One tab in the Tab order, Left/Right and Home/End move between them (wrapping, focus following), and each tab names the panel it shows. They were tab-shaped buttons with no keyboard path.
- **One definition each.** Today's own Banner, the Settings pages' own Field and Select, and Fleet Health's own empty card are gone; Today, Tools, Voice and Fleet Health use the shared Banner, Field, Select and EmptyState (which gained an icon badge). The chat's rich empty state keeps its own name so nothing is called EmptyState twice.
- **Loading looks the same everywhere.** Usage, the routines list and a bot's card showed "Reading…" text; they show skeleton rows now, like every other place.
- **Fields and buttons, measured properly.** Counting raw `<button>` and `<input>` elements overstated the drift: most already use the design system's class strings (`press`, `btn()`, `field()`). Measured by that rule there were 12 fields and 18 buttons outside it. The ones that were drift are migrated (the task sheet's own field string, the backup panel's select, the memory editor's rows, Fleet Health's own pill buttons, the Show/Hide buttons beside key fields, the image viewer's arrows); the rest are fields drawn inside a framed search box or the composer, text links, a tab bar's items and the last-resort error page, which are listed as allowed. The design-rules test now enforces all of this, plus "no arbitrary radius": the two off-token radii became tokens (`pane` 22 px, `capsule` 24 px).
- Reply actions also show while the keyboard focus is anywhere in the row (they already showed on hover and on touch screens). Durations are defined once (the `--dur-*` names alias the theme's).
- Not changed: the approval sheet's own button styles (that sheet is the app's best screen and stays as it is), the v3 border-colour compatibility block (136 places rely on it; removing it is its own pass), and the raw `<button>` count as such, which is not a measure of anything.
- Tests: web (the tab list's keyboard behaviour and panel names; a surface crash and its recovery; the three new design rules over every component).

**A start that recovers (2026-10-06).** The "live chat" round, Phase 3: the desktop shell's start and retry seams, found by reading and fixed with a test each.

- **Retry keeps its ports.** After a start that failed at Chief, the dashboard server was still running on its port, and Retry took that as "taken" and moved the window (and the phone's Tailscale Serve entry) to the next port, where nothing listened, until the health check restarted the server about 90 s later. A port this run's own child holds now counts as ours (`decidePorts`).
- **Retry no longer kills its own gateway.** The pid file names the gateway Hermes started; after a failed start that gateway may well be the one this run's supervisor is running or restarting, and Retry treated it as an orphan of a crashed run and ended it. Only a gateway no supervisor of this run owns is an orphan now (`isOrphan`).
- **The start screen advances by itself.** When Chief failed to answer in time, the supervisor kept retrying in the background and often succeeded, but the screen stayed on "needs attention" until someone pressed Try again. A supervisor coming back while the screen shows a failure now runs the start again (`recoversBoot`).
- **Every failure offers Try again.** A throw from inside a step (no free port in the range, a window that wouldn't load, a problem claiming another launcher's gateway) left the spinner on with no buttons; it now lands on that step as an error, logged as `boot.unhandled`.
- **The window no longer freezes while Chief is stopped or diagnostics are zipped.** Asking a gateway to drain (up to 20 s), ending a process tree and Windows' own zip (up to 2 min) ran synchronously on the main thread. They run as child processes the app waits on.
- **The start screen says what it's doing.** The line under the title read "This takes a few seconds" through a multi-minute backup; it now says the backup can take minutes, and "Something needs attention below" on a failure.
- Not changed: the package installer still blocks the main thread for up to 30 s while it hands the package to Windows, in the moment before the app quits for the install.
- Tests: desktop (a throw lands on its step and the next run is clean; the recovery rule; ports kept on Retry and moved off a stranger's; whose gateway is in the pid file; the diagnostics zip, now asynchronous).

**Replies show as they're written (2026-10-06).** The "live chat" round, Phase 2.

- **What changed for the owner.** While the chief writes, its reply now appears in the chat as it comes, word by word, with a soft cursor at the end; the finished reply then takes its place. On the phone too. Before, a reply arrived whole once the turn ended, after a "thinking" line.
- **How.** Hermes can stream a reply to a chat platform as draft frames (the text so far, every 0.8 s or 24 characters). The app's chat platform now says yes when Hermes asks (`supports_draft_streaming`) and keeps each frame in memory; the transcript carries it (`draft`) and the long-poll wakes on every new frame; it stays until the turn ends, and the chat drops it once the stored reply it became has landed. Nothing is written to disk and nothing lands in the outbox for a frame. Provisioning turns Hermes's `streaming.enabled` on when the owner hasn't chosen; on an adopted install every other platform the owner may run is pinned to today's behaviour first (Hermes's switch is global).
- **Settings → General → Replies** has "Show replies as they're written" (every device; takes effect the next time Chief starts).
- **Fixed on the way: the long-poll ignored a conversation's first question, notice and draft.** The dashboard tells the bridge what it tracks by sending the key with a blank value until it has one (`clarify=`, `notice=`, `draft=`); the bridge's query parsing dropped blank values, so those keys read as "not tracked" and the first question or notice of a conversation only showed when something else woke the poll. Blank values are kept now.
- A screen reader hears "<chief> replied" once when a reply lands, never per frame.
- The fake model used by the tests and the smoke run now streams a word at a time (`STREAM_STEP_S`), so the contract can see a draft before the reply.
- Tests: web (the draft shows, re-renders alone, and is replaced by the stored reply; the long-poll asks to wake on the next frame; the Settings switch), Python (frames, the cursor and leading blank lines, clearing; a frame wakes the long-poll and the turn's end clears it; blank query values reach the long-poll; the adapter keeps a frame out of the outbox; the streaming setting), the chat-controls contract ("the reply streams as a draft while the turn runs", "the stored reply replaces the draft"). Checked live on the throwaway gateway: four frames, then the stored reply, with the box still writable.

**The message box never locks, and Hermes's own announcements read as cards (2026-10-06).** Plan: the "live chat" round (Phase 1).

- **Type the next thing while the last one goes.** The box used to grey out for the whole send (up to 20 s, two minutes with attachments), which also dropped the caret. Now the text leaves the box the moment Send is pressed, the caret stays, and a message typed while one is on its way follows it in order, each with its own id, so nothing is doubled. A refused message comes back into the box ahead of anything typed since. Attachments can be added during a send too.
- **No duplicate approval chip.** When Hermes asks for an approval it also posts "Hermes wants to run a command that needs your OK" with the command, which showed as a raw-markdown chip under the approval sheet. The bridge recognises those words (through its Hermes capability list) and keeps them out of the notices; the sheet is the approval.
- **A failed routine is a card, not a log line.** Hermes's failure notice ("Cron 'Second Brain: morning' failed: Connection error. See the full run with `hermes cron runs f78b…` …, pause it with …") now shows as the routine's name, "Failed · Connection error", "4 in a row" when it keeps failing, and Run again, Pause and Manage buttons on the existing routine routes; Hermes's full text is under Details. The failure can come bare or inside the "Cronjob Response" envelope; both are handled, and an unrecognised shape still shows as text.
- Tests: web (the box stays writable and focused during a send; a second message follows the first; a refused one returns ahead of new text; the failure card and its buttons), Python (the failure parser on Hermes's three shapes, bare and enveloped; the announcement filter; notices output); the chat-controls contract gains an approval step that checks the announcement stays out of the notices.

**Fleet Health: flags that mean something (2026-10-06).** Plan: `docs/PLAN-2026-10-06-fleet-health-rework.md`.

- **Why the "keeps being rewritten" flags never went away.** Hermes' background review is told to update a skill after most conversations, so the old rule (5 edits in 48 h or 10 in 7 days) flagged every skill in regular use. One save counted once per file, version bumps and moves to `references/` counted, a new skill's first afternoon looked like churn, and "Ask" asked for a rewrite that kept the count up. Nothing could switch a flag off, and the phone heard about the same flag every week.
- **The rule now is rework, not volume.** An edit is a save (file changes under 10 minutes apart). A rework save rewrites at least 2 lines that an earlier save added within 14 days. Not counted: front matter, a line moved to another file of the skill in the same save, a skill's first 3 days, and the tidy-up asked for from Fleet Health. 3 rework saves in 7 days, the latest within 48 hours, raise a flag that quotes one of the rewritten rules. Its id is the first save of the run, so the phone hears once.
- On a copy of the live ledger: 5 standing flags became 1. At no point in the past week would more than 2 have shown.
- **Looks fine** hides a flag on every device until something new happens (a memory flag: a week). **Ask** sends a review-first request ("tell me first; tidy at most once; if it's fine, change nothing"), records it, and labels the chief's tidy-up in Show changes. Hidden flags stay under "Looked at" with **Show again**. `flag-acks.json` next to the report, `POST /api/fleet/flag`.
- Show changes marks the saves that rewrote earlier lines, and the skill explains its rework.
- **Adopted installs run the app's ledger.** The live install's cron job ran an older copy of the owner's original tool, so none of the ledger fixes since 0.1.12 had reached it. At start, the bridge now points that job at the app's ledger (same report folder and history) and records the old script; `ownLedger: true` in desktop.json switches back.

## 2026-10-07

**Hermes upgrades: seen coming days ahead (2026-10-07).** Plan: `docs/PLAN-2026-10-07-updates-looks-hermes-tracking.md` (Phase A, and the PR half of Phase D).

- **Where it stood.** The app ships Hermes v2026.9.24, still upstream's newest stable release. The daily upgrade poll worked, but had never had a newer release to act on, and it looked only at stable tags: a patch that upstream's next code wouldn't fit would have shown up as a blocked upgrade on release day. Upstream main is now 5,400 commits past the pin.
- **The nightly drift check** (`packaging/upstream/drift.py`, workflow `upstream-drift.yml`) applies the patch queue to upstream main and its newest release candidate, and checks every Hermes name the bridge uses by reading the source (seconds, no build). One issue, "Upstream drift", is kept up to date and closed when it's clear. Its first run found three things, all fixed here:
  - **Patch 0004 no longer fits either.** Upstream fixed half of the problem on main today (the venv's launchers are off PATH on Windows), and its release candidate sits between the old code and the fix. 0004 now has two `next` forms: on main it only adds the bundled interpreter's folder (so a child's bare `python` is the bundled one); on the release candidate it's the original fix rewritten for that code.
  - **Settings → Tools would have lost the speech model key.** Upstream renamed `_STT_MODEL_CONFIG_KEY` to the public `STT_MODEL_CONFIG_KEY`. The bridge asks for either now (`"new|old"` in the capability list), so it works before and after.
  - A false alarm taught the check that Hermes's registry modules make their names at import time.
- **Upgrade PRs explain themselves** (`upgrade_notes.py`): the release and compare links, the upstream commits that touch our patches or the modules the bridge imports, the release notes, and a feature radar that sorts the release's changes into "arrives automatically", "needs dashboard work" and "not relevant", with a two-line note for testers. Claude drafts the radar when the repository has an `ANTHROPIC_API_KEY` secret; without it the release's own points are listed.
- **The daily poll retries a blocked upgrade by itself** once the patches, the bridge, the contracts or the suite change (an attempt key in each PR and issue), closes the older blocked issues, never builds a tag that would drop pinned commits, promotes a patch's `next` form when the pin moves, uses the payload download cache, and retries the timing-sensitive chat-controls check once (a pass on retry is reported).
- Tests: Python (the patch queue's forms on real git checkouts, promotion, the pin's LF endings, the drift check's reading of definitions, guards, dynamic modules and renames, the attempt key, every listed form exists and none is unlisted; `hermes_api.get` with a rename).

**Updates that look calm, not crashed (2026-10-07).** Plan: `docs/PLAN-2026-10-07-updates-looks-hermes-tracking.md` §1 and §3.6.

- **What testers saw.** Chief closed, then for about 90 seconds the only thing on screen was a terminal window running PowerShell's raw install progress (Windows 11 opens consoles in Windows Terminal, which `-WindowStyle Hidden` can't hide). The relaunched app often came up behind other windows, and a failed install left no trace but a log line.
- **Now an update gets ready while Chief works.** After a check finds a release, it downloads, backs up (when it brings a different Hermes) and has Windows stage the package beside the installed one, all in the background with real progress in Settings. The floating card stays quiet until it's ready, then offers "Version X is ready · Restart to update" (still never mid-turn unless the owner says "Restart now"). Settings → Backup & updates can turn the background preparing off.
- **The restart is a small branded window.** `ChiefUpdater.exe` (new, `apps/desktop/updater-helper/`, C# on .NET Framework 4.8 + WPF, 213 KB, nothing to install) shows "Updating Chief" with Chief's own face and colour, a progress bar and Windows 11's acrylic, waits until the old version is fully closed, registers the staged package (seconds instead of the whole install), opens the new version in front, and closes once its window is up. Failure states say what happened in a sentence ("Chief couldn't update · Your version 0.1.30 is reopening", "Windows needs a restart to finish the update", "Chief is taking longer than usual to open"), and the next start shows a card with Try again.
- **If the helper can't run** (Smart App Control, an antivirus), the old installer runs instead, but now with no window at all (headless console), and the card says Chief reopens by itself in about a minute.
- **Early updates.** `npm run release -- --channel early` publishes a GitHub prerelease that only an app with Early updates on sees; `npm run release:promote -- X.Y.Z` makes the same signed release the latest for everyone and refreshes the tester kit.
- **The first update after this release still uses the old installer** (an installed app updates with the code it has); the calm flow shows from the next one.
- Also: the main-thread freeze before quitting is gone (the hand-off is asynchronous), and the release builds and self-tests the helper (`dist:msix` runs `build:updater`, which signs it with the package certificate and runs a simulated stage).
- `scripts/sandbox-update-test.mjs` runs a real update between two packages in Windows Sandbox; it needs Windows Sandbox turned on (Windows Features), which this PC doesn't have yet.
- Tests: desktop (prepare and restart, one at a time each; a staging failure only costs time; a check never knocks a prepared update back; the hand-off quits only after the helper's window shows, kills a helper that never shows before the fallback runs, and never quits when nothing started; the result file and its wording; the helper's copy; the WMI and fallback scripts parse as PowerShell; early updates read prereleases only when on), web (each card state, the background-quiet floating card, the switches, Chief's look for the window), and the helper's own simulated states, screenshotted.

**Bots you can dress, Chief included (2026-10-07).** Plan: `docs/PLAN-2026-10-07-updates-looks-hermes-tracking.md` §2.

- **Where it's kept.** Hermes already keeps a bot's look in its profile (`profile.yaml`, `ui_meta["hermes-bots"]`: Bot Mode's blob faces, shapes, colour, photo, pet), and the dashboard drew from it but couldn't change it. Looks now save there through Hermes's own revisioned writer, with our extras in `ui_meta["chief"]` and the nearest Hermes-native face mirrored, so Hermes's own apps show a matching face. Nothing in Hermes is patched.
- **Bubble, a new face style** (`lib/bubble.ts`): a soft, lit body in six silhouettes (bean, round, drop, pebble, cloud, tall), five eye styles, rosy cheeks, a floating contact shadow, squash and stretch, three thought dots while busy, lip-sync while speaking. Same face clock as every face (no React renders per frame), no WebGL.
- **Bot details → Change look**: a live preview that can play each mood, Bubble / Blob (Hermes's blob faces) / Shape / Photo, each style's options, the 10-colour family or any colour (a too-dark one is shown lighter), a photo upload, a generated portrait when an image generator is set up, and a companion pet from Hermes's 4,875-pet gallery (searchable, its picks first). A look changed elsewhere meanwhile (by the chief, say) is never overwritten: the editor says so and shows the latest. Reset goes back to the default face.
- **Chief can restyle**: a `set_bot_look` tool ("make yourself teal", "give Ada a bubble with happy eyes"); a hire can come with its own look. Each change is announced on the live channel and logged.
- A chosen colour drives everything the chief's colour drives: its face, its ring, the chat aurora and the Fleet's light rays.
- Also: the bridge's routes take `{id}` templates and raw bodies (`PUT` for photos); the dashboard proxy passes `PUT` and gives portraits, pets and the gallery the time they need.
- Tests: Python (35 in `test_looks.py`: the schema, every style's Hermes mirror, reset, merges that keep the title, compare-and-swap conflicts, photo checks, the tool), the looks contract against the real payload (24 checks, in the compatibility suite), web (the Bubble's geometry for every silhouette and eye, look routing and fallbacks, the editor's save, conflict, reset and photo rules, design rules). Checked live on the throwaway gateway: a look saved from the editor lands in `profile.yaml` with Hermes's revisions, and a pet from the gallery animates in the drawer.

**Hermes upgrades, the local half (2026-10-07).** Plan §3.5–3.8.

- `npm run hermes:upgrade` does the rebuild after an upgrade PR is merged: prepares the pinned source, builds the payload with a Python 3.14 it finds or makes, runs the compatibility suite, and points `release.local.json` at the new payload (the old one stays as the fallback). It refuses an uncommitted tree and says when there's nothing to do.
- **New in Hermes**: `npm run release -- --hermes-highlights "One thing; another"` puts two or three short lines in the signed release; after the update, the What's new card and the History sheet show them under "New in Hermes <version>".
- `docs/UPSTREAM-PATCHES.md` has the pull requests to send upstream for patches 0001, 0002 and 0004 (they fix plain Windows bugs); each one merged upstream is a patch, and a release-day risk, gone.


**Testers far behind can update again, to the newest version or any other (2026-10-07).**

- **What testers hit.** Two things stopped apps several versions behind:
  - Keys given out while the releases repository was private (before 0.1.21) were still sent with every check, and
    GitHub refuses an expired or revoked token (401) even for a public repository: "the update key was refused".
    Settings had no way to remove a key.
  - Without a key GitHub allows 60 API calls an hour per network, and the history sync fetched two files per release
    it hadn't kept through the API: an app 15 versions behind spent most of the hour in one check, and the next check
    or a second tester on the same network got "GitHub's limit … was reached".
- **Fixed (0.1.32 on).** A refused key is retried without it, and Settings says the key isn't needed, with **Remove
  key**. Files come by their plain download links, which don't count against the limit: a check is one API call.
- **Install any version.** Settings → Backup & updates → History → **Install this version** on any published release,
  newer or older: checked against its signed description, prepared in the background like an update, then "Restart
  into X". Going straight to the newest is still the default (the app always asks for the latest release, never the
  next one).
- **Apps already out there** update with their own code, so the fix reaches them through one of these
  (`docs/DISTRIBUTION.md`, "a tester stuck on an old version"): a fresh read-only key pasted in Settings (works from
  0.1.10 on), or the newest package from the tester kit installed over the top.
- Tests: desktop (an expired key retried without and never sent again; a private repository still reports it; a valid
  key kept; one API call per check and for a 20-release history; going back to an older version, kept against the
  daily check, refused for the running or an unknown version), web (Remove key and its note, the older-version card,
  the history's install, nothing on older apps).


**One file to get a stuck tester onto the newest version (2026-10-07).**

- A tester on 0.1.27 saw nothing happen on Check now, even with a fresh key. An app updates with its own code, so
  rather than chase each old version's way of failing, **"Update Chief.cmd"** updates from outside the app: one small
  file (11 KB) the tester double-clicks. It finds the newest release (github.com's own redirect, so no API limit),
  downloads it with progress, checks its checksum and the publisher's signature (the certificate fingerprint is built
  into the file), trusts the certificate if needed (one administrator prompt, only then), asks Chief to close cleanly
  (`--quit`, so the Hermes engine stops properly; Windows closes what's left after 30 s), installs it on the drive
  Chief is on, checks the version and opens Chief. Data is untouched by an update. Everything goes to "Chief update
  log.txt" on the Desktop.
- `node scripts/update-file.mjs` makes it from `packaging/tester/update-chief.template.cmd` (the repository and
  fingerprint come from release.local.json, so neither is in the repository); every release that reaches everyone
  attaches it as `Update-Chief.cmd`. Because it always fetches the newest release, any copy keeps working.
- Checked: a dry run through cmd (`CHIEF_UPDATE_DRYRUN=1`, with `CHIEF_UPDATE_FORCE=1` to get past "already up to
  date") found 0.1.32, downloaded all 782 MB in under a minute, and passed the checksum, signature and trust checks.
  The install step is the tester kit's, already proven; it wasn't run here, where it would replace the owner's install.


**Calmer thinking, smoother faces (2026-10-07).**

- **Chief thinking was too much.** Around Chief's face, thinking showed a fast spinning ring, a brighter glow and eight
  dots on two orbits at once, on top of the face's own thought dots. Now the glow simply breathes (a little quicker
  while working) and the face says the rest; the ring is kept for the voice (speaking, listening) and the amber
  "needs you". Everywhere Chief appears: the Fleet orbit, the phone's top left, the chat header, voice mode.
- **The Bubble looked twitchy while thinking.** Busy eyes jump between points on purpose, but the whole head leaned
  and tilted up to 5 degrees with each 60 ms jump, so a soft body snapped sideways; on phones, faces also ran at 30 fps.
  Now the eyes still jump and the head follows them smoothly a quarter second later; a mood change glides over a third
  of a second instead of popping (it also no longer redraws the face at the clock's start for a frame); the thought
  dots fade on a smooth wave; and phones run faces at 60 fps while one is busy. Measured in the page while thinking:
  60 fps, at most 0.1 degrees of tilt per frame (about a tenth of before).
- Tests: per-frame motion of the head, roll, lean and dots for thinking and working; mood blends start and end exactly
  and move a little each frame; the presence CSS keeps ring and orbit off while thinking and the ring for the voice.


**Connections: email, calendars and work tools in one click (2026-10-07).**

- **The problem.** Bots asked testers to make developer accounts: the only path to Google was Hermes's Google Workspace
  skill, which needs a Google Cloud project, a consent screen, a downloaded client file and a code copied out of a
  broken `localhost:1` page (and its SKILL.md tells the bot flags its `setup.py` doesn't have). The app had no
  connections screen at all.
- **Settings → Connections** (`connections.py`, contract `chief.connections.v1`): one row per service, whatever carries
  it, all through Hermes's own mechanisms:
  - **Quick** (Nous Connectors): one Nous sign-in in the app (Hermes's own device-code flow), then each service's
    ordinary sign-in page. Gmail, Calendar, Drive, Outlook and more; no warning screen, no developer account. Nous
    and Composio keep the sign-in, which the page says plainly. The same sign-in also gives Hermes Nous as a model provider (picking it in Models & keys
    is a later step).
  - **On this PC** (Google only, `google_local.py`): the Chief Google app's sign-in (loopback + PKCE) writes the token
    Hermes's Google Workspace skill reads, so the skill works without its setup. Mail stays between this PC and
    Google. Needs the app's client file (release.local.json `googleClient`, never in the repository).
  - **Direct** (work tools): Hermes's catalog of 60 approved services (Notion, Linear, Asana, Todoist, Atlassian,
    Dropbox…), each with its own sign-in and nothing to register. Money-moving tools (Stripe, PayPal, Plaid,
    Robinhood, Square) and anything that installs software aren't offered.
- **A Connect card in chat.** A bot that needs a service asks with the `connections` tool (or Hermes's own connector
  links, rendered the same way, so a raw sign-in link never lands in chat). One click opens the sign-in; the card turns
  to "connected" and **Continue** tells the bot to go ahead. A prompt section tells the chief what's connected and never
  to send anyone to Google Cloud or ask for API keys.
- **Read freely, ask before sending** (`mail_guard.py`, a `pre_tool_call` hook): searching and reading never ask.
  Sending, replying, forwarding, deleting and moving mail, inviting people and sharing files go to Hermes's own
  approval gate, through Quick connectors and through the skill's `google_api.py` alike. The approval sheet shows who
  it goes to, the subject and the first lines; "Always allow" is per kind ("send email without asking"). Email is
  untrusted input: this gate is what stops a message from talking a bot into forwarding the inbox.
- **Chief only for now.** Worker bots run in their own Hermes processes without the bridge plugin, so the mail guard
  wouldn't be there to ask; sharing connections with them waits until it is (the plan's §2.5).
- Checked on the throwaway home against the real Hermes: the catalog lists 60 services with no Hermes name missing; a
  Notion connect returned Notion's own authorization page (dynamic registration, loopback redirect) and cancelled
  cleanly; a Nous sign-in returned a device code; a scripted "send email" stopped on the approval sheet with the
  recipient, subject and message, and ran once allowed; a scripted request drew the Connect card in the chat (desktop
  and phone widths).
- Tests: the mail guard's rule for every mail action and both paths; Google on this PC end to end against a fake
  Google (state check, PKCE, the skill's token loads with google-auth and refreshes, unticked permissions, cancel,
  revoke); cards from tool rows; the page's rows per backend and that no token ever reaches it; the bots' tool and
  prompt; the file API refuses every connection secret. Dashboard: the page, both connect flows, the chooser, the Nous
  code, disconnect, the chat card's Continue and Not now, and the approval sheet's reading of the guard's reason.

- **First use on the owner's PC.** Gmail, Calendar and Drive showed as connected on this PC at once: the owner had set
  up Hermes's Google skill by hand before, and the page reads the same token. Outlook through Quick failed with "Nous
  didn't answer": Hermes's account runner swallows the connector gateway's error. The bridge now drives the same
  runner itself, logs the gateway's error type and code, and says why ("Nous doesn't offer that service for this
  account yet", "sign in again", "busy"); and a row offers Quick only for services the gateway lists for the account.
- **A service the account can't reach is left out.** Outlook then showed with nothing to press (Nous doesn't serve it
  for this account, and it has no private path). A row now shows only when it's connected, can be connected, or would
  be with a Nous sign-in; a bot asking for one that isn't gets "can't be connected from this app yet", and so does its
  card.
- **Released to everyone as 0.1.36**, folding in the early 0.1.34 and 0.1.35.
- **A message sent while Chief was still starting could be refused** (found by the release's smoke test, which failed
  twice today the same way). The bridge answers before Hermes attaches the chat, and on a busy PC the attach took 17 s,
  past the 15 s a send waited, so the message came back "not attached" and the chat showed an error. A send now waits
  through the start-up minute (at most 45 s), and if the chat still isn't there it answers 503, so the dashboard queues
  the message and sends it on its own. The smoke test also prints every log when it fails.

**Fleet Health: a shared skill is judged on the desks that use it (2026-10-10).**

- Several shared skills were flagged "got worse after 1 edit" with identical numbers (quality 89% → 65%, median 19m → 6.5m). A shared skill was judged on every desk's cards, so any skill edited in the same fortnight inherited the whole team's movement. Now it's judged on the cards of the desks that have used it, from Hermes' own usage records (`profiles/<desk>/skills/.usage.json`), and the flag says whose cards. With no such desk, there's no verdict. On the live ledger, 4 look-alike flags (plus 2 hidden) became 1 with evidence: game-capture-ops on chief's and clip-finder's cards.
- Answering an "Ask" made the chief edit its own flag-handling skill, which was then flagged for rework. Edits to any skill within 6 hours of an Ask are now part of the answer, never rework, and Show changes labels them "Made while answering a Fleet Health request".
- The chief had patched both the live copy of the ledger (`scripts/learning_ledger.py`, replaced at every start) and the repo, rolling the shared flags into one note. Refresh ran the bundled copy and the 30-minute job ran the patched one, so the report flipped between styles. The patch is replaced by this fix; the ledger's header now says edits to the live copy are lost.

**Today shows everything due today; the DeepSeek chip explains itself (2026-10-12).** Plan: `docs/PLAN-2026-10-12-today-and-peak.md`.

- **Tasks in the brief but not in Today.** "Do first" was the top 12 of a ranking that puts overdue above due today, and 16 overdue cards (up to 72 days old) filled it: two cards for an upcoming event, due that day, ranked 17th and 18th. Today is now in sections built from the boards: **Today** (due today and in progress, never cut off), **Overdue** (1–14 days, most recent first, 5 then "Show all"), **Coming up** (next 3 days, undated top priority in This Week or Next Week) and **Stale** (over 14 days, folded, with "Ask the chief to sort these", which asks for suggestions and changes nothing without an OK). Client-side and read-only; the Ops API is unchanged.
- **DeepSeek peak.** The schedule matched DeepSeek's page (01:00–04:00 and 06:00–10:00 UTC weekdays, Chinese holidays off). In Eastern time that's 9 PM–midnight and 2–6 AM, and Golden Week (Oct 1–7) kept it off-peak until Wednesday 9 PM, which is what looked broken. The header chip is now a button ("Peak · 2× until midnight", or "Peak 2×" when the name area is narrow), opening the week's peak hours in local time; the status sheet says why it's off-peak. It refreshes exactly at the flip and when the app comes back.
- **Phone header overlap.** The chip, and a long status label in the Today and Vault headers, couldn't shrink and drew over the name or title. Both now truncate first.
- The Chinese holiday list covers 2026 only: add 2027's (published around November) to `lib/deepseek-schedule.ts`.

**The releases repository is described as public everywhere (2026-10-12).** It has been public since 0.1.21, but
`CLAUDE.md` and a few code comments (`updater.ts`, `secrets.ts`, `release-tool.mjs`) still called it private with a
per-person key. They now say it's read without a key; the optional update key stays, for a private repository and for
GitHub's higher rate limit. No change to the app's behaviour.


**Security hardening, part 1 (2026-10-13).** From a full security review of the app (the plan stays private until its
fixes reach testers).

- **Phone access is pinned.** The dashboard accepts a request that came through Tailscale Serve only while phone access
  is on, only for this PC's own Tailscale name, and only for the allowed account; "whole tailnet" is now an explicit
  choice, never the default of an empty list. Turning phone access off closes it at once. (Phone pairing follows.)
- **Approvals are answered only on the approval sheet.** Notices can no longer offer approve-type buttons.
- **The bridge token is never a file.** An older install's plain-text copy is removed and the token replaced at the
  next start; the bridge no longer reads one.
- **The approval sheet shows exactly what runs.** A mail action shows its email and then the exact call; hidden
  characters and long padding in any command are made visible. The mail check reads the Google skill's own options,
  asks as "Act on your mail" (allowable one time at a time) when it can't be sure, shows Bcc, From and attachments, and
  for Quick connections only reads run without asking. Reading the Google sign-in file with the file tools is refused.
  It says plainly what it can't stop: a bot that can run arbitrary code can reach a mailbox whose token it can read.
- **Media previews** use the running chief's own cache folder and open only local files.

**Security hardening, part 2 (2026-10-13).**

- **Phones pair once.** Phone access now needs, besides the Tailscale address and account, a device cookie the phone
  gets by entering a one-time code from the PC (Settings → Phone → Pair a phone: a QR code, or eight characters typed
  on the phone, which also works inside an iPhone home-screen app). Codes last ten minutes and work once; wrong guesses
  lock pairing for a while; the PC keeps only a hash of each phone's token, and Remove signs a phone out at once.
  Existing phones are asked to pair after the update.
- **The owner approves fleet changes on the approval sheet.** Creating, retiring or restoring a bot, or pinning a costly
  model, asks with the bot's name, role and SOUL; the model-set consent flags are gone, and without the approval hook
  those tools refuse. Archive records can't point outside their folder; a bot's working folder must be a local path.
- **A bot's scheduled job that sends outside the app or runs a script asks first**, and Team & Routines says where each
  job really sends, which a bot made, and any script it runs.
- **`CRITICAL_FACTS.md` can't become a foothold.** It is scanned like Hermes's memory before every conversation, framed
  as facts rather than instructions, never read from a network share, and (with `_CLAUDE.md`) on Hermes's
  protected-instruction list, so a bot's change asks the owner and fails closed in scheduled runs. The Second Brain
  folder comes from the protected profile setting; only known rules file names reach the skills.
- **Bridge:** phone alerts only to the browsers' push services; problem reports hide more secret shapes and the Windows
  user name; the bridge log is redacted; Hermes's browser snapshot, vault and checkpoints are never served; the
  ledger's revert writes only skill files.
- **CI:** the upstream workflow runs upstream code with no write access or secrets and treats its text as data;
  workflows get read-only permissions; `main` can't be force-pushed or deleted and needs passing checks (the owner may
  push); GitHub's secret scanning and push protection are on.
- **Connections** says plainly what the mail check can't stop.
- **Deliberately not done:** limiting the Second Brain routines' tools (their skills need the terminal and the drop
  routine fetches web links on purpose; the protections above cover the foothold), and making Fleet Health tamper-proof
  (a bot with the terminal can rewrite anything it could check; approvals on the trusted files are the boundary).

**Fix (0.1.41, 2026-10-13): the dashboard chat refused every message after 0.1.39.** Hermes imports the bridge plugin a
second time in the same gateway; that copy used to find the token in the old plain-text file, which 0.1.39 removed,
so it stopped before registering the Command Center platform, and Hermes then refused every dashboard message as
"Unauthorized user". The token now outlives a second copy in the gateway's memory (never a file or the environment),
and the platform registers even without it.
**Security hardening, part 3 (2026-10-13): updates, the desktop shell and the rest of the review.**

- **The app itself asks before the risky things.** Installing another version, going back, a restart that interrupts
  Chief, a new update source, turning on phone access, opening it to the whole tailnet and restoring a backup now
  show a Windows dialog from the app (a page can't do them by itself); the in-page "are you sure" steps they replace
  are gone. "Skip this version" skips only the version on offer.
- **Updates:** a release can name a signed floor (`--floor X.Y.Z`): no app installs or goes back to anything older. A
  retired release key can be bounded by version (`through`). The update helper checks the package's SHA-256 again
  while holding it open, right before Windows installs it, and only going back allows a lower version; the helper copy
  is refreshed whenever its bytes differ. The safety backup taken before an update (it keeps secrets unencrypted) is
  readable only by the owner.
- **Local connections:** the app sends its token only to a bridge that first proves it knows it (a program that grabs
  the port during a restart gets nothing). "Open in browser" links work once, for 15 seconds, and the browser's cookie
  is a signed id, never the session secret.
- **Desktop:** Windows tools run from System32 by full path, Python with `-P`; every window gets the navigation rules;
  a debugging port is refused; phone access needs a Tailscale login and its Serve entry is removed while the app is
  closed (put back at the next start); orphan cleanup ends only a process that is still Chief's gateway; crash dumps
  join diagnostics only when the owner says so; logs redact more key shapes, JSON secrets, private keys and the
  Windows user name.
- **Dashboard:** sign-in links open only over https; an attachment that is a web address is a labelled link, never
  loaded into the page; the vault checks hidden folders on the real path (short names, links); choosing the Second
  Brain folder works only on the PC; API calls from another site are refused; COOP and CORP headers.
- **Builds:** releases start with `npm ci`; payload provenance takes the upstream commit from the source, refuses a
  dirty or unknown build (the shipped payload is accepted by hand in `packaging/payload/accepted-trees.json`); Python
  installs in CI are hash-pinned; vendoring the Second Brain toolkit needs its reviewed commit; the privacy scan
  knows more secret shapes and key files and never prints what it found.
- **Tester tools:** the installer wants the whole 40-character fingerprint, and the administrator step gets the
  certificate's bytes and checks them again (no file to swap, no path to quote).
- **Dependencies:** patched sharp and source-map-js. Open Dependabot alerts left for the owner: KaTeX (not shipped:
  aliased out), and two build-time packages inside electron-builder with no fix yet.
- **Still to do, deliberately:** a nonce-based CSP to drop `'unsafe-inline'` (needs Next's nonce support across every
  page; tracked in the security plan).

**Fix (2026-10-13): phone access set up outside the app was refused after 0.1.39.** A Tailscale Serve entry for the
dashboard made by hand (before the app managed phone access) had no record in the app, so the dashboard had no
Tailscale name to accept phones for. The app now adopts such an entry at start.

**Dependencies (2026-10-13):** KaTeX forced to 0.18.9 (the fix for its prototype-pollution advisory; math renders as
before). Three advisories with no fix yet, all in build or development tools only (http-cache-semantics and
sprintf-js inside electron-builder, braces in the lint plugin), are passed over by CI's scan until 2026-11-12 with
the reason recorded in `apps/*/osv-scanner.toml`; the scan fails again on that date.

**Fix (0.1.43, 2026-10-13): a paired phone was asked to pair again after closing Chief.** The phone's device cookie
was SameSite=Strict, which a phone doesn't send when it opens Chief from the home screen, a notification or another
app. It is Lax now; and a paired phone that opens the pairing page goes straight in.

**Fix (2026-10-14): the upstream check missed three Hermes releases.** Upstream changed its tags from dates
(v2026.9.24, which was v0.21.5) to version numbers (v0.21.6, v0.21.7, v0.22.0). Comparing numbers called each of them
older than 2026.9.24, so the daily check passed over them; the stricter tag check from the security work then made it
fail outright. Both tag forms are accepted now, and "newer" is decided by history (the release contains the pinned
commit and adds to it), in the daily check and the nightly drift check.

**Hermes patch 0005 (2026-10-14): the free Edge voice works again** once a payload with it ships. Microsoft changed the
token its Edge speech service requires on 2026-10-13, and edge-tts 7.2.7 (what Hermes pins) gets 403 on every reply;
7.3.1 works. Reviewed before use: the new token and a progress helper, no new endpoints. Also: the persona page
explains Hermes 0.22's new memory-limit wording plainly.

**Fix (2026-10-14): settings could read back stale right after a change.** The bridge's YAML cache trusted a file's
timestamp alone, and Windows' clock moves in ~15 ms steps, so a file rewritten quickly (a new bot's title and model,
a rename) could be read as its old contents. The cache now also compares the size, and the bridge's own writes drop
the cached copy.

**Hermes 0.22.0 (2026-10-14).** The pin moves from 2026.9.24 (v0.21.5) to v0.22.0, 7,628 upstream commits. Patch 0004
is now only its remainder (upstream keeps a sealed payload's venv Scripts off PATH), patch 0005 moves edge-tts to 7.3.1
(the free Edge voice), and the bridge follows 0.22's changes: the question tool's list form, its chat-app "skip"
line kept off the card, and the new memory-limit wording. Found on the way: the daily upstream check had missed every
release since 2026-09-24 (the tag scheme changed), stage.py refused upgrade candidates, the compatibility report could
hide a failing check, and a YAML cache could read a quickly rewritten file stale; all fixed.

**Fix (2026-10-14): the payload no longer carries the build PC's hosts file.** Git for Windows copies the running PC's
hosts, networks, protocols and services files into its own folder on first run; the compatibility suite and the
release's smoke test ran it, so the package shipped the build PC's hosts (loopback names in the current releases; private
network names in the first 0.22 build, caught before release). stage.py now writes neutral copies at build time, and
the release refuses a payload whose hosts names anything but loopback.

**Hermes 0.22 features, part 1 (2026-10-18; plan: `docs/PLAN-2026-10-18-hermes-022-features.md`).**

- Fix: opening Settings → Connections created a Nous guest identity. Since 0.22 Hermes makes one for any hosted
  connector action; the page's status read was one. Reads now never make an identity (nothing to read without one);
  the first quick connect makes it, attributed to the page. Quick connections now work without signing in to Nous.
- Connections: a quick service lists each of its accounts. Name one (bots pick it by that name), add another under a
  name, sign one in again, or remove one while the others stay. The bots' `connections` tool names the accounts and
  tells them to pass `connector_alias`. "All apps" now includes Nous's app directory (services Hermes's own catalog
  doesn't list), searchable by category. Asana isn't offered directly any more: it needs a developer app first.
- Routines: a new routine can start paused, follow the bot's model or be pinned to the one it has now (a bot's pin is
  its own model, never the chief's), and have its failure alerts muted; the editor shows a run of failures. A bot
  that sends a routine's failure alerts outside the app now asks first, as for its results.

**Hermes 0.22 features, part 2 (2026-10-18).**

- Model picker (each bot's Look drawer, and Settings → Models for the chief): favourites first (star a model; the
  owner's list, kept by the bridge), each provider's plan ("17% left · resets today 15:00", amber under 10%, from
  Hermes's usage cache) and rate limits ("rate limited until …"), which models think and which have a fast mode, and
  a Thinking level for a model that reasons, kept per model in the bot's own config (Hermes reads it every turn).
- Helpers: each running task in Background work opens to the helper's live log (Hermes redacts it), takes a short
  note ("focus on prices"; it reads it after its current step) and can be stopped; what it found so far still
  comes back. Only a thread's own helpers.
- A message that hits a usage limit gets a card instead of Hermes's raw text: what happened, when the limit resets,
  "Retry at 15:00" (sends Hermes's /retry once; anything newer in the chat drops it), Retry now, Switch model, and
  the details. A provider that was down gets Retry now. Hermes's "Your request was not processed" line is a quiet
  "Not answered" marker.

**Hermes 0.22 features, part 3 (2026-10-18): the app's look.** Settings → General → Appearance: Dark, Light or
System, and an accent (Hermes's swatch names, or any colour). One choice for every window and the phone, kept by the
bridge; the chief can change it too ("make it violet", the `set_app_look` tool: Hermes's own `set_theme` works only
in Hermes's desktop app), and Settings says "Changed by Chief" with Undo and Reset. Open windows restyle at once, a
reload paints in the last look before the page loads, and the desktop window's background and title-bar buttons
follow. Light mode is new: every fill, line and hover is now a mode token, and each accent is adjusted per mode so
text and buttons in it stay readable (4.5:1). Checked live on the e2e home on Hermes 0.22, with the model picker
(real plan usage, favourites, thinking level written by Hermes's config writer), helpers (a note reached lane one,
lane two stopped, a foreign helper id refused) and routine options (paused, pinned, muted, then changed back).

**Hermes 0.22 features, part 4 (2026-10-18): models on this PC.** Settings → Models & keys → Models on this PC runs a
model on the PC's graphics card with Hermes's managed llama.cpp runtime: the machine (GPU and memory), each model
with its size and whether it fits, and "Set it up" for this machine's build of the recommended one (the engine, the
download, the server and Chief on it, in one job with progress, pause and resume). A downloaded model is used for
Chief or removed; the server can be stopped to free graphics memory. The folder is chosen first (the suggestion is the
roomiest drive that isn't the system drive; on the owner's PC `E:\Chief models`): Hermes patch 0006 adds that setting
(with download partials beside the models) and keeps the catalog the release shipped instead of upstream's newest,
unsigned list. The bridge starts the local server with the gateway when local models are on.

**Fix (2026-10-21): the chat header's buttons no longer slide under the window's minimize, maximize and close.** Two
causes. The room kept for those buttons came only from Chromium's `env(titlebar-area-*)`, which in the desktop app
could be stale or missing after a resize, maximize or snap (so it was sometimes 0). It is now measured from the
window-controls overlay on every geometry change and resize, and never less than the three caption buttons. And in a
narrower chat column the row didn't fit: it now folds a step at a time until it does (voice, status and settings
into "More", then the face, then the thread chip's name) and unfolds as the window widens. Checked in the real
desktop window at eight sizes from 380 px wide to maximized: nothing reaches the window buttons.

**Polish pass (2026-10-26).** A review of the whole app, then fixes in every area (plan:
`docs/PLAN-2026-10-26-polish.md`).

- Nothing lost, nothing stuck. A draft and "send after this" are kept per thread and survive a reload; a message that
  can't be sent goes back into the box instead of vanishing. Stop shows "Stopping…" until it lands. Renaming a thread
  closes only when it worked. The bridge releases a failed send so the retry goes through, and an upload that fails
  halfway leaves nothing behind. In the desktop app, quitting has one path (with "Wait for Chief", "Quit now" and
  "Keep running"), a restart from the tray is hidden when another launcher runs Chief, and the boot page no longer
  dead-ends (backup progress on Go back, Save diagnostics).
- Plain words. Every error is a sentence ("Can't reach Nova right now", "The key wasn't saved. Try again."), never a
  code or a stack trace, on the dashboard and from the bridge. Jargon is gone from Settings ("profile", "bridge",
  environment-variable names, "Web Push", "engine b9000 (cuda)"); "e-mail" is "email"; the assistant's own name is
  used everywhere, including the desktop app's tray, notifications and boot screen.
- Light mode outside the dashboard: the boot page, the update window, the error page and the pairing page follow it;
  shadows, the orbit and glow colours were tuned for light.
- Settings: one way to ask before something can't be undone (a key, a paired phone, phone access, the Nous sign-in, a
  downloaded model, a routine). Models on this PC follows a download by its own route, shows each error beside the
  action that failed, can update the engine, and says "Starting…/Stopping…". Pairing a phone says when it's paired.
  Restoring shows each step and its progress, and first run picks up the restored model. Report a problem says when
  the diagnostics file couldn't be made. The voice key box saves and uses the engine in one step.
- The shell: Team & Routines opens from anywhere (a routine card's Manage, the palette); shortcuts leave AltGr letters,
  paste-as-plain-text and open dialogs alone; toasts show over drawers; the Look drawer's tabs work with the arrow
  keys; dialogs without a title are named by their heading; phone touch targets are 44 px.
- Tests: web 572 passed (4 skipped), desktop 166 passed, Python 573 + 22 (upstream tooling) passed, privacy scan clean.

**Hermes v0.22.5 (2026-10-28).** The bundled Hermes moves from v0.22.0 to v0.22.5 (plan:
`docs/PLAN-2026-10-28-hermes-0225.md`). Upstream's v0.22.2, v0.22.4 and v0.22.5 had been blocked here; v0.22.5 is about
5,500 commits past the pin, including upstream's new gateway runtime.

- Patch queue: 0003 loses its cron hunk, 0005 goes (upstream pins edge-tts 7.3.1 itself), 0006 is re-anchored. New
  0007 keeps the bots' routines in the chief's gateway: 0.22.5 would start a second, detached gateway on the install's
  root profile for every one.
- Breaks fixed: minting a bot (Hermes moved the model seed), every Quick connect (a new required argument), Nous
  sign-in (it now replaces a signed-in account, so the app never offers that; an unused code says it expired), routine
  failures Hermes refuses before they run, and its own "couldn't confirm this run" pauses, in plain words.
- The chat around a restart: a reply a stop or update cut off is a marker ("Cut off when Chief stopped") with Send
  again, never a reply read aloud; a reply lost to a crash, which now pauses the conversation, is a card with Continue
  and Start fresh instead of a line asking for `/discard`. Hermes's acknowledgements of a message sent mid-turn, its
  "your message is saved" lines and its "Discarded 1 lost turn(s)" stay out of the chat and off the phone; a message
  added mid-turn shows as typed. A message sent into a paused chat, or one a limit stopped, no longer shows "thinking".
- Send again and Retry (both Hermes's `/retry`) no longer show the conversation twice: `/retry` writes every row again
  with new ids, and the chat now reloads it instead of adding the copies, without reading old replies aloud again.
- Hermes now runs the chief's commands with copies of its node, npm and Python made outside the app (about 280 MB,
  once per install and after updates that move them). They're made in the background when Chief starts, so the
  first command after this update doesn't wait two and a half minutes (nor its approval).
- Nous plans: each allowance's gauge (today, this week, Large models) in Settings → Models and every bot's picker,
  the plan's picks first, Free and Large tags, and the models a full allowance stops. When a limit stops a reply,
  Hermes's offer of the plan's model is a button (Hermes switches the chat and sends the message again); `/model`,
  `/reasoning` and `/fast` are pickers too.
- Helpers' model: Settings → Models and each bot's model section choose the model background helpers run on.
- A Nous sign-in says who signed in, which apps moved over from the free guest, which to connect again, and the
  chief's new model when Hermes moved it off the free one.
- History clean-up stays as it was (0.22.5 turned it off by default and would ask in the chat when the disk is low).
- Arrives with Hermes: long local-model turns survive sleep, Nemotron 3.5 Bolt in Models on this PC, draft models
  that speed up local generation (the first engine update downloads one per model, about 1 GB), stop withdrawing an
  open question at once, messages sent during a restart kept and answered after it.
- The Hermes compatibility workflow on GitHub had been red since 0.1.47 (the routines contract still looked for the
  bot's name in the message text); fixed.

**Dependencies (2026-10-28).** The advisories that failed CI's dependency scan on every push since 2026-10-21 are
fixed. In what ships: Next.js 16.4.1, DOMPurify 3.4.17 and Electron 44.9.1. In development and build tools only:
happy-dom 21 (the dashboard's tests run on it, unchanged), Vitest 5.0.5, Vite 8.3.5, undici, fast-uri and zod, and in
`requirements-dev.txt` Pillow 13.0.0 and certifi 2026.10.19, which the Hermes 0.22.5 payload already ships (0.1.47's
payload has Pillow 12.3.0, so the next release also fixes the app's own copy). Both are newer than that file's
two-week rule; its header says how to regenerate it until 2026-11-04. http-cache-semantics (no fix yet) is still
passed over until 2026-11-12.

**A deep review, and Hermes v0.23.1 (2026-11-10).** Plan: `docs/PLAN-2026-11-10-review-and-hermes-0231.md`. Five
read-only reviews (the dashboard, the desktop shell, the bridge, packaging and CI, and what Hermes v0.22.6 to v0.23.1
changed), each finding checked against the code, then fixed. Upstream's v0.22.6 to v0.23.1 had all been blocked by
patch 0002.

- Hermes v0.23.1: patches 0002 and 0003 re-anchored, the rest unchanged; the compatibility suite passed all 16 checks.
- What Hermes changed under the app: a message its safety filter refuses stays in the chat, greyed, and the refusal
  is a notice in the app's words (the chat's long-poll used to spin on it); the mail guard's "Exact call" box survives
  Hermes's new escaping; a streamed reply's linked images aren't sent again as messages; Bot Chat's `llm-wiki` is an
  optional skill now; Nous subscription models aren't tagged "Free"; a finished background task reads as finished;
  Chief's questions wait half an hour again (0.23.1 gave up after 90 s); Hermes's lines that name its commands are in
  the app's words.
- New: stop a routine that's running ("Stopped", not "Failed"); choose whether a routine the PC missed runs once
  later; take a chat switched to another model back to the usual one; a new personality reaches the open chat at its
  next message.
- Security: a vault SVG opened on its own can't run script, and PDF previews show again (Next.js put the page's
  headers over the file routes' own); a file path in a chat that names another computer (`\\host\share`) is never
  touched, so Windows can't send the owner's credentials to it; the image provider's links are fetched only over
  https from the public internet;
  the app's Python processes ignore the per-user site-packages; an edited copy of the bridge plugin in the profile is
  put back at start; the start screen's controls answer only the start screen; the installed app ignores developer
  overrides; downloads follow at most five https redirects; CI's untrusted build can't write the cache, and the
  upstream bots trust only their own PRs and issues.
- Steadier: Quit, Restart to update and phone-access changes wait for a running backup; going back to a version can't
  race a background update; a damaged settings file is recovered from its backup; leftovers of a forced quit are ended
  so the ports stay the same; the dashboard's supervisor knows its child (a restart could loop); the update window
  reopens Chief when it gives up; a streamed reply no longer wakes every panel each second.
- The dashboard: a message written offline goes to the thread it was written in; no flash of another thread at
  start, and your own message animates in once; uploads get time in proportion to their size; file names with
  accents download; screen readers hear one status line and who wrote each message; the thread switcher is a
  dialog; "Always allow" works with a click; status colours pass AA on every surface in both looks; the routines
  list shows a run as it starts and ends; Hermes's notices read as plain words, an approval that timed out included.
- Under the hood: the dashboard's server modules are marked `server-only`; Vitest resolves `@/` itself (Vite 8); the
  checks, the smoke test and the release ignore a live Chief's environment (a session started from Chief's terminal).
- Backups: an encrypted backup never exists unencrypted on disk, every backup is read back before it's kept,
  junctions are skipped, and restore is crash-safe: a rollback that can't finish says so and the next start finishes
  it, never starting Chief on a half-restored folder. A pre-update backup that can't be made private on a chosen
  FAT or exFAT drive is made in the app's own folder instead.
- Release tools: the SBOM lists Electron and Chromium with hashes, `verify` re-hashes the package, Ctrl+C during a
  release cleans up, Update Chief.cmd works from a folder with an apostrophe in its name. One minimatch advisory (dev
  and build tools only, no compatible fix yet) is passed over until 2026-12-10.

**Pick a provider, then any of its models (2026-12-01).** The model picker (Settings → Models & keys, and every bot's
card in Fleet) now starts with a Provider dropdown and lists that provider's models: favourites, Hermes's own picks
("Suggested"), then **All models**, everything else the provider offers. For OpenRouter that's its whole public catalog
of models that can use tools (410 today, newest first, with names like "Amazon Ergo" to search by), where Hermes lists
a hand-picked 65 and a model released since (Amazon's `amazon/ergo-1.0`) never showed. A **Refresh** button asks the
provider again; otherwise the list is kept an hour. The footer says how many models there are, when the list was
fetched and how many were left out for not using tools. Onboarding's model list takes the whole list too, Hermes's
picks first. Bridge: `providers.all_models` / `offers`, route `GET /fleet/models/all?provider=…[&refresh=1]`; pinning
a bot or its helpers accepts any model on the provider's whole list. Checked on the 0.23.1 payload (contract) and in
the browser on a throwaway home (chief pinned to `amazon/ergo-1.0`, Hermes accepted it).

**Dependency advisories cleared (2026-12-01).** Next.js 16.4.6 for its seven moderate advisories (0.1.50 shipped on
it), then the dev and build tools: `typescript-eslint` 8.74 (its parser now takes `minimatch` 11), fresh lock entries
for `cross-spawn` 7.1.2 (critical: command injection when spawning batch files on Windows) and `ws` 8.23.1 (high), and
in `apps/desktop` two `overrides` for what electron-builder 26 still pins: `tar` 8 (high; app-builder-lib and node-gyp
call only `extract` and `create`, which 8 keeps) and `minimatch` 9/10 to 11 (the range-keyed override leaves the old
3.x and 5.x copies alone, whose API differs). The minimatch exception in both `osv-scanner.toml` files is gone. `npm
audit` 0 in both apps; the OSV check (npm and PyPI pins, 1111 packages) 0.

## 2026-12-12

Command Center 0.1.53 keeps Hermes 0.23.1+chief. It improves navigation and readability, separates saved conversations and approvals, and preserves review handoffs across retries. Routine results now show pending delivery until the gateway confirms the outcome. Backup planning keeps data when its destination is a parent of the source. Public installs and protected migrated setups take separate startup paths.
