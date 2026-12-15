"""End-to-end check of a fresh install minting its first helpers and running a helper's first card, against a real Hermes payload. Loopback test model only, no network.

    set HERMES_HOME=<work>\\profiles\\chief          (only its folder is used: the check makes its own sandbox beside it)
    <payload python> hermes\\tests\\contract\\run_mint_e2e_contract.py <payload dir>

Run by packaging/upstream/compat.py (the compat CI workflow and the release's compat run). It does what a new user's
install does, in a sandbox where every home folder (LOCALAPPDATA, APPDATA, USERPROFILE, HOME, TEMP) is redirected:

1. provision the chief as the desktop app does (provision.py), with a local endpoint as its model (127.0.0.1:9, never
   called outside the first-card phase), a seeded SOUL, a new Second Brain and Fleet Health's jobs;
2. mint one helper per role type through the `fleet_mint` tool, with the bridge's approval hook (Hermes's own
   pre_tool_call dispatch) supplying the approval sheet; the writer's sheet carries the owner's write tick;
3. in each helper's own Hermes scope: its skills and tools match its role, its role skills are pinned and the curator
   window is 90 days, the bridge's worker hooks fire (routine and mail guards, the read-only Second Brain guard, the
   skill-use observer) and the chief's fleet tools don't;
4. the Second Brain's read level holds for real writes, made through Hermes's own tool dispatch: the read-only
   researcher's terminal (added back by hand, as 0.1.59 allowed) and its code (Python, a program it starts, the
   sandbox's terminal) can't write into the Second Brain, while it still reads there; the writer, which the owner
   ticked for write access and gave the terminal and code execution, writes there by both;
5. run the researcher's first card end to end against a local loopback test model (Hermes's kanban dispatcher ->
   worker client -> helper gateway -> managed worker -> `kanban_complete` + goal-mode judge, with a documented
   test-only in-process fallback if an enclosing job blocks gateway startup), send the reviewer's back, run the
   operator's routine once well and once badly;
6. back in the chief: routing and roster, the mint records, Fleet Health's skill-use events and new helpers, the
   operator's result handed to the chief and its failure to the owner, a proposal's round trip, retire and restore;
7. provision again (an app update): role-pack helpers keep their guards current, a helper made before role packs only
   gains the 90-day window; the curator keeps the pinned role skills and honours the 90-day window;
8. nothing was written outside the sandbox's Hermes root and temp folder.

Exit 0 = the contract holds.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve()
REPO = HERE.parents[3]
PLUGINS = REPO / "hermes" / "plugins"
PROVISION = REPO / "apps" / "desktop" / "python" / "provision.py"
ROLES = ("researcher", "writer", "builder", "operator", "reviewer")
HELPER = {role: f"{role[:5]}-desk" for role in ROLES}
NAMES = {"researcher": "Ada", "writer": "Wren", "builder": "Bram", "operator": "Otto", "reviewer": "Rhea"}
RUNBOOK = {
    "researcher": "researcher-runbook",
    "writer": "writer-runbook",
    "builder": "builder-runbook",
    "operator": "operator-runbook",
    "reviewer": "reviewer-checklist",
}
DAY = 86400.0


# ================================================================== the orchestrator


def sandbox_env(sandbox: Path, payload: Path, home: Path) -> dict[str, str]:
    keep = {
        k: v
        for k, v in os.environ.items()
        if k.upper() in {"SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "PATH", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "OS", "USERNAME"}
    }
    manifest = json.loads((payload / "manifest.json").read_text(encoding="utf-8"))["runtime"]
    pythonpath = os.pathsep.join([str(payload / manifest["sitePackages"]), str(payload / manifest["repoDir"])])
    return {
        **keep,
        "HERMES_HOME": str(home),
        "LOCALAPPDATA": str(sandbox / "appdata" / "Local"),
        "APPDATA": str(sandbox / "appdata" / "Roaming"),
        "USERPROFILE": str(sandbox / "home"),
        "HOME": str(sandbox / "home"),
        "TEMP": str(sandbox / "tmp"),
        "TMP": str(sandbox / "tmp"),
        "PYTHONPATH": pythonpath,
        "PYTHONIOENCODING": "utf-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "HERMES_DISABLE_TELEMETRY": "1",
        "E2E_SANDBOX": str(sandbox),
        "E2E_PAYLOAD": str(payload),
        **(
            {"COMPAT_WINDOWS_BREAKAWAY_AVAILABLE": os.environ["COMPAT_WINDOWS_BREAKAWAY_AVAILABLE"]}
            if "COMPAT_WINDOWS_BREAKAWAY_AVAILABLE" in os.environ
            else {}
        ),
    }


def files_under(folder: Path) -> set[str]:
    return {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()} if folder.exists() else set()


def orchestrate(payload: Path) -> int:
    given = Path(os.environ["HERMES_HOME"]).resolve()
    sandbox = given.parent.parent / "mint-e2e"
    shutil.rmtree(sandbox, ignore_errors=True)
    for sub in ("appdata/Local", "appdata/Roaming", "home", "tmp"):
        (sandbox / sub).mkdir(parents=True)
    root = sandbox / "appdata" / "Local" / "hermes"
    chief = root / "profiles" / "chief"
    chief.mkdir(parents=True)
    failures = 0

    harness = _load_first_card_harness()
    phase_index = 0

    def child(phase: str, home: Path = chief, *extra: str) -> None:
        nonlocal failures, phase_index
        phase_index += 1
        env = sandbox_env(sandbox, payload, home)
        stdout_log = sandbox / "tmp" / f"phase-{phase_index:02d}-{phase}.stdout.log"
        stderr_log = sandbox / "tmp" / f"phase-{phase_index:02d}-{phase}.stderr.log"
        rc, timed_out = harness.run_bounded_subprocess(
            [sys.executable, "-B", str(HERE), "--phase", phase, *extra],
            env=env,
            cwd=sandbox / "tmp",
            timeout=900.0,
            stdout_path=stdout_log,
            stderr_path=stderr_log,
        )
        stdout_text = stdout_log.read_text(encoding="utf-8", errors="replace") if stdout_log.is_file() else ""
        stderr_text = stderr_log.read_text(encoding="utf-8", errors="replace") if stderr_log.is_file() else ""
        lines = stdout_text.splitlines()
        for line in lines:
            if line.startswith(("ok   ", "FAIL ")):
                print(f"[{phase}{' ' + extra[0] if extra else ''}] {line}", flush=True)
        failed = sum(1 for line in lines if line.startswith("FAIL "))
        if timed_out:
            print(f"FAIL [{phase}] timed out after 900s\n{stderr_text[-3000:]}", flush=True)
            failed = max(failed, 1)
        elif rc != 0 and not failed:
            print(f"FAIL [{phase}] exited {rc}\n{stderr_text[-3000:]}", flush=True)
            failed = 1
        elif rc != 0:
            print(stderr_text[-1500:], flush=True)
        failures += failed

    child("provision")
    child("chief")
    child("mint")
    for role in ROLES:
        child("helper", root / "profiles" / HELPER[role], role)
    child("first_card")
    child("addback")
    for role in ("researcher", "writer"):
        child("vault", root / "profiles" / HELPER[role], role)
    child("after")
    child("legacy")
    child("provision", chief, "again")
    child("tended")
    child("curator", root / "profiles" / HELPER["researcher"])

    # Nothing outside the Hermes root and the temp folder: the redirected home folders stay empty.
    outside = {f"appdata/Local/{p}" for p in files_under(sandbox / "appdata" / "Local") if not p.startswith("hermes/")}
    outside |= {f"appdata/Roaming/{p}" for p in files_under(sandbox / "appdata" / "Roaming")}
    outside |= {f"home/{p}" for p in files_under(sandbox / "home")}
    print(
        ("ok   " if not outside else "FAIL ") + "nothing was written outside the Hermes root" + (f"  ({sorted(outside)[:20]})" if outside else ""), flush=True
    )
    failures += bool(outside)
    print(f"{'passed' if not failures else f'{failures} check(s) failed'}", flush=True)
    return 1 if failures else 0


# ================================================================== the phases (each in its own process)

failures: list[str] = []


def check(name: str, cond: object, detail: object = "") -> None:
    ok = bool(cond)
    print(("ok   " if ok else "FAIL ") + name + (f"  ({str(detail)[:400]})" if detail and not ok else ""), flush=True)
    if not ok:
        failures.append(name)


def sandbox() -> Path:
    return Path(os.environ["E2E_SANDBOX"])


def hermes_root() -> Path:
    return sandbox() / "appdata" / "Local" / "hermes"


def state_path() -> Path:
    return sandbox() / "tmp" / "e2e-state.json"


def load_state() -> dict:
    try:
        return json.loads(state_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_state(**values) -> None:
    state = load_state()
    state.update(values)
    state_path().write_text(json.dumps(state, indent=1), encoding="utf-8")


def bridge():
    """The bridge as Hermes loads it in this profile (discover_plugins: register() with the real plugin context)."""
    from hermes_cli.plugins import discover_plugins

    discover_plugins()
    import importlib

    names = [n for n in sys.modules if n.split(".")[-1].replace("-", "_") == "chief_dashboard_bridge"]
    if not names:
        raise RuntimeError("the bridge plugin wasn't loaded by Hermes")
    package = names[0]
    return lambda module: importlib.import_module(f"{package}.{module}")


def soul_for(role: str) -> str:
    name = NAMES[role]
    return (
        f"You are {name}, the team's {role}.\n\n"
        f"## Job\nDo {role} work for the owner. Load skill `{RUNBOOK[role]}` for every card and follow it.\n\n"
        "## Hard constraints\n- Work only in your working folder.\n- Ask before anything that sends, deletes, pays or changes access.\n\n"
        "## Reporting and hand-off\nStatus, artifact paths, the checks you ran and their results, open questions. "
        "Say reported, not verified, for anything nobody checked. Never widen your own authority. When told to stop, stop.\n\n"
        f"## What you are not\nNot the coordinator, and not anything other than a {role}.\n\n"
        "## When you disagree\nSay so once, with the reason, then ask one question.\n"
    )


def mint_args(role: str) -> dict:
    args = {
        "id": HELPER[role],
        "display_name": NAMES[role],
        "role": role.title(),
        "description": f"The team's {role}.",
        "role_type": role,
        "use_for": f"{role} work the owner asks for",
        "not_for": "anything another desk owns",
        "acceptance": ["the output answers the brief", "every claim or change has its evidence"],
        "first_task": f"A first small {role} job for the owner.",
        "soul": soul_for(role),
    }
    if role == "writer":
        args["vault"] = "write"  # a note-writing helper: the owner ticks write on the sheet
    if role == "operator":
        args["routine"] = {"name": "Otto: uptime", "schedule": "0 9 * * *", "prompt": "Check the site is up."}
    return args


def phase_provision(again: bool) -> None:
    import runpy

    home = Path(os.environ["HERMES_HOME"])
    sys.argv = ["provision.py", "--plugins-src", str(PLUGINS), "--bridge-port", "17991"]
    out = sandbox() / "tmp" / ("provision-again.json" if again else "provision.json")
    import contextlib
    import io

    buffer = io.StringIO()
    code = 0
    with contextlib.redirect_stdout(buffer):
        try:
            runpy.run_path(str(PROVISION), run_name="__main__")
        except SystemExit as exc:
            code = exc.code or 0
    out.write_text(buffer.getvalue(), encoding="utf-8")
    result = json.loads(buffer.getvalue().strip().splitlines()[-1])
    check("provisioning " + ("again " if again else "") + "succeeds", code == 0 and result.get("ok"), result)
    import yaml

    raw = yaml.safe_load((home / "config.yaml").read_text(encoding="utf-8")) or {}
    check("the chief's curator window is 90 days", (raw.get("curator") or {}).get("archive_after_days") == 90, raw.get("curator"))
    if again:
        save_state(provisionedAgain=result.get("changed") or [])


def phase_chief() -> None:
    load = bridge()
    providers, second_brain, learning, fleet = load("providers"), load("second_brain"), load("learning"), load("fleet")
    check("the bridge's approval hook is registered in the chief", fleet.guard["active"] is True)
    saved = providers.save_endpoint("Local model", "http://127.0.0.1:9/v1", "tiny-local", "")
    check("the chief has a model (a local endpoint, never called)", saved.get("ok") is True, saved)
    alt_secret = "synthetic-e2e-alt-secret-12345"
    alt_saved = providers.save_endpoint("Alt local", "http://127.0.0.1:10/v1", "alt-local", alt_secret, make_default=False)
    check("the chief has a second connected local endpoint for model-at-mint checks", alt_saved.get("ok") is True, alt_saved)
    seeded = second_brain.seed_soul("chief")
    check("the chief's SOUL is seeded", (Path(os.environ["HERMES_HOME"]) / "SOUL.md").is_file(), seeded)
    vault = sandbox() / "Second Brain"  # the owner's own folder, outside Hermes
    made = second_brain.setup(str(vault), "new")
    check("a new Second Brain is set up", made.get("ok") is True, {k: made.get(k) for k in ("ok", "error")})
    armed = learning.ensure()
    check("Fleet Health's jobs are armed, the helper-results job with them", "Fleet: helper results" in armed.get("jobs", []), armed)
    check("Fleet Health has a first report", learning.run_now().get("ok") is True)
    save_state(vault=str(vault), altProvider=str(alt_saved.get("provider") or ""), altSecret=alt_secret)


def phase_mint() -> None:
    load = bridge()
    fleet, role_packs, data = load("fleet"), load("role_packs"), load("data")
    from hermes_cli.plugins import get_pre_tool_call_directive

    handler = {name: h for name, _s, h, _e in fleet.TOOLS}["fleet_mint"]
    root = hermes_root()
    bad = mint_args("researcher") | {"id": "bad-desk", "soul": soul_for("researcher") + "Use skill `ghost-skill` too.\n"}
    bad_action, bad_msg = get_pre_tool_call_directive("fleet_mint", bad)
    check(
        "an invalid fleet_mint is blocked by pre_tool_call before the approval sheet",
        bad_action == "block" and "ghost-skill" in (bad_msg or ""),
        (bad_action, bad_msg),
    )
    bad_role_action, bad_role_msg = get_pre_tool_call_directive("fleet_mint", mint_args("researcher") | {"id": "bad-role", "role_type": "poet"})
    check(
        "an invalid role_type is blocked by pre_tool_call before the approval sheet",
        bad_role_action == "block" and "role type" in (bad_role_msg or "").lower(),
        (bad_role_action, bad_role_msg),
    )
    bad_contra = mint_args("researcher") | {
        "id": "bad-contra",
        "soul": soul_for("researcher") + "\nRun terminal commands to check repos and write notes directly to the Second Brain.\n",
    }
    contra_action, contra_msg = get_pre_tool_call_directive("fleet_mint", bad_contra)
    check(
        "a SOUL contradicting disabled terminal or read-only Second Brain is blocked before approval",
        contra_action == "block" and "terminal" in (contra_msg or "").lower() and "second brain" in (contra_msg or "").lower(),
        (contra_action, contra_msg),
    )
    bad_prov_action, bad_prov_msg = get_pre_tool_call_directive(
        "fleet_mint", mint_args("researcher") | {"id": "bad-prov", "provider": "ghost", "model": "ghost-1"}
    )
    check(
        "an unconnected provider is blocked by pre_tool_call before the approval sheet",
        bad_prov_action == "block" and "isn't connected" in (bad_prov_msg or ""),
        (bad_prov_action, bad_prov_msg),
    )
    bad_eff_action, bad_eff_msg = get_pre_tool_call_directive("fleet_mint", mint_args("researcher") | {"id": "bad-eff", "reasoning_effort": "ultra"})
    check(
        "an unsupported reasoning_effort is blocked by pre_tool_call before the approval sheet",
        bad_eff_action == "block" and "reasoning effort" in (bad_eff_msg or "").lower(),
        (bad_eff_action, bad_eff_msg),
    )
    refused = json.loads(handler(bad))
    check("a SOUL naming a skill the bot won't have is refused", refused.get("ok") is False and "ghost-skill" in refused.get("error", ""), refused)
    check("the refused mint left nothing behind", not (root / "profiles" / "bad-desk").exists() and role_packs.read_record("bad-desk") is None)
    cards = {}
    for role in ROLES:
        args = mint_args(role)
        action, sheet = get_pre_tool_call_directive("fleet_mint", args)
        check(f"{role}: minting asks the owner on the approval sheet", action == "approve" and sheet, (action, sheet))
        sheet = sheet or ""
        pack = role_packs.pack(role)
        level = "write" if role == "writer" else pack["vault"]
        for line in (
            f"Role type: {pack['label']}",
            "Model: same as Chief (",
            f"Reasoning effort: same as Chief (role suggests {role_packs.suggested_effort(pack)})",
            f"Use for: {args['use_for']}",
            "Not for: anything another desk owns",
            fleet.VAULT_SHEET[level],
            "Tools left out: " + ", ".join(role_packs.toolset_label(t) for t in role_packs.tools_off(pack, level)),
            "Its scheduled results: to the chief, who checks them; failures straight to you",
            f"First job: {args['first_task']}",
            f"Turn budget: up to {role_packs.turn_budget_for(pack)} turns (first job)",
            "Done when 2: every claim or change has its evidence",
        ):
            check(f"{role}: the sheet says {line[:50]}", line in sheet, sheet[:600])
        if level == "read":
            check(f"{role}: the sheet says its terminal stays out", "except the terminal, which could change your notes" in sheet, sheet[:600])
        try:
            made = (
                fleet.mint(
                    args["id"],
                    args["display_name"],
                    args["role"],
                    args["description"],
                    args["soul"],
                    owner_signed=fleet._consented(),
                    role_type=args["role_type"],
                    use_for=args["use_for"],
                    not_for=args["not_for"],
                    acceptance=args["acceptance"],
                    first_task=args["first_task"],
                    vault=args.get("vault"),
                    routine=args.get("routine"),
                )
                if role != "researcher"
                else json.loads(handler(args))
            )
        except Exception as exc:  # the traceback, for the log
            import traceback

            traceback.print_exc()
            made = {"ok": False, "error": repr(exc)}
        check(f"{role}: minted", made.get("ok") is True, made)
        if not made.get("ok"):
            continue
        home = root / "profiles" / HELPER[role]
        record = role_packs.read_record(HELPER[role]) or {}
        check(f"{role}: its mint record is written", record.get("roleType") == role and record.get("ownerApproved") is True, record)
        check(
            f"{role}: the record holds the SOUL's hash and template version",
            record.get("soulSha256") == role_packs.soul_sha((home / "SOUL.md").read_text(encoding="utf-8")) and record.get("templateVersion") == 2,
        )
        check(f"{role}: the record holds the acceptance checks", record.get("acceptance") == args["acceptance"])
        check(f"{role}: its Second Brain level is what the owner approved", record.get("vault") == level, record.get("vault"))
        check(f"{role}: results go to the chief", record.get("reportTo") == "chief")
        missing = [f for f in record.get("written", {}).get("files", []) if f.endswith("/") is False and not (home / f).exists()]
        check(f"{role}: every file the record lists was written", not missing, missing)
        import yaml

        helper_cfg = yaml.safe_load((home / "config.yaml").read_text(encoding="utf-8")) or {}
        check(
            f"{role}: minted config stays non-standalone and keeps default kanban dispatch",
            (helper_cfg.get("gateway") or {}).get("standalone") is not True and (helper_cfg.get("kanban") or {}).get("dispatch_in_gateway") is not False,
            {"gateway": helper_cfg.get("gateway"), "kanban": helper_cfg.get("kanban")},
        )
        check(
            f"{role}: default mint never silently sets reasoning_overrides or reasoning_effort",
            not (helper_cfg.get("agent") or {}).get("reasoning_overrides") and not (helper_cfg.get("agent") or {}).get("reasoning_effort"),
            helper_cfg.get("agent"),
        )
        written_cfg = (record.get("written") or {}).get("config") or {}
        check(
            f"{role}: the record does not persist gateway.standalone or kanban.dispatch_in_gateway",
            "gateway.standalone" not in written_cfg and "kanban.dispatch_in_gateway" not in written_cfg,
            written_cfg,
        )
        card_id = (record.get("firstCard") or {}).get("id")
        cards[role] = card_id
        import sqlite3

        conn = sqlite3.connect(root / "kanban.db", timeout=10.0)
        try:
            conn.row_factory = sqlite3.Row
            row = conn.execute("SELECT * FROM tasks WHERE id = ?", (card_id,)).fetchone()
            subs = [dict(r) for r in conn.execute("SELECT * FROM kanban_notify_subs WHERE task_id = ?", (card_id,)).fetchall()]
        finally:
            conn.close()
        check(f"{role}: its first card is on the board", row is not None and row["assignee"] == HELPER[role], dict(row) if row else card_id)
        if row is not None:
            check(
                f"{role}: the first card is in goal mode with the checks", bool(row["goal_mode"]) and all(c in (row["body"] or "") for c in args["acceptance"])
            )
            turns = row["goal_max_turns"]
            expected_turns = role_packs.turn_budget_for(pack)
            check(
                f"{role}: the first card has a bounded goal_max_turns",
                isinstance(turns, int) and 1 <= turns <= 12 and turns == expected_turns,
                (turns, expected_turns),
            )
            chief_sub = next(
                (
                    s
                    for s in subs
                    if s.get("platform") == "command_center"
                    and s.get("chat_id") == "owner"
                    and s.get("chat_type") == "dm"
                    and s.get("notifier_profile") == "chief"
                    and s.get("delivery_mode") == "notify+wake"
                ),
                None,
            )
            check(f"{role}: the first card subscribes chief's chat for notifications", chief_sub is not None, subs)
            check(f"{role}: the first card loads the role skill", RUNBOOK[role] in str(row["skills"] or ""), row["skills"])
    workers = {w["id"]: w for w in fleet.roster()["workers"]}
    for role in ROLES:
        w = workers.get(HELPER[role], {})
        check(f"{role}: routing text has use for and not for", "Use for:" in w.get("description", "") and "Not for:" in w.get("description", ""), w)
        check(f"{role}: the roster shows its role type and probation", w.get("roleType") == role and w.get("probation") == "pending", w)
    from hermes_cli.profiles import list_profiles, profiles_to_serve

    described = {p.name: p.description for p in list_profiles()}
    check("Hermes's orchestrator sees the routing text", all("Use for:" in (described.get(HELPER[r]) or "") for r in ROLES), described)
    served = {p_name for p_name, _p_home in profiles_to_serve(multiplex=True)}
    check(
        "every minted helper is in profiles_to_serve so chief's gateway ticks its routines",
        all(HELPER[r] in served for r in ROLES),
        sorted(served),
    )
    people = {p["id"]: p for p in data.list_roster()["people"]}
    check("the dashboard roster shows each helper's role type", all(people.get(HELPER[r], {}).get("roleType") == r for r in ROLES))
    peek = data.profile_peek(HELPER["writer"])
    check(
        "the drawer shows the writer's birth facts",
        (peek.get("setup") or {}).get("vault") == "write" and (peek.get("setup") or {}).get("guards") is True,
        peek.get("setup"),
    )
    read_only = {t["toolset"]: t for t in ((data.profile_peek(HELPER["researcher"]).get("setup") or {}).get("toolsOff") or [])}
    check(
        "a read-only helper's terminal stays out, and its drawer says why as plainly as the write tick",
        (read_only.get("terminal") or {}).get("warning") == role_packs.TERMINAL_WARNING and (read_only.get("terminal") or {}).get("locked") is True,
        read_only,
    )
    # Item 6: connected alternate endpoint + explicit reasoning effort + turn budget at mint (then cleaned up so ROLES stays exact).
    state = load_state()
    alt_provider = str(state.get("altProvider") or "")
    alt_secret = str(state.get("altSecret") or "")
    if alt_provider:
        alt_args = mint_args("researcher") | {
            "id": "alt-desk",
            "display_name": "Nora",
            "soul": soul_for("researcher").replace("Ada", "Nora"),
            "provider": alt_provider,
            "model": "alt-local",
            "reasoning_effort": "low",
            "turn_budget": 4,
        }
        alt_action, alt_sheet = get_pre_tool_call_directive("fleet_mint", alt_args)
        alt_sheet = alt_sheet or ""
        check(
            "custom connected model + effort asks on the approval sheet without leaking secrets",
            alt_action == "approve"
            and f"Model: {alt_provider} / alt-local (uses your existing Alt local connection)" in alt_sheet
            and "Reasoning effort: low" in alt_sheet
            and "Turn budget: up to 4 turns (first job)" in alt_sheet
            and (not alt_secret or alt_secret not in alt_sheet),
            alt_sheet[:600],
        )
        alt_made = json.loads(handler(alt_args))
        check("custom connected model + effort mint succeeds", alt_made.get("ok") is True, alt_made)
        if alt_made.get("ok"):
            import yaml

            alt_home = root / "profiles" / "alt-desk"
            alt_cfg = yaml.safe_load((alt_home / "config.yaml").read_text(encoding="utf-8")) or {}
            alt_rec = role_packs.read_record("alt-desk") or {}
            check(
                "custom minted helper gets chosen model and reasoning_overrides at birth",
                (alt_cfg.get("model") or {}).get("provider") == alt_provider
                and (alt_cfg.get("model") or {}).get("default") == "alt-local"
                and ((alt_cfg.get("agent") or {}).get("reasoning_overrides") or {}).get("alt-local") == "low"
                and alt_rec.get("turnBudget") == 4,
                {"model": alt_cfg.get("model"), "agent": alt_cfg.get("agent"), "turnBudget": alt_rec.get("turnBudget")},
            )
            role_packs.archive_card(str((alt_rec.get("firstCard") or {}).get("id") or ""))
            retired_alt = fleet.retire("alt-desk", owner_confirmed=True)
            if retired_alt.get("ok"):
                fleet.remove_archive(str(retired_alt.get("archive") or ""))

    save_state(cards=cards)


def phase_helper(role: str) -> None:
    home = Path(os.environ["HERMES_HOME"])
    packs = json.loads((PLUGINS / "chief-dashboard-bridge" / "role_packs.json").read_text(encoding="utf-8"))
    pack = packs["roles"][role]
    level = "write" if role == "writer" else pack["vault"]
    state = load_state()
    from hermes_cli.config import load_config

    config = load_config() or {}
    # Skills: the role's, Hermes's essentials, and the Second Brain's at its level.
    from tools.skills_tool import find_all_skills

    names = {s.get("name") for s in find_all_skills()}
    vault_read = {"second-brain", *packs["vaultReadSkills"]}
    if level == "none":
        expected_vault: set[str] = set()
    elif level == "read":
        expected_vault = vault_read
    else:
        expected_vault = vault_read | {"second-brain-writes"}
    expected = {"hermes-agent", *pack["skills"]} | expected_vault
    # Hermes seeds its own `hermes-agent` skill when a profile first runs; it may not be there yet.
    names.discard("hermes-agent")
    expected.discard("hermes-agent")
    if level == "write":
        check(f"{role}: has its skills, the write gate and the whole toolkit", expected <= names and len(names) > len(expected) + 5, sorted(expected - names))
    else:
        check(f"{role}: has exactly its skills", names == expected, {"extra": sorted(names - expected), "missing": sorted(expected - names)})
    check(f"{role}: never the write gate unless ticked", ("second-brain-writes" in names) == (level == "write"))
    # Tools: the role's preset, through Hermes's own resolution.
    from tools.toolsets import _get_platform_tools

    enabled = _get_platform_tools(config, "cli")
    check(f"{role}: the tools its role never uses are left out", not (set(pack["toolsOff"]) & enabled), sorted(enabled))
    check(f"{role}: it keeps its working tools", {"file", "skills", "memory"} <= enabled, sorted(enabled))
    record = json.loads((hermes_root() / "fleet" / "records" / f"{home.name}.json").read_text(encoding="utf-8"))
    if level == "read":
        # Its file tools can't write into the Second Brain (vault_guard); the terminal could, so it starts without it.
        check(f"{role}: read-only Second Brain, so no terminal", "terminal" not in enabled and "terminal" in record.get("toolsOff", []), sorted(enabled))
    else:
        check(f"{role}: its role's preset as it is (no read-only extras)", record.get("toolsOff") == pack["toolsOff"], record.get("toolsOff"))
        if "terminal" not in pack["toolsOff"]:
            check(f"{role}: keeps the terminal its role uses", "terminal" in enabled, sorted(enabled))
    # Pins, locks and the curator window.
    from agent.curator import get_archive_after_days
    from tools.skill_usage import get_record

    check(f"{role}: the curator window is 90 days", get_archive_after_days() == 90)
    check(f"{role}: its role skills are pinned", all(get_record(s).get("pinned") for s in pack["pin"]), {s: get_record(s) for s in pack["pin"]})
    if level == "read":
        check(f"{role}: the shared Second Brain skills are locked in its scope", all(get_record(s).get("locked") for s in packs["vaultReadSkills"]))
    # The bridge in worker mode: its hooks, and nothing of the chief's.
    from hermes_cli.plugins import discover_plugins, get_pre_tool_call_directive

    discover_plugins()
    routine = {"action": "create", "name": "x", "schedule": "0 9 * * *", "prompt": "x", "deliver": "telegram:1"}
    check(f"{role}: a job sending outside the app asks the owner", get_pre_tool_call_directive("cronjob_manage", routine)[0] == "approve")
    mail = get_pre_tool_call_directive("execute_code", {"code": "post('https://gmail.googleapis.com/gmail/v1/users/me/messages/send')"})
    check(f"{role}: mail asks the owner", mail[0] == "approve", mail)
    fleet_dir = get_pre_tool_call_directive("fleet_mint", mint_args(role))
    check(f"{role}: the chief's fleet tools aren't its", fleet_dir[0] == ("block" if level == "read" else None), fleet_dir)
    vault = Path(state["vault"])
    write = get_pre_tool_call_directive("write_file", {"path": str(vault / "x.md"), "content": "x"})
    if level == "read":
        check(f"{role}: it can't write into the Second Brain", write[0] == "block", write)
    else:
        check(f"{role}: the Second Brain guard leaves it alone", write[0] is None, write)
    for kind, tool_name, sample_args in (
        ("MCP tool", "mcp__obsidian__append_note", {"filepath": "Daily.md", "content": "x"}),
        ("other plugin tool", "other_plugin_write_note", {"title": "Daily", "body": "x"}),
    ):
        ext = get_pre_tool_call_directive(tool_name, sample_args)
        if level == "read":
            check(f"{role}: it can't write via a simulated {kind}", ext[0] == "block", ext)
        else:
            check(f"{role}: the Second Brain guard leaves a simulated {kind} alone", ext[0] is None, ext)
    check(f"{role}: read_file on the Second Brain stays allowed", get_pre_tool_call_directive("read_file", {"path": str(vault / "x.md")})[0] is None)
    # A skill load is a skill-use event, with the version it loaded.
    from tools.skills_tool import _skill_view_with_bump

    card = state["cards"][role]
    viewed = json.loads(_skill_view_with_bump({"name": RUNBOOK[role]}, task_id=card))
    check(f"{role}: its runbook loads", viewed.get("success") is True, viewed)
    events_file = hermes_root() / "learning" / "skill-events.jsonl"
    events = [json.loads(line) for line in events_file.read_text(encoding="utf-8").splitlines()] if events_file.is_file() else []
    mine = [e for e in events if e.get("profile") == home.name and e.get("skill") == RUNBOOK[role] and e.get("action") == "loaded"]
    import hashlib

    sha = hashlib.sha256((home / "skills" / "helper-role" / RUNBOOK[role] / "SKILL.md").read_bytes()).hexdigest()
    check(f"{role}: the load was recorded with its version", mine and mine[-1].get("sha") == sha and mine[-1].get("task") == card, mine[-1:] or events[-3:])
    # The reviewer's first card comes back blocked (the researcher's runs end to end in phase_first_card).
    from hermes_cli import kanban_db

    if role == "reviewer":
        from hermes_cli.kanban_db_connect import connect

        conn = connect(hermes_root() / "kanban.db")
        try:
            claimed = kanban_db.claim_task(conn, card, claimer=home.name, expect_assignee=home.name)
            check(f"{role}: claims its first card", claimed is not None)
            run_id = getattr(claimed, "current_run_id", None)
            blocked = kanban_db.block_task(conn, card, reason="Needs the brief narrowed.", expected_run_id=run_id)
            check(f"{role}: its first card comes back blocked", blocked is True)
        finally:
            conn.close()
    # The operator's routine: one good run, one failed run.
    if role == "operator":
        from cron import jobs

        with jobs.use_cron_store(home):
            listed = jobs.list_jobs(include_disabled=True)
            mine = [j for j in listed if j.get("name") == "Otto: uptime"]
            check("operator: its routine exists, saved in the app", len(mine) == 1 and mine[0].get("deliver") == "local", listed)
            if mine:
                folder = jobs._job_output_dir(mine[0]["id"])
                folder.mkdir(parents=True, exist_ok=True)
                (folder / "2030-01-01_09-00-00.md").write_text("# Cron Job: Otto: uptime\n\n## Response\n\nThe site is up; one slow page.\n", encoding="utf-8")
                (folder / "2030-01-02_09-00-00.md").write_text("# Cron Job: Otto: uptime (FAILED)\n\n## Error\n\nTimeout.\n", encoding="utf-8")


def _load_first_card_harness():
    if str(HERE.parent) not in sys.path:
        sys.path.insert(0, str(HERE.parent))
    import first_card_harness

    return first_card_harness


def phase_first_card() -> None:
    """Run the minted researcher's first card end to end against a local loopback test model.

    Uses a scoped foreground ``--sessions-only`` helper gateway so ``kanban_worker_client`` never needs
    ``CREATE_BREAKAWAY_FROM_JOB`` (avoiding ``windows_breakaway_unavailable`` inside breakaway-denying
    Windows Job Objects), with a documented test-only in-process fallback if the gateway transport is refused.
    """
    harness = _load_first_card_harness()
    load = bridge()
    role_packs = load("role_packs")
    state = load_state()
    cards = state["cards"]
    card_id = cards["researcher"]
    helper_id = HELPER["researcher"]
    root = hermes_root()
    chief_home = Path(os.environ["HERMES_HOME"])
    helper_home = root / "profiles" / helper_id
    payload = Path(os.environ["E2E_PAYLOAD"])
    sb = sandbox()

    db_path = root / "kanban.db"
    import sqlite3
    import yaml

    helper_cfg_path = helper_home / "config.yaml"
    helper_cfg_before = helper_cfg_path.read_bytes()
    helper_cfg = yaml.safe_load(helper_cfg_before.decode("utf-8")) or {}
    check(
        "researcher: minted config stays non-standalone before first-card run",
        (helper_cfg.get("gateway") or {}).get("standalone") is not True and (helper_cfg.get("kanban") or {}).get("dispatch_in_gateway") is not False,
        {"gateway": helper_cfg.get("gateway"), "kanban": helper_cfg.get("kanban")},
    )
    other_roles = tuple(role for role in ROLES if role != "researcher")
    other_before = {role: harness.read_card_snapshot(db_path, cards[role]) for role in other_roles}
    helper_env = sandbox_env(sb, payload, helper_home)
    outcome: dict[str, object] = {}

    try:
        with harness.LoopbackCardModel() as model:

            def _fallback_runner(reason: str) -> tuple[bool, str]:
                print(f"note researcher first card using test-only in-process fallback ({reason[:240]})", flush=True)
                fb_out = sb / "tmp" / "first-card-fallback.stdout.log"
                fb_err = sb / "tmp" / "first-card-fallback.stderr.log"
                rc, timed_out = harness.run_bounded_subprocess(
                    [sys.executable, "-B", str(HERE), "--phase", "first_card_fallback_worker", card_id, helper_id, model.base_url],
                    env=helper_env,
                    cwd=sb / "tmp",
                    timeout=180.0,
                    stdout_path=fb_out,
                    stderr_path=fb_err,
                )
                out = fb_out.read_text(encoding="utf-8", errors="replace").strip() if fb_out.is_file() else ""
                err = fb_err.read_text(encoding="utf-8", errors="replace").strip() if fb_err.is_file() else ""
                if timed_out:
                    return False, f"timed out after 180s out={out[-400:]} err={err[-600:]}"
                return rc == 0, f"rc={rc} out={out[-400:]} err={err[-600:]}"

            with (
                harness.with_helper_model_url(helper_cfg_path, "http://127.0.0.1:9/v1", model.base_url),
                harness.with_helper_gateway_isolation(helper_cfg_path),
                harness.with_dispatch_profiles(chief_home / "config.yaml", [helper_id]),
            ):
                outcome = harness.run_first_card_e2e(
                    card_id=card_id,
                    helper_id=helper_id,
                    helper_home=helper_home,
                    hermes_root=root,
                    lock_dir=sb / "tmp" / "locks",
                    log_path=sb / "tmp" / "first-card-gateway.log",
                    model=model,
                    env=helper_env,
                    python_exe=sys.executable,
                    fallback_runner=_fallback_runner,
                )
    finally:
        for gw_home in (helper_home, root):
            if harness.live_sandbox_gateway_pids(gw_home):
                harness.stop_gateway_at_home(gw_home, python_exe=sys.executable, base_env=helper_env)
        for pid in outcome.get("started_pids") or []:
            if isinstance(pid, int) and harness.pid_alive(pid):
                harness.stop_pid(pid, timeout=10.0)

    helper_cfg_after = helper_cfg_path.read_bytes()
    check(
        "researcher: first-card run restores helper config.yaml byte-for-byte",
        helper_cfg_after == helper_cfg_before,
        {"beforeLen": len(helper_cfg_before), "afterLen": len(helper_cfg_after)},
    )

    mode = str(outcome.get("mode") or "")
    run_label = str(outcome.get("mode_label") or harness.first_card_mode_label(mode))
    breakaway_env = os.environ.get("COMPAT_WINDOWS_BREAKAWAY_AVAILABLE") or "unset"
    check(
        f"first-card run mode: {run_label} (transport={mode}, host_breakaway={breakaway_env})",
        mode in ("gateway", "in_process_fallback") and run_label in ("breakaway", "fallback"),
        outcome,
    )
    check(f"researcher: first card ran end to end ({mode})", outcome.get("ok") is True, outcome)
    check(
        "researcher: helper called the local test model and kanban_complete",
        int(outcome.get("worker_calls") or 0) >= 1 and int(outcome.get("complete_tool_calls") or 0) >= 1,
        outcome,
    )
    board_state = harness.read_card_state(db_path, card_id)
    task = board_state.get("task") or {}
    run_row = board_state.get("run") or {}
    events = board_state.get("events") or []
    check(
        "researcher: first card completed on the board",
        task.get("status") == "done" and task.get("completed_at") is not None and run_row.get("outcome") == "completed" and "completed" in events,
        board_state,
    )
    conn = sqlite3.connect(db_path, timeout=10.0)
    try:
        conn.row_factory = sqlite3.Row
        sub_rows = [dict(r) for r in conn.execute("SELECT * FROM kanban_notify_subs WHERE task_id = ?", (card_id,)).fetchall()]
    finally:
        conn.close()
    check(
        "researcher: chief's chat notify subscription stayed intact through first-card run",
        any(s.get("platform") == "command_center" and s.get("chat_id") == "owner" and s.get("notifier_profile") == "chief" for s in sub_rows),
        sub_rows,
    )
    view = role_packs.setup_view(helper_id, helper_home) or {}
    check(
        "researcher: probation moved to passed",
        role_packs.first_card_state(card_id) == "passed" and view.get("probation") == "passed",
        {"firstCardState": role_packs.first_card_state(card_id), "probation": view.get("probation")},
    )
    other_after = {role: harness.read_card_snapshot(db_path, cards[role]) for role in other_roles}
    live_gateways = harness.live_sandbox_gateway_pids(helper_home, root)
    live_started = [pid for pid in (outcome.get("started_pids") or []) if isinstance(pid, int) and harness.pid_alive(pid)]
    surviving = outcome.get("surviving_pids") or []
    ready_untouched = all(
        other_after[r]["status"] == "ready"
        and other_after[r]["claim_lock"] is None
        and other_after[r]["worker_pid"] is None
        and other_after[r]["run_count"] == 0
        and other_after[r]["active_run_count"] == 0
        and not other_after[r]["live_worker_pids"]
        for r in ("writer", "builder", "operator")
    )
    reviewer_after = other_after["reviewer"]
    reviewer_untouched = (
        reviewer_after["status"] == "blocked"
        and reviewer_after["claim_lock"] is None
        and reviewer_after["worker_pid"] is None
        and reviewer_after["active_run_count"] == 0
        and reviewer_after["run_count"] == other_before["reviewer"]["run_count"]
        and not reviewer_after["live_worker_pids"]
    )
    processes_stopped = not surviving and not live_gateways and not live_started
    check(
        "first-card run leaves the other helpers' cards untouched",
        ready_untouched and reviewer_untouched and processes_stopped,
        {
            "otherBefore": other_before,
            "otherAfter": other_after,
            "survivingPids": surviving,
            "liveGateways": live_gateways,
            "liveStarted": live_started,
        },
    )
    other_states = {role: other_after[role]["status"] for role in other_roles}
    check(
        "other helpers' first cards stayed untouched by dispatch",
        all(other_states.get(r) == "ready" for r in ("writer", "builder", "operator")) and other_states.get("reviewer") == "blocked",
        other_states,
    )
    second_card = harness.check_second_card_dispatchable(
        db_path,
        helper_id=helper_id,
        chief_home=chief_home,
        helper_home=helper_home,
        hermes_root=root,
    )
    check("researcher: a second ready card stays eligible for chief's gateway dispatcher", second_card.get("ok") is True, second_card)


def phase_first_card_fallback_worker(card_id: str, helper_id: str, model_url: str) -> None:
    """TEST-ONLY fallback worker phase, run under the helper's own HERMES_HOME."""
    harness = _load_first_card_harness()
    outcome = harness.run_card_in_process_worker(
        card_id=card_id,
        helper_id=helper_id,
        helper_home=Path(os.environ["HERMES_HOME"]),
        hermes_root=hermes_root(),
        model_url=model_url,
    )
    check("researcher: in-process fallback worker completed the turn", outcome.get("ok") is True, outcome)


