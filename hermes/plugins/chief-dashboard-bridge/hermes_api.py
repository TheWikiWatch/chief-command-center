"""Every part of Hermes the bridge relies on, in one list, checked when the gateway starts.

Hermes is upstream code that changes between releases, and the bridge uses some of its private names. When one
moves, the feature that needs it must say so, not fail quietly: `check()` imports every listed name (in the
background, once per process) and `/health` reports the features that are missing, which the dashboard's status
sheet shows. `get()` is the way in for code that must not fail silently (approvals first): a missing name is
logged once as a warning and raised as `HermesMissing`.

`hermes/tests/test_hermes_api.py` fails when a plugin module imports a Hermes name that isn't listed here, so
the check stays complete, and the upstream compatibility suite runs `check()` against a candidate Hermes.
"""

from __future__ import annotations

import importlib
import logging
import threading
from typing import Any

logger = logging.getLogger("chief-dashboard-bridge")

# feature -> {module: (names...)}; an empty tuple means the module itself. A name written "new|old" is found under
# either (the first that exists): how the bridge spans a Hermes rename without a release in lockstep.
CAPABILITIES: dict[str, dict[str, tuple[str, ...]]] = {
    "approvals": {
        "tools.approval": ("get_pending_gateway_approval", "list_gateway_approvals", "resolve_gateway_approval"),
        "tools.slash_confirm": ("get_pending",),
        # The words Hermes posts when it asks for an approval: the chat drops that announcement (the sheet shows it).
        "gateway.platforms.base_exec_approval": ("EA_HEADER_TEXT",),
    },
    "questions": {
        "gateway.approval_actor": (),
        "tools.clarify_gateway": ("mark_awaiting_text", "resolve_gateway_clarify", "get_pending_for_session"),
        # The chat apps' "reply skip" line (0.22), in the owner's language, kept off the question card.
        "agent.i18n": ("t",),
    },
    "chat platform": {
        "gateway.config": ("Platform", "PlatformConfig"),
        "gateway.platforms._shared": ("get_scoped_secret", "seed_extra_from_env"),
        "gateway.platforms.base": ("BasePlatformAdapter", "SendResult"),
        "gateway.platforms.event": ("MessageEvent", "MessageType"),
    },
    "status line": {
        "agent.display": ("build_status_phrase",),
    },
    "transcript": {
        # A message sent while the chief worked is stored inside Hermes's out-of-band frame; the chat shows what was typed.
        "agent.conversation_compression": ("_extract_steer_text_from_message",),
    },
    "terminal": {
        # The copies of Hermes's node, npm and Python that commands run with in the installed app, made at start.
        "pm.user_facing": ("user_facing_path",),
    },
    "fresh prompts": {
        # The modern store and the legacy session database are alternatives, checked without opening either.
        "persistence_assembly": ("profile_scope", "open_persistence"),
        "persistence.conversation.sessions": ("SessionRepository",),
        "hermes_state": ("SessionDB",),
    },
    "taking a message back": {
        # `/undo`, and Hermes's own plan of which message it would remove (data.last_owner_turn).
        "persistence_assembly": ("open_persistence_reader",),
        "tools.slash_confirm": ("resolve",),
    },
    "profiles": {
        "hermes_constants": (
            "get_default_hermes_root",
            "get_hermes_home",
            "named_profile_is_deleted",
            "reset_hermes_home_override",
            "set_hermes_home_override",
        ),
        "hermes_cli": (),
        # The chief's (and a bot's) secret scope around every Hermes call (data.chief_config_scope).
        "agent.secret_scope": ("build_profile_secret_scope", "reset_secret_scope", "set_secret_scope"),
        "agent.runtime_scope": ("bind_profile_scope",),
        # Hermes's one-key config writer (settings, models, the fleet, the Second Brain, speech, local models).
        "cli": ("save_config_value",),
    },
    "models and keys": {
        "hermes_cli.auth": ("PROVIDER_REGISTRY", "has_usable_secret"),
        "hermes_cli.config": (
            "custom_endpoint_key_env",
            "get_config_path",
            "load_config",
            "load_env",
            "read_user_config_raw",
            "remove_env_value",
            "save_env_value",
        ),
        # Reasoning effort per model: the levels a route takes.
        "agent.reasoning_effort": ("route_supported_efforts",),
        "hermes_cli.credential_lifecycle": ("remove_provider_env_credential", "save_provider_env_credential"),
        "hermes_cli.inventory": ("build_model_options_payload", "load_picker_context"),
        # One provider's model list, fetched now (setup/models); OpenRouter's whole catalog, read with the helpers Hermes
        # filters its own short list with (fleet/models/all).
        "hermes_cli.models": (
            "provider_model_ids",
            "_OPENROUTER_CATALOG_URL",
            "_chat_catalog_rows",
            "_configured_relay_base_url",
            "_fetch_live_catalog_index",
            "_openrouter_model_supports_tools",
            "_urlopen_model_catalog_request",
        ),
        "hermes_cli.runtime_provider": ("resolve_runtime_provider",),
        "hermes_cli.web_models": ("CustomEndpointUpdate", "ModelAssignment"),
        "hermes_cli.model_selection_guards": ("combined_selection_warning",),
        "hermes_cli.web_routers.config_env": ("upsert_custom_endpoint", "validate_custom_endpoint"),
        "hermes_cli.web_routers.models": ("get_recommended_default_model", "set_model_assignment"),
        "agent.auxiliary_client": ("call_llm",),
        "agent.model_metadata": ("is_local_endpoint",),
    },
    "identity and memory": {
        "hermes_cli.default_soul": ("DEFAULT_SOUL_MD", "_normalize_soul", "is_legacy_template_soul"),
        "tools.memory_tool": ("ENTRY_DELIMITER", "load_on_disk_store"),
        "tools.threat_patterns": ("scan_for_threats",),
        "agent.prompt_builder": ("_get_context_file_max_chars",),
        "utils": ("atomic_write_text",),
    },
    "fleet": {
        "hermes_cli.profiles": ("create_profile", "export_profile", "import_profile"),
        # A new bot's model and the endpoint it runs on (moved out of hermes_cli.profiles in 0.22.5).
        "hermes_cli.profile_model_seed": ("launch_model_seed", "merge_endpoint_seed"),
    },
    "routines": {
        "cron.jobs": (
            "use_cron_store",
            "list_jobs",
            "get_job",
            "create_job",
            "update_job",
            "pause_job",
            "resume_job",
            "remove_job",
            "trigger_job",
            "_job_output_dir",
            "parse_schedule",
        ),
    },
    "voice": {
        "tools.tool_backend_helpers": ("read_selection",),
        "tools.tts_tool": ("_get_provider", "_load_tts_config", "text_to_speech_tool", "BUILTIN_TTS_PROVIDERS"),
        "tools.tts_command_provider": ("BUILTIN_TTS_PROVIDERS",),
        "agent.tts_registry": ("get_provider",),
        "tools.voice_mode": ("transcribe_recording",),
        "tools.transcription_tools": ("_get_provider", "_load_stt_config", "is_stt_enabled"),
    },
    "tool settings": {
        "hermes_cli.tools_config": ("TOOL_CATEGORIES", "get_nous_subscription_features"),
        "hermes_cli.tools_config_providers": (
            "STT_MODEL_CATALOG",
            "STT_MODEL_CONFIG_KEY|_STT_MODEL_CONFIG_KEY",
            "_visible_providers",
            "provider_readiness_status",
        ),
        "tools.tool_backend_helpers": ("resolve_provider_secret",),
    },
    "local models": {
        # Hermes's managed llama.cpp runtime: its dashboard handlers and their request bodies (local_ai.py).
        "hermes_cli.web_routers.local_models": (
            "JobIdBody",
            "ModelActivateBody",
            "ModelDownloadBody",
            "QuickstartBody",
            "RuntimeInstallBody",
            "ServerActionBody",
            "local_models_activate",
            "local_models_catalog",
            "local_models_delete",
            "local_models_download",
            "local_models_download_pause",
            "local_models_download_resume",
            "local_models_hardware",
            "local_models_job",
            "local_models_jobs",
            "local_models_quickstart",
            "local_models_runtime_install",
            "local_models_server",
            "local_models_status",
        ),
        "hermes_cli.local_runtime.bootstrap": ("ensure_local_runtime", "models_dir"),
        "hermes_cli.config": ("get_config_path", "load_config", "load_config_readonly"),
        # The models folder (patch 0006's `local_runtime.models_dir`), saved with Hermes's one-key writer.
        "cli": ("save_config_value",),
    },
    "failed turns": {
        # Hermes's closing line for a failed turn, shown as a marker under the app's failure card.
        "agent.turn_failure_copy": ("untyped_failed_turn_display_kind",),
    },
    "background work": {
        "tools.async_delegation": ("list_async_delegations",),
        # Each running helper: its record (live log, tool count), a note to it, stopping it.
        "tools.delegate_tool_registry": ("_active_subagents", "_active_subagents_lock", "interrupt_subagent", "steer_subagent"),
    },
    "critical facts": {
        # The plugin API behind ctx.register_system_prompt_section (the owner's facts in each conversation).
        "hermes_cli.plugins_dispatch": ("PluginSystemPromptSection",),
    },
    "images and web search": {
        "hermes_cli.tools_config": (
            "TOOL_CATEGORIES",
            "IMAGEGEN_BACKENDS",
            "_is_provider_active",
            "_plugin_image_gen_catalog",
            "_visible_providers",
            "apply_provider_selection",
            "get_nous_subscription_features",
            "provider_readiness_status",
            "web_provider_capabilities",
        ),
        "hermes_cli.config": ("get_env_value", "load_config", "save_config"),
        "tools.web_tools": ("_get_extract_backend", "_get_search_backend"),
        "tools.registry": ("registry",),
    },
    "tool switches": {
        # Settings → Tools, "What the chief can do" (abilities.py): what a chat gets, the two ways a switch is saved,
        # each tool's own check, and the programs Hermes downloads for computer use and the browser.
        "tools.toolsets": ("_get_platform_tools",),
        "tools.schemas": (),
        "tools.registry": ("registry",),
        "agent.skill_utils": ("parse_config_string_list",),
        "agent.tool_snapshot": ("reprobe_tool_availability",),
        "hermes_cli.config": ("load_config", "save_config"),
        "hermes_cli.tools_config": ("_save_platform_tools",),
        "hermes_cli.browser_runtime": ("chromium_executable",),
        "tools.computer_use.tool": ("check_computer_use_requirements",),
        "tools.computer_use.cua_backend_driver": ("cua_driver_runtime_contract_status",),
        "pm": ("ensure",),
        "pm.install": ("installed_package",),
    },
    "connections": {
        # Nous sign-in: Hermes's dashboard device-code flow, its session table (owned by web_server_oauth since
        # 0.22.5; the router only re-imports it), and sign-out.
        "hermes_cli.web_routers.oauth": ("_start_nous_device_code",),
        "hermes_cli.web_server_oauth": ("_oauth_sessions", "_oauth_sessions_lock"),
        "hermes_cli.auth": ("clear_provider_auth", "invalidate_nous_auth_status_cache"),
        "hermes_cli.nous_account": ("get_nous_portal_account_info",),
        # Quick connections (Nous Connectors).
        # Status reads never create the guest identity (guest_identity_pending, a ConnectorClient of our own);
        # a connect does, through managed_client, attributed to the page.
        "tools.connectors.gateway.config": ("connectors_available", "guest_identity_pending"),
        "tools.connectors.gateway.client": ("ConnectorClient",),
        "tools.connectors.managed": ("managed_client", "managed_kind", "WATCH_TICK_SECONDS", "DESKTOP_PAGE"),
        "tools.connectors.live": ("open",),
        "tools.connectors.operation": ("ConnectionOperation", "Target"),
        # Cancelling a quick sign-in settles its operation, as the chat card's Continue does.
        "tools.connectors.contract": ("SettleReason",),
        "tools.connectors.run": ("drive_operation",),
        "tools.connectors.portal.client": ("PortalConnectorClient",),
        # Work tools (the MCP catalog) and their OAuth.
        "hermes_cli.mcp_catalog": ("list_catalog", "installed_servers", "uninstall_entry"),
        "tools.connectors.mcp": ("_CatalogBackend",),
        # 1.x removed the bundled directory. Configured servers remain independent.
        "hermes_cli.mcp_config": ("_get_mcp_servers",),
        "hermes_cli.web_routers.mcp": ("list_removed_catalog", "install_removed_catalog_entry"),
        "tools.connectors.mcp_oauth": ("cancel_attempt",),
        "tools.mcp_oauth": ("remove_oauth_tokens",),
        "tools.mcp_tool_discovery": ("register_mcp_servers",),
    },
    "redaction": {
        # Hermes's own secret patterns for the bridge's log and problem reports (report.py, __init__.py).
        "agent.redact": ("RedactingFormatter", "redact_sensitive_text"),
    },
    "mail guard": {
        # Our pre_tool_call hook's {"action": "approve"} lands on this gate (mail_guard.py).
        "tools.approval": ("request_tool_approval",),
    },
    "bot looks": {
        # Bot Mode's ui_meta writer (per-key compare-and-swap, 64 KB cap, atomic write), and what its body uses.
        "tui_gateway.methods_profiles": ("_configure_ui_meta",),
        "utils": ("atomic_yaml_write",),
        "hermes_yaml": (),
        # Pets: the petdex gallery, the per-profile store, its frame geometry, and `display.pet` in config.yaml.
        "agent.pet.manifest": ("fetch_manifest",),
        "agent.pet.store": ("install_pet", "thumbnail_png"),
        "agent.pet.constants": ("FRAME_W", "FRAME_H", "FRAMES_PER_STATE", "LOOP_MS", "state_rows_for_grid"),
        "hermes_cli.pets": ("_set_active", "_set_enabled"),
        # Portraits: the chief's image generator, the same tool Settings → Tools tests.
        "tools.registry": ("registry",),
    },
    "role packs": {
        # A new helper's role skills pinned against the curator, and the Second Brain's shared skills locked in its
        # scope (role_packs.py, second_brain.py); its first card on the board and Chief's chat notification sub.
        "tools.skill_usage": ("set_pinned", "set_locked", "get_record", "read_skill_name"),
        "hermes_cli.kanban_db": ("create_task", "archive_task"),
        "hermes_cli.kanban_db_connect": ("connect",),
        "hermes_cli.kanban_db_notify": ("add_notify_sub",),
    },
    "skill-use events": {
        # The plugin hook `on_skill_lifecycle` and the folders a profile resolves skills from (skill_events.py).
        "agent.skill_utils": ("get_all_skills_dirs",),
    },
}


