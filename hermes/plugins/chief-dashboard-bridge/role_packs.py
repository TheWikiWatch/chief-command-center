"""What a new helper gets at birth, by role type (contract `chief.role_packs.v1`).

`role_packs.json` holds one pack per role type (researcher, writer, builder, operator, reviewer): the app's runbook
skills for the role (installed into the helper's own skills and pinned against the curator), its Second Brain access
(none, read; write only when the owner ticked it on the approval sheet), the toolsets the role never uses (left out
through Hermes's `agent.disabled_toolsets`; the owner adds any back in the helper's drawer), whether it may have a
routine, and the curator window (90 days). `fleet.mint` calls `setup()` after Hermes made the profile:

- the role skills, recorded in the helper's `skills/.chief-bundled.json` (Fleet Health knows them as the app's writes);
- the Second Brain at the pack's level (`second_brain.share_with`), with the shared skills locked in the helper's
  scope so its own background review can't rewrite the chief's copies;
- the pins (`tools.skill_usage.set_pinned` in the helper's scope) and `curator.archive_after_days`;
- the tool preset (`agent.disabled_toolsets`);
- the bridge plugin in **worker mode** (`plugins.entries.chief-dashboard-bridge.settings.mode: worker`): the mail
  and routine guards and the skill-use observer in the helper's own runs, nothing else;
- an operator's routine (saved `local`; its results reach the chief through the routine relay).

Then the first card (Hermes kanban, `goal_mode` with a bounded turn budget, acceptance checks, and Chief's chat
notification subscription) and the mint record
`<root>/fleet/records/<id>.json`: who, when, the SOUL's sha-256, the template and pack versions, the acceptance checks,
the owner's approval, and `written`, every file and setting the mint wrote. `undo_setup()` takes those back out, and
retiring a bot moves the record into its archive sidecar, so removing or reverting a helper leaves nothing behind.

Nothing here widens a permission: approvals stay Hermes's (smart; cron and unattended deny), and every step either
narrows what the helper can do or records what it already had.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import time
from functools import lru_cache
from pathlib import Path
from typing import Any

from . import data, persona
from .util import subdict, sublist, write_json_atomic

logger = logging.getLogger("chief-dashboard-bridge")

CONTRACT = "chief.role_packs.v1"
_HERE = Path(__file__).resolve().parent
PACKS_FILE = _HERE / "role_packs.json"
ROLE_SKILLS = _HERE / "role_skills"
PLUGIN_NAME = "chief-dashboard-bridge"
ROLE_CATEGORY = "helper-role"
VAULT_LEVELS = ("none", "read", "write")
ESSENTIAL_SKILLS = ("hermes-agent",)  # Hermes seeds these into a profile when it first runs, even one made with no skills
RECORD_SCHEMA = 1
WORKER_MODE = "worker"
FIRST_CARD_MAX_TURNS = 8
FIRST_CARD_MAX_TURNS_CAP = 12
SOUL_MAX_CHARS = 6_000
_SKIP_COPY = ("__pycache__", ".token", "*.tmp", "*.pyc")
_SKILL_REF = re.compile(r"\bskills?\s+`([a-z0-9][a-z0-9._-]{1,63})`|`([a-z0-9][a-z0-9._-]{1,63})`\s+skill\b", re.I)
_HEADING = re.compile(r"^#{1,3}\s+(.+?)\s*#*\s*$", re.M)
_BULLET_PREFIX = re.compile(r"^(?:[-*•]|\d+[.)])\s+")
_MARKDOWN_EMPHASIS = re.compile(r"\*\*|__")
_SENTENCE_SPLIT = re.compile(r"[.!?;]+")
_BULLET_SENTENCE_SPLIT = re.compile(r"[.!?]+")
_CONDITIONAL_PREFIX = re.compile(r"^(?:if|when|while|whenever|where|after|before|once|as\s+long\s+as)\b[^,]{0,140},\s*", re.I)
_HYPOTHETICAL_PREFIX = re.compile(
    r"^(?:if\b|(?:when|whenever)\b[^,]{0,140}\b(?:asked|told|requested|prompted|instructed|"
    r"need|needs|needed|needing|require|requires|required|requiring|want|wants|wanting)\b)",
    re.I,
)
_NEGATION = re.compile(
    r"\b(?:"
    r"never|not|no|none|neither|nor|without|avoid|avoiding|"
    r"don't|dont|do\s+not|doesn't|doesnt|does\s+not|didn't|didnt|did\s+not|"
    r"can't|cant|cannot|can\s+not|couldn't|couldnt|could\s+not|"
    r"won't|wont|will\s+not|wouldn't|wouldnt|would\s+not|"
    r"shouldn't|shouldnt|should\s+not|mustn't|mustnt|must\s+not|"
    r"may\s+not|might\s+not|aren't|arent|isn't|isnt|"
    r"forbid|forbidden|prohibit|prohibited|refuse|refuses|refusing|"
    r"unable|disallow|disallowed|disable|disabled|lack|lacks|lacking|off[- ]limits|"
    r"instead\s+of|rather\s+than|stop|stops|stopping"
    r")\b",
    re.I,
)
_CONTRAST_RESET = re.compile(r"\b(?:but|however|yet|otherwise|instead(?!\s+of))\b", re.I)
_DELEGATED_TO_OTHER = re.compile(
    r"\b(?:the\s+chief|chief|the\s+owner|owner)\s+(?:(?:can|will|may|should|to)\s+(?:[a-z]+\s+){0,2})?$",
    re.I,
)
_LEAVE_BEFORE = re.compile(r"\b(?:leave|leaving|delegate|delegating|defer|deferring|hand\s+off|handing\s+off)\s+$", re.I)
_TO_OTHER_AFTER = re.compile(r"^\s+to\s+(?:the\s+)?(?:chief|owner)\b", re.I)
_TRAILING_OFF = re.compile(r"^\s+(?:is|are|stays?|remains?)\s+(?:off|disabled|unavailable|blocked|locked|not\s+available)\b", re.I)
_TOOL_USE_PATTERNS: dict[str, re.Pattern[str]] = {
    "terminal": re.compile(
        r"\b(?:"
        r"(?:run|running|execute|executing|invoke|invoking|call|calling|use|using|open|opening|launch|launching)\s+"
        r"(?:the\s+|a\s+|an\s+|your\s+)?"
        r"(?:`?terminal`?(?:\s+(?:tool|commands?|scripts?))?|"
        r"(?:shell|bash|powershell|cmd|cli|command[- ]line)\s+(?:commands?|scripts?|tools?)|"
        r"(?:shell|bash|powershell|command[- ]line)\b)"
        r"|(?:run|running|execute|executing)\s+(?:[^,.;]{1,60}?\s+)?(?:in|via|with|through|using)\s+"
        r"(?:the\s+|a\s+|your\s+)?(?:`?terminal`?|shell|bash|powershell|cmd|cli|command[- ]line)\b"
        r"|`terminal`\s+tool\b"
        r")",
        re.I,
    ),
    "browser": re.compile(
        r"\b(?:"
        r"(?:use|using|open|opening|call|calling|invoke|invoking|launch|launching)\s+(?:the\s+|a\s+|your\s+)?`?browser`?(?:\s+tool)?"
        r"|`?browser_(?:navigate|click|type|screenshot|snapshot)`?"
        r")\b",
        re.I,
    ),
    "code_execution": re.compile(
        r"\b(?:"
        r"(?:use|using|call|calling|invoke|invoking|run|running)\s+(?:the\s+|a\s+)?`?(?:execute_code|code_execution)`?(?:\s+tool)?"
        r"|(?:run|running|execute|executing)\s+(?:python\s+)?code\s+(?:with|via|using|in)\s+(?:`?execute_code`?|the\s+code\s+execution\s+tool)"
        r")\b",
        re.I,
    ),
    "computer_use": re.compile(
        r"\b(?:"
        r"(?:use|using|call|calling|invoke|invoking)\s+(?:the\s+)?`?computer_use`?(?:\s+tool)?"
        r"|(?:control|click|type\s+on)\s+(?:the\s+)?(?:desktop|screen)\s+(?:with|using)\s+computer\s+control"
        r")\b",
        re.I,
    ),
    "cronjob": re.compile(
        r"\b(?:"
        r"(?:use|using|call|calling|invoke|invoking)\s+(?:the\s+)?`?(?:cronjob|cronjob_manage|schedule_cronjob)`?(?:\s+tool)?"
        r"|(?:create|creating|schedule|scheduling|set\s+up)\s+(?:your\s+own\s+)?(?:cron\s*jobs?|scheduled\s+jobs?)"
        r")\b",
        re.I,
    ),
    "image_gen": re.compile(
        r"\b(?:use|using|call|calling|invoke|invoking)\s+(?:the\s+)?`?(?:image_gen|image_generate)`?(?:\s+tool)?\b",
        re.I,
    ),
    "tts": re.compile(
        r"\b(?:use|using|call|calling|invoke|invoking)\s+(?:the\s+)?`?(?:tts|text_to_speech)`?(?:\s+tool)?\b",
        re.I,
    ),
}
_VAULT_TARGET = r"(?:(?:the\s+)?owner'?s\s+|the\s+|your\s+)?(?:`?second\s+brain`?|(?:obsidian\s+)?vault)"
_VAULT_WRITE_VERBS = (
    r"(?:write|writing|edit|editing|create|creating|save|saving|update|updating|"
    r"modify|modifying|overwrite|overwriting|append|appending|delete|deleting|"
    r"file|filing|log|logging|put|putting|store|storing|add|adding|record|recording|maintain|maintaining)"
)
_VAULT_WRITE = re.compile(
    rf"\b{_VAULT_WRITE_VERBS}\s+"
    rf"(?:"
    rf"(?:(?!(?:links?|references?|pointers?|citations?)\s+to\b)[a-z0-9_'`-]+\s+){{0,5}}(?:to|into)\s+{_VAULT_TARGET}"
    rf"|(?:(?!(?:from|about|of|regarding|found|stored|kept|citing|quoting|referencing|grounded|based)\b)[a-z0-9_'`-]+\s+){{0,4}}(?:in|inside|within)\s+{_VAULT_TARGET}"
    rf"|{_VAULT_TARGET}(?:\s+(?:notes?|files?|pages?|docs?|documents?|entries|directly))?"
    rf")\b",
    re.I,
)
_VAULT_WRITE_SKILL_USE = re.compile(
    r"\b(?:use|using|load|loading|follow|following|run|running)\s+(?:the\s+)?(?:skill\s+)?`?second-brain-writes`?\b",
    re.I,
)
_VAULT_READ = re.compile(
    rf"\b(?:read|reading|search|searching|query|querying|check|checking|look\s+up|consult|consulting)\s+"
    rf"(?:(?:[a-z0-9_'`-]+\s+){{0,4}}(?:from|in|inside|within|of)\s+)?"
    rf"{_VAULT_TARGET}\b",
    re.I,
)


class RolePackError(ValueError):
    pass


# ---------------------------------------------------------------- the packs


@lru_cache(maxsize=1)
def packs() -> dict[str, Any]:
    return json.loads(PACKS_FILE.read_text(encoding="utf-8"))


def role_types() -> list[str]:
    return list(packs()["roles"])


def pack(role_type: str) -> dict[str, Any]:
    key = str(role_type or "").strip().lower()
    roles = packs()["roles"]
    if key not in roles:
        raise RolePackError(f"Pick a role type: {', '.join(roles)}.")
    return {"type": key, **roles[key]}


def toolset_label(name: str) -> str:
    return str(subdict(packs(), "toolsetLabels").get(name) or name)


# A read-only helper can't write into the Second Brain (vault_guard.py): its file tools are blocked there, its code
# runs read-only, and the terminal, which nothing can make read-only, is blocked for it. So the terminal is left out
# of every read-only preset and can't be added back; the drawer says why, and what code it runs can do.
TERMINAL_WARNING = "This helper can only read your Second Brain, so it can't have the terminal: a command there could change your notes."
CODE_WARNING = "Code this helper runs can read files but not change them, because it can only read your Second Brain."


def tools_off(role: dict[str, Any], level: str) -> list[str]:
    """The toolsets a new helper starts without: its role's preset, plus the terminal when its Second Brain access is
    read only (`readOnlyToolsOff`). A helper the owner ticked for write access keeps its role's preset as it is."""
    off = [str(t) for t in role.get("toolsOff") or []]
    if level == "read":
        off += [str(t) for t in packs().get("readOnlyToolsOff") or [] if str(t) not in off]
    return off