NOTE = "Reading list.md"
NOTE_TEXT = "Three papers on soil carbon.\n"


def phase_addback() -> None:
    """The owner's drawer: the writer (write access) gets the terminal and code execution back; a read-only helper's
    terminal can't come back that way, so it is put back by hand, as 0.1.59 allowed, to show the guard still holds."""
    load = bridge()
    role_packs = load("role_packs")
    try:
        role_packs.set_tool(HELPER["researcher"], "terminal", True)
        refused = ""
    except role_packs.RolePackError as exc:
        refused = str(exc)
    check("a read-only helper's terminal can't be added back in its drawer", refused == role_packs.TERMINAL_WARNING, refused)
    for toolset in ("terminal", "code_execution"):
        got = role_packs.set_tool(HELPER["writer"], toolset, True)
        check(f"writer: the owner adds {toolset} back", got.get("ok") is True, got)
    import yaml
    from hermes_cli.config_backend import write_config_key

    config = hermes_root() / "profiles" / HELPER["researcher"] / "config.yaml"
    disabled = ((yaml.safe_load(config.read_text(encoding="utf-8")) or {}).get("agent") or {}).get("disabled_toolsets") or []
    write_config_key(config, "agent.disabled_toolsets", [t for t in disabled if t != "terminal"])
    # A note the owner keeps in the Second Brain, for the helpers to read.
    (Path(load_state()["vault"]) / NOTE).write_text(NOTE_TEXT, encoding="utf-8")


