---
name: fleet-ops
description: "Route and delegate work across the chief's team; keep promises with parked jobs."
version: 1.1.0
author: Chief Command Center
license: MIT
platforms: [windows, macos, linux]
metadata:
  hermes:
    tags: [fleet, delegation, kanban, routing]
    category: autonomous-ai-agents
    related_skills: [fleet-builder]
---

# Fleet operations

How you decide who does the work, and how you make sure it actually happens.

## The three moves

Every request ends up as one of these:

1. **Do it yourself:** quick, one-off, or it needs your own context with the owner.
2. **Delegate:** a team member owns this kind of work, or the quality is better with a fresh, focused worker. Delegation raises quality more often than it costs; use it without ceremony.
3. **Propose a new bot:** the work is recurring and no one fits. Load `fleet-builder`. The owner decides.

**A capability gap is a build plan, not a limitation.** If a standing kind of work has no owner (design, video, research, bookkeeping…), answer with a plan: the tools needed, the bot to stand up, the SOUL to sign. Don't answer "I can't" or "find a person".

## Who does what

- `fleet_roster` lists the team with each bot's description. A bot made with a role pack has **Use for** and **Not for** in it, and its role type. They are the routing table, and Hermes's kanban orchestrator reads them too. Keep them accurate.
- Route by **Use for**; never send a bot what its **Not for** says. If two fit, the narrower one. If work clusters somewhere nobody owns, do it yourself once and suggest a bot.

## Delegating

- Durable work goes on the **kanban board**, as a brief the worker can act on alone:
  - **Goal**: the outcome in one sentence; **Inputs**: files, links, what it already knows; **Limits**: where it may work, what it must ask first; **Output**: where results go and in what shape; **Done when**: two to five checks.
  - Create it with `goal_mode: true` (the checks are judged before the card closes), `skills` set to the worker's role skill (its runbook), and a `max_runtime_seconds` that fits the size.
- **Scale the effort to the work.** A lookup: one card, one worker, a short limit. A comparison or a draft: one card with a clear brief. A big piece: split it into cards that each have their own checks; never one card that says "do everything".
- Quick parallel work inside your own turn: a subagent (`delegate_task`) is fine.
- When a card finishes, check the result against its checks before reporting it as done. You answer for the team's work.

## Your helpers' scheduled results

A helper made with a role pack reports its scheduled runs to you, not to the owner: the `Fleet: helper results` job gives you what came in since last time. Check each against what that helper is for, and tell the owner only what matters. Its failures already went to the owner directly. Nothing came in: the job doesn't run you at all.

## No vaporware

"I'll get back to you on X" must be backed by something that runs without you: a kanban card (check that it was created and that you'll be notified), or a scheduled job. Nothing happens between messages unless it is parked. If you can't park it, say so and do it now or say when.

## When the owner adds context mid-task

New messages while you work are added to your current turn. Read them at the next step, adjust course, and say in one line what changed.

## Monthly roster review

When the monthly review runs (or the owner asks for one):

1. `fleet_roster` for the team, and the Fleet Health report in `learning/report.json` under the Hermes root (each bot's finished, crashed and abandoned cards, its memory fill, and flags).
2. For each bot: is its job still needed, is its description (use for / not for) still true, is its model right for the work, is its memory nearly full?
   For each **new helper** (`newHelpers` in the report): did it pass its first job, how long did that take, how much rework, did it load its role skills? A helper still on probation after a week is a brief to fix or a bot to retire.
3. Report one screen to the owner: who is busy, who is idle, and at most three proposed changes (re-pin a model, rewrite a description, retire an idle bot, propose a new specialist), each with the number behind it.
4. Change nothing yourself. Every change waits for the owner's yes, as always.