# Where Hermes 1.x keeps what the list above names by its older module (tried first, the old module after it).
# packaging/upstream/drift.py reads this too.
REPLACEMENTS: dict[str, str] = {
    "tools.approval": "approval.gate",
    "tools.threat_patterns": "approval.threat_patterns",
    "tools.clarify_gateway": "approval.clarify_gateway",
    "tools.transcription_tools": "speech.transcription.transcriber",
    "tools.voice_mode": "speech.voice.mode",
    "tools.tts_command_provider": "tools.tts_tool",
}


class HermesMissing(RuntimeError):
    """A part of Hermes the bridge needs isn't there (an upstream change)."""


_warned: set[str] = set()
_lock = threading.Lock()
_result: dict[str, Any] | None = None
_running = False


def get(module: str, name: str = "") -> Any:
    """`module.name` from Hermes, or HermesMissing (logged once as a warning, never a silent None).

    `name` may be "new|old": the first of them the module has."""
    key = f"{module}.{name}" if name else module
    try:
        if replacement := REPLACEMENTS.get(module):
            try:
                mod = importlib.import_module(replacement)
            except ModuleNotFoundError as exc:
                if exc.name not in (replacement, replacement.split(".")[0]):
                    raise
                mod = importlib.import_module(module)
        else:
            mod = importlib.import_module(module)
        if not name:
            return mod
        for candidate in name.split("|"):
            if hasattr(mod, candidate):
                return getattr(mod, candidate)
        raise AttributeError(f"module {module!r} has none of {name!r}")
    except Exception as exc:  # ImportError, AttributeError, or an error while importing
        if key not in _warned:
            _warned.add(key)
            logger.warning("chief-dashboard-bridge: Hermes lacks %s (%s)", key, type(exc).__name__)
        raise HermesMissing(key) from exc


