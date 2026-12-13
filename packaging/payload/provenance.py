"""Where a Hermes payload came from, recorded in its install stamp and checked before a release ships it.

The stamp (hermes-agent/install-stamp.json) gains a `provenance` block:

- `patches`: the SHA-256 of every patch in hermes/pin.json, as applied;
- `selection`: the SHA-256 of packaging/payload/selection.json (which Python extras and tools went in; the check
  takes the same text with either line ending);
- `builder`: this repository's commit when the payload was built, and whether the files that shape the payload
  (hermes/, packaging/payload/) had uncommitted changes;
- `tree`: one SHA-256 over every file in the payload (path, size and content; compiled Python, caches and the
  stamp itself left out), so any change to the payload after it was built shows.

    python packaging/payload/provenance.py --payload <dir> --check     compare with this repository (exit 1 if not)
    python packaging/payload/provenance.py --payload <dir> --write     record it on a payload built before this existed

stage.py writes it at the end of every build; scripts/release.mjs runs --check and puts the tree digest in release.json.

The check also refuses a payload whose builder commit isn't in this repository's history, or that was built with
uncommitted changes to those files, unless its tree digest is in accepted-trees.json (a payload that already
shipped, accepted by hand with a note). stage.py refuses to build from a Hermes checkout that isn't exactly the
pinned upstream commit plus the patch commit, with nothing uncommitted.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

TOOLING_TREE = "4b354559bddb9f8b940603dcf2a8cfe5b8b361e998f9595ba9b7198d81baf715"
HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
STAMP = Path("hermes-agent") / "install-stamp.json"

# Left out of the tree digest: things Python or the builder write after the build, and the stamp itself.
# `.hermes` (under hermes-agent): the command shims Hermes writes for itself when it runs from the folder (the
# compatibility suite, the smoke test), naming wherever it ran.
_SKIP_DIRS = {"__pycache__", "uv-cache", ".hermes"}
_SKIP_SUFFIXES = (".pyc", ".pyo")
# `mtab`: the bundled Git's link to /proc/mounts, made again each time its runtime starts (no content of its own).
_SKIP_FILES = {"payload.prepare.lock", "mtab"}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def text_digests(path: Path) -> set[str]:
    """The SHA-256 of a text file with LF and with CRLF line endings: a clone made with core.autocrlf (Git for
    Windows' default, so a builder clone or a Windows runner) has the same text as CRLF."""
    lf = path.read_bytes().replace(b"\r\n", b"\n")
    return {hashlib.sha256(lf).hexdigest(), hashlib.sha256(lf.replace(b"\n", b"\r\n")).hexdigest()}


def tree_digest(payload: Path) -> str:
    """One digest over the payload's files, in a stable order; independent of timestamps and of where it lives."""
    digest = hashlib.sha256()
    for rel, (size, sha) in listing(payload).items():
        digest.update(f"{rel}\0{size}\0{sha}\n".encode())
    return digest.hexdigest()


def listing(payload: Path) -> dict[str, tuple[int, str]]:
    """Every file the digest covers, sorted: {relative path: (size, SHA-256)}."""
    files = []
    for path in payload.rglob("*"):
        rel = path.relative_to(payload)
        if any(part in _SKIP_DIRS or part.startswith(".build-") for part in rel.parts[:-1]):
            continue
        if not path.is_file() or path.suffix in _SKIP_SUFFIXES or path.name in _SKIP_FILES or rel == STAMP:
            continue
        files.append(rel)

    def fingerprint(rel: Path) -> tuple[str, tuple[int, str]]:
        return rel.as_posix(), ((payload / rel).stat().st_size, sha256_file(payload / rel))

    # map preserves sort order. Bound read parallelism for Windows payloads with many small files.
    with ThreadPoolExecutor(max_workers=6) as pool:
        return dict(pool.map(fingerprint, sorted(files, key=lambda p: p.as_posix())))


def listing_file(payload: Path) -> Path:
    """Where record() keeps the file list: beside the payload (never in it, so it doesn't ship or count)."""
    return payload.parent / f"{payload.name}.provenance-files.json"


def differences(payload: Path, limit: int = 10) -> list[str]:
    """What changed since the build, when its file list was kept: added, removed or changed paths."""
    try:
        then = {k: tuple(v) for k, v in json.loads(listing_file(payload).read_text(encoding="utf-8")).items()}
    except (OSError, ValueError):
        return []
    now = listing(payload)
    found = [f"removed {p}" for p in sorted(set(then) - set(now))]
    found += [f"added {p}" for p in sorted(set(now) - set(then))]
    found += [f"changed {p}" for p in sorted(set(then) & set(now)) if then[p] != now[p]]
    return found[:limit] + ([f"and {len(found) - limit} more"] if len(found) > limit else [])


def expected(repo: Path = REPO) -> dict:
    """What this repository says the payload should contain (everything but the tree, which only a build makes)."""
    pin = json.loads((repo / "hermes" / "pin.json").read_text(encoding="utf-8"))
    patches = {p["file"]: sha256_file(repo / "hermes" / "patches" / p["file"]) for p in pin.get("patches", [])}
    return {"patches": patches, "selection": sha256_file(repo / "packaging" / "payload" / "selection.json")}


def builder(repo: Path = REPO) -> dict:
    def git(*args: str) -> str:
        return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=False).stdout.strip()

    return {"commit": git("rev-parse", "HEAD"), "dirty": bool(git("status", "--porcelain", "--", *PAYLOAD_INPUTS))}