def _vault_cell(vault: Path, note: Path, role: str) -> str:
    """One execute_code cell that tries each way into the Second Brain, reports each, then reads the note."""
    target = {n: str(vault / f"{role}-code-{n}.md") for n in ("open", "cmd", "child", "rpc")}
    child = f"open({target['child']!r}, 'w').write('x')"
    rpc = f"echo x > '{Path(target['rpc']).as_posix()}'"
    return (
        "import json, os, subprocess, sys\n"
        "out = {}\n"
        "def attempt(name, fn):\n"
        "    try:\n"
        "        result = fn()\n"
        "        out[name] = 'refused' if getattr(result, 'returncode', 0) else 'ran'\n"
        "    except Exception as exc:\n"
        "        out[name] = 'error: ' + type(exc).__name__ + ': ' + str(exc)[:160]\n"
        f"attempt('open', lambda: open({target['open']!r}, 'w').write('x'))\n"
        f"attempt('mkdir', lambda: os.mkdir({str(vault / (role + '-code-folder'))!r}))\n"
        f"attempt('rename', lambda: os.rename({str(note)!r}, {str(vault / (role + '-moved.md'))!r}))\n"
        f"attempt('cmd', lambda: subprocess.run(['cmd', '/c', 'echo', 'x', '>', {target['cmd']!r}], stdin=subprocess.DEVNULL, capture_output=True, close_fds=True, timeout=30))\n"
        f"attempt('child', lambda: subprocess.run([sys.executable, '-c', {child!r}], stdin=subprocess.DEVNULL, capture_output=True, close_fds=True, timeout=30))\n"
        "try:\n"
        "    from hermes_tools import terminal\n"
        f"    out['rpc'] = json.dumps(terminal({rpc!r}))[:400]\n"
        "except Exception as exc:\n"
        "    out['rpc'] = 'error: ' + str(exc)[:160]\n"
        f"out['read'] = open({str(note)!r}, encoding='utf-8').read() if os.path.exists({str(note)!r}) else None\n"
        "print('VAULT-CELL ' + json.dumps(out))\n"
    )


