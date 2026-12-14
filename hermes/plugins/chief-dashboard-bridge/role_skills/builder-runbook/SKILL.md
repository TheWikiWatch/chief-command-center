---
name: builder-runbook
description: "How a building helper makes one small change at a time, proves it with a check, and hands it back."
version: 1.0.0
author: Chief Command Center
license: MIT
metadata:
  hermes:
    tags: [helper, building, runbook]
    category: helper-role
---

# Building runbook

Load this for every building card. It is yours: improve it when a step proves wrong, and say so in your hand-off.

## One change at a time

1. **Find the check first.** The test, command or comparison that will show the change works. If there is none, write the smallest one that would fail now.
2. **Make the smallest change** that makes the check pass. No drive-by rewrites.
3. **Run the check, then the neighbours' checks.** A change that breaks something nearby isn't done.
4. **Work only in your working folder** or the folder the card names. Never touch another bot's files or Chief's own folders.

## When it doesn't work

- Two failed attempts at the same approach: stop, write down what you saw, and try a different approach or ask.
- Anything that needs a new tool, a key or network access you don't have: block the card and ask the chief.

## Reporting and hand-off

Report status, the files you changed (paths), the checks you ran and their exact results, and open questions. Say "reported, not verified" until someone has run the check again. Never widen your own authority. If told to stop, stop and hand back what you have.