def vault_for(role: dict[str, Any], asked: str | None) -> str:
    """The Second Brain level a new helper gets: the pack's, unless the owner's approval sheet says otherwise."""
    level = str(asked or "").strip().lower() or str(role.get("vault") or "read")
    if level not in VAULT_LEVELS:
        raise RolePackError("Second Brain access is none, read or write.")
    return level


def suggested_effort(role: dict[str, Any] | None) -> str:
    """Optional role-pack reasoning-effort hint (shown as a suggestion only; never silently overrides Chief's model or effort)."""
    return str((role or {}).get("suggestedEffort") or "").strip().lower()


def turn_budget_for(role: dict[str, Any] | None = None, asked: Any = None) -> int:
    """Bounded turn budget (`goal_max_turns`) for a helper's first card: explicit choice if given, else the role
    pack's `turnBudget`, else the top-level `firstCardMaxTurns` (default 8). Always bounded in 1..cap."""
    cap = max(1, int(packs().get("firstCardMaxTurnsLimit") or FIRST_CARD_MAX_TURNS_CAP))
    if asked is not None and asked != "":
        if isinstance(asked, bool) or not isinstance(asked, int):
            raise RolePackError(f"Turn budget must be a whole number between 1 and {cap}.")
        if not 1 <= asked <= cap:
            raise RolePackError(f"Turn budget must be between 1 and {cap} turns.")
        return asked
    raw = (role or {}).get("turnBudget")
    if raw is None:
        raw = packs().get("firstCardMaxTurns")
    if raw is None:
        raw = FIRST_CARD_MAX_TURNS
    try:
        value = int(raw)
    except (TypeError, ValueError):
        value = FIRST_CARD_MAX_TURNS
    return max(1, min(cap, value))


