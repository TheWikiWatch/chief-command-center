"""Synthetic historical/previous/candidate records only. No discovery, home, live grants or secrets."""

from __future__ import annotations

import importlib.util
import json
import sys
import unittest
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1] / "packaging/transfer"


def load_product():
    # Load only these two adjacent sources. Do not import a system "packaging" distribution.
    spec = importlib.util.spec_from_file_location("_chief_test_exact_v2", ROOT / "exact.py", submodule_search_locations=[str(ROOT)])
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


exact = load_product()
PROFILES = (".", "auxiliary", "chief")
PHASES = ("forward", "return", "prepared", "healthy")
ISSUE = 1800000000123
UNTIL = ISSUE + 120000
ROLES = ("historical", "previous", "candidate")
FIELDS = (
    "transaction phase owner installation scope observation profiles issuedMs expiresMs permissions "
    "previousConnectors candidateConnectors unresolved historical previous candidate oauth capabilities inventory"
).split()
GLOBAL = """
    alternateHomes managedOverlay backendOverrides environmentOverrides projectPlugins installedEntryPoints
    externalOwners unresolvedSources discoveryErrors dynamicRegistrations ambiguousProfiles
""".split()
LOCAL = """
    rawDeclarations effectiveDeclarations portablePackages pluginOverrides inheritedRoutes sharedRegistrations
    lazyOrPending deferredTools toolRegistry editorSessions subscriptions savedRoutes managedConnectors nativePlugins
    dynamicHandlers promptResources applicationTools platformRoutes delegatedRoutes scheduledRoutes blockedOrDisabled
    unresolvedSources discoveryErrors
""".split()


