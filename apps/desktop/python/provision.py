"""Prepare a Hermes profile for the app, idempotently, through Hermes's own config code.

Run by the desktop app with the payload's Python, HERMES_HOME set to the profile folder:

    python provision.py --plugins-src <dir> --bridge-port 7790 [--plugin chief-dashboard-bridge]

- Copies each bundled plugin into the profile's `plugins/` when its files differ, and removes a plain-text `.token`
  an older install left there (the app seals the bridge token with DPAPI and rotates one that was exposed).
  Hermes's own override for bundled plugins would replace upstream's whole plugins folder, so the app's
  plugins are user plugins that the app keeps current.
- Enables them in config.yaml, with gateway injection allowed (the bridge's chat platform needs it).
- Sets the bridge port, turns on the Command Center platform and makes the owner's chat its home channel
  (where scheduled jobs and notices go) in the profile .env.
- Stamps a new profile's config with Hermes's current schema version before writing anything else.
- Marks the profile's gateway as standalone (`gateway.standalone: true`): the app runs it, and Hermes otherwise
  refuses a named profile's own gateway on a PC where no Hermes launcher is registered for that profile.
- Keeps local models on the catalog the release shipped (`local_runtime.catalog_refresh: false`, patch 0006).
- Gives the chief twice Hermes's default memory (4400 / 2750 characters) unless the owner set their own.
- Gives the chief the `kanban` toolset (delegating to workers) and the bridge's `fleet` toolset (mint, re-pin,
  retire and restore workers), and, unless the owner chose otherwise,
  `display.busy_input_mode: steer`, so a message sent while the chief works is added to that work instead of
  stopping it; Hermes's echo of that is off for the app's platform and its one-time `/busy` tip counts as seen.
- Keeps Hermes 0.22.0's history clean-up (`sessions.auto_prune: true`) unless the owner chose.
- Lets the chief's questions wait half an hour (`agent.clarify_timeout: 1800`; Hermes 0.23 gives up after 90 s)
  unless the owner chose.
- Gives the curator a 90-day window (`curator.archive_after_days: 90`, Hermes's default is 30) for the chief and each
  helper that doesn't set its own, and keeps the worker-mode bridge copy of each helper that has one current
  (`tend_helpers`).

Prints one JSON object: {"ok": true, "changed": [...]}.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

_SKIP = {"__pycache__", ".token"}


def _digest(folder: Path) -> str:
    h = hashlib.sha256()
    if not folder.is_dir():
        return ""
    for path in sorted(p for p in folder.rglob("*") if p.is_file() and not (_SKIP & set(p.relative_to(folder).parts))):
        h.update(path.relative_to(folder).as_posix().encode())
        h.update(path.read_bytes())
    return h.hexdigest()


def sync_plugin(src: Path, dst: Path) -> bool:
    # A plain-text bridge token from an older install: never kept (the agent's file tools can read it).
    (dst / ".token").unlink(missing_ok=True)
    if _digest(src) == _digest(dst):
        return False
    staging = dst.with_name(dst.name + ".updating")
    shutil.rmtree(staging, ignore_errors=True)
    shutil.copytree(src, staging, ignore=shutil.ignore_patterns("__pycache__", ".token"))
    old = dst.with_name(dst.name + ".old")
    shutil.rmtree(old, ignore_errors=True)
    if dst.exists():
        os.replace(dst, old)
    os.replace(staging, dst)
    shutil.rmtree(old, ignore_errors=True)
    return True


def _same_named(name: str, roots: list[Path], target: Path) -> bool:
    """A skill with this name somewhere else in these skill folders (the owner's, at another path)."""
    for root in roots:
        if root.is_dir() and any(p.resolve() != target.resolve() for p in root.rglob(f"{name}/SKILL.md")):
            return True
    return False


def install_bundled_skills(src: Path, dest: Path, external: list[Path] | None = None) -> list[str]:
    """Install the app's skills into the chief's profile. A skill the app installed earlier is updated only if
    the owner hasn't edited it; a same-named skill the app didn't install is never touched, at this path or any
    other in the profile's skills or its `skills.external_dirs` (it would be shadowed or duplicated)."""
    if not src.is_dir():
        return []
    record_path = dest / ".chief-bundled.json"
    try:
        record = json.loads(record_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        record = {}
    changed = []
    for skill in sorted(src.glob("*/*/SKILL.md")):
        rel = skill.relative_to(src).as_posix()
        target = dest / rel
        new = skill.read_text(encoding="utf-8")
        new_hash = hashlib.sha256(new.encode("utf-8")).hexdigest()
        if target.exists():
            current = hashlib.sha256(target.read_bytes()).hexdigest()
            if current == new_hash:
                record[rel] = new_hash
                continue
            if record.get(rel) != current:
                continue  # the owner's own skill, or edited by the owner: keep it
        elif _same_named(skill.parent.name, [dest, *(external or [])], target):
            continue  # the owner has a skill of this name elsewhere: theirs stays the only one
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(new, encoding="utf-8", newline="\n")
        record[rel] = new_hash
        changed.append(f"skill {skill.parent.name}")
    dest.mkdir(parents=True, exist_ok=True)
    record_path.write_text(json.dumps(record, indent=2), encoding="utf-8")
    return changed


TOOLKIT = "obsidian-second-brain"


def external_skill_dirs(home: Path) -> list[Path]:
    try:
        import yaml

        config = yaml.safe_load((home / "config.yaml").read_text(encoding="utf-8")) or {}
    except (OSError, ValueError):
        return []
    skills = config.get("skills") if isinstance(config.get("skills"), dict) else {}
    return [Path(str(d)) for d in skills.get("external_dirs") or []]


def owner_toolkit(home: Path) -> Path | None:
    """An adopted install's own copy of the toolkit, in one of its `skills.external_dirs` (a profile copy would
    shadow it, skill by skill, with a different version). None when it has none."""
    try:
        import yaml

        config = yaml.safe_load((home / "config.yaml").read_text(encoding="utf-8")) or {}
    except (OSError, ValueError):
        return None
    skills = config.get("skills") if isinstance(config.get("skills"), dict) else {}
    for folder in skills.get("external_dirs") or []:
        candidate = Path(str(folder)) / TOOLKIT
        if candidate.is_dir():
            return candidate
    return None


_UPSTREAM_ROOT = "$HOME/.hermes/skills/obsidian-second-brain"
_TILDE_ROOT = "~/.hermes/skills/obsidian-second-brain"


def _toolkit_layout(src: Path) -> list[tuple[Path, str]]:
    """(source file, path under the install root): skills and the routine blueprints at the root (as the
    toolkit's INSTALL.md lays them out), references and scripts beside them, plus its licence and notices."""
    out: list[tuple[Path, str]] = []
    for base in (src / "skills", src / "optional-skills"):
        for f in sorted(p for p in base.rglob("*") if p.is_file()):
            out.append((f, f.relative_to(base).as_posix()))
    for sub in ("references", "scripts"):
        for f in sorted(p for p in (src / sub).rglob("*") if p.is_file() and "__pycache__" not in p.parts):
            out.append((f, f"{sub}/{f.relative_to(src / sub).as_posix()}"))
    for name in ("LICENSE", "NOTICE.md", "vendor.json", "pyproject.toml"):
        if (src / name).is_file():
            out.append((src / name, name))
    return out


def _toolkit_text(text: str, root: str, python: str, pythonpath: str) -> str:
    """Point the toolkit at its real install folder, and run its helper scripts on the app's own Python
    (its standard-library scripts need nothing else) instead of `uv`, which would download packages."""
    import re

    head = r'uv run --directory "?' + re.escape(_UPSTREAM_ROOT) + r'"?'
    env = f'PYTHONPATH="{pythonpath}" "{python}"' if pythonpath else f'"{python}"'
    text = re.sub(head + r"(?: python)? scripts/([\w./-]+\.py)", lambda m: f'{env} "{root}/scripts/{m.group(1)}"', text)
    text = re.sub(head + r" python -c ", lambda m: f"{env} -c ", text)
    return text.replace(_UPSTREAM_ROOT, root).replace(_TILDE_ROOT, root)


def install_toolkit(src: Path, dest: Path, python: str, pythonpath: str) -> list[str]:
    """Install the vendored Second Brain toolkit into `<profile>/skills/obsidian-second-brain`. Like the
    app's skills: a file the app installed earlier is updated only if the owner hasn't edited it."""
    if not (src / "vendor.json").is_file():
        return []
    root = dest.as_posix()
    record_path = dest / ".chief-bundled.json"
    try:
        record = json.loads(record_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        record = {}
    changed = 0
    for source, rel in _toolkit_layout(src):
        target = dest / rel
        data = source.read_bytes()
        if source.suffix in (".md", ".sh", ".yaml", ".toml"):
            data = _toolkit_text(data.decode("utf-8"), root, python.replace("\\", "/"), pythonpath).encode("utf-8")
        new_hash = hashlib.sha256(data).hexdigest()
        if target.exists():
            current = hashlib.sha256(target.read_bytes()).hexdigest()
            if current == new_hash:
                record[rel] = new_hash
                continue
            if record.get(rel) != current:
                continue  # edited by the owner: keep it
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        record[rel] = new_hash
        changed += 1
    dest.mkdir(parents=True, exist_ok=True)
    record_path.write_text(json.dumps(record, indent=2), encoding="utf-8")
    version = json.loads((src / "vendor.json").read_text(encoding="utf-8")).get("version", "")
    return [f"{TOOLKIT} {version}: {changed} files"] if changed else []


def _other_platform_keys() -> list[str]:
    """The config.yaml keys of every messaging platform Hermes knows except the app's own (gateway.config.Platform;
    the CLI's key is "cli"). Empty when Hermes can't say, so nothing is pinned by guesswork."""
    try:
        from gateway.config import Platform

        keys = [("cli" if p.name == "LOCAL" else str(p.value)) for p in Platform]
    except Exception:
        return []
    return [k for k in keys if k and k != "command_center"]


CURATOR_ARCHIVE_DAYS = 90
BRIDGE = "chief-dashboard-bridge"


def _helper_homes(home: Path) -> list[Path]:
    """The chief's fellow profiles (its helpers): folders next to it with a config.yaml."""
    if home.parent.name != "profiles" or not home.parent.is_dir():
        return []
    return sorted(p for p in home.parent.iterdir() if p.is_dir() and p != home and (p / "config.yaml").is_file())


def _has_mint_record(home: Path, helper_name: str) -> bool:
    """True only when `<root>/fleet/records/<helper_name>.json` exists and names this helper."""
    record_path = home.parent.parent / "fleet" / "records" / f"{helper_name}.json"
    if not record_path.is_file():
        return False
    try:
        record = json.loads(record_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(record, dict) and record.get("id") == helper_name


def tend_helpers(home: Path, plugins_src: Path) -> list[str]:
    """What an update does to the helpers, all of it plainly safe (docs/PROGRESS.md 0.1.59's migration note):

    - a helper that runs the bridge in worker mode (minted with a role pack, or the owner turned its guards on) gets
      the new plugin copy, so its guards stay current; one without it is left alone;
    - a minted role-pack helper (one that BOTH runs in `mode: worker` AND has `<root>/fleet/records/<id>.json`) gets
      `gateway.standalone: true` and `kanban.dispatch_in_gateway: false` only when those keys are unset, so helpers
      without a mint record stay untouched and explicit owner choices are kept;
    - a helper whose config doesn't set `curator.archive_after_days` gets 90 (Hermes's default is 30): the curator
      only ever keeps its skills longer. A value the owner set is kept.
    Nothing else in a helper changes."""
    import yaml
    from hermes_cli.config_backend import write_config_key

    out: list[str] = []
    for helper in _helper_homes(home):
        try:
            raw = yaml.safe_load((helper / "config.yaml").read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError):
            continue
        raw = raw if isinstance(raw, dict) else {}
        plugins = raw.get("plugins") if isinstance(raw.get("plugins"), dict) else {}
        entry = (plugins.get("entries") or {}).get(BRIDGE) if isinstance(plugins.get("entries"), dict) else None
        settings = entry.get("settings") if isinstance(entry, dict) and isinstance(entry.get("settings"), dict) else {}
        is_worker = settings.get("mode") == "worker"
        if is_worker and (helper / "plugins" / BRIDGE).is_dir():
            if sync_plugin(plugins_src / BRIDGE, helper / "plugins" / BRIDGE):
                out.append(f"helper {helper.name}: guards updated")
        if is_worker and _has_mint_record(home, helper.name):
            gateway = raw.get("gateway") if isinstance(raw.get("gateway"), dict) else {}
            if "standalone" not in gateway:
                write_config_key(helper / "config.yaml", "gateway.standalone", True)
                out.append(f"helper {helper.name}: gateway standalone")
            kanban = raw.get("kanban") if isinstance(raw.get("kanban"), dict) else {}
            if "dispatch_in_gateway" not in kanban:
                write_config_key(helper / "config.yaml", "kanban.dispatch_in_gateway", False)
                out.append(f"helper {helper.name}: kanban dispatch off")
        curator = raw.get("curator") if isinstance(raw.get("curator"), dict) else {}
        if "archive_after_days" not in curator:
            write_config_key(helper / "config.yaml", "curator.archive_after_days", CURATOR_ARCHIVE_DAYS)
            out.append(f"helper {helper.name}: curator 90 days")
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--plugins-src", required=True)
    parser.add_argument("--bridge-port", type=int, required=True)
    parser.add_argument("--plugin", action="append", default=[])
    parser.add_argument("--skills-src", default="", help="bundled skills (default: <plugins-src>/chief-dashboard-bridge/skills)")
    parser.add_argument("--vendor-src", default="", help="the vendored Second Brain toolkit (default: <plugins-src>/../vendor/obsidian-second-brain)")
    parser.add_argument("--adopted", action="store_true", help="an existing install the app took over: its own copy of the toolkit is kept, not shadowed")
    args = parser.parse_args()
    home = Path(os.environ["HERMES_HOME"])
    home.mkdir(parents=True, exist_ok=True)
    names = args.plugin or ["chief-dashboard-bridge"]
    changed: list[str] = []

    for name in names:
        if sync_plugin(Path(args.plugins_src) / name, home / "plugins" / name):
            changed.append(f"plugin {name}")

    skills_src = Path(args.skills_src) if args.skills_src else Path(args.plugins_src) / "chief-dashboard-bridge" / "skills"
    changed += install_bundled_skills(skills_src, home / "skills", external_skill_dirs(home))
    vendor = Path(args.vendor_src) if args.vendor_src else Path(args.plugins_src).parent / "vendor" / TOOLKIT
    own_toolkit = owner_toolkit(home) if args.adopted else None
    if own_toolkit is None:
        # The agent's own `python` (the interpreter Hermes puts first on its PATH, with the bundled packages on
        # PYTHONPATH), not a path: the installed app's folder is named for its version, so naming it rewrote every
        # toolkit file at each update, and Fleet Health counted those as edits.
        changed += install_toolkit(vendor, home / "skills" / TOOLKIT, "python", "")

    from cli import save_config_value
    from hermes_cli.config import load_config, load_env, save_env_value
    from hermes_cli.config_defaults import DEFAULT_CONFIG

    # A new profile: stamp the current schema version before writing anything, or Hermes's start-up
    # migration reads the file as pre-version-12 and skips (it did on the first 0.1.1 start).
    if not (home / "config.yaml").exists():
        save_config_value("_config_version", DEFAULT_CONFIG["_config_version"])
        changed.append("config version")

    config = load_config() or {}
    plugins = config.get("plugins") if isinstance(config.get("plugins"), dict) else {}
    enabled = list(plugins.get("enabled") or [])
    for name in names:
        if name not in enabled:
            enabled.append(name)
            changed.append(f"enabled {name}")
    if enabled != list(plugins.get("enabled") or []):
        save_config_value("plugins.enabled", enabled)
    entries = plugins.get("entries") if isinstance(plugins.get("entries"), dict) else {}
    for name in names:
        entry = entries.get(name) if isinstance(entries.get(name), dict) else {}
        if entry.get("allow_gateway_injection") is not True:
            save_config_value(f"plugins.entries.{name}.allow_gateway_injection", True)
            changed.append(f"{name} gateway injection")
        if "allow_tool_override" not in entry:
            save_config_value(f"plugins.entries.{name}.allow_tool_override", False)

    toolsets = list(config.get("toolsets") or ["hermes-cli"])
    added = [t for t in ("kanban", "fleet") if t not in toolsets]
    if added:
        save_config_value("toolsets", toolsets + added)
        changed.append("toolsets: " + ", ".join(added))
    # load_config() merges Hermes's defaults in, so read the file itself to see what the owner actually set.
    try:
        import yaml

        raw = yaml.safe_load((home / "config.yaml").read_text(encoding="utf-8")) or {}
    except (OSError, ValueError):
        raw = {}
    # The app runs one gateway of its own for this profile. Hermes refuses a named profile's gateway unless a
    # launcher for it is registered on this Windows account (a per-user check, not per install) or the profile
    # opts out of the host multiplexer: `gateway.standalone: true`, Hermes's documented opt-out.
    gateway = raw.get("gateway") if isinstance(raw.get("gateway"), dict) else {}
    if gateway.get("standalone") is not True:
        save_config_value("gateway.standalone", True)
        changed.append("gateway: standalone")
    display = raw.get("display") if isinstance(raw.get("display"), dict) else {}
    if not display.get("busy_input_mode"):
        save_config_value("display.busy_input_mode", "steer")
        changed.append("busy input: steer")
    # The chat tags a message sent while the chief works "Added while working"; Hermes's own echo of it ("⏩ Steered
    # into current run…") is off for the app's platform only, and its one-time tip (which suggests typing `/busy
    # interrupt`, a mode that would stop the work instead) counts as seen. Unless the owner chose.
    platforms = (display.get("platforms") if isinstance(display.get("platforms"), dict) else {}) or {}
    ours = platforms.get("command_center") if isinstance(platforms.get("command_center"), dict) else {}
    if "busy_steer_ack_enabled" not in ours:
        save_config_value("display.platforms.command_center.busy_steer_ack_enabled", False)
        changed.append("busy input: no steer echo in the app")
    onboarding = raw.get("onboarding") if isinstance(raw.get("onboarding"), dict) else {}
    seen = onboarding.get("seen") if isinstance(onboarding.get("seen"), dict) else {}
    if "busy_input_prompt" not in seen:
        save_config_value("onboarding.seen.busy_input_prompt", True)
        changed.append("busy input: tip seen")
    # Hermes 0.22.5 stopped cleaning up old history by default and asks in the chat, with commands, when the disk runs
    # low. Keep 0.22.0's behaviour (ended conversations idle for 90 days go), unless the owner chose.
    sessions = raw.get("sessions") if isinstance(raw.get("sessions"), dict) else {}
    if "auto_prune" not in sessions:
        save_config_value("sessions.auto_prune", True)
        changed.append("history: old conversations cleaned up")
    # Hermes 0.23 drops a question nobody answered after 90 seconds (it was an hour) and lowers a stored hour to 90 s.
    # The chat keeps the question on a card the owner can come back to, and writing anything instead answers it at once,
    # so the app keeps half an hour, unless the owner chose (an hour was Hermes's default, never a choice).
    agent = raw.get("agent") if isinstance(raw.get("agent"), dict) else {}
    if agent.get("clarify_timeout", 3600) == 3600:
        save_config_value("agent.clarify_timeout", 1800)
        changed.append("questions: wait half an hour")
    # Replies show in the app as they're written: Hermes streams draft frames to the chat platform (the bridge
    # adapter opts in; `streaming.transport` stays "auto"). Hermes's master switch is global, so on an adopted
    # install every other platform the owner may run is pinned to today's behaviour (a per-platform value can
    # only narrow the switch), unless the owner already chose. Settings → General can turn it off again.
    streaming = raw.get("streaming") if isinstance(raw.get("streaming"), dict) else {}
    if "enabled" not in streaming:
        if args.adopted:
            platforms = (display.get("platforms") if isinstance(display.get("platforms"), dict) else {}) or {}
            for key in _other_platform_keys():
                chosen = platforms.get(key) if isinstance(platforms.get(key), dict) else {}
                if "streaming" not in chosen:
                    save_config_value(f"display.platforms.{key}.streaming", False)
        save_config_value("streaming.enabled", True)
        changed.append("streaming: on")
    # The chief carries more than a single-job bot: twice Hermes's default memory, unless the owner chose.
    memory = raw.get("memory") if isinstance(raw.get("memory"), dict) else {}
    for key, value in (("memory_char_limit", 4400), ("user_char_limit", 2750)):
        if key not in memory:
            save_config_value(f"memory.{key}", value)
            changed.append(f"memory.{key}")

    # Local models: the catalog the release shipped (Hermes otherwise swaps in upstream main's newest list every
    # six hours, unsigned; `catalog_refresh` is the app's patch 0006), unless the owner chose.
    local_runtime = raw.get("local_runtime") if isinstance(raw.get("local_runtime"), dict) else {}
    if "catalog_refresh" not in local_runtime:
        save_config_value("local_runtime.catalog_refresh", False)
        changed.append("local models: the shipped catalog")

    # The curator puts a skill nobody used away after 90 days, not Hermes's 30 (pinned skills never), unless the
    # owner chose. Gentler than before: it only ever keeps skills longer.
    curator = raw.get("curator") if isinstance(raw.get("curator"), dict) else {}
    if "archive_after_days" not in curator:
        save_config_value("curator.archive_after_days", CURATOR_ARCHIVE_DAYS)
        changed.append("curator: 90 days")
    changed += tend_helpers(home, Path(args.plugins_src))

    env = load_env()
    for key, value in (("COMMAND_CENTER_ENABLED", "true"), ("COMMAND_CENTER_ALLOW_ALL_USERS", "true"), ("CHIEF_DASHBOARD_PORT", str(args.bridge_port))):
        if env.get(key) != value:
            save_env_value(key, value)
            changed.append(key)
    # The owner's chat is the home channel: scheduled-job results and gateway notices go there.
    if not env.get("COMMAND_CENTER_HOME_CHANNEL"):
        save_env_value("COMMAND_CENTER_HOME_CHANNEL", "owner")
        changed.append("COMMAND_CENTER_HOME_CHANNEL")

    # New skills or a new bridge reach the open conversation at its next message, not only after a fresh start: Hermes
    # 0.23 keeps a conversation on the system prompt it started with until asked to rebuild it once.
    warnings: list[str] = []
    if any(item.startswith(("plugin ", "skill ", TOOLKIT)) for item in changed) and (home / "state.db").is_file():
        try:
            try:
                from persistence_assembly import open_persistence, profile_scope
            except ModuleNotFoundError as exc:
                if exc.name != "persistence_assembly":
                    raise
                # Chief 0.23.1 predates the persistence interface.
                from hermes_state import SessionDB

                with SessionDB(db_path=home / "state.db") as db:
                    db.request_prompt_refresh()
            else:
                # The 1.x SessionDB compatibility shim lacks prompt refresh.
                with open_persistence(profile_scope(home=home), eager=True) as store:
                    store.sessions.request_prompt_refresh()
            changed.append("open conversations: prompt refreshed")
        except Exception:
            warnings.append("Could not refresh existing conversations. Start a new chat to load updated skills.")

    print(json.dumps({"ok": True, "changed": changed, **({"warnings": warnings} if warnings else {})}))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # the app shows this; never a traceback with paths or values
        print(json.dumps({"ok": False, "error": f"Preparing Hermes failed ({type(exc).__name__}: {str(exc)[:200]})"}))
        sys.exit(1)
