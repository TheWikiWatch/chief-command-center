// The installed readers do not know about managed engine migrations.
// Exercise the historical release files with a private synthetic catalog.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import path from "node:path";
import test from "node:test";

const revisions = {
  "0.1.43": "3cb163936ce4f4bad87f2188d54079126b2c6c18",
  "0.1.50": "232b532a16c6191f123a1dd2104693ee8e109c74",
  "0.1.53": "01d41e0e98f69cd39ee7dc75c9718f350f32ea57",
  "0.1.54": "4f550ad14f4b6bc1bdc693eb9ab7405165eaad96",
  "0.1.55": "0e0e5594e513da150c2ebd7de83a47fd8367af63",
  "0.1.56": "4ed33b90b068f5481badac8d4e97d96f5ce80849"
};
const repo = path.resolve(import.meta.dirname, "../..");
const desktop = path.join(repo, "apps/desktop");
const deps = path.join(desktop, "node_modules");
const read = file => readFileSync(file, "utf8").replaceAll("\r\n", "\n");
const readModule = name => [name, read(path.join(repo, "scripts/transfer/desktop", name + ".ts"))];
function historical(sha, file) {
  return execFileSync("git", ["--no-replace-objects", "cat-file", "blob", sha + ":apps/desktop/src/" + file + ".ts"],
    {cwd:repo, windowsHide:true, encoding:"utf8"}).replaceAll("\r\n","\n");
}
test("Managed offers are separate from all supported daily update readers", () => {
  const names = ["updater","release-source","release-history"];
  const clients = Object.fromEntries(Object.entries(revisions).map(([v,sha]) =>
    [v,Object.fromEntries(names.map(n=>[n,historical(sha,n)]))]));
  const modules = Object.fromEntries(["offer","eligibility","managed-releases","build-offer","offer-pins"].map(readModule));
  // Pin only the pure description expression. Never execute the release tool or load its signing key.
  const tooling=read(path.join(repo,"packaging/release/release-tool.mjs"));
  const start=tooling.indexOf("  const manifest = {");
  const daily=tooling.slice(start,tooling.indexOf("  const key = createPrivateKey",start));
  assert.equal(createHash("sha256").update(daily).digest("hex"),"5688d891208747e3702ff128268b87664d2fca3b0be5e340e9b9ce442a5cfa9a");
  const fixture=path.join(import.meta.dirname,"fixtures/managed-offer.cjs");
  const prior={bytes:805707889,sha256:"983ab6f954d6354122dc4c5b516e5e2fceedeb375131278ecc5061c1db053945"};
  const input=JSON.stringify({clients,modules,daily,prior,ts:path.join(deps,"typescript/lib/typescript.js"),
    deps,scratch:desktop,tsconfig:JSON.parse(read(path.join(desktop,"tsconfig.json")))});
  const access=[fixture,...["typescript","@types","undici-types"].map(n=>path.join(deps,n))];
  const output=execFileSync(process.execPath,["--permission",...access.map(p=>"--allow-fs-read="+p),fixture],{
    env:{SystemRoot:process.env.SystemRoot,WINDIR:process.env.WINDIR,NODE_DISABLE_COMPILE_CACHE:"1"},
    input,encoding:"utf8",timeout:90000,windowsHide:true});
  const result=JSON.parse(output);
  assert.equal(result.activation,"stop");
  assert.equal(result.approvals,0);
  assert.deepEqual(Object.keys(result.clients),Object.keys(revisions));
  assert.ok(result.refusals.length>=57);
  assert.ok(Object.keys(result.routes).length>=47);
  assert.equal(result.preRegistration.driftRefusals,7);
});