def prompt_backend() -> Any:
    """Select by the installed API. A missing dependency inside a modern store must never trigger a legacy write."""
    try:
        return importlib.import_module("persistence_assembly")
    except ModuleNotFoundError as exc:
        if exc.name != "persistence_assembly":
            raise
        return None


def profile_binder() -> Any:
    """Use the local runtime's whole-profile binding. A refused scope or broken import is never a fallback."""
    try:
        return importlib.import_module("agent.runtime_scope").bind_profile_scope
    except ModuleNotFoundError as exc:
        if exc.name not in ("agent", "agent.runtime_scope") or prompt_backend() is not None:
            raise
        return None


def _fresh_prompts() -> bool:
    try:
        assembly = prompt_backend()
        if assembly is None:
            owner = get("hermes_state", "SessionDB")
        else:
            if not all(callable(getattr(assembly, key, None)) for key in CAPABILITIES["fresh prompts"]["persistence_assembly"]):
                return False
            owner = get("persistence.conversation.sessions", "SessionRepository")
        return callable(getattr(owner, "request_prompt_refresh", None))
    except Exception:
        return False


def catalog_status() -> str:
    """Retirement requires Hermes's two explicit compatibility routes. Broken dependencies still fail the check."""
    try:
        try:
            importlib.import_module("hermes_cli.mcp_catalog")
            return "legacy"
        except ModuleNotFoundError as exc:
            if exc.name != "hermes_cli.mcp_catalog":
                return "unavailable"
        routes = importlib.import_module("hermes_cli.web_routers.mcp")
        if all(callable(getattr(routes, name, None)) for name in CAPABILITIES["connections"]["hermes_cli.web_routers.mcp"]):
            return "retired"
    except Exception:
        pass
    return "unavailable"


