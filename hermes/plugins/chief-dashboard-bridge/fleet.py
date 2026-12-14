"""The chief's workforce (contract `chief.fleet.v1`): mint, pin a model, retire to an archive, restore.

Used by the dashboard (Fleet tab, each bot's Look drawer) and by the chief itself through the `fleet` toolset
(plugin tools), so both go through the same code and the same rules:

- Mint needs the owner's sign-off. The worker is a Hermes profile created by Hermes (`create_profile`, no skills,
  **no alias**: Hermes would otherwise write a command wrapper named after the profile into a folder shared by
  every Hermes install of this user). It starts on the chief's model (the owner's default), gets only the API
  key that model needs, its own working folder, a display name, its signed SOUL and a place on the roster.
- A bot's model can be changed to any model of a connected provider; the key goes with it.
- Retire = Hermes's own `export_profile` (secrets are left out) into `fleet-archive/`, then only that profile's
  folder is removed. Never `delete_profile`: on Windows it also disables the scheduled task named after the
  profile, which can belong to ANOTHER Hermes install on the same PC (see docs/FRAGILE_SEAMS.md).
- Restore imports the archive and gives the bot its provider key again. Removing an archive is permanent and
  is offered to the owner only (not a tool).
- A new bot can arrive with a look (looks.py); the chief restyles any bot with `set_bot_look`, cosmetic and
  reversible, so it needs no sign-off.
"""

from __future__ import annotations

import json
import logging
import os
import re
import secrets
import shutil
import stat
import threading
import time
from pathlib import Path
from typing import Any

from . import data, identity, looks, persona, providers, role_packs
from .util import subdict

logger = logging.getLogger("chief-dashboard-bridge")

CONTRACT = "chief.fleet.v1"
_NAME = re.compile(r"^[a-z][a-z0-9-]{1,31}$")
_RESERVED = {"chief", "default"}
_SOUL_MAX = 20_000
TEAM_SECTION = "Team"


class FleetError(ValueError):
    pass


def _root() -> Path:
    return data.install_root()


def _archive_dir() -> Path:
    return _root() / "fleet-archive"


def _load_yaml(path: Path) -> dict[str, Any]:
    return data.load_yaml(path) if path.is_file() else {}


def _write_yaml(path: Path, value: dict[str, Any]) -> None:
    import yaml

    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(yaml.safe_dump(value, sort_keys=False, allow_unicode=True), encoding="utf-8")
    os.replace(tmp, path)
    data.forget_yaml(path)


def _worker_dirs() -> list[Path]:
    pdir = data.profiles_dir(_root())
    if not pdir.is_dir():
        return []
    out = []
    for entry in sorted(pdir.iterdir()):
        if entry.is_dir() and not entry.name.startswith(".") and entry.name not in _RESERVED and not data.named_profile_is_deleted(entry):
            out.append(entry)
    return out


def _jobs() -> dict[str, Any]:
    """The kanban's jobs by worker (one read: the board and a process check per job)."""
    try:
        return data.work_status().get("jobs") or {}
    except Exception:
        return {}


def _busy(name: str, jobs: dict[str, Any] | None = None) -> bool:
    try:
        return (data.job_for_person(_jobs() if jobs is None else jobs, name).get("status") or "") == "working"
    except Exception:
        return False


def _describe(entry: Path, jobs: dict[str, Any] | None = None) -> dict[str, Any]:
    meta = _load_yaml(entry / "profile.yaml")
    ui = (meta.get("ui_meta") or {}).get("hermes-bots") if isinstance(meta.get("ui_meta"), dict) else {}
    ui = ui if isinstance(ui, dict) else {}
    cfg = _load_yaml(entry / "config.yaml")
    model = subdict(cfg, "model")
    terminal = subdict(cfg, "terminal")
    out = {
        "id": entry.name,
        "title": str(ui.get("title") or entry.name),
        "description": str(meta.get("description") or ""),
        "model": {"provider": str(model.get("provider") or ""), "model": str(model.get("default") or "")},
        "cwd": str(terminal.get("cwd") or ""),
        "working": _busy(entry.name, jobs),
    }
    record = role_packs.read_record(entry.name)
    if record:
        # A helper minted with a role pack: its role type and how its first job went (probation).
        out["roleType"] = str(record.get("roleType") or "")
        out["probation"] = role_packs.first_card_state(str(subdict(record, "firstCard").get("id") or ""))
    return out


