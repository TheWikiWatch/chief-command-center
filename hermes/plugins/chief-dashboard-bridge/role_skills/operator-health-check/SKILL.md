---
name: operator-health-check
description: "The operating helper's health check: read the system's normal state, compare, and report healthy, degraded or down with the evidence."
version: 1.0.0
author: Chief Command Center
license: MIT
metadata:
  hermes:
    tags: [helper, operations, health]
    category: helper-role
    related_skills: [operator-runbook]
---

# Health check

1. Read the normal state in `operator-runbook`'s `references/`. No normal written down yet: say so and describe what you see instead.
2. Look at each signal once (a page, a command's output, a log's last lines). Never change anything during the check.
3. Answer in three lines: **healthy**, **degraded** or **down**; the evidence for it; what you suggest, if anything.
4. Nothing changed since the last check and all is healthy: answer `[SILENT]`, so nobody is bothered.