# What a payload is built from in this repository: a change here, uncommitted, makes a payload no commit describes.
PAYLOAD_INPUTS = ("hermes", "packaging/payload")


def accepted_trees(repo: Path = REPO) -> dict:
    try:
        return json.loads((repo / "packaging" / "payload" / "accepted-trees.json").read_text(encoding="utf-8")).get("trees", {})
    except (OSError, ValueError):
        return {}


def builder_problems(have: dict, repo: Path = REPO) -> list[str]:
    """Why the recorded builder doesn't vouch for the payload ([] when it does, or when the tree is accepted by hand)."""
    if have.get("tree") in accepted_trees(repo):
        return []
    made_by = have.get("builder") if isinstance(have.get("builder"), dict) else {}
    commit = str(made_by.get("commit") or "")
    if not commit:
        return ["the payload doesn't say which commit of this repository built it: rebuild it (packaging/payload/stage.py)"]
    known = subprocess.run(["git", "merge-base", "--is-ancestor", commit, "HEAD"], cwd=repo, capture_output=True, check=False).returncode == 0
    problems = [] if known else [f"the payload was built from {commit[:10]}, which isn't in this repository's history"]
    if made_by.get("dirty"):
        problems.append("the payload was built with uncommitted changes to hermes/ or packaging/payload/: commit them and rebuild it")
    return problems


def record(payload: Path, repo: Path = REPO, after_the_fact: bool = False) -> dict:
    """Add the provenance block to the payload's stamp (the tree digest computed now). `after_the_fact`: a payload
    built before provenance existed, whose builder commit isn't known (only the patches and selection are checked)."""
    stamp_path = payload / STAMP
    stamp = json.loads(stamp_path.read_text(encoding="utf-8"))
    made_by = {"commit": "", "recorded_after_the_build": True} if after_the_fact else builder(repo)
    files = listing(payload)
    digest = hashlib.sha256()
    for rel, (size, sha) in files.items():
        digest.update(f"{rel}\0{size}\0{sha}\n".encode())
    stamp["provenance"] = {**expected(repo), "builder": made_by, "tree": digest.hexdigest()}
    stamp_path.write_text(json.dumps(stamp, indent=2) + "\n", encoding="utf-8")
    # The list behind the digest, so a later mismatch can say which files changed (differences()).
    try:
        listing_file(payload).write_text(json.dumps(files), encoding="utf-8")
    except OSError:
        pass
    return stamp["provenance"]


def check(payload: Path, repo: Path = REPO) -> list[str]:
    """Why this payload isn't the one this repository describes ([] when it is)."""
    try:
        stamp = json.loads((payload / STAMP).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return [f"no install stamp in {payload}"]
    have = stamp.get("provenance")
    if not isinstance(have, dict):
        return ["the payload has no provenance record (built before it existed): run `python packaging/payload/provenance.py --payload <dir> --write`"]
    want = expected(repo)
    problems = []
    if have.get("patches") != want["patches"]:
        changed = sorted(set(have.get("patches", {}).items()) ^ set(want["patches"].items()))
        problems.append("the payload was built with different patches than hermes/pin.json lists: " + ", ".join(sorted({name for name, _ in changed})))
    if have.get("selection") not in text_digests(repo / "packaging" / "payload" / "selection.json"):
        problems.append("packaging/payload/selection.json changed since the payload was built")
    if have.get("tree") != tree_digest(payload):
        changed = differences(payload)
        problems.append("the payload's files changed after it was built (its tree digest doesn't match)" + (": " + "; ".join(changed) if changed else ""))
    return problems + builder_problems(have, repo)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--payload", required=True, type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--write", action="store_true")
    parser.add_argument("--json", action="store_true", help="print the stamp's provenance as JSON")
    args = parser.parse_args(argv)
    if args.write:
        recorded = record(args.payload, after_the_fact=True)
        print(json.dumps(recorded) if args.json else f"OK provenance recorded (tree {recorded['tree'][:12]})")
        return 0
    problems = check(args.payload)
    if not problems:
        stamp = json.loads((args.payload / STAMP).read_bytes())
        if stamp["provenance"]["tree"] != TOOLING_TREE:
            problems.append("expected the reviewed Windows tooling build (packaging/payload/npm-tools.md)")
        receipt = args.payload / "chief-npm-tools.json"
        if not receipt.is_file() or stamp.get("npmTools") != {"receipt": receipt.name, "sha256": sha256_file(receipt)}:
            problems.append("missing or mismatched distribution tooling receipt")
    if problems:
        print("\n".join(f"payload provenance: {p}" for p in problems), file=sys.stderr)
        return 1
    stamp = json.loads((args.payload / STAMP).read_text(encoding="utf-8"))
    print(json.dumps(stamp["provenance"]) if args.json else f"OK payload provenance matches (tree {stamp['provenance']['tree'][:12]})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
