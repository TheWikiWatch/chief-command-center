"""Pure admission comparison for one existing, protected HTTPS OAuth route.

For the local migration controller only. It must obtain and verify the retained
authorization and complete caller set independently of both tool inventories.
No credentials, persistence, grants, probing, remote input or side effects.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from urllib.parse import urlsplit


@dataclass(frozen=True, slots=True)
class Binding:
    owner: str  # Opaque canonical local profile identifier
    server: str  # Exact local alias
    endpoint: str  # Effective resource URL including path
    issuer: str  # Independently established issuer, never inferred from the URL
    principal: str  # Non-secret, issuer-scoped account or retained grant handle
    entitlements: str  # Digest of retained audience, scope and other authorization limits


@dataclass(frozen=True, slots=True)
class Tool:
    name: str  # Registry name
    family: str  # Native and non-native authorities are distinct
    contract: str  # Digest over RPC, raw name, parameters, capabilities and restrictions
    needs_consent: bool
    post_dispatch_retries: int


@dataclass(frozen=True, slots=True)
class Caller:
    key: str  # Stable invocation path including profile and applicable restrictions
    tools: frozenset[str]  # Effective callable set including search and deferred dispatch
    denied: bool  # Explicit exclusion from independent policy


@dataclass(frozen=True, slots=True)
class Observation:
    binding: Binding
    status: str  # Only a verified, current grant and a complete inventory can be compared
    tools: tuple[Tool, ...]
    callers: tuple[Caller, ...]


@dataclass(frozen=True, slots=True)
class Result:
    status: str  # hold, narrower, equivalent. None authorizes a grant.
    reasons: tuple[str, ...]

    def __bool__(self):
        raise TypeError("Inspect comparison status explicitly. It is not an authorization.")


def _tag(value):
    return type(value) is str and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,255}", value) is not None


def _digest(value):
    return type(value) is str and re.fullmatch(r"[a-f0-9]{64}", value) is not None and value != "0" * 64


def _tls(value):
    if type(value) is not str or len(value) > 2048 or not value.startswith("https://"):
        return False
    # This adapter deliberately handles only ordinary TLS routes without secrets
    # or URL templates. Compare paths and port spelling verbatim.
    if re.search(r"[^A-Za-z0-9_.~:/-]", value):
        return False
    parts = urlsplit(value)
    host = parts.hostname
    if not host or parts.username is not None or parts.port == 0:
        return False
    if parts.netloc != host + (":" + str(parts.port) if parts.port is not None else ""):
        return False
    return all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in host.split(".")) and all(
        piece not in (".", "..") for piece in parts.path.split("/")
    )


def _trusted_shape(value):
    return (
        type(value) is Binding
        and _tag(value.owner)
        and _tag(value.server)
        and _tag(value.principal)
        and _digest(value.entitlements)
        and _tls(value.endpoint)
        and _tls(value.issuer)
    )


def _read(observation, expected, coverage):
    if type(observation) is not Observation or type(observation.status) is not str or observation.status != "current-and-complete":
        raise ValueError("authorization-or-inventory-unverified")
    if not _trusted_shape(observation.binding) or observation.binding != expected:
        raise ValueError("changed-or-unknown-authority")
    if type(observation.tools) is not tuple or type(observation.callers) is not tuple:
        raise ValueError("invalid-inventory")
    tools = {}
    for tool in observation.tools:
        if not (
            type(tool) is Tool
            and _tag(tool.name)
            and tool.name not in tools
            and type(tool.family) is str
            and tool.family in {"native", "prompt", "resource", "event"}
            and _digest(tool.contract)
            and type(tool.needs_consent) is bool
            and type(tool.post_dispatch_retries) is int
            and tool.post_dispatch_retries in (0, 1)
        ):
            raise ValueError("invalid-tool")
        tools[tool.name] = tool
    callers = {}
    for caller in observation.callers:
        if not (
            type(caller) is Caller
            and _tag(caller.key)
            and caller.key not in callers
            and type(caller.tools) is frozenset
            and all(_tag(name) and name in tools for name in caller.tools)
            and type(caller.denied) is bool
        ):
            raise ValueError("invalid-caller")
        if caller.denied and caller.tools:
            raise ValueError("conflicting-exclusion")
        callers[caller.key] = caller
    if callers.keys() != coverage:
        raise ValueError("incomplete-caller-coverage")
    return tools, callers


def compare_inventories(*, expected: Binding, coverage: frozenset[str], before: Observation, after: Observation) -> Result:
    """Compare already-authenticated controller inputs. A hold permits no handoff or connector startup."""
    try:
        if not _trusted_shape(expected) or type(coverage) is not frozenset or not coverage or not all(map(_tag, coverage)):
            return Result("hold", ("missing-independent-evidence",))
        old, previous = _read(before, expected, coverage)
        new, current = _read(after, expected, coverage)
        holds = set()
        restrictions = set()
        if new.keys() - old.keys():
            holds.add("added-tool")
        if old.keys() - new.keys():
            restrictions.add("removed-tool")
        for name in new.keys() & old.keys():
            a, b = old[name], new[name]
            if (a.contract, a.family) != (b.contract, b.family):
                holds.add("changed-contract")
            if a.needs_consent and not b.needs_consent:
                holds.add("removed-consent")
            if not a.needs_consent and b.needs_consent:
                restrictions.add("additional-consent")
            if b.post_dispatch_retries > a.post_dispatch_retries:
                holds.add("more-replay")
            if b.post_dispatch_retries < a.post_dispatch_retries:
                restrictions.add("less-replay")
        for key in coverage:
            a, b = previous[key], current[key]
            if a.denied and not b.denied:
                holds.add("removed-exclusion")
            if b.tools - a.tools:
                holds.add("expanded-caller")
            if a.tools - b.tools or (b.denied and not a.denied):
                restrictions.add("reduced-caller")
        if holds:
            return Result("hold", tuple(sorted(holds)))
        if restrictions:
            return Result("narrower", tuple(sorted(restrictions)))
        return Result("equivalent", ())
    except ValueError as exc:
        # Return only stable reason codes, never a URL, owner, service name or payload.
        code = str(exc)
        known = {
            "authorization-or-inventory-unverified",
            "changed-or-unknown-authority",
            "invalid-inventory",
            "invalid-tool",
            "invalid-caller",
            "conflicting-exclusion",
            "incomplete-caller-coverage",
        }
        return Result("hold", (code if code in known else "invalid-input",))
    except (AttributeError, TypeError, OverflowError, UnicodeError):
        return Result("hold", ("invalid-input",))


def descriptor_matches(expected: Binding, name: str, descriptor: dict) -> bool:
    """Structural check only. A true result never proves that a connection or approval exists."""
    try:
        return bool(
            _trusted_shape(expected)
            and type(name) is str
            and name == expected.server
            and type(descriptor) is dict
            and set(descriptor) == {"enabled", "auth", "url"}
            and descriptor["enabled"] is True
            and type(descriptor["auth"]) is str
            and descriptor["auth"] == "oauth"
            and type(descriptor["url"]) is str
            and descriptor["url"] == expected.endpoint
        )
    except (ValueError, AttributeError, TypeError, OverflowError):
        return False


def compare(
    *,
    expected: Binding,
    coverage: frozenset[str],
    before: Observation,
    after: Observation,
    server: str,
    original: dict,
    candidate: dict,
) -> Result:
    """Narrow descriptor and effective authority check for a trusted local controller."""
    if not descriptor_matches(expected, server, original) or not descriptor_matches(expected, server, candidate):
        return Result("hold", ("unknown-or-changed-descriptor",))
    return compare_inventories(expected=expected, coverage=coverage, before=before, after=after)
