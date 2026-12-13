"""In-process comparison of one already authorized HTTPS OAuth connector.

Only the independent custodian may supply Context. It authenticates each input
and the complete current observation under its exclusive lease. Never construct
the expected hashes from the records offered for comparison. This module has no
file, discovery, consent, sign-in, network, persistence or activation interface.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from hashlib import sha256

from . import parity

_LIMIT_MS = 253402300799999
_OLD, _NEW = "0.23.1+chief", "1.0.3+chief"
_GLOBAL = """
    alternateHomes managedOverlay backendOverrides environmentOverrides
    projectPlugins installedEntryPoints externalOwners unresolvedSources
    discoveryErrors dynamicRegistrations ambiguousProfiles
""".split()
_LOCAL = """
    rawDeclarations effectiveDeclarations portablePackages pluginOverrides
    inheritedRoutes sharedRegistrations lazyOrPending deferredTools
    toolRegistry editorSessions subscriptions savedRoutes managedConnectors
    nativePlugins dynamicHandlers promptResources applicationTools
    platformRoutes delegatedRoutes scheduledRoutes blockedOrDisabled
    unresolvedSources discoveryErrors
""".split()
_CHANNELS = "chat cli gateway scheduled jobs delegates deferred".split()
_RPC = {
    "prompt": {"list_prompts": "prompts/list", "get_prompt": "prompts/get"},
    "resource": {"list_resources": "resources/list", "read_resource": "resources/read"},
    "event": {"subscribe": "resources/subscribe", "unsubscribe": "resources/unsubscribe"},
}


class Hold(ValueError):
    """Stable, non-sensitive reason. An incomplete comparison has no default result."""


@dataclass(frozen=True, slots=True, repr=False)
class Context:
    transaction: str
    phase: str
    owner: str
    installation: str
    scope: str
    observation: str
    profiles: tuple[str, ...]
    issued_ms: int
    expires_ms: int
    history_sha256: str
    previous_sha256: str
    candidate_sha256: str
    # Measured from the scheduler and caller registries outside all three records.
    caller_keys: tuple[str, ...]


def _need(condition, reason="invalid-input"):
    if not condition:
        raise Hold(reason)


def _canonical(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")


def _digest(value):
    return sha256(_canonical(value)).hexdigest()


def _hex(value, length=64):
    return type(value) is str and len(value) == length and bool(value.strip("0")) and re.fullmatch("[a-f0-9]+", value) is not None


def _shape(obj, keys):
    _need(type(obj) is dict and obj.keys() == set(keys), "incomplete-or-unknown-fields")


def _name(value):
    return type(value) is str and re.fullmatch("[a-z0-9][a-z0-9_-]{0,63}", value) is not None and "__" not in value


def _instant(ms):
    return type(ms) is int and 0 < ms <= _LIMIT_MS


def _boundary(c, now):
    _need(type(c) is Context and _hex(c.transaction, 32) and type(c.phase) is str and c.phase in ("forward", "return", "prepared", "healthy"), "wrong-phase")
    pins = (c.owner, c.installation, c.scope, c.observation, c.history_sha256, c.previous_sha256, c.candidate_sha256)
    _need(all(map(_hex, pins)) and len(set(pins)) == len(pins), "missing-or-ambiguous-pins")
    _need(all(map(_instant, (c.issued_ms, now, c.expires_ms))) and c.issued_ms <= now < c.expires_ms, "stale-observation")
    p = c.profiles
    _need(
        type(p) is tuple
        and 2 <= len(p) <= 256
        and all(type(v) is str and (v == "." or _name(v)) for v in p)
        and tuple(sorted(set(p))) == p
        and "." in p
        and "chief" in p
        and "default" not in p,
        "invalid-roster",
    )
    return dict(
        transaction=c.transaction,
        phase=c.phase,
        owner=c.owner,
        installation=c.installation,
        scope=c.scope,
        observation=c.observation,
        profiles=list(p),
        issuedMs=c.issued_ms,
        expiresMs=c.expires_ms,
    )


def _grant(g, boundary, proof, now):
    _shape(g, "profile server endpoint issuer account id audience scopes restrictions issuedMs expiresMs".split())
    _need(g["profile"] in boundary["profiles"] and _name(g["server"]), "unknown-owner")
    _need(all(_hex(g[k]) for k in ("account", "id", "audience", "restrictions")) and g["account"] != g["id"], "unverified-grant")
    scopes = g["scopes"]
    _need(
        type(scopes) is list
        and 0 < len(scopes) <= 256
        and all(type(s) is str and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,191}", s) for s in scopes)
        and sorted(set(scopes)) == scopes,
        "ambiguous-scopes",
    )
    _shape(proof, "id issuer account checkedMs validThroughMs revoked".split())
    _need(
        all(_instant(v) for v in (g["issuedMs"], g["expiresMs"], proof["checkedMs"], proof["validThroughMs"]))
        and g["issuedMs"] < boundary["issuedMs"] <= proof["checkedMs"] <= now
        and boundary["expiresMs"] <= proof["validThroughMs"] <= g["expiresMs"]
        and proof["revoked"] is False
        and all(proof[k] == g[k] for k in ("id", "issuer", "account")),
        "grant-not-current",
    )
    # Prefix the canonical root profile "." as the original gate requires opaque tags.
    binding = parity.Binding("p:" + g["profile"], g["server"], g["endpoint"], g["issuer"], g["account"], _digest(g))
    descriptor = dict(enabled=True, url=g["endpoint"], auth="oauth")
    _need(parity.descriptor_matches(binding, g["server"], descriptor), "invalid-authority")
    return binding, descriptor


def _tools(families, server):
    _shape(families, ("native", *_RPC))
    result = []
    names = set()
    for family, manifest in families.items():
        _shape(manifest, ("catalog", "operations"))
        operations = manifest["operations"]
        _need(_hex(manifest["catalog"]) and type(operations) is dict and len(operations) <= 1024, "invalid-manifest")
        if family != "native" and operations:
            _shape(operations, _RPC[family])
        for operation, spec in operations.items():
            _shape(spec, "rpc contract restrictions needsConsent postDispatchRetries".split())
            rpc = "tools/call" if family == "native" else _RPC[family][operation]
            _need(_name(operation) and operation not in names and spec["rpc"] == rpc, "ambiguous-operation")
            _need(_hex(spec["contract"]) and _hex(spec["restrictions"]), "unverified-operation")
            names.add(operation)
            contract = _digest([operation, rpc, spec["contract"], spec["restrictions"], manifest["catalog"]])
            result.append(parity.Tool(f"mcp__{server}__{operation}", family, contract, spec["needsConsent"], spec["postDispatchRetries"]))
    _need(result, "missing-operations")
    return tuple(result)


def _callers(matrix, profiles, profile):
    _shape(matrix, profiles)
    result = []
    for owner, channels in matrix.items():
        _shape(channels, _CHANNELS)
        for channel, routes in channels.items():
            _need(type(routes) is dict and len(routes) <= 4096 and (routes or channel == "jobs"), "missing-caller-class")
            for key, policy in routes.items():
                _shape(policy, ("denied", "tools", "restrictions"))
                _need(_name(key) and _hex(policy["restrictions"]), "invalid-caller")
                tools = policy["tools"]
                _need(type(tools) is list and all(type(v) is str for v in tools) and sorted(set(tools)) == tools, "ambiguous-caller")
                _need(owner == profile or policy["denied"] is True, "cross-profile")
                result.append(parity.Caller(f"p:{owner}/{channel}/{key}", frozenset(tools), policy["denied"]))
    return tuple(result)


def _sources(sources, roster, grant, descriptor):
    # The collections contain *additional* or unresolved routes after accounting
    # for the single explicit grant and the complete effective caller matrices.
    _shape(sources, ("gateway", "ticker", "global", "homes"))
    _need(sources["gateway"] == roster == sources["ticker"], "wrong-roster")
    _need(sources["global"] == dict.fromkeys(_GLOBAL, []), "unresolved-global-source")
    _shape(sources["homes"], roster)
    for name, home in sources["homes"].items():
        _shape(home, ("directory", "native", "effective", "remaining"))
        _need(home["directory"] == roster[name] and home["remaining"] == dict.fromkeys(_LOCAL, []), "unresolved-local-source")
        servers = {grant["server"]: descriptor} if name == grant["profile"] else {}
        expected = _canonical({"mcp_servers": servers, "plugins": {"mcp_tools": {}}})
        _need(_canonical(home["native"]) == expected == _canonical(home["effective"]), "unknown-or-changed-descriptor")


def _read(raw, pin, role, boundary, now):
    _need(type(raw) is bytes and 0 < len(raw) <= 4 * 1024 * 1024 and sha256(raw).hexdigest() == pin, "unauthenticated-record")
    item = json.loads(raw.decode("ascii"))
    _shape(item, ("domain", "binding", "stage", "revocation", "record"))
    _need(_canonical(item) == raw and item["domain"] == f"chief.connector.{role}.v2", "wrong-record")
    _need(_canonical(item["binding"]) == _canonical(boundary) and item["stage"] == "pre-discovery", "wrong-observation")
    record = item["record"]
    _shape(record, ("engine", "access") if role == "historical" else ("engine", "access", "sources"))
    _need(record["engine"] == (_NEW if role == "candidate" else _OLD), "wrong-engine")
    a = record["access"]
    _shape(a, ("roster", "grant", "tools", "callers"))
    roster = a["roster"]
    _shape(roster, boundary["profiles"])
    _need(all(map(_hex, roster.values())) and len(set(roster.values())) == len(roster), "ambiguous-directory")
    binding, descriptor = _grant(a["grant"], boundary, item["revocation"], now)
    if role != "historical":
        _sources(record["sources"], roster, a["grant"], descriptor)
    tools = _tools(a["tools"], binding.server)
    callers = _callers(a["callers"], roster, a["grant"]["profile"])
    return record, parity.Observation(binding, "current-and-complete", tools, callers)


def _produce(c, history, previous, candidate, now):
    boundary = _boundary(c, now)
    original, approved = _read(history, c.history_sha256, "historical", boundary, now)
    prior, old = _read(previous, c.previous_sha256, "previous", boundary, now)
    proposed, new = _read(candidate, c.candidate_sha256, "candidate", boundary, now)
    _need(type(c.caller_keys) is tuple and all(type(k) is str for k in c.caller_keys), "unknown-caller-roster")
    coverage = frozenset(c.caller_keys)
    _need(
        coverage and len(coverage) == len(c.caller_keys) and coverage == frozenset(caller.key for caller in approved.callers),
        "caller-roster-changed",
    )
    for side, observed in ((prior, old), (proposed, new)):
        verdict = parity.compare_inventories(expected=approved.binding, coverage=coverage, before=approved, after=observed)
        _need(verdict.status == "equivalent" and not verdict.reasons, "narrower" if verdict.status == "narrower" else "changed-authority")
        _need(_canonical(original["access"]) == _canonical(side["access"]), "changed-policy")

    stable = {k: boundary[k] for k in ("owner", "installation", "scope", "profiles")}
    access = original["access"]
    claims = {
        role: _digest(dict(domain=f"chief.connector.{role}.v2", **stable, record=record))
        for role, record in (("historical", original), ("previous", prior), ("candidate", proposed))
    }
    claims["oauth"] = _digest(dict(domain="chief.connector.oauth.v2", **stable, grant=access["grant"]))
    claims["capabilities"] = _digest(
        dict(domain="chief.connector.capabilities.v2", **stable, roster=access["roster"], callers=access["callers"], tools=access["tools"])
    )
    claims["inventory"] = _digest(dict(domain="chief.connector.inventory.v2", **stable, **claims))
    _need(all(map(_hex, claims.values())) and len(set(claims.values())) == len(claims), "ambiguous-commitment")
    boundary["profiles"] = ",".join(c.profiles)
    fields = dict(**boundary, permissions="verified-exact", previousConnectors=1, candidateConnectors=1, unresolved=0, **claims)
    return ("chief.connector.exact.v2\n" + "".join(f"{k}={v}\n" for k, v in fields.items())).encode("ascii")


def produce(*, context: Context, history: bytes, previous: bytes, candidate: bytes, now_ms: int) -> bytes:
    """Return comparison bytes only. The trusted custodian owns freshness, replay and authorization."""
    try:
        return _produce(context, history, previous, candidate, now_ms)
    except Hold:
        raise
    except (TypeError, ValueError, KeyError, AttributeError, RecursionError, OverflowError):
        pass
    raise Hold("invalid-input")