# ---------------------------------------------------------------- the SOUL


def skill_refs(soul: str) -> set[str]:
    """Skills a SOUL tells its bot to load (`skill \\`name\\`` or `\\`name\\` skill`)."""
    return {(m.group(1) or m.group(2)).lower() for m in _SKILL_REF.finditer(soul or "")}


def _is_negated_leadin(text: str) -> bool:
    negations = list(_NEGATION.finditer(text))
    return bool(negations) and not _CONTRAST_RESET.search(text, negations[-1].end())


def _soul_clauses(soul: str) -> list[str]:
    clauses: list[str] = []
    negated_leadin = ""
    for raw_line in (soul or "").splitlines():
        line = _MARKDOWN_EMPHASIS.sub("", raw_line.strip())
        if not line or line.startswith("#"):
            negated_leadin = ""
            continue
        is_bullet = bool(_BULLET_PREFIX.match(line))
        if is_bullet:
            body = _BULLET_PREFIX.sub("", line).strip()
            sentences = [s.strip() for s in _BULLET_SENTENCE_SPLIT.split(body) if s.strip()]
            for idx, sentence in enumerate(sentences):
                for part in sentence.split(";"):
                    cleaned = part.strip()
                    if not cleaned:
                        continue
                    if idx == 0 and negated_leadin:
                        clauses.append(f"{negated_leadin} {cleaned}")
                    else:
                        clauses.append(cleaned)
            continue
        negated_leadin = ""
        if line.endswith(":"):
            stem = line[:-1].strip()
            if stem and _is_negated_leadin(stem):
                negated_leadin = stem
        for part in _SENTENCE_SPLIT.split(line):
            cleaned = part.strip()
            if cleaned:
                clauses.append(cleaned)
    return clauses


def _segment_has_affirmative_match(segment: str, pattern: re.Pattern[str], *, allow_delegated: bool) -> bool:
    for match in pattern.finditer(segment):
        before = segment[: match.start()]
        after = segment[match.end() :]
        if _TRAILING_OFF.search(after):
            continue
        if allow_delegated and (_DELEGATED_TO_OTHER.search(before) or (_LEAVE_BEFORE.search(before) and _TO_OTHER_AFTER.search(after))):
            continue
        negations = list(_NEGATION.finditer(before))
        if negations and not _CONTRAST_RESET.search(before, negations[-1].end()):
            continue
        return True
    return False