def roster() -> dict[str, Any]:
    jobs = _jobs()
    return {"ok": True, "contract": CONTRACT, "workers": [_describe(e, jobs) for e in _worker_dirs()], "archives": archives()}


# ---------------------------------------------------------------- sections (the Fleet tab's grouping)


def _sections_assign(name: str, section: str | None) -> None:
    path = _root() / "bot-sections.json"
    try:
        doc = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    except ValueError:
        doc = {}
    sections = [s for s in (doc.get("sections") or []) if isinstance(s, str)]
    assign = subdict(doc, "assign")
    if section:
        if section not in sections:
            sections.append(section)
        assign[name] = section
    else:
        assign.pop(name, None)
    doc["sections"], doc["assign"] = sections, assign
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    os.replace(tmp, path)


# ---------------------------------------------------------------- mint


def _chief_model() -> dict[str, str]:
    cfg = _load_yaml(data.chief_home() / "config.yaml")
    model = subdict(cfg, "model")
    return {"provider": str(model.get("provider") or ""), "model": str(model.get("default") or "")}


def _one_line(value: Any, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def _brief(role_type: str, use_for: str, not_for: str, acceptance: Any, first_task: str, vault: str | None, routine: Any) -> dict[str, Any]:
    """The new bot's role pack and its first job, checked: what the owner sees on the approval sheet."""
    try:
        role = role_packs.pack(role_type)
        level = role_packs.vault_for(role, vault)
    except role_packs.RolePackError as exc:
        raise FleetError(str(exc)) from None
    use_for, not_for, first_task = _one_line(use_for, 200), _one_line(not_for, 200), _one_line(first_task, 300)
    if not use_for or not not_for:
        raise FleetError("Say what the bot is for and what it is not for (the chief routes work on both).")
    checks = [_one_line(c, 200) for c in (acceptance if isinstance(acceptance, (list, tuple)) else [])]
    checks = [c for c in checks if c]
    if not 2 <= len(checks) <= 5:
        raise FleetError("Give 2 to 5 acceptance checks: how you'll know its work is done.")
    if not first_task:
        raise FleetError("Give it a first real task, small enough to check.")
    if routine is not None and not isinstance(routine, dict):
        raise FleetError("A routine is {name, schedule, prompt}.")
    if routine and not role.get("routine"):
        raise FleetError(f"A {role['label'].lower()} doesn't get a routine at birth; add one later in Routines.")
    return {"role": role, "vault": level, "useFor": use_for, "notFor": not_for, "acceptance": checks, "firstTask": first_task, "routine": routine or None}


def mint(
    name: str,
    display_name: str,
    role: str,
    description: str,
    soul: str,
    *,
    owner_signed: bool,
    cwd: str = "",
    look: Any = None,
    role_type: str = "",
    use_for: str = "",
    not_for: str = "",
    acceptance: Any = None,
    first_task: str = "",
    vault: str | None = None,
    routine: Any = None,
) -> dict[str, Any]:
    if not owner_signed:
        raise FleetError("A new bot needs the owner's sign-off on its SOUL draft first. Show the draft and ask.")
    name = (name or "").strip().lower()
    display_name, role = " ".join(str(display_name or "").split()), " ".join(str(role or "").split())
    description, soul = " ".join(str(description or "").split()), str(soul or "").replace("\r\n", "\n").strip()
    if not _NAME.match(name) or name in _RESERVED:
        raise FleetError("Use a short lowercase id like 'research-desk' (letters, digits, dashes).")
    if not display_name or len(display_name) > 40 or not role or len(role) > 60:
        raise FleetError("Give the bot a first name and a short role.")
    if not soul or len(soul) > _SOUL_MAX:
        raise FleetError("The SOUL is empty or too long (one screen is the goal).")
    if (data.profiles_dir(_root()) / name).exists():
        raise FleetError(f"A bot with the id '{name}' already exists.")
    brief = _brief(role_type, use_for, not_for, acceptance, first_task, vault, routine)
    problems = role_packs.soul_problems(soul, role_packs.planned_skills(brief["role"], brief["vault"]))
    if problems:
        raise FleetError("The SOUL isn't ready: " + " ".join(problems))
    routing = f"{description} Use for: {brief['useFor'].rstrip('.')}. Not for: {brief['notFor'].rstrip('.')}.".strip()
    face = None
    if look:
        if not isinstance(look, dict):
            raise FleetError("The look must be an object like {style, color}.")
        try:
            face = looks.face_from_args({**look, "blob_kind": look.get("blob_kind") or look.get("blobKind")}, None, name)
        except looks.LookError as exc:
            raise FleetError(f"The look: {exc}") from exc
        if face["style"] == "photo":
            raise FleetError("A new bot can't start with a photo; give it a bubble, blob or shape (a photo can be added later).")
    chief_model = _chief_model()
    with data.chief_config_scope():
        from hermes_cli.profiles import create_profile

        home = Path(create_profile(name, no_alias=True, no_skills=True, description=description[:300] or None))
    card = ""
    try:
        cfg = _load_yaml(home / "config.yaml")
        if not cfg.get("model"):
            # Hermes seeds the active profile's model; make sure it's the chief's (the owner's default).
            from hermes_cli.config import read_user_config_raw
            from hermes_cli.profile_model_seed import launch_model_seed, merge_endpoint_seed

            seed = launch_model_seed(read_user_config_raw(data.chief_home() / "config.yaml") or {})
            if seed:
                # The chief's model and the endpoint it runs on, over any entry of the bot's that claims the same name.
                _write_yaml(home / "config.yaml", {**merge_endpoint_seed(cfg, seed), "model": seed["model"]})
        workdir = _workdir(cwd) if cwd else _root() / "workspaces" / name
        workdir.mkdir(parents=True, exist_ok=True)
        from cli import save_config_value

        with persona.profile_scope(home):
            if not save_config_value("terminal.cwd", str(workdir)):
                raise FleetError("Couldn't save the new bot's settings. Try again.")
        meta = _load_yaml(home / "profile.yaml")
        if not isinstance(meta.get("ui_meta"), dict):
            meta["ui_meta"] = {}
        ui = meta["ui_meta"]
        bots = subdict(ui, "hermes-bots")
        bots["title"] = f"{display_name} - {role}"
        ui["hermes-bots"] = bots
        # The routing text: what it's good at, what to send it and what not (fleet_roster, Hermes's orchestrator).
        meta["description"] = routing[:600]
        chief_meta = subdict(ui, "chief")
        chief_meta["routing"] = {"useFor": brief["useFor"], "notFor": brief["notFor"]}
        ui["chief"] = chief_meta
        _write_yaml(home / "profile.yaml", meta)
        (home / "SOUL.md").write_text(soul + "\n", encoding="utf-8")
        granted = providers.grant_provider(chief_model["provider"], home) if chief_model["provider"] else {"keys": 0}
        # The role pack: its skills (pinned), the Second Brain at its level, the tool preset, the worker-mode guards.
        record: dict[str, Any] = {
            "schema": role_packs.RECORD_SCHEMA,
            "id": name,
            "displayName": display_name,
            "role": role,
            "roleType": brief["role"]["type"],
            "roleLabel": brief["role"]["label"],
            "mintedAt": role_packs.stamp(),
            "ownerApproved": True,
            "soulSha256": role_packs.soul_sha(soul + "\n"),
            "templateVersion": role_packs.packs()["templateVersion"],
            "packVersion": role_packs.packs()["version"],
            "appVersion": role_packs.app_version(),
            "useFor": brief["useFor"],
            "notFor": brief["notFor"],
            "acceptance": brief["acceptance"],
            "firstCard": {"id": "", "title": brief["firstTask"]},
        }
        record.update(role_packs.setup(home, {"role": brief["role"], "vault": brief["vault"], "routine": brief["routine"], "display_name": display_name}))
        record["written"]["files"] = ["SOUL.md", "profile.yaml", "config.yaml", *record["written"]["files"]]
        record["written"]["outside"] = [f"workspaces/{name}" if not cwd else "", "bot-sections.json", f"fleet/records/{name}.json", "kanban.db"]
        record["written"]["outside"] = [w for w in record["written"]["outside"] if w]
        _sections_assign(name, TEAM_SECTION)
        if face is not None:
            looks.write_face(name, face)
        card = role_packs.create_first_card(record, workdir, record["skills"])
        record["firstCard"]["id"] = card
        role_packs.write_record(record)
    except Exception:
        logger.warning("mint of %s failed part-way; removing the half-made profile", name)
        _remove_tree(home)
        _undo_outside(name, card)
        raise
    _arm_helper_results()
    logger.info("fleet: minted %s (%s) on %s/%s", name, record["roleType"], chief_model["provider"], chief_model["model"])
    return {
        "ok": True,
        "worker": _describe(home),
        "keys_granted": granted.get("keys", 0),
        "firstCard": record["firstCard"],
        "setup": role_packs.setup_view(name, home),
    }


def _arm_helper_results() -> None:
    """The chief's `Fleet: helper results` job, where this helper's scheduled results go (Q4). A fresh install armed it
    at start-up; an adopted one gets it with its first role-pack helper. It stays when helpers go: with nothing
    waiting it never wakes the model."""
    try:
        from . import learning

        learning.ensure_helper_results(data.chief_home())
    except Exception:
        logger.warning("fleet: couldn't arm the chief's helper-results job; results wait in fleet/inbox", exc_info=True)


def _undo_outside(name: str, card: str = "") -> None:
    """A failed mint leaves nothing outside the profile: its place on the team, its record, its first card."""
    try:
        record = role_packs.drop_record(name)
        role_packs.archive_card(card or str(subdict(record, "firstCard").get("id") or ""))
        path = _root() / "bot-sections.json"
        if path.is_file() and name in subdict(json.loads(path.read_text(encoding="utf-8")), "assign"):
            _sections_assign(name, None)
    except Exception:
        logger.warning("fleet: clean-up after a failed mint of %s was incomplete", name, exc_info=True)


# ---------------------------------------------------------------- model


def models(refresh: bool = False) -> dict[str, Any]:
    return {**providers.connected_models(refresh=refresh), "confirmProviderGrants": True}


def all_models(provider: str, refresh: bool = False) -> dict[str, Any]:
    """Every model one connected provider offers (its whole list, not only Hermes's picks)."""
    return providers.all_models(provider, refresh=refresh)


_confirm_lock = threading.Lock()
_confirmations: dict[str, tuple[float, tuple[str, ...]]] = {}


def _ask_model_confirmation(target: tuple[str, ...], message: str) -> dict[str, Any]:
    """A short-lived, single-use decision. Pending records contain no credential or config values."""
    nonce = secrets.token_urlsafe(24)
    with _confirm_lock:
        now = time.monotonic()
        while _confirmations:
            first = next(iter(_confirmations))
            if len(_confirmations) < 64 and _confirmations[first][0] > now:
                break
            del _confirmations[first]
        _confirmations[nonce] = (now + 300, target)
    return {"ok": False, "confirm": message, "confirmId": nonce}


def _bot_model(home: Path, provider: str, model: str, slot: str, confirmed: bool, confirm_id: str) -> dict[str, Any]:
    """Do not give a bot a key or change its endpoint just to display a model warning."""
    changed, revision = providers.provider_change(provider, home)
    target = (identity.owner_id(), home.name, provider, model, slot, revision)
    if confirmed:
        with _confirm_lock:
            pending = _confirmations.pop(confirm_id, None)
        if not pending or pending[0] <= time.monotonic() or pending[1] != target:
            raise FleetError("This model selection changed or expired. Select the model again.")
    elif changed:
        who = f"{home.name}'s helpers" if slot == "helpers" else home.name
        warning = providers.model_warning(provider, model)
        message = f"Use {provider} / {model} for {who}? This shares the provider's configured key or endpoint with {home.name} and can replace existing access."
        return _ask_model_confirmation(target, "\n\n".join(x for x in (warning, message) if x))

    def assign():
        if slot == "helpers":
            return providers.set_helpers(provider, model, home)
        return providers.choose_model(provider, model, confirm_expensive=confirmed, home=home)

    result = providers.grant_provider(provider, home, revision=revision, assign=assign) if changed else assign()
    if result.get("confirm"):
        return _ask_model_confirmation(target, str(result["confirm"]))
    if result.get("ok"):
        logger.info("fleet: %s now on %s/%s", home.name, provider, model)
        result.setdefault("keys_granted", 0)
    return result


def set_model(profile: str, provider: str, model: str, *, confirm_expensive: bool = False, confirm_id: str = "", tool: bool = False) -> dict[str, Any]:
    profile = (profile or "chief").strip().lower()
    if not providers.offers(provider, model):
        raise FleetError("That model isn't offered by a connected provider. Add the provider's key first.")
    if profile == "chief":
        if confirm_id:
            raise FleetError("This confirmation is for another profile.")
        return providers.choose_model(provider, model, confirm_expensive=confirm_expensive)
    home = persona.profile_home(profile)
    return _bot_model(home, provider, model, "tool" if tool else "model", confirm_expensive, confirm_id)


def _model_home(profile: str) -> Path | None:
    profile = (profile or "chief").strip().lower()
    return None if profile == "chief" else persona.profile_home(profile)


def effort(profile: str) -> dict[str, Any]:
    """How hard the profile's current model thinks, and the levels it takes."""
    return providers.effort(_model_home(profile))


def set_effort(profile: str, value: str) -> dict[str, Any]:
    return providers.set_effort(value, _model_home(profile))


def helpers(profile: str) -> dict[str, Any]:
    """The model a profile's background helpers use ("" for its own)."""
    return providers.helpers(_model_home(profile))


def set_helpers(profile: str, provider: str, model: str, *, confirm: bool = False, confirm_id: str = "") -> dict[str, Any]:
    """Pin a profile's helpers to one of the offered models (a bot gets that provider's key, as with its own model),
    or with both "" let them use the profile's own model."""
    provider, model = (provider or "").strip(), (model or "").strip()
    home = _model_home(profile)
    if (confirm or confirm_id) and (home is None or not provider or not model):
        raise FleetError("This confirmation is for a different model.")
    if provider or model:
        if not providers.offers(provider, model):
            raise FleetError("That model isn't offered by a connected provider. Add the provider's key first.")
        if home is not None:
            return _bot_model(home, provider, model, "helpers", confirm, confirm_id)
    result = providers.set_helpers(provider, model, home)
    if result.get("ok"):
        logger.info("fleet: %s's helpers on %s", (profile or "chief").strip().lower(), f"{provider}/{model}" if model else "its own model")
    return result


# ---------------------------------------------------------------- retire / restore


def _remove_tree(path: Path) -> None:
    def _writable(func, target, _exc):
        try:
            os.chmod(target, stat.S_IWRITE)
            func(target)
        except OSError:
            pass

    for _ in range(3):
        if path.exists():
            shutil.rmtree(path, onexc=_writable)
        if not path.exists():
            return
        time.sleep(0.5)
    if path.exists():
        raise FleetError("Some of the bot's files are in use. Close anything using them and try again.")


def archives() -> list[dict[str, Any]]:
    folder = _archive_dir()
    out = []
    for sidecar in sorted(folder.glob("*.json"), reverse=True) if folder.is_dir() else []:
        try:
            info = json.loads(sidecar.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if Path(info.get("file", "")).is_file():
            info["id"] = sidecar.stem
            out.append(info)
    return out


def _workdir(cwd: str) -> Path:
    """A bot's own working folder: a full path on this PC (never a network share), outside Chief's own files."""
    path = Path(str(cwd).strip().strip('"')).expanduser()
    text = str(path)
    if not path.is_absolute() or text.startswith(("\\\\", "//")):
        raise FleetError("Give the working folder as a full path on this PC, like C:\\Users\\you\\Projects\\research.")
    resolved = path.resolve(strict=False)
    root = _root().resolve(strict=False)
    inside_chief = resolved == root or root in resolved.parents
    in_workspaces = (root / "workspaces") in resolved.parents
    if inside_chief and not in_workspaces:
        raise FleetError("That folder belongs to Chief itself. Choose one of your own folders.")
    return path


def _archive(archive_id: str) -> tuple[Path, dict[str, Any]]:
    """An archive's sidecar and what it says, checked: a bot can write into `fleet-archive\\`, so the archive it
    names must be a file in that folder with the expected name, and the bot id must be a valid one."""
    if not re.fullmatch(r"[a-z0-9-]+-\d{8}-\d{6}", archive_id or ""):
        raise FleetError("Unknown archive.")
    folder = _archive_dir()
    sidecar = folder / f"{archive_id}.json"
    if not sidecar.is_file():
        raise FleetError("Unknown archive.")
    try:
        info = json.loads(sidecar.read_text(encoding="utf-8"))
    except ValueError:
        raise FleetError("That archive's record is damaged.") from None
    if not isinstance(info, dict):
        raise FleetError("That archive's record is damaged.")
    file = Path(str(info.get("file") or ""))
    try:
        inside = file.resolve(strict=False).parent == folder.resolve(strict=False)
    except OSError:
        inside = False
    if not inside or not file.name.startswith(archive_id):
        raise FleetError("That archive's record points outside the archive folder.")
    name = str(info.get("id") or archive_id.rsplit("-", 2)[0])
    if not _NAME.match(name) or name in _RESERVED:
        raise FleetError("That archive's record names an invalid bot.")
    info["id"] = name
    return sidecar, info


def retire(profile: str, *, owner_confirmed: bool) -> dict[str, Any]:
    if not owner_confirmed:
        raise FleetError("Retiring a bot needs the owner's go-ahead. Ask first.")
    name = (profile or "").strip().lower()
    if name in _RESERVED or not _NAME.match(name):
        raise FleetError("That bot can't be retired.")
    home = persona.profile_home(name)
    if _busy(name):
        raise FleetError("That bot is working on a task. Let it finish (or stop the task) before retiring it.")
    summary = _describe(home)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    folder = _archive_dir()
    folder.mkdir(parents=True, exist_ok=True)
    with data.chief_config_scope():
        from hermes_cli.profiles import export_profile

        archive = Path(export_profile(name, str(folder / f"{name}-{stamp}")))
    sidecar = folder / f"{name}-{stamp}.json"
    record = role_packs.read_record(name)
    info = {**summary, "retired_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "file": str(archive)}
    if record:
        info["mintRecord"] = record  # back in fleet/records/ if the bot is restored, gone with the archive
    sidecar.write_text(json.dumps(info, indent=2), encoding="utf-8")
    _remove_tree(home)
    role_packs.drop_record(name)
    _sections_assign(name, None)
    logger.info("fleet: retired %s to %s", name, archive.name)
    return {"ok": True, "archive": f"{name}-{stamp}", "title": summary["title"]}


def restore(archive_id: str) -> dict[str, Any]:
    sidecar, info = _archive(archive_id)
    name = str(info.get("id") or archive_id.rsplit("-", 2)[0])
    if (data.profiles_dir(_root()) / name).exists():
        raise FleetError(f"A bot with the id '{name}' exists again. Retire or rename it first.")
    with data.chief_config_scope():
        from hermes_cli.profiles import import_profile

        home = Path(import_profile(str(info["file"]), name))
    provider = _describe(home)["model"]["provider"]
    granted = providers.grant_provider(provider, home) if provider else {"keys": 0}
    record = info.get("mintRecord")
    if isinstance(record, dict) and record.get("id") == name:
        role_packs.write_record(record)
    _sections_assign(name, TEAM_SECTION)
    Path(info["file"]).unlink(missing_ok=True)
    sidecar.unlink(missing_ok=True)
    logger.info("fleet: restored %s", name)
    return {"ok": True, "worker": _describe(home), "keys_granted": granted.get("keys", 0)}


def remove_archive(archive_id: str) -> dict[str, Any]:
    sidecar, info = _archive(archive_id)
    Path(info["file"]).unlink(missing_ok=True)
    sidecar.unlink(missing_ok=True)
    return {"ok": True}


# ---------------------------------------------------------------- the chief's tools

# The owner's consent for the tools that create, remove or bring back a bot, or pin a costly model, comes from Hermes's
# approval sheet (`approval_for`, through the plugin's pre_tool_call hook), never from a flag the model sets. Set by
# the plugin once that hook is registered: without it these tools refuse instead of running unasked.
guard = {"active": False}

_GUARDED = ("fleet_mint", "fleet_retire", "fleet_restore")


VAULT_SHEET = {
    "none": "Second Brain: no access",
    "read": "Second Brain: read only",
    # The owner's tick: approving a sheet with this line is what gives a helper write access (never the default).
    "write": "Second Brain: [x] read and write (it can change your notes)",
}


def _add_back(level: str) -> str:
    """What the owner can add back later; a read-only helper's terminal stays out (vault_guard.py)."""
    if level == "read" and role_packs.packs().get("readOnlyToolsOff"):
        return "you can add any back in its drawer except the terminal, which could change your notes"
    return "you can add any back in its drawer"


def _mint_sheet(args: dict[str, Any]) -> list[str]:
    """The role pack and first job on the approval sheet: one approval covers everything the owner sees here."""
    try:
        role = role_packs.pack(str(args.get("role_type") or ""))
        level = role_packs.vault_for(role, args.get("vault"))
    except role_packs.RolePackError:
        return ["Role type: ? (the mint will refuse it)"]
    given = args.get("acceptance")
    checks = [c for c in (given if isinstance(given, list) else []) if str(c).strip()]
    off = [role_packs.toolset_label(t) for t in role_packs.tools_off(role, level)]
    lines = [
        f"Role type: {role['label']} (skills: {', '.join(role.get('skills') or [])}, kept for good)",
        f"Use for: {_one_line(args.get('use_for'), 200) or '?'}",
        f"Not for: {_one_line(args.get('not_for'), 200) or '?'}",
        VAULT_SHEET[level],
        f"Tools left out: {', '.join(off) or 'none'} ({_add_back(level)})",
        "Its scheduled results: to the chief, who checks them; failures straight to you",
        f"First job: {_one_line(args.get('first_task'), 300) or '?'}",
        *[f"Done when {i}: {_one_line(c, 200)}" for i, c in enumerate(checks[:5], 1)],
    ]
    routine = args.get("routine") if isinstance(args.get("routine"), dict) else None
    if routine:
        lines.append(f"Routine: {_one_line(routine.get('schedule'), 60)}: {_one_line(routine.get('prompt'), 160)}")
    return lines


def approval_for(tool_name: str, args: Any) -> dict[str, Any] | None:
    """The approval this fleet call needs, as Hermes's pre_tool_call answer, or None."""
    import hashlib

    args = args if isinstance(args, dict) else {}
    if tool_name == "fleet_mint":
        soul = str(args.get("soul") or "").strip()
        lines = [
            f"Create a new bot: {' '.join(str(args.get('display_name') or '?').split())} ({' '.join(str(args.get('role') or '').split())})",
            f"Id: {args.get('id') or '?'}",
        ]
        if args.get("cwd"):
            lines.append(f"Working folder: {args.get('cwd')}")
        lines += _mint_sheet(args)
        lines += ["", "Its SOUL:", soul[:1200] + ("…" if len(soul) > 1200 else "")]
        reason = "\n".join(lines)
    elif tool_name == "fleet_retire":
        reason = f"Retire the bot {args.get('profile') or '?'} (it is archived and can be restored)"
    elif tool_name == "fleet_restore":
        reason = f"Bring back the retired bot from archive {args.get('archive_id') or '?'}"
    elif tool_name == "fleet_set_model" and args.get("confirm_expensive"):
        reason = f"Pin {args.get('profile') or '?'} to {args.get('provider') or '?'} / {args.get('model') or '?'}. This may cost more than usual."
        if str(args.get("profile") or "").strip().lower() != "chief":
            reason += " This can share or replace the bot's provider key and endpoint."
    else:
        return None
    # "Always allow" can only ever trust this exact request, never every future one.
    key = hashlib.sha256(json.dumps(args, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:16]
    return {"action": "approve", "message": reason, "rule_key": f"chief:{tool_name.replace('_', '-')}:{key}"}


def pre_tool_call(tool_name: str = "", args: Any = None, **_kw: Any) -> dict[str, Any] | None:
    """Hermes's hook: never raises; a fleet call it can't read asks anyway."""
    try:
        return approval_for(str(tool_name or ""), args)
    except Exception:
        if str(tool_name or "") in _GUARDED or tool_name == "fleet_set_model":
            return {"action": "approve", "message": f"A fleet action: {tool_name}", "rule_key": "chief:fleet-unknown"}
        return None


def _consented() -> bool:
    if not guard["active"]:
        raise FleetError("This needs the owner's approval, and the approval check isn't available. Ask the owner to do it in the app.")
    return True


def _tool(fn):
    def handle(args: dict, **_kw) -> str:
        try:
            result = fn(args or {})
        except (FleetError, persona.PersonaError, looks.LookError, providers.ProvidersError, role_packs.RolePackError) as exc:
            result = {"ok": False, "error": str(exc)}
        except Exception as exc:  # never a traceback (or a value) into the conversation
            logger.warning("fleet tool failed: %s", type(exc).__name__)
            result = {"ok": False, "error": f"That didn't work ({type(exc).__name__})."}
        return json.dumps(result)

    return handle


def _schema(name: str, description: str, properties: dict, required: tuple = ()) -> dict:
    return {"name": name, "description": description, "parameters": {"type": "object", "properties": properties, "required": list(required)}}


_S = {"type": "string"}
_B = {"type": "boolean"}

TOOLS = (
    (
        "fleet_roster",
        _schema(
            "fleet_roster",
            "List the chief's workforce: each bot's id, name, role, model, working folder and whether it is busy, plus retired bots that can be restored.",
            {},
        ),
        _tool(lambda a: roster()),
        "👥",
    ),
    (
        "fleet_models",
        _schema("fleet_models", "List every model of the owner's connected providers (what a bot can be pinned to).", {}),
        _tool(lambda a: models()),
        "🧠",
    ),
    (
        "fleet_mint",
        _schema(
            "fleet_mint",
            "Create a new specialist bot. ONLY after the owner has signed off on the SOUL draft in this chat "
            "(the app then asks them on its approval sheet, with the SOUL, its role pack, its Second Brain access and its first job). "
            "It starts on the chief's model, with its own working folder, its role's skills (pinned), the role's tool preset, the app's "
            "guards in its own runs, and a first card in goal mode with the acceptance checks. The SOUL needs the sections Job, "
            "Hard constraints, Reporting and hand-off, What you are not, When you disagree, and may name only skills the bot will have.",
            {
                "id": {**_S, "description": "short lowercase id, e.g. research-desk"},
                "display_name": {**_S, "description": "the bot's human first name"},
                "role": {**_S, "description": "short role, e.g. Researcher"},
                "description": {**_S, "description": "one or two sentences on what it is good at (used for routing)"},
                "role_type": {**_S, "enum": ["researcher", "writer", "builder", "operator", "reviewer"], "description": "its role pack"},
                "use_for": {**_S, "description": "what to send it (routing)"},
                "not_for": {**_S, "description": "what not to send it (routing)"},
                "acceptance": {"type": "array", "items": _S, "minItems": 2, "maxItems": 5, "description": "2-5 checks: how its work is judged done"},
                "first_task": {**_S, "description": "its first real task, small enough to check against the acceptance checks"},
                "vault": {
                    **_S,
                    "enum": ["none", "read", "write"],
                    "description": "Second Brain access; leave it out for the role's default (read; none for a builder). "
                    "write only when the owner asked for a note-writing helper: the approval sheet shows it ticked",
                },
                "routine": {"type": "object", "description": "operators only, optional: {name, schedule, prompt}, its own scheduled check"},
                "soul": {**_S, "description": "the signed one-screen SOUL.md text"},
                "cwd": {**_S, "description": "optional working folder (absolute path)"},
                "look": {
                    "type": "object",
                    "description": "optional face, as set_bot_look takes it: {style: bubble|blob|shape, color: '#rrggbb', body, eyes, "
                    "cheeks, shape, seed, blobKind}",
                },
            },
            ("id", "display_name", "role", "description", "role_type", "use_for", "not_for", "acceptance", "first_task", "soul"),
        ),
        _tool(
            lambda a: mint(
                a.get("id", ""),
                a.get("display_name", ""),
                a.get("role", ""),
                a.get("description", ""),
                a.get("soul", ""),
                owner_signed=_consented(),
                cwd=str(a.get("cwd") or ""),
                look=a.get("look") if isinstance(a.get("look"), dict) else None,
                role_type=str(a.get("role_type") or ""),
                use_for=str(a.get("use_for") or ""),
                not_for=str(a.get("not_for") or ""),
                acceptance=a.get("acceptance"),
                first_task=str(a.get("first_task") or ""),
                vault=str(a.get("vault") or "") or None,
                routine=a.get("routine"),
            )
        ),
        "🛠️",
    ),
    (
        "fleet_set_model",
        _schema(
            "fleet_set_model",
            "Pin a bot (or 'chief') to a model from fleet_models. Its provider key goes with it. "
            "If confirmation is needed, repeat with confirm_expensive=true and pass any returned confirmId as confirm_id. The app asks the owner.",
            {"profile": _S, "provider": _S, "model": _S, "confirm_expensive": _B, "confirm_id": _S},
            ("profile", "provider", "model"),
        ),
        _tool(
            lambda a: set_model(
                a.get("profile", ""),
                a.get("provider", ""),
                a.get("model", ""),
                tool=True,
                confirm_expensive=a.get("confirm_expensive") is True and _consented(),
                confirm_id=str(a.get("confirm_id") or ""),
            )
        ),
        "🔁",
    ),
    (
        "fleet_retire",
        _schema(
            "fleet_retire",
            "Retire (unmint) a bot: it is archived (restorable) and removed. The app asks the owner on its approval sheet.",
            {"profile": _S},
            ("profile",),
        ),
        _tool(lambda a: retire(a.get("profile", ""), owner_confirmed=_consented())),
        "📦",
    ),
    (
        "fleet_restore",
        _schema("fleet_restore", "Bring a retired bot back from its archive (ids from fleet_roster).", {"archive_id": _S}, ("archive_id",)),
        _tool(lambda a: _consented() and restore(a.get("archive_id", ""))),
        "♻️",
    ),
    ("set_bot_look", looks.TOOL_SCHEMA, _tool(looks.set_bot_look), "🎨"),
)
