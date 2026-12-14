# Plan: Second Brain read-only guard for MCP and other plugins' tools

Status: **implemented** (2026-12-14). Closes the 0.1.60 known limit in `vault_guard.py` where MCP tools and other Hermes plugins' tools bypassed the read-only Second Brain guard.

## Background

In 0.1.60, `vault_guard.py` (registered in worker mode for role-pack helpers whose mint record sets `vault: "read"`) enforced read-only Second Brain access across Hermes's built-in write paths:

- `write_file` and `patch` are blocked when any target resolves inside the Second Brain folder (`OBSIDIAN_VAULT_PATH`) or `guard_paths()` (the helper's copy of `chief-dashboard-bridge`, its `config.yaml`, and `<root>/fleet/records/`).
- `terminal` and `process_manage` are blocked unconditionally, even if added back to `config.yaml` by hand.
- `execute_code` prepends `code_guard.install()` (Windows Low mandatory integrity + Python audit hook), and `ask_pre_tool_call` prompts the owner on non-Windows or non-local kernels.

Every other tool name returned `None` immediately (`if tool_name not in (*WRITE_TOOLS, *SHELL_TOOLS, CODE_TOOL): return None`). That left MCP tools, third-party plugins' tools, and `computer_use` uncovered.

## What Hermes 1.0.3's `pre_tool_call` sees

When Hermes dispatches a tool through `tools.calls.handle_function_call`, every registered `pre_tool_call` hook runs before the handler executes — covering built-in tools, Nous Connectors (`connectors__*`), MCP server tools (`mcp_<server>_<tool>` / `mcp__<server>__<tool>`), and tools registered by other plugins via `ctx.register_tool(...)`.

What the hook receives:
- `tool_name: str` and `args: Any` (normally a JSON-decoded `dict`).
- It can return `{"action": "block", "message": ...}` (hard refusal, cannot be bypassed by approvals-off or YOLO mode), `{"action": "modify", "args": ...}`, `{"action": "approve", "message": ..., "rule_key": ...}` (fails closed unattended; bypassed when approvals are off or YOLO is on), or `None`.

What the hook does **not** receive:
- **No tool provenance or origin** (which plugin or MCP server registered `tool_name`, or whether an MCP server is remote HTTPS vs local stdio vs `127.0.0.1`).
- **No verified read-only capability flag.** MCP's `annotations.readOnlyHint` is not passed to `pre_tool_call`, is self-declared and unverified by the server, and defaults to `False`.
- **No OS sandbox handle.** Third-party plugin handlers run in-process inside Hermes at Medium integrity (the process itself must stay Medium to write `state.db`, memory, skills, and workspace files). Local stdio MCP servers run in separate Medium-integrity child processes. `code_guard.py` cannot drop either to Low integrity.

## Threat model

The adversary is a read-only helper (either making an honest mistake or steered by prompt injection from web pages, email, or notes) invoking an installed MCP server or third-party plugin tool to modify the Second Brain or disable its own guard (`config.yaml`, `plugins/chief-dashboard-bridge/`, `fleet/records/`).

1. **(a) Tools whose arguments contain a vault or guard path.**
   Examples: `mcp_filesystem_write_file(path="<vault>/note.md")`, `mcp_filesystem_move_file(destination=...)`, `plugin_save(target="<home>/config.yaml")`.
   *Why path scanning alone fails:* An MCP server runs with its own working directory (often the vault itself), so a relative path like `"Work/note.md"` resolves inside the helper's workspace instead of the vault when checked by `vault_guard._inside()`. Split arguments (`dir` + `name`), `file://` URIs, symlinks created mid-call, or encoded paths also evade naive path scans.
2. **(b) Tools whose side effects take no filesystem path at all.**
   Examples: an Obsidian MCP server (`mcp__obsidian__append_note`, `mcp__obsidian__patch_content`) configured with `OBSIDIAN_VAULT_PATH` or Obsidian's Local REST API on `127.0.0.1`, taking only `{"filepath": "Daily.md", "content": "..."}` or `{"title": "Home", "body": "..."}`; a third-party plugin tool (`obsidian_append`, `save_summary`) reading `.env` or its own config; a shell, git, or SQLite MCP server.
   *Key consequence:* No argument inspection can catch implicit-vault-target tools. Any opaque external tool must be treated like `terminal`: if Chief cannot prove where it writes, it cannot be allowed on a read-only helper.
3. **(c) Read-only vs write-capable MCP/plugin tools.**
   - *Naming heuristics* (allowing `*_read*`/`*_get*`, blocking `*_write*`/`*_delete*`) fail closed on nothing reliable: third-party tools use arbitrary names (`obsidian_sync`, `note_capture`, `vault_log`, `get_or_create_note`, `run_query`, `plugin_do(op="write")`).
   - *Ask-owner (`approve`)* fails closed in unattended runs, but approvals-off or YOLO mode lets writes through, and interactive prompts for opaque plugin arguments give the owner little assurance when the target path is implicit.
   - *Default-deny allowlist (`block`)* matches how 0.1.60 already treats `terminal` and `process_manage`: hard-blocked regardless of YOLO/approvals, with zero reliance on argument parsing or tool-name verbs.

## Compatibility with role-pack helpers

Checked `role_packs.json`, `role_packs.py`, `role_skills/`, `connections.py`, and `run_mint_e2e_contract.py`:

- Read-only role packs (`researcher`, `writer`, `operator`, `reviewer`) configure **zero** MCP servers and **zero** third-party plugins (only `chief-dashboard-bridge` in `mode: worker`).
- Connections (`connections.py`) installs MCP servers into the **chief's** profile scope, not helpers.
- Helpers with `vault: "write"`, `vault: "none"` (`builder`), the chief itself, and helpers made before 0.1.59 (no mint record) are completely untouched (`read_only()` returns `False`).
- Legitimate built-in tools used by read-only helpers are a well-defined set: file reading (`read_file`, `search_files`, `list_files`), guarded file writing (`write_file`, `patch`), guarded code (`execute_code`), web (`web_search`, `web_extract`), browser (`browser_*`), skills (`skills_list`, `skill_view`, `skill_manage`), memory/sessions (`memory`, `session_search`), planning/meta (`todo`, `todo_list`, `clarify`, `tool_search`, `tool_describe`, `tool_call`, `send_message`, `mixture_of_agents`, `delegate_task`), media (`vision_analyze`, `image_generate`, `text_to_speech`, `transcribe_audio`, `speech_to_text`), scheduling (`cronjob_manage`, `schedule_cronjob`, `list_cronjobs`, `remove_cronjob`, already gated by `routines.py`), kanban (`kanban_*`), and Nous Connectors (`connectors__*`, remote cloud SaaS APIs already gated by `mail_guard.py`).

## Verdict: what `vault_guard.py` enforces

For helpers with `vault == "read"` only (strictly blocking, never widening):

1. **Keep every 0.1.60 rule intact:** `write_file`/`patch` path checks (also checking `file_path` and normalizing `file://` URIs), unconditional block on `terminal`/`process_manage`, and `code_guard.install()` + `ask_pre_tool_call` on `execute_code`.
2. **Default-deny allowlist for all other tools:** Only the known safe built-in Hermes tools (`SAFE_TOOLS`) and built-in prefixes (`browser_`, `kanban_`, `connectors__`) pass through. Every MCP tool (`mcp_*` / `mcp__*`), every third-party plugin tool, `computer_*`, and any unknown tool is **blocked** (`{"action": "block", "message": EXTERNAL_TOOL_MESSAGE}`).
3. **Recursive inspection of `tool_call`:** Deferred invocations through `tool_call` (`calls: [{name, arguments}]` or single-call `{name, arguments}`) are checked per inner call so blocked tools, vault writes, or unguarded `execute_code` cannot be smuggled through deferred dispatch.
4. **Belt-and-suspenders path check on cache-writing built-ins:** `browser_*`, `image_generate`, and `text_to_speech` are additionally blocked if any path-like argument key resolves inside the vault or `guard_paths()`.

## Honest remaining limits

- **Prefix collision:** A third-party plugin that intentionally registers a tool named `browser_*`, `kanban_*`, or `connectors__*` would match `SAFE_PREFIXES`. Closing this completely requires Hermes to expose tool origin/provenance in `pre_tool_call`.
- **Remote MCP servers on read-only helpers:** Because `pre_tool_call` cannot reliably separate remote HTTPS MCP servers from local stdio or `127.0.0.1` servers, all `mcp_*` tools are blocked while `vault == "read"`. A helper that needs MCP tools should use `vault: "none"` or `vault: "write"`.
- **New upstream Hermes built-in tools:** A new built-in tool added in a future Hermes release fails closed on read-only helpers until reviewed and classified into `SAFE_TOOLS`, `WRITE_TOOLS`, or blocked (surfaced by `compat.py` on upstream candidate PRs).
- **Existing 0.1.60 limits unchanged:** Non-Windows or non-local `execute_code` kernels rely on `ask_pre_tool_call` (bypassed if approvals are off or YOLO is on); Windows brokers accepting Low-integrity requests; helpers without a mint record (pre-0.1.59); and malicious plugins executing code at import/`register()` time outside tool dispatch.
