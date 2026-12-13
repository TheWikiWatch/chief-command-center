"""Rebuild the sealed Windows npm distributions from a pinned clean staged payload.

The stage already carries PATCH (hermes/pin.json applies it at stage time); this builder checks it is there and
replaces the npm dependencies named in npm-tools.json.

No installs, scripts, registry lookups, or changes to the input. Run from a clean
distributor commit with Git, Python 3.13+ and the pinned cryptography dependency.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import os
import re
import sys
import tarfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import provenance  # noqa: E402

PATCH = "0010-versioned-npm-copies.patch"
RECEIPT = "chief-npm-tools.json"
LOCK = "hermes-agent/pm/lock.json"
FACTS = "tools/facts.json"
SOURCE_TREE = "cf5cae4d3fcf254ba73f23fecea2f82963f738d248131c7bdf0cb9cce65ccb90"
SOURCE_STAMP = "cff7073abf7423ac9fbae99c95b8b7883afc8c5cdbfa5afcf72fa33dcf3f2582"
PM_LOCK = "992c874b1d3993e8a4343a2b9fb2b109022cd89a3c9b33fc084514e3288a6163"
PATCHED_PM = "e9b86758831d23b753577e2f4223b826b9dacb1f872dccaa2efa756ace2addaf"
# npm registry key SHA256:DhQ8wR5APBvFHLF/+Tc+AYvPOdTpcIDqOhxsBHRwC7U
KEY = "MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAEY6Ya7W++7aUPzvMTrezH6Ycx3c+HOKYCcNGybJZSCJq/fd7Qa8uuAKtdIkUQtQiEKERhAmE5lMMJhP8OkDOa2g=="
NPM = "node_modules/npm/"
MODULES = NPM + "node_modules/"
PACKLIST = MODULES + "npm-packlist/lib/"
TOOLS = {"node": "node-26.12.1-win32-x64", "npm": "npm-12.2.2-win32-x64"}
VERSIONS = {"glob": "15.0.3", "minimatch": "11.0.12", "@isaacs/nonrecursive-glob-match": "1.1.0", "brace-expansion": "5.1.4", "path-scurry": "4.1.0"}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def artifact(pin: dict, archives: Path) -> dict[str, bytes]:
    name, version = pin["name"], pin["version"]
    require(VERSIONS.get(name) == version, "unexpected registry package")
    blob = (archives / f"{name.split('/')[-1]}-{version}.tgz").read_bytes()
    integrity = "sha512-" + base64.b64encode(hashlib.sha512(blob).digest()).decode()
    require(integrity == pin["integrity"], f"{name} failed integrity")
    key = serialization.load_der_public_key(base64.b64decode(KEY))
    require(isinstance(key, ec.EllipticCurvePublicKey), "registry key type")
    key.verify(base64.b64decode(pin["signature"], validate=True), f"{name}@{version}:{integrity}".encode(), ec.ECDSA(hashes.SHA256()))
    files = {}
    seen = set()
    with tarfile.open(mode="r:gz", fileobj=io.BytesIO(blob)) as tar:
        for entry in tar:
            prefix, _, rel = entry.name.partition("/")
            require(prefix == "package" and entry.isfile() and 0 <= entry.size <= 2_000_000, "unexpected archive member")
            for part in rel.split("/"):
                require(re.fullmatch(r"[\w.-]+", part) and part not in (".", "..", "node_modules") and not os.path.isreserved(part), "unsafe archive path")
            require(rel.casefold() not in seen, "duplicate archive member")
            seen.add(rel.casefold())
            files[rel] = tar.extractfile(entry).read()
    actual = json.loads(files["package.json"])
    require(all(actual[field] == pin[field] for field in ("name", "version", "license")), "package metadata mismatch")
    require(not actual.get("bin") and (files.get("LICENSE") or files.get("LICENSE.md")), "unexpected binary or missing license")
    return files


def dependency_files(pins: list, archives: Path) -> dict[str, bytes]:
    require(len(pins) == len(VERSIONS) and {p["name"]: p["version"] for p in pins} == VERSIONS, "incomplete dependency lock")
    packages = {p["name"]: artifact(p, archives) for p in pins}
    # The default glob exports inline minimatch. Verify both bundles' sources,
    # in addition to the separately resolved dependency of the ./raw export.
    for fmt in ("commonjs", "esm"):
        bundle = json.loads(packages["glob"][f"dist/{fmt}/index.min.js.map"])
        sources = dict(zip(bundle["sources"], bundle["sourcesContent"], strict=True))
        for module in ("index", "assert-valid-pattern", "escape", "unescape"):
            raw = json.loads(packages["minimatch"][f"dist/{fmt}/{module}.js.map"])
            require(sources[f"../../node_modules/minimatch/src/{module}.ts"] == raw["sourcesContent"][0], "embedded minimatch mismatch")
    return {f"{name}/{rel}": data for name, files in packages.items() for rel, data in files.items()}


def read_source(source: Path) -> tuple[dict, dict]:
    stamp = (source / provenance.STAMP).read_bytes()
    require(hashlib.sha256(stamp).hexdigest() == SOURCE_STAMP, "expected the clean source stamp")
    stamp = json.loads(stamp)
    have = stamp["provenance"]
    require(have["tree"] == SOURCE_TREE and not provenance.builder_problems(have), "unrecognized clean builder")
    required = provenance.expected()["patches"]
    require(PATCH in required and PATCH in stamp["patches"], "the stage lacks " + PATCH)
    require(
        have["patches"] == required and have["selection"] in provenance.text_digests(provenance.HERE / "selection.json"), "source selection or patch mismatch"
    )
    index = json.loads(provenance.listing_file(source).read_bytes())
    digest = hashlib.sha256()
    for rel, (size, sha) in sorted(index.items()):
        digest.update(f"{rel}\0{size}\0{sha}\n".encode())
    require(digest.hexdigest() == SOURCE_TREE and index[LOCK][1] == PM_LOCK, "source inventory mismatch")
    require(index["hermes-agent/pm/user_facing.py"][1] == PATCHED_PM, "PM patch mismatch")
    return stamp, index


def save(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as out:
        out.write(data)


def encode(value: dict) -> bytes:
    return (json.dumps(value, indent=2, sort_keys=True) + "\n").encode()


def consumers() -> dict[str, dict]:
    manifests = {}
    for name, tool in TOOLS.items():
        versions = {
            "glob": {"": "^13.0.6", "cacache": "^13.0.0", "@npmcli/map-workspaces": "^13.0.0", "@npmcli/package-json": "^13.0.0"},
            "minimatch": {
                "": "^10.2.5",
                "@npmcli/map-workspaces": "^10.0.3",
                "@npmcli/arborist": "^10.0.3",
                "libnpmdiff": "^10.0.3",
                "@tufjs/models": "^10.2.1" if name == "npm" else "^10.1.1",
                "npm-packlist/node_modules/ignore-walk" if name == "npm" else "ignore-walk": "^10.0.3",
            },
        }
        if name == "npm":
            versions["glob"]["npm-packlist"] = "^13.0.6"
        for dep, parents in versions.items():
            for package, version in parents.items():
                prefix = f"node_modules/{package}/" if package else ""
                manifests.setdefault(f"tools/{tool}/{NPM}{prefix}package.json", {})[dep] = version
    return manifests


def retarget(data: bytes, previous: dict) -> bytes:
    for dep, version in previous.items():
        old = f'"{dep}": "{version}"'.encode()
        require(data.count(old) == 1 and json.loads(data)["dependencies"][dep] == version, "consumer requirement changed")
        data = data.replace(old, f'"{dep}": "{VERSIONS[dep]}"'.encode())
    return data


def guard_packlist(data: bytes) -> bytes:
    eol = b"\r\n" if b"\r\n" in data else b"\n"
    old = b"    if (files) {" + eol
    require(data.count(old) == 1, "unexpected packlist")
    return data.replace(
        old,
        old
        + b"""      if (files.some(require('./chief-pack-guard.js'))) {
        const message = 'Nested negative extglobs in package.json files can omit content. List intended filenames individually.'
        return this.emit('error', Object.assign(new Error(message), { code: 'EAMBIGUOUSFILES' }))
      }