def encode(v):
    return json.dumps(v, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii")


def sha(data):
    return sha256(data).hexdigest()


def fixture(tag):
    return sha(("invented-transfer-only/" + tag).encode("ascii"))


def access(owner="chief", profiles=PROFILES):
    grant = dict(
        profile=owner,
        server="example",
        endpoint="https://resource.invalid/mcp",
        issuer="https://issuer.invalid",
        account=fixture("grant-principal"),
        id=fixture("retained-grant"),
        audience=fixture("resource-audience"),
        scopes=["catalog.read", "record.request"],
        restrictions=fixture("existing-authority-limits"),
        issuedMs=1600000000000,
        expiresMs=4102444800000,
    )
    manifest = {}
    names = []
    for family, operations in {
        "native": {"inspect": "tools/call", "request": "tools/call"},
        "prompt": {"get_prompt": "prompts/get", "list_prompts": "prompts/list"},
        "resource": {"list_resources": "resources/list", "read_resource": "resources/read"},
        "event": {"subscribe": "resources/subscribe", "unsubscribe": "resources/unsubscribe"},
    }.items():
        manifest[family] = {"catalog": fixture("approved-" + family), "operations": {}}
        for operation, rpc in operations.items():
            names.append("mcp__example__" + operation)
            manifest[family]["operations"][operation] = dict(
                rpc=rpc,
                contract=fixture(operation),
                restrictions=fixture("restrictions-" + operation),
                needsConsent=operation in ("request", "subscribe"),
                postDispatchRetries=int(operation == "inspect"),
            )
    callers = {}
    roster = {}
    for profile in profiles:
        roster[profile] = fixture("directory-" + profile)
        callers[profile] = {}
        for channel in ("chat", "cli", "gateway", "scheduled", "jobs", "delegates", "deferred"):
            denied = profile != owner or channel in ("scheduled", "delegates")
            permitted = sorted(names) if channel in ("chat", "gateway") else ["mcp__example__inspect"]
            callers[profile][channel] = {"sample": dict(denied=denied, restrictions=fixture(profile + channel), tools=[] if denied else permitted)}
    return dict(roster=roster, grant=grant, tools=manifest, callers=callers)


def sources(a):
    grant = a["grant"]
    homes = {}
    for profile, directory in a["roster"].items():
        servers = {"example": dict(enabled=True, url=grant["endpoint"], auth="oauth")} if profile == grant["profile"] else {}
        config = dict(mcp_servers=servers, plugins={"mcp_tools": {}})
        homes[profile] = dict(directory=directory, native=config, effective=deepcopy(config), remaining={k: [] for k in LOCAL})
    return {"gateway": dict(a["roster"]), "ticker": dict(a["roster"]), "global": {k: [] for k in GLOBAL}, "homes": homes}


def records(phase="prepared", owner="chief", profiles=PROFILES):
    bound = dict(
        transaction=fixture("transaction")[:32],
        phase=phase,
        owner=fixture("local-account"),
        installation=fixture("installation"),
        scope=fixture("scope"),
        observation=fixture("observation-" + phase),
        profiles=list(profiles),
        issuedMs=ISSUE,
        expiresMs=UNTIL,
    )
    packets = {}
    for role in ROLES:
        a = access(owner, profiles)
        record = dict(engine="1.0.3+chief" if role == "candidate" else "0.23.1+chief", access=a)
        if role != "historical":
            record["sources"] = sources(a)
        revocation = {k: a["grant"][k] for k in ("id", "issuer", "account")}
        revocation.update(checkedMs=ISSUE, validThroughMs=UNTIL, revoked=False)
        packets[role] = dict(domain=f"chief.connector.{role}.v2", binding=deepcopy(bound), stage="pre-discovery", revocation=revocation, record=record)
    return bound, packets


def arguments(bound, packets):
    h, p, c = (encode(packets[role]) if not isinstance(packets[role], bytes) else packets[role] for role in ROLES)
    context = exact.Context(
        bound["transaction"],
        bound["phase"],
        bound["owner"],
        bound["installation"],
        bound["scope"],
        bound["observation"],
        tuple(bound["profiles"]),
        bound["issuedMs"],
        bound["expiresMs"],
        sha(h),
        sha(p),
        sha(c),
        tuple(f"p:{p}/{ch}/sample" for p in bound["profiles"] for ch in ("chat", "cli", "gateway", "scheduled", "jobs", "delegates", "deferred")),
    )
    return dict(context=context, history=h, previous=p, candidate=c, now_ms=ISSUE + 5)


def fields(wire):
    lines = wire.split("\n")
    return dict(s.split("=", 1) for s in lines[1:-1])


def fixture_claim(*, phase, transaction, issued_ms, expires_ms, observation, owner=None, installation=None, scope=None, profiles=PROFILES):
    """Build comparison bytes with the invented grant only. Never a production entry point."""
    bound, packets = records(phase, profiles=profiles)
    bound.update(transaction=transaction, observation=observation, issuedMs=issued_ms, expiresMs=expires_ms)
    for name, value in (("owner", owner), ("installation", installation), ("scope", scope)):
        if value is not None:
            bound[name] = value
    for packet in packets.values():
        packet["binding"] = deepcopy(bound)
        packet["revocation"].update(checkedMs=issued_ms, validThroughMs=expires_ms)
    args = arguments(bound, packets)
    args["now_ms"] = issued_ms
    return exact.produce(**args)


def vectors():
    accepted, rejected = [], []
    for phase in PHASES:
        args = arguments(*records(phase))
        raw = exact.produce(**args)
        wire = raw.decode("ascii")
        accepted.append(dict(wire=wire, digest=sha(raw), fields=fields(wire), nowMs=args["now_ms"]))

    def reject(name, wire, source=0):
        rejected.append(dict(name=name, wire=wire, digest=sha(wire.encode("utf8")), source=source))

    base = accepted[0]["wire"]
    first = fields(base)
    for field in FIELDS:
        wrong = dict(
            transaction=fixture("wrong")[:32],
            phase="return",
            profiles=".,chief",
            issuedMs=str(ISSUE - 1),
            expiresMs=str(UNTIL - 1),
            permissions="verified-empty",
            previousConnectors="0",
            candidateConnectors="2",
            unresolved="1",
        ).get(field, fixture("different-" + field))
        reject("changed-" + field, base.replace(f"{field}={first[field]}\n", f"{field}={wrong}\n"))
    reject("stale-role", accepted[1]["wire"])
    reject("duplicate", base + "permissions=verified-exact\n")
    reject("missing-owner", base.replace("owner=" + first["owner"] + "\n", ""))
    reject("wrong-domain", base.replace(".v2\n", ".v1\n"))
    reject("zero-pin", base.replace(first["previous"], "0" * 64))
    reject("same-pin", base.replace(first["candidate"], first["previous"]))
    reject("extra", base + "authority=true\n")
    reject("unterminated", base[:-1])
    reject("crlf", base.replace("\n", "\r\n"))
    reject("owner-installation", base.replace(first["installation"], first["owner"]))
    reject("decimal-padding", base.replace("issuedMs=", "issuedMs=0"))
    reject("duplicate-profile", base.replace(".,auxiliary,chief", ".,chief,chief"))
    reject("extra-order", base.replace(".,auxiliary,chief", ".,chief,auxiliary"))
    reject("swapped", "\n".join([base.split("\n")[0], *base.split("\n")[1:3][::-1], *base.split("\n")[3:]]))
    return {"accepted": accepted, "rejected": rejected}


class ComparisonTests(unittest.TestCase):
    def held(self, args, reason=None):
        with self.assertRaises(exact.Hold) as stopped:
            exact.produce(**args)
        self.assertRegex(str(stopped.exception), r"^[a-z-]+$")
        if reason:
            self.assertEqual(str(stopped.exception), reason)

    def edit(self, path, bad, roles=ROLES):
        # Rebind the whole authenticated input on purpose. A malformed observation
        # must fail its semantic checks even if all of its bytes are attested.
        bound, packets = records()
        keys = path.split("/")
        for role in roles:
            item = packets[role]
            for key in keys[:-1]:
                item = item[key]
            item[keys[-1]] = bad
        self.held(arguments(bound, packets))

    def test_caller_roster_is_independent_of_submitted_manifests(self):
        boundary, packets = records()
        like = arguments(boundary, packets)
        keys = like["context"].caller_keys
        for roster in ((), keys + keys[:1], keys + ("p:chief/jobs/new",), keys[1:]):
            with self.assertRaises(exact.Hold):
                exact.produce(**{**like, "context": replace(like["context"], caller_keys=roster)})
        # Re-pin three consistently incomplete envelopes. The independently measured job is still present.
        for record in packets.values():
            record["record"]["access"]["callers"]["chief"]["jobs"] = {}
        common = arguments(boundary, packets)
        with self.assertRaises(exact.Hold):
            exact.produce(**common)
        # A measured absence of jobs on this profile is a different, valid inventory.
        common["context"] = replace(common["context"], caller_keys=tuple(k for k in keys if k != "p:chief/jobs/sample"))
        self.assertTrue(exact.produce(**common).startswith(b"chief.connector.exact.v2\n"))

    def test_known_vectors(self):
        supplied = json.loads((HERE / "fixtures" / "transfer-exact.json").read_bytes())
        self.assertEqual(supplied, vectors())
        stable = set()
        for row in supplied["accepted"]:
            line = row["wire"]
            self.assertTrue(line.startswith("chief.connector.exact.v2\n") and line.endswith("\n"))
            self.assertEqual(list(fields(line)), FIELDS)
            data = row["fields"]
            self.assertEqual(data["permissions"], "verified-exact")
            self.assertEqual([data[k] for k in ("previousConnectors", "candidateConnectors", "unresolved")], ["1", "1", "0"])
            cover = {k: data[k] for k in ("owner", "installation", "scope", "historical", "previous", "candidate", "oauth", "capabilities")}
            self.assertEqual(data["inventory"], sha(encode(dict(domain="chief.connector.inventory.v2", profiles=list(PROFILES), **cover))))
            stable.add(tuple(data[k] for k in FIELDS[-6:]))
        self.assertEqual(len(stable), 1)
        self.assertEqual(len(next(iter(stable))), len(set(next(iter(stable)))))
        self.assertEqual(len(set(row["digest"] for row in supplied["accepted"])), len(PHASES))
        for row in supplied["rejected"]:
            self.assertEqual(row["digest"], sha(row["wire"].encode("utf8")))
            self.assertNotEqual(row["digest"], supplied["accepted"][row["source"]]["digest"])

    def test_fixture_and_clock_independence(self):
        self.assertEqual(Path(exact.parity.__file__).resolve(), ROOT / "parity.py")
        rows = json.loads((HERE / "fixtures" / "transfer-exact.json").read_bytes())["accepted"]
        for i, phase in enumerate(PHASES):
            data = rows[i]["fields"]
            options = dict(phase=phase, transaction=data["transaction"], issued_ms=ISSUE, expires_ms=UNTIL, observation=data["observation"])
            self.assertEqual(fixture_claim(**options).decode("ascii"), rows[i]["wire"])
            options.update(transaction="a" * 32, issued_ms=ISSUE + 600000, expires_ms=UNTIL + 600000, observation="1" * 64)
            updated = fields(fixture_claim(**options).decode("ascii"))
            self.assertEqual(updated["inventory"], data["inventory"])
            for key, value in (("owner", "a" * 64), ("installation", "b" * 64), ("scope", "c" * 64), ("profiles", (".", "chief"))):
                other = fields(fixture_claim(**options, **{key: value}).decode("ascii"))
                self.assertNotEqual(other["inventory"], data["inventory"])

    def test_deterministic_no_clear_grant_or_activation(self):
        for owner in PROFILES:
            args = arguments(*records(owner=owner))
            before = deepcopy(args)
            raw = exact.produce(**args)
            self.assertIs(type(raw), bytes)
            self.assertEqual(raw, exact.produce(**args))
            self.assertEqual(before, args)
            self.assertLessEqual(len(raw), 32768)
            self.assertTrue(all(b == 10 or 33 <= b <= 126 for b in raw))
            for private in ("example", "issuer.invalid", "scopes=", "record.request", "activation", "grant-principal", fixture("grant-principal")):
                self.assertNotIn(private.encode(), raw)
        self.assertFalse(hasattr(exact, "activate"))

    def test_separate_pins_and_no_credential_echo(self):
        args = arguments(*records())
        for key in ("history", "previous", "candidate"):
            for malformed in (None, b"", bytearray(args[key]), args[key] + b" ", b"synthetic-private-marker"):
                self.held(dict(args, **{key: malformed}), "unauthenticated-record")
        for bad in (
            {"history": args["previous"]},
            {"previous": args["candidate"]},
            {"candidate": args["history"]},
            {"context": None},
            {"context": {}},
            {"context": {"verified": True}},
        ):
            self.held(dict(args, **bad))
        for k in ("history_sha256", "previous_sha256", "candidate_sha256"):
            self.held(dict(args, context=replace(args["context"], **{k: fixture("untrusted")})), "unauthenticated-record")

    def test_expiry_and_ambiguous_custody(self):
        args = arguments(*records())
        for now in (0, True, float(ISSUE), ISSUE - 1, UNTIL, UNTIL + 1, "now"):
            self.held(dict(args, now_ms=now))
        original = args["context"]
        invalid = {
            "transaction": ("0" * 32, fixture("x"), "A" * 32, "b" * 32, 4),
            "phase": ("reserved", "release", "return", "", 1),
            "owner": (original.installation, "a" * 63, None, "0" * 64),
            "installation": (original.owner, "A" * 64),
            "scope": (original.observation, "invalid"),
            "observation": (None, original.previous_sha256, "0" * 64, "a" * 64),
            "profiles": (("chief",), (".",), (".", "chief", "chief"), (".", "default", "chief"), ("chief", "."), (".", "chief", "x:owner"), PROFILES[:2]),
            "issued_ms": (False, 0, ISSUE + 6),
            "expires_ms": (ISSUE, 253402300800000),
        }
        for k, values in invalid.items():
            for value in values:
                with self.subTest(field=k):
                    self.held(dict(args, context=replace(original, **{k: value})))

    def test_exact_packet_encoding_and_envelopes(self):
        for side in ROLES:
            bound, base = records()
            raw = encode(base[side])
            for malformed in (
                raw + b"\n",
                raw + raw,
                raw.replace(b'{"binding":', b'{"binding":null,"binding":', 1),
                b'{"bad":NaN}',
                raw.replace(b"example", b"\\u0065xample", 1),
                b"\xef\xbb\xbf" + raw,
                b"[[]]",
                b"{",
                b"[" * 5000 + b"]" * 5000,
                b"x" * (4 * 1024 * 1024 + 1),
                encode(dict(base[side], granted=True)),
                encode(dict(base[side], stage="connected")),
            ):
                with self.subTest(role=side, size=len(malformed)):
                    self.held(arguments(bound, dict(base, **{side: malformed})))
            for key in bound:
                replacement = dict(base[side]["binding"], **{key: "different"})
                self.held(arguments(bound, dict(base, **{side: dict(base[side], binding=replacement)})), "wrong-observation")
            self.edit("record/engine", "unverified", (side,))
            self.edit("domain", "chief.connector.other.v2", (side,))
            self.edit("stage", "discovery-complete", (side,))

    def test_no_omitted_evidence(self):
        for role in ROLES:
            bound, packets = records()
            access_path = "record/access"
            paths = [
                "",
                "binding",
                "revocation",
                "record",
                access_path,
                access_path + "/roster",
                access_path + "/grant",
                access_path + "/tools",
                access_path + "/tools/native",
                access_path + "/tools/native/operations/inspect",
                access_path + "/callers",
                access_path + "/callers/chief",
                access_path + "/callers/chief/chat/sample",
            ]
            if role != "historical":
                paths += [
                    "record/sources",
                    "record/sources/global",
                    "record/sources/homes",
                    "record/sources/homes/chief",
                    "record/sources/homes/chief/remaining",
                ]
            for path in paths:
                item = packets[role]
                for key in path.split("/") if path else []:
                    item = item[key]
                for key in tuple(item):
                    with self.subTest(role=role, path=path, missing=key):
                        old = item.pop(key)
                        self.held(arguments(bound, packets))
                        item[key] = old

    def test_unresolved_dynamic_or_implicit_sources(self):
        for side in ("previous", "candidate"):
            for path, keys in (("global", GLOBAL), ("homes/auxiliary/remaining", LOCAL)):
                for source in keys:
                    with self.subTest(role=side, source=source):
                        self.edit(f"record/sources/{path}/{source}", ["unresolved"], (side,))
            self.edit("record/sources/gateway/chief", fixture("other"), (side,))
            self.edit("record/sources/ticker/auxiliary", fixture("other"), (side,))
            self.edit("record/sources/homes/chief/directory", fixture("other"), (side,))
            for source in ("native", "effective"):
                prefix = "record/sources/homes/chief/" + source
                for field, bad in (("enabled", 1), ("enabled", False), ("url", "https://new.invalid/mcp"), ("auth", "basic"), ("trust", True)):
                    self.edit(f"{prefix}/mcp_servers/example/{field}", bad, (side,))
                self.edit(prefix + "/mcp_servers/sibling", {"enabled": False}, (side,))
                self.edit(prefix + "/plugins/mcp_tools", {"other": {}}, (side,))

    def test_issuer_account_scope_and_revocation(self):
        for role in ROLES:
            for key, value in (
                ("revoked", True),
                ("revoked", None),
                ("revoked", 0),
                ("account", fixture("replaced-account")),
                ("issuer", "https://unknown.invalid"),
                ("id", fixture("other")),
                ("checkedMs", ISSUE - 1),
                ("checkedMs", ISSUE + 6),
                ("validThroughMs", UNTIL - 1),
                ("validThroughMs", 4102444800001),
            ):
                with self.subTest(role=role, key=key):
                    self.edit("revocation/" + key, value, (role,))
            for key, value in (
                ("profile", "auxiliary"),
                ("account", fixture("changed")),
                ("audience", fixture("other")),
                ("id", fixture("other")),
                ("issuer", "https://unknown.invalid"),
                ("restrictions", fixture("different")),
                ("issuedMs", ISSUE),
                ("expiresMs", UNTIL - 1),
                ("scopes", ["catalog.read"]),
                ("scopes", ["catalog.read", "write"]),
            ):
                with self.subTest(role=role, key=key):
                    self.edit("record/access/grant/" + key, value, (role,))
        for field, bad in (
            ("scopes", []),
            ("scopes", ["x", "x"]),
            ("scopes", ["write", "read"]),
            ("scopes", ["r w"]),
            ("account", "alias"),
            ("server", "bad__alias"),
            ("id", "0" * 64),
            ("expiresMs", True),
        ):
            self.edit("record/access/grant/" + field, bad)
        for url in (
            "http://fixture.invalid",
            "https://issuer.invalid:0",
            "https://u@example.com",
            "https://x.invalid/mcp?scope=y",
            "https://x.invalid/../other",
            "https://x.invalid:65536",
            "https://x.invalid/%2e",
        ):
            bound, packets = records()
            for packet in packets.values():
                packet["record"]["access"]["grant"]["issuer"] = packet["revocation"]["issuer"] = url
            self.held(arguments(bound, packets))

    def test_allowlist_is_independent_of_both_effective_inventories(self):
        for sides in (("historical",), ("previous",), ("candidate",), ("previous", "candidate")):
            # Agreement between the two observations must never authorize a change.
            for k, bad in (
                ("tools/native/operations/request/needsConsent", False),
                ("tools/native/operations/inspect/needsConsent", True),
                ("tools/native/operations/inspect/postDispatchRetries", 0),
                ("tools/native/operations/request/postDispatchRetries", 1),
                ("tools/prompt/operations/get_prompt/contract", fixture("changed-schema")),
                ("tools/resource/operations/read_resource/restrictions", fixture("new-resource")),
                ("tools/event/operations/subscribe/needsConsent", False),
                ("tools/resource/catalog", fixture("new-uris")),
                ("tools/prompt/catalog", fixture("new-templates")),
                ("tools/native/catalog", fixture("add")),
                ("tools/event/catalog", fixture("event-changed")),
                ("callers/chief/jobs/sample/tools", ["mcp__example__request"]),
                ("callers/chief/cli/sample/tools", []),
                ("callers/chief/delegates/sample/denied", False),
                ("callers/chief/deferred/sample/restrictions", fixture("roles")),
                ("callers/chief/jobs", {}),
                ("callers/chief/gateway/sample/tools", []),
            ):
                with self.subTest(sides=sides, field=k):
                    self.edit("record/access/" + k, bad, sides)

    def test_even_matching_malformed_policies_are_held(self):
        for k, bad in (
            ("tools/native/operations/request/needsConsent", 1),
            ("tools/native/operations/request/postDispatchRetries", True),
            ("tools/native/operations/request/postDispatchRetries", 3),
            ("tools/native/operations/request/rpc", "tools/other"),
            ("tools/prompt/operations/list_prompts/rpc", "tools/call"),
            ("tools/resource/operations/read_resource/restrictions", "none"),
            ("tools/event/operations/subscribe/contract", "0" * 64),
            ("tools/native/operations/get_prompt", access()["tools"]["native"]["operations"]["request"]),
            ("callers/chief/jobs/sample/tools", ["mcp__example__inspect"] * 2),
            ("callers/chief/jobs/sample/tools", ["mcp__other__inspect"]),
            ("callers/chief/cli", {}),
            ("callers/chief/delegates/sample/tools", ["mcp__example__inspect"]),
            ("callers/auxiliary/chat/sample/denied", False),
            ("callers/chief/gateway/sample/denied", 0),
            ("roster/chief", fixture("directory-.")),
        ):
            with self.subTest(field=k):
                self.edit("record/access/" + k, bad)

    def test_changed_independent_grant_cannot_reuse_old_pins(self):
        bound, packets = records()
        base = arguments(bound, packets)
        previous = fields(exact.produce(**base).decode())
        for entry in packets.values():
            entry["record"]["access"]["grant"]["restrictions"] = fixture("separate-grant-limits")
        different = arguments(bound, packets)
        self.held(dict(different, context=base["context"]), "unauthenticated-record")
        revised = fields(exact.produce(**different).decode())
        for key in ("historical", "previous", "candidate", "oauth", "inventory"):
            self.assertNotEqual(previous[key], revised[key])


if __name__ == "__main__":
    unittest.main()
