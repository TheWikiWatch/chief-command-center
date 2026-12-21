"""Run the sealed Node and npm CLIs on local disposable projects without registry or profile access."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import tarfile
import tempfile
from pathlib import Path


def require(condition, message):
    if not condition:
        raise ValueError(message)


def manifest(folder, **data):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "package.json").write_text(json.dumps({"version": "1.0.0", **data}), encoding="utf-8")


def environment(root, node, npm):
    windows = os.environ["SystemRoot"]
    env = {
        "SYSTEMROOT": windows,
        "WINDIR": windows,
        "COMSPEC": windows + r"\System32\cmd.exe",
        "PATHEXT": ".EXE;.CMD;.BAT",
        "PATH": os.pathsep.join([str(npm), str(node), windows + r"\System32"]),
        "USERPROFILE": str(root),
        "HOME": str(root),
        "TEMP": str(root),
        "TMP": str(root),
        "APPDATA": str(root / "Roaming"),
        "LOCALAPPDATA": str(root / "Local"),
        "HERMES_HOME": str(root / "home"),
        "NPM_CONFIG_USERCONFIG": str(root / "user.npmrc"),
        "NPM_CONFIG_GLOBALCONFIG": str(root / "global.npmrc"),
        "NPM_CONFIG_CACHE": str(root / "cache"),
        "NPM_CONFIG_PREFIX": str(root / "prefix"),
        "NPM_CONFIG_OFFLINE": "true",
        "NPM_CONFIG_IGNORE_SCRIPTS": "true",
        "NPM_CONFIG_FUND": "false",
        "NPM_CONFIG_AUDIT": "false",
        "NPM_CONFIG_UPDATE_NOTIFIER": "false",
        "NPM_CONFIG_REGISTRY": "http://127.0.0.1:1/",
        "NO_COLOR": "1",
    }
    for key in ("NPM_CONFIG_USERCONFIG", "NPM_CONFIG_GLOBALCONFIG"):
        Path(env[key]).touch()
    return env


def exercise(root, node, package, version, expected):
    root.mkdir()
    env = environment(root, node, package)
    cli = package / "node_modules/npm/bin/npm-cli.js"
    root_project = root / "project"
    manifest(root_project, name="fixture", private=True, workspaces=["packages/*", "!packages/ignored"])
    for name in ("alpha", "beta", "ignored"):
        workspace = root_project / "packages" / name
        manifest(workspace, name="@fixture/" + name, files=["src/*.js", "!src/internal.js"])
        (workspace / "src").mkdir()
        (workspace / "src/index.js").write_text("module.exports = 1\n", encoding="ascii")
        for path in ("src/internal.js", "src/scratch.txt", "excluded.txt"):
            (workspace / path).write_text("fixture\n", encoding="ascii")

    def run(cwd, *args):
        cmd = [str(node / "node.exe"), *map(str, args)]
        r = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, encoding="utf-8", timeout=90, check=False)
        require(r.returncode == 0, f"{version} {args[1:3]}: {r.stderr[-600:]}")
        return r.stdout.strip()

    def npm(*args):
        return run(root_project, cli, *args)

    require(run(root_project, "--version") == "v26.15.1" and npm("--version") == version, "incorrect runtime")
    check = r"""