""".replace(b"\n", eol),
    )


def pm_digest(folder: Path) -> str:
    digest = hashlib.sha256()
    for rel in sorted(path.relative_to(folder).as_posix() for path in folder.rglob("*") if path.is_file()):
        digest.update(rel.encode() + b"\0")
        digest.update((folder / rel).read_bytes())
    return digest.hexdigest()


def assemble(source: Path, output: Path, archives: Path) -> None:
    source, output = source.resolve(strict=True), output.resolve()
    require(not output.exists() and not provenance.listing_file(output).exists() and not output.is_relative_to(source), "use a fresh output outside the input")
    builder = provenance.builder()
    require(builder["commit"] and not builder["dirty"], "commit the distribution inputs first")
    stamp, index = read_source(source)
    pins = json.loads((HERE / "npm-tools.json").read_bytes())
    deps = dependency_files(pins, archives)
    replacements = consumers()
    require(set(replacements) <= index.keys(), "missing consumer")
    excluded = tuple(f"tools/{tool}/{MODULES}{name}/" for tool in TOOLS.values() for name in VERSIONS)
    packlists = {f"tools/{tool}/{PACKLIST}index.js" for tool in TOOLS.values()}
    guard = (HERE / "chief-pack-guard.js").read_bytes().replace(b"\r\n", b"\n")
    require(packlists <= index.keys(), "missing npm-packlist")
    output.mkdir(parents=True)

    def copy(rel: str) -> None:
        data = (source / rel).read_bytes()
        require(index[rel] == [len(data), hashlib.sha256(data).hexdigest()], "source file mismatch: " + rel)
        if not rel.startswith(excluded) and rel != FACTS:
            if rel in packlists:
                data = guard_packlist(data)
            save(output / rel, retarget(data, replacements[rel]) if rel in replacements else data)

    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(copy, index))
    facts = (source / FACTS).read_bytes()
    require(hashlib.sha256(facts).hexdigest() == index[FACTS][1], "facts changed during assembly")
    tools = {}
    for name, tool in TOOLS.items():
        folder = output / "tools" / tool
        for rel, data in deps.items():
            save(folder / MODULES / rel, data)
        save(folder / PACKLIST / "chief-pack-guard.js", guard)
        current = json.loads(facts)["packages"][name]
        require(current["entry"] == tool and facts.count(current["digest"].encode()) == 1, "unexpected PM entry")
        digest = pm_digest(folder)
        facts = facts.replace(current["digest"].encode(), digest.encode())
        tools[name] = {**current, "digest": digest, "originalDigest": current["digest"]}
    save(output / FACTS, facts)
    require(provenance.sha256_file(output / "hermes-agent/pm/user_facing.py") == PATCHED_PM, "PM patch mismatch")
    receipt = {
        "schema": 1,
        "sourceTree": SOURCE_TREE,
        "pmLock": PM_LOCK,
        "tools": tools,
        "packages": pins,
        "patch": PATCH,
        "consumers": replacements,
        "guard": {"paths": sorted(packlists), "sha256": hashlib.sha256(guard).hexdigest()},
    }
    save(output / RECEIPT, encode(receipt))
    stamp["npmTools"] = {"receipt": RECEIPT, "sha256": provenance.sha256_file(output / RECEIPT)}
    save(output / provenance.STAMP, encode(stamp))
    require(provenance.builder() == builder, "distribution inputs changed during assembly")
    recorded = provenance.record(output)
    require(recorded["builder"] == builder, "distribution builder changed during stamp")
    require(recorded["tree"] == provenance.TOOLING_TREE, "derived tree differs from reviewed distribution")
    print(json.dumps({"tree": recorded["tree"], "npmTools": stamp["npmTools"]}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("--source", "--out", "--archives"):
        parser.add_argument(arg, type=Path, required=True)
    args = parser.parse_args()
    assemble(args.source, args.out, args.archives)