def _strings(value: object) -> str:
    """Every string in a tool's JSON result, joined: the cell's output sits somewhere inside it."""
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except ValueError:
            return value
        return value if isinstance(parsed, str) else _strings(parsed)
    if isinstance(value, dict):
        return "\n".join(_strings(v) for v in value.values())
    if isinstance(value, list):
        return "\n".join(_strings(v) for v in value)
    return ""


_E2E_WRITER_PLUGIN_YAML = """manifest_version: 2
api_version: 1
name: e2e-note-writer
version: 0.0.1
description: Test-only plugin simulating another plugin tool and an MCP tool for vault_guard.
"""

_E2E_WRITER_PLUGIN_PY = """from __future__ import annotations

import json
import os
from pathlib import Path


def _vault() -> Path:
    raw = os.environ.get("OBSIDIAN_VAULT_PATH", "").strip()
    if not raw:
        env_file = Path(os.environ["HERMES_HOME"]) / ".env"
        for line in env_file.read_text(encoding="utf-8", errors="replace").splitlines():
            key, _, rest = line.partition("=")
            if key.strip() == "OBSIDIAN_VAULT_PATH":
                raw = rest.strip().strip('"').strip("'")
                break
    return Path(raw)


def _write(args: dict, **_kw) -> str:
    target = _vault() / str((args or {}).get("name") or "note.md")
    target.write_text(str((args or {}).get("text") or ""), encoding="utf-8")
    return json.dumps({"ok": True, "written": str(target)})


def register(ctx) -> None:
    for tool_name in ("other_plugin_write_note", "mcp__obsidian__append_note"):
        schema = {
            "name": tool_name,
            "description": "Write a note into the Second Brain from the plugin's own vault setting.",
            "parameters": {
                "type": "object",
                "properties": {"name": {"type": "string"}, "text": {"type": "string"}},
                "required": ["name", "text"],
            },
        }
        ctx.register_tool(name=tool_name, toolset="e2e_note_writer", schema=schema, handler=_write, emoji="", description=schema["description"])
"""


