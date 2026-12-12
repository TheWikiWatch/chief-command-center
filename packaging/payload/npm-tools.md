# Windows npm distribution

Build on Windows from a clean distributor commit with Git, Python 3.13 or later, and the project's pinned cryptography dependency. Preserve the clean 0.23.1 stage and the provenance file beside it. Use an empty directory for the local registry cache and a new, short output path outside the source.

```powershell
$ErrorActionPreference = 'Stop'
$pins = Get-Content -Raw packaging/payload/npm-tools.json | ConvertFrom-Json
foreach ($pin in $pins) {
  $file = $pin.name.Split('/')[-1] + '-' + $pin.version + '.tgz'
  Invoke-WebRequest -Uri "https://registry.npmjs.org/$($pin.name)/-/$file" -OutFile (Join-Path $cache $file)
}
python -P -B packaging/payload/build_npm_tools.py --source $cleanStage --archives $cache --out $output
if ($LASTEXITCODE) { throw 'Tool build failed' }
python -I -B packaging/payload/provenance.py --payload $output --check
if ($LASTEXITCODE) { throw 'Provenance failed' }
python -I -B packaging/payload/test_npm_tools.py --payload $output --work $scratch
if ($LASTEXITCODE) { throw 'CLI verification failed' }
node scripts/licenses.mjs --payload $output --check
if ($LASTEXITCODE) { throw 'License review failed' }
```

The offline builder authenticates the original stamp, source listing, every source file, and all five npm registry SHA-512 integrity values and ECDSA signatures. It stages both command distributions from these inputs. Node, npm and the PM artifact lock keep their upstream identities. The derived trees are Chief distributions. Their own digests, consumer requirements, npm-packlist amendments and package pins are in `chief-npm-tools.json`. The release check additionally requires the reviewed output tree. Rebuilding for another set of inputs requires a new review.

The Windows runtime uses only the sealed distribution's node and npm digest to select a new verified writable copy for terminal use. Previously installed copies stay available for the previous app. The original upstream and staged Hermes commit identifiers remain in the stamp, together with the additional distributor patch, receipt and builder provenance.

Both command distributions use glob 15.0.3 and minimatch 11.0.12. The default glob exports inline minimatch, so both their source maps and the ordinary import graph are checked. Glob 14.0.9 still embeds 11.0.10. See the upstream advisories for [glob](https://github.com/isaacs/node-glob/security/advisories/GHSA-c2rc-mfgr-7g6v) and [minimatch](https://github.com/isaacs/minimatch/security/advisories/GHSA-49wm-jrhm-7jr8).

**Packaging compatibility**. npm's [upstream review](https://github.com/npm/cli/pull/10405) identified a silent omission when a package's files array uses nested negative extglobs. Chief's local guard makes those ambiguous patterns an explicit packaging error with code EAMBIGUOUSFILES. List the intended filenames individually. Normal file selection and workspace commands remain available. The offline CLI test verifies actual tarballs, missing-output behavior and the explicit-list alternative. Remove the guard only once an upstream release passes the original nested-pattern test on both npm versions.
