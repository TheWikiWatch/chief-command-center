# Plan: one look, a Home screen, a lighter app, and Hermes 1.0.8

Status: **in progress** (2026-12-21), on the branch `overhaul/home-and-hermes-108`. Nothing is pushed or released without
the owner's yes.

What the app is for: a non-technical owner opens one window (or their phone) and sees what needs them, what is being
done for them, and can talk to their chief about any of it. Every choice below serves that.

## Decisions (owner, 2026-12-21)

- One accent colours everything; the default is teal on navy. Red means "wrong" or "late", nothing else.
- Today becomes **Home**: what needs you, what's being worked on, then your tasks. Fleet and Vault stay.
- Work lands on a branch in tested stages; the owner is asked before any push or release.
- The managed transfer controller is tagged, then removed.

## What the review found

| | Finding | Evidence |
|---|---|---|
| R1 | Each package since 0.1.57 carries `uv-cache.hpkg`: 601 MB of 0.1.62's 1,358 MB download, 1.8 GB installed. The filter only names the folder form. | `electron-builder.config.cjs`, the 0.1.62 package |
| R2 | Two colour systems: `workspace.css` hard-codes teal over the accent tokens, so the accent picker changes only half the app. | `app/workspace.css`, Settings → Appearance |
| R3 | Code in chat is unreadable when Windows is light and the app dark: its colours follow the system, not the app's mode. | Streamdown's `dark:` classes, no variant for `data-theme` |
| R4 | Today shows tasks only; approvals, questions, failed routines and running work are elsewhere. | `components/today-pane.tsx` |
| R5 | The Fleet shader draws up to 4x the needed pixels, and idle animation runs at the monitor's full refresh rate. | `orbit-space.tsx`, `lib/face-clock.ts` |
| R6 | Each change refetches three things, one usually redundant; Today makes six requests a refresh. | `command-shell.tsx`, `today-pane.tsx` |
| R7 | The window waits for the gateway (15-18 s) though the dashboard is ready in about 8 s. | `apps/desktop/src/boot.ts`, the app log |
| R8 | Hermes is pinned at 1.0.3; 1.0.8 is out. Two patches need refreshing (0007, 0008). The drift report's 18 missing names are false alarms: it doesn't follow Hermes's import redirects. | `packaging/upstream/drift.py` |
| R9 | Hermes 1.0.8 raises the goal limit from 20 to 250 turns and turns on automatic plugin updates. Neither is wanted here. | `hermes_cli/config_defaults.py` |
| R10 | 0.1.63 was never released: two backup tests failed in its build. They pass alone on the same PC; the cause is open. The Hermes compatibility workflow is red on main. | the 0.1.63 build log, CI |

## Stages

1. **Release health.** Leave out `uv-cache.hpkg`; refuse a release whose package grows more than 10%; make the backup
   test print its job's error; find why the compatibility workflow is red.
2. **One look.** One set of tokens, the teal ones derived from the accent; `workspace.css` keeps layout only; code
   colours follow the app's mode; status colours never used as the accent.
3. **Home.** "Needs you" (approval, question, failed or blocked work), "In progress", then the task list as it is today.
   Each row opens the thing itself. Same on the phone.
4. **Speed.** Shader pixel cap, animation frame budget, fewer refetches, one request for Home's tasks, no whole-app
   render while dragging the divider. Then the start: open the window when the dashboard is ready.
5. **Hermes 1.0.8.** `drift.py` follows redirects and reports every failing patch; 0007 and 0008 refreshed; goal limit
   and plugin updates pinned; new payload; the compatibility suite must pass. Early channel first.
6. **Hermes features the app lacks**, most useful first: a backup model when the main one fails; take back the last
   message; deny with a reason; how full the conversation is, with a tidy-up; helpers that resume after a restart (opt-in).
7. **Clean-up.** Tag and remove `scripts/transfer`; run the independent checks side by side.

## Not doing

Hermes's own desktop, web app, cloud machines, group chats and plugin market (they duplicate the app or bring unreviewed
code); live voice calls for now (large, and adds provider cost); a dashboard rewrite (it is already well tuned).