const assert = require('node:assert/strict');
const path = require('node:path');
const { createRequire } = require('node:module');
const req = createRequire(process.argv[1]);
assert.equal(req('glob/package.json').version, process.argv[2]);
const glob = req('glob');
const expected = ['packages/alpha/package.json', 'packages/beta/package.json'];
const opts = {ignore: ['packages/ignored/**'], posix: false};
const norm = a => a.map(x => x.replaceAll('\\','/')).sort();
const pattern = 'packages/*/package.json';
assert.deepEqual(norm(glob.globSync(pattern,opts)), expected);
(async () => {
    assert.deepEqual(norm(await glob.glob(pattern,opts)), expected);
    if (process.argv[2] === '15.0.3') {
        const local = createRequire(req.resolve('glob/package.json'));
        assert.equal(local('minimatch/package.json').version,'11.0.12');
        assert.equal(local('path-scurry/package.json').version,'4.1.0');
        assert.equal(local('balanced-match/package.json').version,'4.0.4');
        assert.deepEqual(norm(req('glob/raw').globSync(pattern,opts)), expected);
        const esm = await import(require('node:url').pathToFileURL(path.join(path.dirname(req.resolve('glob/package.json')), 'dist/esm/index.min.js')));
        assert.deepEqual(norm(await esm.glob(pattern,opts)), expected);
    }
})().catch(e => { console.error(e); process.exitCode = 1 });
"""
    run(root_project, "-e", check, cli, expected)
    npm("install", "--offline", "--ignore-scripts")
    found = json.loads(npm("pkg", "get", "name", "--workspaces", "--json"))
    names = sorted(item["name"] if isinstance(item, dict) else item for item in found.values())
    require(names == ["@fixture/alpha", "@fixture/beta"], f"workspace exclusion failed: {names}")
    listing = json.loads(npm("ls", "--workspaces", "--json"))
    require(sorted(listing["dependencies"]) == names, "workspace installation differs")
    npm("ci", "--offline", "--ignore-scripts")
    reports = []

    def pack(folder, workspace=None):
        command = ["pack", "--offline", "--ignore-scripts", "--json"]
        if workspace:
            command += ["--workspace", workspace]
        reports_json = json.loads(run(folder, cli, *command))
        require(len(reports_json) == 1, "expected a single tarball")
        report = next(iter(reports_json.values())) if isinstance(reports_json, dict) else reports_json[0]
        archive = folder / report["filename"]
        with tarfile.open(archive, "r:gz") as tar:
            files = sorted(item.name.removeprefix("package/") for item in tar if item.isfile())
        require(files == sorted(f["path"] for f in report["files"]), "packed file list differs from manifest")
        reports.append(files)
        return files

    actual = pack(root_project, "@fixture/alpha")
    require(actual == ["package.json", "src/index.js"], f"wrong workspace pack contents: {actual}")
    for i, (patterns, paths, want) in enumerate(
        [
            (["*!(a|*!(b))"], ["b", "ab"], ["ab", "b"]),
            (["a^b.txt"], ["a^b.txt", "ab.txt", "other.txt"], ["a^b.txt"]),
            (["part{1..2}.txt"], ["part1.txt", "part2.txt", "part3.txt"], ["part1.txt", "part2.txt"]),
        ]
    ):
        folder = root / f"fixture-{i}"
        manifest(folder, name=f"fixture-{i}", files=patterns)
        for f in paths:
            (folder / f).write_text("fixture\n", encoding="ascii")
        if i == 0 and expected == "15.0.3":
            result = subprocess.run(
                [str(node / "node.exe"), str(cli), "pack", "--offline", "--ignore-scripts", "--json"],
                cwd=folder,
                env=env,
                capture_output=True,
                encoding="utf-8",
                timeout=90,
                check=False,
            )
            diagnostic = result.stdout + result.stderr
            require(
                result.returncode != 0 and "EAMBIGUOUSFILES" in diagnostic and "List intended filenames individually" in diagnostic,
                f"pack guard failed: {diagnostic[-320:]}",
            )
            require(not list(folder.glob("*.tgz")), "failed pack left an archive")
            manifest(folder, name=f"fixture-{i}", files=want)
        actual = pack(folder)
        require(actual == sorted(["package.json", *want]), f"pack {patterns}: {actual}")
    npm("cache", "verify")
    return {"npm": version, "glob": expected, "workspaces": names, "packed": reports}


def smoke(payload: Path, work: Path, expected: str):
    node = payload / "tools/node-26.15.1-win32-x64"
    npm = payload / "tools/npm-12.2.2-win32-x64"
    with tempfile.TemporaryDirectory(dir=work, prefix="tooling-") as temp:
        for key, folder, version in (("node", node, "11.21.3"), ("npm", npm, "12.2.2")):
            print(json.dumps(exercise(Path(temp) / key, node, folder, version, expected)), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--payload", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--glob", default="15.0.3", choices=["15.0.3", "13.0.6"])
    opts = parser.parse_args()
    smoke(opts.payload.resolve(), opts.work.resolve(), opts.glob)