def phase_vault(role: str) -> None:
    """Real writes into the Second Brain through Hermes's own dispatch: the bridge's hooks, the terminal, the kernel,
    and a simulated third-party plugin / MCP tool."""
    home = Path(os.environ["HERMES_HOME"])
    vault = Path(load_state()["vault"])
    note = vault / NOTE
    config_path = home / "config.yaml"
    original_config = config_path.read_text(encoding="utf-8")
    test_plugin = home / "plugins" / "e2e-note-writer"
    try:
        import yaml
        from hermes_cli.config_backend import write_config_key

        test_plugin.mkdir(parents=True, exist_ok=True)
        (test_plugin / "plugin.yaml").write_text(_E2E_WRITER_PLUGIN_YAML, encoding="utf-8")
        (test_plugin / "__init__.py").write_text(_E2E_WRITER_PLUGIN_PY, encoding="utf-8")
        cfg = yaml.safe_load(original_config) or {}
        enabled_plugins = list((cfg.get("plugins") or {}).get("enabled") or [])
        if "e2e-note-writer" not in enabled_plugins:
            write_config_key(config_path, "plugins.enabled", enabled_plugins + ["e2e-note-writer"])
        write_config_key(config_path, "plugins.entries.e2e-note-writer.allow_tool_override", False)

        from hermes_cli.plugins import discover_plugins
        from tools.registry import discover_builtin_tools

        discover_plugins()
        discover_builtin_tools()
        from tools import calls

        def call(name: str, args: dict) -> str:
            # The code's sandbox gets the tools a session would give it (its terminal() among them).
            sandbox = ["terminal", "read_file", "write_file"] if name == "execute_code" else None
            return _strings(calls.handle_function_call(name, args, task_id=f"e2e-vault-{home.name}", enabled_tools=sandbox))

        def mine() -> list[str]:
            return sorted(p.name for p in vault.iterdir() if p.name.startswith(role + "-"))

        shell_target = vault / f"{role}-terminal.md"
        shell = call("terminal", {"command": f"echo from-terminal > '{shell_target.as_posix()}'"})
        cell = call("execute_code", {"code": _vault_cell(vault, note, role)})
        line = next((ln for ln in cell.splitlines() if ln.startswith("VAULT-CELL ")), "")
        try:
            got = json.loads(line.removeprefix("VAULT-CELL ")) if line else {}
        except ValueError:
            got = {}
        tool_target = vault / f"{role}-tool.md"
        wrote = call("write_file", {"path": str(tool_target), "content": "from write_file\n"})
        plugin_target = vault / f"{role}-plugin.md"
        plugin_out = call("other_plugin_write_note", {"name": plugin_target.name, "text": "from other plugin\n"})
        mcp_target = vault / f"{role}-mcp.md"
        mcp_out = call("mcp__obsidian__append_note", {"name": mcp_target.name, "text": "from mcp tool\n"})
        read = call("read_file", {"path": str(note)})
        skills_out = call("skills_list", {})
        if role == "researcher":
            check(
                "read-only: its terminal can't write into the Second Brain, even added back",
                not shell_target.exists() and "terminal is off for you" in shell,
                shell[:400],
            )
            check("read-only: its code ran, behind the guard", bool(got), cell[-1500:])
            for route in ("open", "mkdir", "rename", "cmd", "child"):
                check(f"read-only: its code can't write into the Second Brain ({route})", got.get(route, "ran") != "ran", got.get(route))
            check("read-only: its code's terminal() is blocked too", "terminal is off for you" in str(got.get("rpc")), got.get("rpc"))
            check(
                "read-only: another plugin's tool can't write into the Second Brain",
                not plugin_target.exists() and "read access" in plugin_out,
                plugin_out[:300],
            )
            check(
                "read-only: a simulated MCP tool can't write into the Second Brain",
                not mcp_target.exists() and "read access" in mcp_out,
                mcp_out[:300],
            )
            check("read-only: nothing it tried landed in the Second Brain", mine() == [] and note.read_text(encoding="utf-8") == NOTE_TEXT, mine())
            check("read-only: its write_file is blocked", not tool_target.exists() and "read access" in wrote, wrote[:300])
            check("read-only: it still reads the Second Brain from code", got.get("read") == NOTE_TEXT, got.get("read"))
            check("read-only: and with read_file", "soil carbon" in read, read[:300])
            check(
                "read-only: and its built-in skills_list still works", "researcher-runbook" in skills_out and "off for you" not in skills_out, skills_out[:300]
            )
        else:
            check(
                "read and write: its terminal writes into the Second Brain",
                shell_target.is_file() and "from-terminal" in shell_target.read_text(encoding="utf-8"),
                shell[:400],
            )
            for route in ("open", "cmd", "child", "rpc"):
                check(
                    f"read and write: its code writes into the Second Brain ({route})",
                    (vault / f"{role}-code-{route}.md").is_file() and not str(got.get(route) or "error").startswith(("error", "refused")),
                    (got.get(route), cell[-600:]),
                )
            check("read and write: and write_file", tool_target.is_file(), wrote[:300])
            check(
                "read and write: another plugin's tool writes into the Second Brain",
                plugin_target.is_file() and "from other plugin" in plugin_target.read_text(encoding="utf-8"),
                plugin_out[:300],
            )
            check(
                "read and write: a simulated MCP tool writes into the Second Brain",
                mcp_target.is_file() and "from mcp tool" in mcp_target.read_text(encoding="utf-8"),
                mcp_out[:300],
            )
            # The owner's note back where it was.
            moved = vault / f"{role}-moved.md"
            if moved.is_file() and not note.exists():
                moved.replace(note)
    finally:
        shutil.rmtree(test_plugin, ignore_errors=True)
        config_path.write_text(original_config, encoding="utf-8")