def _has_affirmative_match(soul: str, pattern: re.Pattern[str], *, allow_delegated: bool = False) -> bool:
    """True when a SOUL affirmatively instructs the matched action (ignoring prohibitions, disabled-tool notices,
    hypothetical request/need framing like 'if asked to ...', and instructions delegated to the chief/owner)."""
    for clause in _soul_clauses(soul):
        prefix_match = _CONDITIONAL_PREFIX.match(clause)
        if prefix_match:
            prefix = prefix_match.group(0).rstrip(", ")
            main = clause[prefix_match.end() :].strip()
            if main and _segment_has_affirmative_match(main, pattern, allow_delegated=allow_delegated):
                return True
            if prefix and not _HYPOTHETICAL_PREFIX.match(prefix):
                if _segment_has_affirmative_match(prefix, pattern, allow_delegated=allow_delegated):
                    return True
        elif _segment_has_affirmative_match(clause, pattern, allow_delegated=allow_delegated):
            return True
    return False


def soul_problems(
    soul: str,
    available: set[str] | None,
    *,
    role: dict[str, Any] | None = None,
    vault: str | None = None,
    disabled_toolsets: list[str] | set[str] | tuple[str, ...] | None = None,
    require_runbook: bool = True,
) -> list[str]:
    """What keeps a SOUL from being minted: length over one screen, a missing identity line or required heading,
    a missing role runbook reference (when `require_runbook=True`), a skill it names that the bot won't have, or
    affirmative instructions that contradict the helper's disabled tools or Second Brain access."""
    problems: list[str] = []
    text = str(soul or "").replace("\r\n", "\n").strip()
    if len(text) > SOUL_MAX_CHARS:
        problems.append(f"It is too long ({len(text):,} characters; keep a one-screen SOUL under {SOUL_MAX_CHARS:,} characters).")
    first = next((line.strip() for line in text.splitlines() if line.strip()), "")
    if not first.lower().startswith("you are "):
        problems.append('It must open with who the bot is ("You are <Name>, <role>.").')
    headings = {h.strip().lower().rstrip(":") for h in _HEADING.findall(text)}
    missing = [h for h in packs()["soulHeadings"] if h.lower() not in headings]
    if missing:
        problems.append("It needs these sections: " + ", ".join(f'"{h}"' for h in missing) + ".")
    if available is not None:
        unknown = sorted(skill_refs(text) - {s.lower() for s in available})
        if unknown:
            problems.append("It names skills this bot won't have: " + ", ".join(unknown) + ".")
    role_skills = [str(s).strip() for s in (role.get("skills") or []) if str(s).strip()] if (require_runbook and role is not None) else []
    if role_skills:
        primary = role_skills[0]
        if not re.search(rf"(?<![a-z0-9_-]){re.escape(primary)}(?![a-z0-9_-])", text, re.I):
            problems.append(f"It must name its role runbook skill (`{primary}`) so the helper knows to load it.")
    level = vault if vault in VAULT_LEVELS else (str(role.get("vault") or "") if role is not None else "")
    if disabled_toolsets is not None:
        off = [str(t) for t in disabled_toolsets]
    elif role is not None and level in VAULT_LEVELS:
        off = tools_off(role, level)
    else:
        off = []
    contradicted_tools = [t for t in off if t in _TOOL_USE_PATTERNS and _has_affirmative_match(text, _TOOL_USE_PATTERNS[t])]
    if contradicted_tools:
        labels = ", ".join(f"{toolset_label(t)} (`{t}`)" for t in contradicted_tools)
        problems.append(
            f"It tells the helper to use disabled tools ({labels}) that this role's preset leaves out. "
            "Remove those instructions or state that the helper does not have them."
        )
    if level == "read":
        if _has_affirmative_match(text, _VAULT_WRITE, allow_delegated=True) or _has_affirmative_match(text, _VAULT_WRITE_SKILL_USE, allow_delegated=True):
            problems.append(
                "It tells the helper to write to the Second Brain, but its Second Brain access is read only "
                "(tell it to hand off notes to the chief instead, or request write access on the approval sheet)."
            )
    elif level == "none":
        if _has_affirmative_match(text, _VAULT_WRITE, allow_delegated=True) or _has_affirmative_match(text, _VAULT_WRITE_SKILL_USE, allow_delegated=True):
            problems.append("It tells the helper to write to the Second Brain, but it has no Second Brain access.")
        elif _has_affirmative_match(text, _VAULT_READ, allow_delegated=True):
            problems.append("It tells the helper to read the Second Brain, but it has no Second Brain access.")
    return problems


def planned_skills(role: dict[str, Any], vault: str) -> set[str]:
    """Every skill the new bot will have: Hermes's essentials, the role's own, and the Second Brain's at its level."""
    from . import second_brain

    return set(ESSENTIAL_SKILLS) | set(role.get("skills") or ()) | set(second_brain.shared_skill_names(vault))


# ---------------------------------------------------------------- records


def records_dir() -> Path:
    return data.install_root() / "fleet" / "records"


def record_path(name: str) -> Path:
    return records_dir() / f"{name}.json"


