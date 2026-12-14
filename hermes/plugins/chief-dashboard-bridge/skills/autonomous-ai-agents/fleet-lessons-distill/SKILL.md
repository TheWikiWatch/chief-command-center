---
name: fleet-lessons-distill
description: "Weekly: turn the team's week (Fleet Health report, the owner's decisions, corrections in conversations) into a few proposed improvements the owner approves or dismisses. Proposals only; never applies anything."
version: 1.1.1
author: Chief Command Center
license: MIT
metadata:
  hermes:
    tags: [fleet, learning, skills, review]
    category: autonomous-ai-agents
    related_skills: [fleet-ops, fleet-builder]
---

# Weekly lessons distill

Your team's skills and memories change on their own: Hermes reviews conversations and patches them. Fleet Health keeps the record. Once a week you read that record and propose what should change next. **You propose; the owner decides; nothing is applied here.**

The Fleet Health folder is `learning/` under the Hermes root (the folder that holds `profiles/`).

## Inputs (stop when you have the picture)

1. `learning/report.json`:
   - `flags`: churn, bloat, a "worse" episode, a nearly full memory, a stale proposal;
   - `skills`: each skill's edits in 48 h, 7 days and 30 days, its size trend, and episodes with verdicts ("helped", "worse", "no clear change", "too early", "too little work", "confounded");
   - `desks`: each bot's week;
   - `newHelpers`: each helper born in the last 60 days, its first job (probation), days to its first finished card, its rework (cards sent back, blocked, abandoned or crashed) and whether it loaded its role skills;
   - `skillUse`: which bot loaded which skill this month, and which recorded version.
2. `learning/decisions.json` (the owner's Approve / Dismiss, written by the app) and last week's `learning/proposals.json`. Never propose again what the owner dismissed.
3. Corrections: what the week's conversations pushed back on. Use `session_search` with at most six targeted queries ("that's wrong", "not what I asked", "root cause", "lesson").

## Output

Write `learning/proposals.json`, replacing it:

```json
{"items": [
  {"id": "<yyyymmdd>-<n>", "kind": "skill|memory|revert|desk|template", "target": "<for a skill: report.json's skills[].skill path (e.g. devops/review); else bot id or #change id>", "scope": "<for a skill: report.json's skills[].scope (shared, chief, or a bot id)>", "change": "<the exact change, one or two lines>", "why": "<the event or number from the report>"}
]}
```

- A `skill` proposal names the exact copy: its `scope` (`shared`, `chief`, or a bot id — from `report.json`'s `skills[].scope`) and its relative path as `target` (`skills[].skill`, e.g. `devops/review`, never just the bare skill name), so the app can tell which copy changed.
- A `template` proposal is a lesson about how new bots are set up (their SOUL template, interview or first job). It targets `fleet-builder`; base it on the helpers' rework or probation in `newHelpers`.
- An item whose text (`kind`, `target`, `scope`, `change`, or `why`) you change gets a **new id**: the owner's decision is bound to the exact text they saw.

- At most five items, the strongest first. Keep last week's undecided items that still hold (same id); drop decided ones.
- A revert proposal for a "worse" episode targets `#<the episode's first change id>` and says how many later edits it would also undo.
- Append the week to `learning/LEARNINGS.md` (create it if missing): a `## <yyyy-mm-dd>` heading, then two or three lines on what the team learned, what got worse and what you proposed. Never rewrite earlier weeks.
- Then send the owner one short screen: the week in two lines (edits, verdicts, flags) and the proposals in plain words. They approve or dismiss each one in Fleet Health.

## Rules

- **Never apply anything.** No `skill_manage`, no memory writes, no task cards. The only files you write are `learning/proposals.json` (replaced) and `learning/LEARNINGS.md` (appended). Never write `decisions.json`; it belongs to the owner.
- Base every proposal on a number or an event in the inputs. No proposal without one.
- If the week was quiet, say so in one line and write an empty `items` list.