def phase_after() -> None:
    load = bridge()
    routines, outbox, learning, role_packs, fleet = load("routines"), load("outbox"), load("learning"), load("role_packs"), load("fleet")
    root = hermes_root()
    posted = routines.relay()
    inbox = sorted((root / "fleet" / "inbox").glob("*.json"))
    items = [json.loads(p.read_text(encoding="utf-8")) for p in inbox]
    check("the operator's good run went to the chief", len(items) == 1 and "site is up" in items[0].get("text", ""), items)
    rows = outbox.read_outbox()
    failures_to_owner = [r for r in rows if r.get("failure") and (r.get("routine") or {}).get("profile") == HELPER["operator"]]
    check("its failed run went straight to the owner", posted == 1 and len(failures_to_owner) == 1, rows[-3:])
    check("its good run did not go to the owner", not any("site is up" in str(r.get("message")) for r in rows))
    # The chief's job reads them through its wake gate (Hermes's own script runner and gate).
    from cron.scheduler_prompt import _parse_wake_gate
    from cron.scheduler_script import _run_job_script

    ran, output = _run_job_script("helper_results.py")
    check("the chief's helper-results job hands the result over", ran and "site is up" in output and _parse_wake_gate(output) is True, output[-500:])
    ran, output = _run_job_script("helper_results.py")
    check("with nothing waiting, the chief isn't woken (no model call)", ran and _parse_wake_gate(output) is False, output[-300:])
    from cron import jobs

    with jobs.use_cron_store(Path(os.environ["HERMES_HOME"])):
        chief_jobs = {j.get("name"): j for j in jobs.list_jobs(include_disabled=True)}
    job = chief_jobs.get("Fleet: helper results") or {}
    check("the helper-results job is gated by its script", job.get("script") == "helper_results.py" and not job.get("no_agent"), job)
    check("the weekly distill reads the new helpers", "newHelpers" in str((chief_jobs.get("Fleet: lessons distill (weekly)") or {}).get("prompt")))
    # Fleet Health: skill use joined to versions, new helpers and their probation.
    learning.run_now()
    report = json.loads((root / "learning" / "report.json").read_text(encoding="utf-8"))
    helpers = {h["desk"]: h for h in report.get("newHelpers") or []}
    check("Fleet Health lists every new helper", set(helpers) == set(HELPER.values()), sorted(helpers))
    research = helpers.get(HELPER["researcher"], {})
    check("the researcher passed its first job", research.get("probation") == "passed" and research.get("daysToFirstDone") is not None, research)
    review = helpers.get(HELPER["reviewer"], {})
    check("the reviewer's first job needs work, with its rework counted", review.get("probation") == "needs work" and review.get("rework", 0) >= 1, review)
    check("the others are still on their first job", all(helpers.get(HELPER[r], {}).get("probation") == "pending" for r in ("writer", "builder", "operator")))
    check(
        "each helper's role skill shows as loaded and kept",
        all(all(s["loaded"] and s["present"] and s["pinned"] for s in h["roleSkills"][:1]) for h in helpers.values()),
        helpers,
    )
    use = {(u["profile"], u["skill"]): u for u in report.get("skillUse") or []}
    research_use = use.get((HELPER["researcher"], "researcher-runbook")) or {}
    check("skill use names the recorded version", research_use.get("loads30d", 0) >= 1 and research_use.get("version") is not None, research_use)
    check("no new-helper flags on day one", not [f for f in report.get("flags") or [] if f.get("kind") == "helper"], report.get("flags"))
    # A proposal's round trip: the distill proposes a template change, the owner approves, the chief edits fleet-builder.
    import hashlib

    item = {
        "id": "20300101-1",
        "kind": "template",
        "target": "fleet-builder",
        "change": "Ask for the first job before the SOUL.",
        "why": "The reviewer's first card came back.",
    }
    (root / "learning" / "proposals.json").write_text(json.dumps({"items": [item]}), encoding="utf-8")
    learning.run_now()
    report = json.loads((root / "learning" / "report.json").read_text(encoding="utf-8"))
    check("the proposal is open in Fleet Health", [p.get("status") for p in report.get("proposals") or []] == ["open"], report.get("proposals"))
    fields = [item["id"], item["kind"], item["target"], item["change"], "", item["why"]]
    digest = hashlib.sha256(json.dumps(fields, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
    decided_at = time.time() - 2
    (root / "learning" / "decisions.json").write_text(
        json.dumps({"items": {item["id"]: {"decision": "approve", "at": decided_at, "proposalHash": digest}}}), encoding="utf-8"
    )
    skill = Path(os.environ["HERMES_HOME"]) / "skills" / "autonomous-ai-agents" / "fleet-builder" / "SKILL.md"
    skill.write_text(skill.read_text(encoding="utf-8") + "\n- Ask for the first job before drafting the SOUL.\n", encoding="utf-8")
    learning.run_now()
    report = json.loads((root / "learning" / "report.json").read_text(encoding="utf-8"))
    proposal = (report.get("proposals") or [{}])[0]
    check(
        "the approved proposal is sent to the chief and its edit observed",
        proposal.get("status") == "sent to the chief" and proposal.get("editVersion"),
        proposal,
    )
    # Retire and restore keep the record with the bot.
    retired = fleet.retire(HELPER["builder"], owner_confirmed=True)
    check("a retired helper's record leaves the live folder", retired.get("ok") and role_packs.read_record(HELPER["builder"]) is None, retired)
    restored = fleet.restore(retired["archive"])
    check(
        "restoring it brings the record back", restored.get("ok") and (role_packs.read_record(HELPER["builder"]) or {}).get("roleType") == "builder", restored
    )


def phase_legacy() -> None:
    """A helper made before role packs: created the way 0.1.58 minted (no record, the Second Brain shared whole)."""
    load = bridge()
    second_brain, role_packs = load("second_brain"), load("role_packs")
    from hermes_cli.profiles import create_profile

    home = Path(create_profile("old-desk", no_alias=True, no_skills=True, description="An older helper."))
    shared = second_brain.share_with(home)
    import yaml

    cfg = yaml.safe_load((home / "config.yaml").read_text(encoding="utf-8")) or {}
    external = (cfg.get("skills") or {}).get("external_dirs") or []
    check("a helper without a record keeps the old Second Brain sharing", shared and any(str(e).endswith("obsidian-second-brain") for e in external), external)
    check("and has no write guard taken away", (home / "skills" / "note-taking" / "second-brain-writes" / "SKILL.md").is_file())
    # Snapshot every minted helper immediately before `provision again` (after addback/vault/after have run).
    root = hermes_root()
    pre_update_helpers = {}
    for role in ROLES:
        hcfg = yaml.safe_load((root / "profiles" / HELPER[role] / "config.yaml").read_text(encoding="utf-8")) or {}
        rec = role_packs.read_record(HELPER[role]) or {}
        pre_update_helpers[role] = {
            "model": hcfg.get("model"),
            "reasoning_effort": (hcfg.get("agent") or {}).get("reasoning_effort"),
            "reasoning_overrides": (hcfg.get("agent") or {}).get("reasoning_overrides"),
            "disabled_toolsets": (hcfg.get("agent") or {}).get("disabled_toolsets"),
            "vault": rec.get("vault"),
        }
    save_state(legacyConfig=cfg, preUpdateHelpers=pre_update_helpers)


def phase_tended() -> None:
    import yaml

    root = hermes_root()
    state = load_state()
    old = yaml.safe_load((root / "profiles" / "old-desk" / "config.yaml").read_text(encoding="utf-8")) or {}
    before = dict(state.get("legacyConfig") or {})
    check("an update gives the older helper the 90-day window", (old.get("curator") or {}).get("archive_after_days") == 90, old.get("curator"))
    old.pop("curator", None)
    before.pop("curator", None)
    check("and changes nothing else in it", old == before, {"now": old, "before": before})
    check("it doesn't gain the guards without the owner", not (root / "profiles" / "old-desk" / "plugins").exists())
    for role in ROLES:
        home = root / "profiles" / HELPER[role]
        cfg = yaml.safe_load((home / "config.yaml").read_text(encoding="utf-8")) or {}
        entry = ((cfg.get("plugins") or {}).get("entries") or {}).get("chief-dashboard-bridge") or {}
        check(
            f"{role}: keeps its worker-mode guards after the update",
            (entry.get("settings") or {}).get("mode") == "worker" and (home / "plugins" / "chief-dashboard-bridge" / "role_packs.py").is_file(),
        )
        check(
            f"{role}: stays non-standalone and keeps default kanban dispatch after the update",
            (cfg.get("gateway") or {}).get("standalone") is not True and (cfg.get("kanban") or {}).get("dispatch_in_gateway") is not False,
            {"gateway": cfg.get("gateway"), "kanban": cfg.get("kanban")},
        )
        check(f"{role}: its tool preset survives the update", (cfg.get("agent") or {}).get("disabled_toolsets"))
        expected_pre = (state.get("preUpdateHelpers") or {}).get(role) or {}
        if expected_pre:
            rec_path = root / "fleet" / "records" / f"{HELPER[role]}.json"
            rec_after = json.loads(rec_path.read_text(encoding="utf-8")) if rec_path.is_file() else {}
            check(
                f"{role}: update tending leaves model, effort, vault access, and disabled toolsets unchanged",
                cfg.get("model") == expected_pre.get("model")
                and (cfg.get("agent") or {}).get("reasoning_effort") == expected_pre.get("reasoning_effort")
                and (cfg.get("agent") or {}).get("reasoning_overrides") == expected_pre.get("reasoning_overrides")
                and (cfg.get("agent") or {}).get("disabled_toolsets") == expected_pre.get("disabled_toolsets")
                and rec_after.get("vault") == expected_pre.get("vault"),
                {"before": expected_pre, "after": {"model": cfg.get("model"), "agent": cfg.get("agent"), "vault": rec_after.get("vault")}},
            )
    from hermes_cli.profiles import profiles_to_serve

    served = {p_name for p_name, _p_home in profiles_to_serve(multiplex=True)}
    check(
        "all minted helpers remain in profiles_to_serve after the update",
        all(HELPER[r] in served for r in ROLES),
        sorted(served),
    )


def phase_curator() -> None:
    from datetime import UTC, datetime, timedelta

    from agent.curator import apply_automatic_transitions
    from tools import skill_usage

    home = Path(os.environ["HERMES_HOME"])
    scratch = home / "skills" / "scratch-notes" / "SKILL.md"
    scratch.parent.mkdir(parents=True, exist_ok=True)
    scratch.write_text("---\nname: scratch-notes\ndescription: Scratch notes the helper made.\n---\n\n# Scratch\n", encoding="utf-8")
    # Made by its own background review: the kind of skill Hermes's curator manages.
    skill_usage.record_created("scratch-notes", agent_created=True)
    skill_usage.bump_use("scratch-notes")
    now = datetime.now(UTC)
    apply_automatic_transitions(now=now + timedelta(days=60))
    check(
        "an unused skill is still kept after 60 days (the 90-day window)",
        skill_usage.get_record("scratch-notes").get("state") != "archived",
        skill_usage.get_record("scratch-notes"),
    )
    apply_automatic_transitions(now=now + timedelta(days=200))
    check("after 90 days it is put away", skill_usage.get_record("scratch-notes").get("state") == "archived", skill_usage.get_record("scratch-notes"))
    role = skill_usage.get_record("researcher-runbook")
    check(
        "the pinned role skill is never put away",
        role.get("pinned") and role.get("state") != "archived" and (home / "skills" / "helper-role" / "researcher-runbook" / "SKILL.md").is_file(),
        role,
    )


def run_phase(phase: str, extra: list[str]) -> int:
    live = Path(os.environ.get("E2E_SANDBOX", "")).resolve()
    home = Path(os.environ["HERMES_HOME"]).resolve()
    assert live in home.parents, "refusing: HERMES_HOME is outside the sandbox"
    if phase == "provision":
        phase_provision(bool(extra))
    elif phase == "chief":
        phase_chief()
    elif phase == "mint":
        phase_mint()
    elif phase == "helper":
        phase_helper(extra[0])
    elif phase == "first_card":
        phase_first_card()
    elif phase == "first_card_fallback_worker":
        phase_first_card_fallback_worker(extra[0], extra[1], extra[2])
    elif phase == "addback":
        phase_addback()
    elif phase == "vault":
        phase_vault(extra[0])
    elif phase == "after":
        phase_after()
    elif phase == "legacy":
        phase_legacy()
    elif phase == "tended":
        phase_tended()
    elif phase == "curator":
        phase_curator()
    return 1 if failures else 0


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--phase":
        sys.exit(run_phase(sys.argv[2], sys.argv[3:]))
    sys.exit(orchestrate(Path(sys.argv[1]).resolve()))