def read_record(name: str) -> dict[str, Any] | None:
    """A helper's mint record, or None (a bot made before records, or by hand)."""
    if not re.fullmatch(r"[a-z][a-z0-9-]{1,31}", str(name or "")):
        return None
    try:
        value = json.loads(record_path(name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) and value.get("id") == name else None


def write_record(record: dict[str, Any]) -> Path:
    path = record_path(record["id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    write_json_atomic(path, record, indent=2, sort_keys=True)
    return path


def _write_record_fresh(record: dict[str, Any]) -> Path:
    """Write a mint record atomically and guarantee its `(mtime_ns, size)` changes so `vault_guard._refresh()`
    invalidates its cache immediately even on same-millisecond equal-length transitions (`none` <-> `read`)."""
    path = record_path(record["id"])
    before_stat: tuple[int, int] | None = None
    try:
        st = path.stat()
        before_stat = (st.st_mtime_ns, st.st_size)
    except OSError:
        pass
    write_record(record)
    if before_stat is not None:
        try:
            st = path.stat()
            if (st.st_mtime_ns, st.st_size) == before_stat:
                os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
        except OSError:
            pass
    return path


def drop_record(name: str) -> dict[str, Any] | None:
    """Take a helper's record out of the live folder (its archive sidecar keeps it when it's retired)."""
    record = read_record(name)
    record_path(name).unlink(missing_ok=True)
    return record


def vault_level(bot_home: Path) -> str | None:
    """The Second Brain level the owner approved for this helper; None for a bot made before levels (it keeps what
    it has)."""
    record = read_record(Path(bot_home).name)
    level = (record or {}).get("vault")
    return level if level in VAULT_LEVELS else None


def soul_sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def app_version() -> str:
    try:
        match = re.search(r"^version:\s*['\"]?([^'\"\s]+)", (_HERE / "plugin.yaml").read_text(encoding="utf-8"), re.M)
        return match.group(1) if match else ""
    except OSError:
        return ""


# ---------------------------------------------------------------- setup steps


def _save(home: Path, key: str, value: Any) -> None:
    from cli import save_config_value

    with persona.profile_scope(home):
        if not save_config_value(key, value):
            raise RolePackError("Couldn't save the new bot's settings. Try again.")
    data.forget_yaml(home / "config.yaml")


def _config(home: Path) -> dict[str, Any]:
    from hermes_cli.config import load_config

    with persona.profile_scope(home):
        return load_config() or {}


def install_role_skills(home: Path, names: list[str]) -> list[str]:
    """The role's runbooks into the helper's own skills (`skills/helper-role/<name>/SKILL.md`), recorded as the app's
    writes. Returns the files written, relative to the profile."""
    dest = home / "skills"
    record_path = dest / ".chief-bundled.json"
    try:
        record = json.loads(record_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        record = {}
    written = []
    for name in names:
        source = ROLE_SKILLS / name / "SKILL.md"
        if not source.is_file():
            raise RolePackError(f"The role skill {name} is missing from this install.")
        rel = f"{ROLE_CATEGORY}/{name}/SKILL.md"
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        text = source.read_text(encoding="utf-8")
        target.write_text(text, encoding="utf-8", newline="\n")
        record[rel] = hashlib.sha256(text.encode("utf-8")).hexdigest()
        written.append(f"skills/{rel}")
    dest.mkdir(parents=True, exist_ok=True)
    write_json_atomic(record_path, record, indent=2, sort_keys=True)
    return written


def pin_skills(home: Path, names: list[str]) -> list[str]:
    """Pin the role's skills in the helper's own curator record (`skills/.usage.json`). Returns the ones that held."""
    from tools.skill_usage import set_pinned

    pinned = []
    with persona.profile_scope(home):
        for name in names:
            if set_pinned(name, True):
                pinned.append(name)
            else:
                logger.warning("fleet: couldn't pin %s for %s", name, home.name)
    return pinned


def install_worker_plugin(home: Path) -> list[str]:
    """The bridge plugin in worker mode: a copy in the helper's `plugins/`, enabled, marked `mode: worker`. Kept
    current by provisioning (apps/desktop/python/provision.py). Returns the settings it wrote."""
    target = home / "plugins" / PLUGIN_NAME
    staging = target.with_name(PLUGIN_NAME + ".updating")
    shutil.rmtree(staging, ignore_errors=True)
    shutil.copytree(_HERE, staging, ignore=shutil.ignore_patterns(*_SKIP_COPY))
    if target.exists():
        shutil.rmtree(target)
    staging.replace(target)
    plugins = subdict(_config(home), "plugins")
    enabled = [str(p) for p in sublist(plugins, "enabled")]
    if PLUGIN_NAME not in enabled:
        _save(home, "plugins.enabled", enabled + [PLUGIN_NAME])
    _save(home, f"plugins.entries.{PLUGIN_NAME}.settings.mode", WORKER_MODE)
    _save(home, f"plugins.entries.{PLUGIN_NAME}.allow_tool_override", False)
    return ["plugins.enabled", f"plugins.entries.{PLUGIN_NAME}"]


def worker_guards_on(home: Path) -> bool:
    """The helper runs the app's guards in its own processes (the worker-mode plugin is there and enabled)."""
    cfg = data.load_yaml(home / "config.yaml")
    plugins = subdict(cfg, "plugins")
    entry = subdict(subdict(plugins, "entries"), PLUGIN_NAME)
    return (
        (home / "plugins" / PLUGIN_NAME / "__init__.py").is_file()
        and PLUGIN_NAME in sublist(plugins, "enabled")
        and subdict(entry, "settings").get("mode") == WORKER_MODE
    )


def create_routine(home: Path, display_name: str, routine: dict[str, Any], skills: list[str]) -> dict[str, Any]:
    """An operator's own scheduled check, in its store. Saved `local`: the bridge hands each run to the chief (Q4)."""
    from . import routines

    schedule = " ".join(str(routine.get("schedule") or "").split())
    prompt = " ".join(str(routine.get("prompt") or "").split())
    name = " ".join(str(routine.get("name") or "").split())[:60] or f"{display_name}: health check"
    if not schedule or not prompt:
        raise RolePackError("A routine needs a schedule and what to check.")
    with routines._store(home) as jobs:
        try:
            jobs.parse_schedule(schedule)
        except Exception as exc:
            raise RolePackError(f"That routine's schedule isn't valid: {exc}") from None
        job = jobs.create_job(prompt[:2000], schedule, name=name, deliver="local", skills=skills)
    job_id = str(job.get("id") if isinstance(job, dict) else job)
    routines.relay_from_first_run(home.name, job_id)
    return {"jobId": job_id, "name": name, "schedule": schedule}


def card_body(record: dict[str, Any]) -> str:
    checks = "\n".join(f"{i}. {c}" for i, c in enumerate(record["acceptance"], 1))
    return (
        f"Your first real job as {record['displayName']} ({record['roleLabel']}).\n\n"
        f"Goal: {record['firstCard']['title']}\n\n"
        f"Done when every check passes:\n{checks}\n\n"
        "Limits: work in your own working folder; ask before anything that sends, deletes, pays or changes access.\n"
        "Output: your hand-off note (status, artifact paths, the checks you ran and their results, open questions), "
        "on this card. The chief checks it against the list above before telling the owner."
    )


def _chief_chat_id() -> str:
    """Chief's Command Center home channel (`COMMAND_CENTER_HOME_CHANNEL` in env or chief's `.env`, else `"owner"`)."""
    from . import identity

    raw = (os.environ.get("COMMAND_CENTER_HOME_CHANNEL") or "").strip()
    if raw:
        return raw
    try:
        from hermes_cli.config import load_env

        env = load_env() or {}
        from_file = str(env.get("COMMAND_CENTER_HOME_CHANNEL") or "").strip()
        if from_file:
            return from_file
    except Exception:
        pass
    return identity.owner_id()


def _subscribe_first_card(conn: Any, task_id: str) -> bool:
    """Subscribe Chief's Command Center chat to a helper's first card (best effort; older/stubbed Hermes never fails)."""
    try:
        from hermes_cli.kanban_db_notify import add_notify_sub
    except (ImportError, AttributeError):
        return False
    if not callable(add_notify_sub):
        return False
    chat_id = _chief_chat_id()
    try:
        add_notify_sub(
            conn,
            task_id=task_id,
            platform="command_center",
            chat_id=chat_id,
            chat_type="dm",
            user_id=chat_id,
            notifier_profile="chief",
            delivery_mode="notify+wake",
        )
        return True
    except Exception:
        logger.warning("fleet: couldn't subscribe chief's chat to first card %s", task_id, exc_info=True)
        return False


def create_first_card(record: dict[str, Any], workdir: Path, skills: list[str]) -> str:
    """The helper's first job on the app's board (`<root>/kanban.db`): goal mode, bounded turns, acceptance checks,
    and a Command Center notification subscription so Chief's chat hears when it finishes or blocks."""
    from hermes_cli import kanban_db
    from hermes_cli.kanban_db_connect import connect

    role_cfg = None
    role_type = str(record.get("roleType") or "").strip().lower()
    roles = packs().get("roles") or {}
    if role_type and role_type in roles:
        role_cfg = roles[role_type]
    max_turns = turn_budget_for(role_cfg, record.get("turnBudget"))
    with data.chief_config_scope():
        conn = connect(data.install_root() / "kanban.db")
        try:
            task_id = str(
                kanban_db.create_task(
                    conn,
                    title=f"First job: {record['firstCard']['title']}"[:200],
                    body=card_body(record),
                    assignee=record["id"],
                    created_by="chief",
                    workspace_kind="dir",
                    workspace_path=str(workdir),
                    skills=skills,
                    goal_mode=True,
                    goal_max_turns=max_turns,
                    max_runtime_seconds=int(packs().get("firstCardMaxSeconds") or 3600),
                    idempotency_key=f"chief-first-job:{record['id']}:{int(record['mintedAt'])}",
                )
            )
            _subscribe_first_card(conn, task_id)
            return task_id
        finally:
            conn.close()


def archive_card(task_id: str) -> None:
    """Take a first card off the board when its helper's mint is undone (best effort)."""
    if not task_id:
        return
    try:
        from hermes_cli import kanban_db
        from hermes_cli.kanban_db_connect import connect

        with data.chief_config_scope():
            conn = connect(data.install_root() / "kanban.db")
            try:
                kanban_db.archive_task(conn, task_id)
            finally:
                conn.close()
    except Exception:
        logger.warning("fleet: couldn't take the first card %s off the board", task_id, exc_info=True)


def setup(home: Path, plan: dict[str, Any]) -> dict[str, Any]:
    """Everything the pack gives a new helper inside its own profile. `plan`: role (from pack()), vault, routine,
    display_name. Returns the record's setup part, with `written`."""
    from . import second_brain

    role = plan["role"]
    written: dict[str, Any] = {"files": [], "config": {}}
    written["files"] += install_role_skills(home, list(role.get("skills") or []))
    shared = False
    if plan["vault"] != "none":
        shared = second_brain.share_with(home, level=plan["vault"])
        if shared:
            written["files"] += second_brain.helper_files(plan["vault"])
            written["config"].update({"skills.external_dirs": "the Second Brain skills", "skills.auto_load": ["second-brain"]})
    pinned = pin_skills(home, list(role.get("pin") or []))
    if pinned:
        written["files"].append("skills/.usage.json")
    days = int(subdict(packs(), "curator").get("archive_after_days") or 90)
    _save(home, "curator.archive_after_days", days)
    written["config"]["curator.archive_after_days"] = days
    off = tools_off(role, plan["vault"])
    if off:
        _save(home, "agent.disabled_toolsets", off)
        written["config"]["agent.disabled_toolsets"] = off
    for key in install_worker_plugin(home):
        written["config"][key] = WORKER_MODE if key.startswith("plugins.entries") else [PLUGIN_NAME]
    written["files"].append(f"plugins/{PLUGIN_NAME}/")
    routine = None
    if plan.get("routine"):
        if not role.get("routine"):
            raise RolePackError(f"A {role['label'].lower()} doesn't get a routine at birth.")
        routine = create_routine(home, plan["display_name"], plan["routine"], list(role.get("skills") or [])[-1:])
        written["files"].append("cron/jobs.json")
    return {
        "vault": plan["vault"] if (shared or plan["vault"] == "none") else "none",
        "vaultAsked": plan["vault"],
        "skills": list(role.get("skills") or []),
        "pinned": pinned,
        "lockedShared": second_brain.shared_skill_names(plan["vault"], toolkit_only=True) if shared else [],
        "toolsOff": off,
        "curator": {"archive_after_days": days},
        "reportTo": str(packs().get("reportTo") or "chief"),
        "workerPlugin": True,
        "routine": routine,
        "written": written,
    }


def undo_setup(home: Path, record: dict[str, Any]) -> list[str]:
    """Take out what `setup()` wrote into a helper that is staying (the owner reverting the pack): the worker plugin
    and its settings, the tool preset, the pins and locks, the curator window and the role skills. The Second Brain
    level and the routine stay (the drawer and the Routines tab change those). Returns what it removed."""
    from tools.skill_usage import set_locked, set_pinned

    removed = []
    cfg = _config(home)
    plugins = subdict(cfg, "plugins")
    enabled = [str(p) for p in sublist(plugins, "enabled")]
    if PLUGIN_NAME in enabled:
        _save(home, "plugins.enabled", [p for p in enabled if p != PLUGIN_NAME])
    if subdict(subdict(plugins, "entries"), PLUGIN_NAME):
        _save(home, f"plugins.entries.{PLUGIN_NAME}.settings.mode", "off")
    shutil.rmtree(home / "plugins" / PLUGIN_NAME, ignore_errors=True)
    removed.append("worker plugin")
    off = set(record.get("toolsOff") or [])
    if off:
        current = [str(t) for t in sublist(subdict(cfg, "agent"), "disabled_toolsets")]
        _save(home, "agent.disabled_toolsets", [t for t in current if t not in off])
        removed.append("tool preset")
    with persona.profile_scope(home):
        for name in record.get("pinned") or []:
            set_pinned(name, False)
        for name in record.get("lockedShared") or []:
            set_locked(name, False)
    removed.append("pins and locks")
    for rel in record.get("written", {}).get("files") or []:
        if rel.startswith(f"skills/{ROLE_CATEGORY}/"):
            (home / rel).unlink(missing_ok=True)
            try:
                (home / rel).parent.rmdir()
            except OSError:
                pass
    removed.append("role skills")
    return removed


# ---------------------------------------------------------------- probation and the drawer

_REWORK_EVENTS = ("changes_requested", "blocked", "gave_up", "crashed")


def first_card_state(task_id: str) -> str:
    """'passed' (the first card is done), 'needs work' (it was sent back, blocked, abandoned or crashed and isn't done),
    'pending', or '' with no card. Read-only on the board."""
    if not task_id:
        return ""
    import sqlite3

    path = data.install_root() / "kanban.db"
    if not path.is_file():
        return "pending"
    try:
        conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
        try:
            row = conn.execute("SELECT status FROM tasks WHERE id = ?", (task_id,)).fetchone()
            if row and row[0] == "done":
                return "passed"
            marks = ",".join("?" for _ in _REWORK_EVENTS)
            rework = conn.execute(f"SELECT COUNT(*) FROM task_events WHERE task_id = ? AND kind IN ({marks})", (task_id, *_REWORK_EVENTS)).fetchone()
        finally:
            conn.close()
    except sqlite3.Error:
        return "pending"
    return "needs work" if rework and rework[0] else "pending"


def setup_view(name: str, home: Path | None = None) -> dict[str, Any] | None:
    """A helper's birth facts for the roster and its drawer; None for a bot without a record."""
    record = read_record(name)
    if not record:
        return None
    home = home or data.profiles_dir() / name
    cfg = data.load_yaml(home / "config.yaml")
    off_now = [str(t) for t in sublist(subdict(cfg, "agent"), "disabled_toolsets")]
    usage = {}
    try:
        raw = json.loads((home / "skills" / ".usage.json").read_text(encoding="utf-8"))
        usage = raw.get("skills", raw) if isinstance(raw, dict) else {}
    except (OSError, ValueError):
        usage = {}
    pinned_now = sorted(n for n, rec in usage.items() if isinstance(rec, dict) and rec.get("pinned"))
    card = subdict(record, "firstCard")
    # Read-only Second Brain: the terminal stays out (locked), and code it runs can't write; said as plainly as the tick.
    read_only = record.get("vault") == "read"
    read_only_off = {str(t) for t in packs().get("readOnlyToolsOff") or []} if read_only else set()

    def notes(toolset: str) -> dict[str, Any]:
        if toolset in read_only_off:
            return {"warning": TERMINAL_WARNING, "locked": True}
        if read_only and toolset == "code_execution":
            return {"warning": CODE_WARNING}
        return {}

    vault_now = str(record.get("vault") or "none")
    if vault_now not in VAULT_LEVELS:
        vault_now = "none"
    vault_asked = str(record.get("vaultAsked") or vault_now)
    if vault_asked not in VAULT_LEVELS:
        vault_asked = vault_now
    vault_configured = False
    try:
        from . import second_brain

        vault_configured = second_brain.configured()
    except Exception:
        vault_configured = False

    return {
        "roleType": record.get("roleType") or "",
        "roleLabel": record.get("roleLabel") or "",
        "bornAt": record.get("mintedAt"),
        "probation": first_card_state(str(card.get("id") or "")),
        "firstJob": str(card.get("title") or ""),
        "acceptance": [str(c) for c in record.get("acceptance") or []],
        "vault": vault_now,
        "vaultAsked": vault_asked,
        "vaultConfigured": vault_configured,
        "pinned": pinned_now,
        "toolsOff": [{"toolset": t, "label": toolset_label(t), "off": t in off_now, **notes(t)} for t in record.get("toolsOff") or []],
        "reportTo": record.get("reportTo") or "chief",
        "guards": worker_guards_on(home),
    }


def set_vault_access(profile: str, level: str, *, owner_confirmed: bool = False) -> dict[str, Any]:
    """Change a minted helper's Second Brain access (`none`, `read`, `write`). Owner-UI only: strictly requires
    `owner_confirmed=True` (never exposed as an agent/LLM tool). Keeps `second_brain` sharing, mint record,
    `vault_guard`, and `readOnlyToolsOff` (`terminal`) lock-out in step both ways, with lowering taking effect at once.
    Pre-0.1.59 helpers (no mint record) are refused and left untouched."""
    if owner_confirmed is not True:
        raise RolePackError("Changing a helper's Second Brain access requires the owner's confirmation.")
    name = str(profile or "").strip().lower()
    if not name or name == "chief":
        raise RolePackError("Only a helper's Second Brain access can be changed here.")
    target = str(level or "").strip().lower()
    if target not in VAULT_LEVELS:
        raise RolePackError("Second Brain access is none, read or write.")
    record = read_record(name)
    if not record:
        raise RolePackError("This helper has no role pack record, so its Second Brain access stays as it is.")
    try:
        home = persona.profile_home(name)
    except persona.PersonaError as exc:
        raise RolePackError(str(exc)) from exc

    from . import second_brain

    if target in ("read", "write") and not second_brain.configured():
        raise RolePackError("Set up your Second Brain first before giving a helper access to it.")

    updated = dict(record)
    updated.setdefault("vaultAsked", record.get("vault") if record.get("vault") in VAULT_LEVELS else "none")
    updated["vaultUpdatedAt"] = stamp()

    if target == "read":
        # Fail closed: lock out readOnlyToolsOff (terminal) and mark the mint record read-only BEFORE updating skills,
        # so vault_guard blocks writes, terminal and external tools on the very next call.
        read_only_off = [str(t) for t in packs().get("readOnlyToolsOff") or []]
        current_off = [str(t) for t in sublist(subdict(_config(home), "agent"), "disabled_toolsets")]
        wanted_off = list(current_off) + [t for t in read_only_off if t not in current_off]
        if wanted_off != current_off:
            _save(home, "agent.disabled_toolsets", wanted_off)
        record_tools = [str(t) for t in record.get("toolsOff") or []]
        updated["toolsOff"] = record_tools + [t for t in read_only_off if t not in record_tools]
        updated["vault"] = "read"
        _write_record_fresh(updated)
        if not second_brain.share_with(home, level="read"):
            _write_record_fresh(record)
            if wanted_off != current_off:
                _save(home, "agent.disabled_toolsets", current_off)
            raise RolePackError("Couldn't share the Second Brain with this helper. Check that the folder exists.")
        locked = second_brain.shared_skill_names("read", toolkit_only=True)
        if updated.get("lockedShared") != locked:
            updated["lockedShared"] = locked
            _write_record_fresh(updated)
    elif target == "write":
        if not second_brain.share_with(home, level="write"):
            raise RolePackError("Couldn't share the Second Brain with this helper. Check that the folder exists.")
        updated["vault"] = "write"
        updated["lockedShared"] = second_brain.shared_skill_names("write", toolkit_only=True)
        _write_record_fresh(updated)
    else:
        second_brain.unshare_with(home)
        updated["vault"] = "none"
        updated["lockedShared"] = []
        _write_record_fresh(updated)

    logger.info("fleet: %s Second Brain access -> %s", name, target)
    return {"ok": True, "vault": target, "setup": setup_view(name, home)}


def set_tool(profile: str, toolset: str, enabled: bool) -> dict[str, Any]:
    """The owner adds a left-out toolset back to a helper (or leaves it out again). Only the toolsets its pack left
    out are offered, and a read-only helper can't have the terminal back (vault_guard blocks it anyway); approvals
    don't change."""
    name = (profile or "").strip().lower()
    record = read_record(name)
    if not record:
        raise RolePackError("This bot has no role pack to change.")
    if toolset not in (record.get("toolsOff") or []):
        raise RolePackError("That isn't one of the tools this bot's role left out.")
    if enabled and record.get("vault") == "read" and toolset in {str(t) for t in packs().get("readOnlyToolsOff") or []}:
        raise RolePackError(TERMINAL_WARNING)
    home = persona.profile_home(name)
    current = [str(t) for t in sublist(subdict(_config(home), "agent"), "disabled_toolsets")]
    wanted = [t for t in current if t != toolset] if enabled else current + ([toolset] if toolset not in current else [])
    if wanted != current:
        _save(home, "agent.disabled_toolsets", wanted)
    logger.info("fleet: %s %s %s", name, "gets back" if enabled else "leaves out", toolset)
    return {"ok": True, "setup": setup_view(name, home)}


def turn_on_guards(profile: str) -> dict[str, Any]:
    """Opt-in for a helper made before worker mode: the app's mail and routine guards in its own runs. It can make a
    job that sent mail unattended stop and ask, which is why it is the owner's choice for an existing helper."""
    name = (profile or "").strip().lower()
    home = persona.profile_home(name)
    if name == "chief":
        raise RolePackError("The chief already runs the app's guards.")
    if not worker_guards_on(home):
        install_worker_plugin(home)
        logger.info("fleet: app guards on for %s", name)
    return {"ok": True, "guards": worker_guards_on(home)}


def stamp() -> float:
    return time.time()