def run_check() -> dict[str, Any]:
    """Import every listed name now; returns {"ok", "missing": [...], "features": {feature: ok}}."""
    missing: list[str] = []
    features: dict[str, bool] = {}
    catalog = catalog_status()
    for feature, modules in CAPABILITIES.items():
        if feature == "fresh prompts":
            features[feature] = _fresh_prompts()
            if not features[feature]:
                missing.append("request_prompt_refresh (fresh prompts)")
            continue
        ok = True
        for module, names in modules.items():
            if module == "agent.runtime_scope":
                try:
                    if profile_binder() is None:
                        continue  # 0.23 uses the home and secret setters listed above.
                except Exception:
                    pass  # Report the exact missing import as usual.
            if feature == "connections":
                if catalog == "retired" and module in ("hermes_cli.mcp_catalog", "tools.connectors.mcp"):
                    continue
                if catalog != "retired" and module in ("hermes_cli.mcp_config", "hermes_cli.web_routers.mcp"):
                    continue
            for name in names or ("",):
                try:
                    get(module, name)
                except HermesMissing as exc:
                    ok = False
                    missing.append(f"{exc} ({feature})")
        features[feature] = ok
    return {"ok": not missing, "missing": missing, "features": features, "mcpCatalog": catalog}


def check(background: bool = True) -> dict[str, Any]:
    """The cached result, or {"pending": True} while the first check runs in the background."""
    global _result, _running
    with _lock:
        if _result is not None:
            return _result
        if _running:
            return {"pending": True}
        _running = True

    def work():
        global _result, _running
        result = run_check()
        if result["missing"]:
            logger.warning("chief-dashboard-bridge: Hermes compatibility: %d missing: %s", len(result["missing"]), "; ".join(result["missing"]))
        with _lock:
            _result = result
            _running = False

    if background:
        threading.Thread(target=work, name="chief-hermes-check", daemon=True).start()
        return {"pending": True}
    work()
    return _result or {"pending": True}


def reset_for_tests() -> None:
    global _result, _running
    with _lock:
        _result = None
        _running = False
    _warned.clear()
