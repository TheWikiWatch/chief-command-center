"use strict";
// Everything except the reviewed source and TypeScript exists in memory only.
const assert = require("node:assert/strict");
const crypto = require("node:crypto");
const path = require("node:path");
const data = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
const ts = require(data.ts);
for (const grant of ["net", "child", "fs.write"]) assert.equal(process.permission.has(grant), false);
global.fetch = async () => { throw new Error("network disabled"); };
const report = { activation: "stop", syntheticOnly: true, compiler: ts.version, clients: {}, refusals: [], routes: {} };
const checkpoint = "0.1.56", future = "0.99.103";
const hash = bytes => crypto.createHash("sha256").update(bytes).digest("hex");
const canon = o => Buffer.from(JSON.stringify(o, Object.keys(o).sort()));
const bytes = v => Buffer.from("synthetic package bytes " + v);
const file = v => "ChiefCommandCenter-" + v + ".msix";
const stamp = "2026-12-13T01:00:00.000Z";
const prior = "2026-12-12T01:00:00.000Z";
const keypair = crypto.generateKeyPairSync("ed25519");
const key = { id: "ephemeral", publicKey: keypair.publicKey.export({ type: "spki", format: "der" }).toString("base64") };
const sign = b => crypto.sign(null, b, keypair.privateKey).toString("base64") + "\n";

function typecheck() {
  const base = path.resolve(data.scratch, "src");
  const norm = p => path.resolve(p).toLowerCase();
  const files = { ...data.clients[checkpoint], ...data.modules,
    "release-key": 'export declare const RELEASE_KEYS: import("./updater").ReleaseKey[];',
    "active-work": "export type ActiveWork = { busy:boolean; reasons:string[] };",
  };
  const sources = new Map(Object.entries(files).map(([p,v]) => [norm(path.join(base, p+".ts")), v]));
  const {options, errors} = ts.convertCompilerOptionsFromJson(data.tsconfig.compilerOptions, data.scratch);
  assert.deepEqual(errors, []);
  Object.assign(options, {noEmit:true, typeRoots:[path.join(data.deps, "@types")]});
  const host = ts.createCompilerHost(options), original = {...host};
  const local = p => norm(p).startsWith(norm(data.deps) + path.sep);
  host.fileExists = p => sources.has(norm(p)) || (local(p) && original.fileExists(p));
  host.readFile = p => sources.get(norm(p)) ?? (local(p) ? original.readFile(p) : undefined);
  host.directoryExists = p => norm(p) === norm(base) || (local(p) && original.directoryExists(p));
  host.getSourceFile = (p,v,...rest) => sources.has(norm(p))
    ? ts.createSourceFile(p,host.readFile(p),v,true) : local(p) ? original.getSourceFile(p,v,...rest) : undefined;
  host.getCurrentDirectory = () => data.scratch;
  const program = ts.createProgram([...sources.keys()],options,host);
  const diag = ts.getPreEmitDiagnostics(program);
  if (diag.length) throw Error(ts.formatDiagnostics(diag,host));
}

function memory() {
  const fs = new Map(), dirs = new Set();
  return {
    existsSync:p=>fs.has(p)||dirs.has(p), writeFileSync:(p,b)=>fs.set(p,Buffer.from(b)),
    readFileSync:(p,enc)=>enc?fs.get(p).toString(enc):fs.get(p),
    mkdirSync:p=>dirs.add(p), readdirSync:d=>[...fs.keys()].filter(p=>path.dirname(p)===d).map(p=>path.basename(p)),
    renameSync:(from,to)=>{assert(fs.has(from));fs.set(to,fs.get(from));fs.delete(from);},
  };
}
const compiled = new Map();
function load(v, mocks = {}) {
  const source = {...data.clients[v],...data.modules};
  const cache = { "node:crypto":crypto, "node:path":path, "node:stream":require("node:stream"), "node:fs":memory(),
    "./release-key":{RELEASE_KEYS:[key]}, ...mocks };
  function get(id) {
    if (Object.hasOwn(cache,id)) return cache[id];
    assert(id.startsWith("./") && Object.hasOwn(source,id.slice(2)), id);
    const text = source[id.slice(2)];
    if (!compiled.has(text)) {
      const body = ts.transpileModule(text,{compilerOptions:{
        target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.CommonJS,esModuleInterop:true}}).outputText;
      compiled.set(text,new Function("exports","require",body));
    }
    cache[id] = {};
    compiled.get(text)(cache[id], get);
    return cache[id];
  }
  return get;
}

// Compile only the exact daily-description expression isolated by managed-offer.test.mjs.
// Stat, digest, version and timestamp are synthetic. No distributor CLI runs.
const dailyExpression = new Function("opts","name","target","statSync","sha256","Date","desktop","pin","patches","bridge","sbom","highlights",
  "return (async()=>{" + data.daily + "\nreturn bytes;})()");
async function daily(v) {
  const body = bytes(v);
  const pin = v === "0.1.43" ? ["2026.9.24","41cd3117ae62a689c2b37a137e78eee21bc7650c"]
    : v === future ? ["1.0.3","0d1146454c1f98757ec420f14ab480c29dc8367e"]
    : ["0.23.1","3b421578588243f920886e6fe79a6faa87ea026e"];
  return dailyExpression({version:v, "key-id":key.id, floor:"0.1.43"},file(v),body,
    b=>({size:b.length}),hash,class {toISOString(){return prior;}}, {},{baseVersion:pin[0],commit:pin[1]},[],v,null,[]);
}
const raw = new Map();
const media = v => ({name:file(v), chunks:[bytes(v).subarray(0,5),bytes(v).subarray(5)]});
const row = Object.freeze({version:future,controller:hash("controller"),standard:hash("standard"),adopted:hash("adopted")});
const actual = load(checkpoint);
const pins = actual("./offer-pins");
const fixture = {
  "./managed-releases":{APPROVED:[row]},
  "./offer-pins":{...pins,DAILY:{version:checkpoint,sha256:hash(bytes(checkpoint)),bytes:bytes(checkpoint).length}},
};
const mod = load(checkpoint, fixture);
const api = mod("./build-offer"), reader=mod("./offer"), gate=mod("./eligibility");
function input(changes = {}, props = {}) {
  const description = raw.get(checkpoint);
  const review = Object.freeze({...row, key:key.id, published:stamp, floor:"0.1.43",
    checkpointDescription:hash(description), packageHash:hash(bytes(future)),bytes:bytes(future).length,
    engine:pins.ENGINE,upstream:pins.UPSTREAM,...changes});
  return {review, now:Date.parse(stamp)+1000, observedFloor:"0.1.43", daily:media(checkpoint),
    candidate:media(future), description, signature:sign(description), ...props};
}
function listing(v, desc, isolated) {
  const subject = isolated ? reader.SUBJECT : "release.json";
  const assets = [subject,subject+".sig",file(v)].map((name,i)=>({
    id:i+1, name,browser_download_url:"https://fixture.invalid/"+v+"/"+name,
    data:i===0?desc:i===1?Buffer.from(sign(desc)):null,
  }));
  return {tag_name:"v"+v,prerelease:v===future,draft:false,assets};
}
function signed(desc) {
  const latest=listing(checkpoint,raw.get(checkpoint),false);
  return {description:desc, signature:sign(desc),catalog:{previousLatest:checkpoint,latest,
    firstPage:[listing(future,desc,true),latest]}};
}
function refuse(label, fn) {
  assert(!report.refusals.includes(label));
  assert.throws(fn, undefined, label);
  report.refusals.push(label);
}

async function historical(v, description, generic) {
  const client=load(v);
  const {Updater,verifyRelease}=client("./updater");
  const {githubSource}=client("./release-source");
  const {syncGithubHistory,readReleases}=client("./release-history");
  const releases=[listing(future,generic?raw.get(future):description,!generic),listing(checkpoint,raw.get(checkpoint),false)];
  let packageReads=0;
  async function feed(url) {
    const u=new URL(url);
    if (u.hostname==="api.github.com") {
      if (u.pathname.endsWith("/releases/latest")) return Response.json(releases[1]);
      if (u.pathname.endsWith("/releases")) return Response.json(releases);
      if (u.pathname.endsWith("/tags/v"+future)) return Response.json(releases[0]);
    }
    const a=releases.flatMap(r=>r.assets).find(a=>a.browser_download_url===url);
    assert(a);
    if (!a.data) {packageReads++; throw Error("unexpected package request");}
    return new Response(a.data);
  }
  const source = early=>githubSource("local","inert","",feed,{early:()=>early});
  const selected = [];
  const actions=[];
  for (const early of [false,true]) {
    const app=source(early);
    const updater=new Updater({
      source:()=>app,currentVersion:v,publicKey:[key],skipped:()=>[],dataSchema:()=>1,
      activeWork:async()=>({busy:false,reasons:[]}),stage:async()=>{actions.push("stage");return {ok:false,error:"fixture"};},
      stopChief:async()=>actions.push("stop"),handOff:async(_f,_r,staged)=>{assert(!staged);actions.push("fallback");return {ok:true,via:"fallback"};},
    });
    const outcome=await updater.check(), expected=early&&generic?future:checkpoint;
    assert.equal(outcome.status,expected===v?"up-to-date":"available");
    if (v!==expected) assert.equal(outcome.release.version,expected);
    selected.push(expected);
    if (early&&generic) {
      assert.equal((await updater.stage(outcome.release,"memory")).staged,false);
      assert.equal((await updater.restart(false)).status,"restarting");
    }
  }
  const cached=await syncGithubHistory("local","inert","","memory",[key],feed);
  const history=readReleases("memory",[key]).map(r=>r.version);
  assert.equal(cached,generic?2:1);
  assert.deepEqual(history,generic?[future,checkpoint]:[checkpoint]);
  assert.deepEqual(actions,generic?["stage","stop","fallback"]:[]);
  assert.throws(()=>verifyRelease(description,sign(description),[key]),/malformed/);
  if (!generic) {
    const dedicated=source(false);
    await dedicated.select(future);
    await assert.rejects(dedicated.read("release.json"));
    assert((await dedicated.read(reader.SUBJECT)).equals(description));
  }
  assert.equal(packageReads,0);
  return {stable:selected[0],early:selected[1],history,simulatedFullInstallFallback:actions.includes("fallback")};
}

function buildChecks() {
  const template = api.describe(input());
  assert.equal(template.activation,"stop");
  assert.deepEqual(template.listing.assets.map(a=>a.name),[reader.SUBJECT,reader.SUBJECT+".sig",file(future)]);
  const publication = signed(template.description);
  const transfer=api.validate(input(),publication);
  assert(reader.authenticated(transfer) && !reader.authenticated({...transfer}));
  assert.equal(transfer.descriptorHash,template.digest);
  assert.equal(transfer.packageHash,hash(bytes(future)));
  assert.equal(transfer.checkpointHash,hash(bytes(checkpoint)));
  assert(template.description.equals(canon(JSON.parse(template.description))));
  assert(!template.description.includes("release.json"));
  assert.deepEqual(actual("./managed-releases").APPROVED,[]);
  assert.equal(pins.DAILY.sha256,data.prior.sha256);
  assert.equal(pins.DAILY.bytes,data.prior.bytes);
  refuse("empty reviewed table",()=>actual("./build-offer").describe(input()));
  refuse("no approvals even on fixture media",()=>load(checkpoint,{"./offer-pins":fixture["./offer-pins"]})("./build-offer").describe(input()));
  refuse("real prior pin rejects synthetic pair",()=>load(checkpoint,{"./managed-releases":fixture["./managed-releases"]})("./build-offer").describe(input()));
  for (const [k,v] of Object.entries({
    engine:"changed",upstream:"other",floor:future,key:"unapproved",published:"2099-01-01T00:00:00.000Z",
    version:"00.1.58",checkpointDescription:hash("other"),packageHash:hash(bytes(checkpoint)),bytes:1,
    controller:hash("substitution"),standard:row.adopted,adopted:hash("other"),
  })) refuse("review "+k,()=>api.describe(input({[k]:v})));
  for (const [keyName,change] of Object.entries({through:"0.1.55",expires:"2026-01-01"}))
    refuse("key "+keyName,()=>load(checkpoint,{...fixture,"./release-key":{RELEASE_KEYS:[{...key,[keyName]:change}]}})("./build-offer").describe(input()));
  for (const side of ["daily","candidate"]) {
    const src=input()[side];
    const altered=Buffer.concat(src.chunks); altered[5]^=1;
    for (const [label,value] of Object.entries({rename:{name:"copy.msix"},empty:{chunks:[]},truncated:{chunks:src.chunks.slice(0,1)},
      corrupt:{chunks:[altered]},appended:{chunks:[...src.chunks,Buffer.from(" ")]}}))
      refuse(side+" "+label,()=>api.validate(input({},{[side]:{...src,...value}}),publication));
  }
  for (const [label,v] of Object.entries({invalid:"n/a",raised:"0.1.55",incompatible:future}))
    refuse("observed floor "+label,()=>api.validate(input({},{observedFloor:v}),publication));
  const priorDoc=JSON.parse(raw.get(checkpoint));
  for (const [label,desc] of Object.entries({
    unverified:Buffer.from("{}"),skipped:raw.get("0.1.55"),noncanonical:Buffer.from(JSON.stringify(priorDoc)),
    higherFloor:Buffer.from(JSON.stringify({...priorDoc,floor:checkpoint},null,2)+"\n"),
    collision:Buffer.from(JSON.stringify({...priorDoc,package:{...priorDoc.package,sha256:hash("other")}},null,2)+"\n"),
  })) refuse("checkpoint "+label,()=>api.describe(input({checkpointDescription:hash(desc)},{description:desc,signature:sign(desc)})));
  refuse("prior signature",()=>api.describe(input({},{signature:publication.signature})));
  refuse("handoff signature",()=>api.validate(input(),{...publication,signature:input().signature}));
  refuse("edited offer",()=>api.validate(input(),signed(Buffer.concat([template.description,Buffer.from(" ")]))));
  refuse("approved version reuses another build",()=>api.validate(input({packageHash:hash("other"),bytes:5},
    {candidate:{name:file(future),chunks:[Buffer.from("other")]}}),publication));
  for (const [label,mutate] of Object.entries({
    draft:c=>{c.firstPage[0].draft=true;},latest:c=>{c.latest=c.firstPage[0];},
    promoted:c=>{c.firstPage[0].prerelease=false;},alias:c=>{c.firstPage[0].assets.push({name:"RELEASE.JSON"});},
    duplicate:c=>{c.firstPage.push(c.firstPage[0]);},kit:c=>{c.firstPage[0].assets.push({name:"Install Chief.exe"});},
    ordinary:c=>{c.firstPage[0]=listing(future,raw.get(future),false);},conflicting:c=>{c.latest.assets.push({name:file(future)});},
    missing:c=>{c.firstPage[0].assets.pop();},stableChanged:c=>{c.previousLatest="0.1.55";},
    buried:c=>{for(let i=0;i<19;i++)c.firstPage.unshift({tag_name:"draft"+i,draft:true,assets:[]});},
  })) {
    const bad=signed(template.description);mutate(bad.catalog);
    refuse("listing "+label,()=>api.validate(input(),bad));
  }
  const split = signed(template.description);
  split.catalog.latest.prerelease=true;
  split.catalog.previousLatest="0.1.55";
  split.catalog.latest=listing("0.1.55",raw.get("0.1.55"),false);
  split.catalog.firstPage.push(split.catalog.latest);
  assert.equal(api.validate(input(),split).descriptorHash,template.digest);
  for(const [name,mutate] of Object.entries({
    signature:(i,s)=>{s.signature=sign(raw.get(checkpoint));},
    descriptor:(i,s)=>{s.description[3]^=1;},
    visibility:(i,s)=>{s.catalog.previousLatest="0.1.55";},
    floor:i=>{i.observedFloor="";},
    checkpoint:i=>{i.description[0]^=1;},
    replacement:i=>{i.review={...i.review};},
  })) {
    const proposal=signed(Buffer.from(template.description)), i=input({},{description:Buffer.from(raw.get(checkpoint))});
    i.candidate.chunks=(function* (){yield bytes(future);mutate(i,proposal);})();
    refuse("changed during scan "+name,()=>api.validate(i,proposal));
  }
  const secret = Object.freeze({...input().review,get key(){throw Error("must not call getter");}});
  refuse("dynamic policy getter",()=>api.describe(input({},{review:secret})));
  return {template,publication,transfer};
}

function eligibility({publication,transfer}) {
  const snapshot=hash("daily snapshot"), backup=hash("independent snapshot");
  function state(v=checkpoint, adopted=false) {
    const bytes=raw.get(v), app=reader.reviewDaily(bytes,sign(bytes));
    const layout=adopted?"adopted":"standard", setup=adopted?"protected":"standard";
    return {request:transfer.descriptorHash,verifiedUserAndPackage:true,packageHash:transfer.packageHash,packageSize:transfer.bytes,
      observedFloor:"0.1.43",installed:app,previous:{app,layout,setup,signedCopy:app.sha256,signedSize:app.bytes,
        coldState:snapshot,backup,backupReadback:backup},record:null,witness:"",attempt:"none",data:"original",desktop:v,
      database:v==="0.1.43"?30:33,snapshot,retained:"",retainedReadback:"",owner:layout,managedLayout:layout,exclusive:true,
      idle:true,pending:0,foreignWriters:0,noOtherInstallState:false,continuity:"exact",controllerEvidence:"",planDigest:"",stateVerified:true};
  }
  const evidence=(owner="standard",mode="verified-exact")=>(nonce,request)=>
    Object.freeze({nonce,request,owner,cold:snapshot,mode,inventory:hash("fixture-approved")});
  const verified=(owner,mode)=>({expected:evidence(owner,mode),measure:evidence(owner,mode)});
  const checks = (label,obs,route,target="",access=verified(obs.owner)) => {
    const result=api.inspect(input(),publication,(nonce,at)=>{
      assert.equal(at,"inspect"); return {nonce,...obs};
    },access);
    assert.deepEqual(result,{activation:"stop",route,target}, label);
    report.routes[label]=[route,target];
  };
  for (const v of Object.keys(data.clients)) {
    const legacy=v!==checkpoint;
    checks("standard "+v,state(v),legacy?"review-daily-hop":"prepare-cold",checkpoint);
    if (v>="0.1.53") checks("protected "+v,state(v,true),legacy?"review-daily-hop":"prepare-cold",v==="0.1.53"?"0.1.54":checkpoint);
    if (legacy) {
      const s=state(v);
      const direct={...s,installed:{version:future,sha256:transfer.packageHash}};
      const result=gate.firstStart(transfer,nonce=>({nonce,...direct}));
      assert.equal(result.next,"stop");
      assert.equal(result.decision.route,"review-return-unchanged");
      checks("direct "+v,direct,"hold");
    }
  }
  const s=state();
  const fresh={...s,previous:null,installed:null,data:"empty",database:0,desktop:"",snapshot:"",owner:"none",managedLayout:null,noOtherInstallState:true};
  checks("fresh",fresh,"review-clean-daily",checkpoint,null);
  checks("fresh ambiguous",{...fresh,noOtherInstallState:false},"hold");
  checks("no independent authorization",s,"hold","",null);
  checks("verified empty",s,"prepare-cold",checkpoint,verified("standard","verified-empty"));
  checks("unknown mode",s,"hold","",verified("standard","unknown"));
  checks("lost comparison",s,"hold","",{...verified(),measure:()=>{throw Error("unavailable");}});
  for(const [field,value] of Object.entries({
    nonce:hash("stale"),request:hash("different offer"),owner:"adopted",cold:hash("different backup"),
    mode:"verified-empty",inventory:hash("expanded"),
  })) checks("changed permission "+field,s,"hold","",{
    ...verified(),measure:(...args)=>Object.freeze({...evidence()(...args),[field]:value}),
  });
  const changed={...s,previous:{...s.previous}};
  checks("owner state moved during comparison",changed,"hold","",{
    ...verified(),measure:(...args)=>{
      changed.previous.backup=changed.previous.backupReadback=hash("new snapshot");
      return evidence()(...args);
    },
  });
  checks("protected .53 daily hop barred by floor",{...state("0.1.53",true),observedFloor:"0.1.55"},"hold");
  for (const [name,value] of Object.entries({
    continuity:"unknown",idle:false,pending:1,foreignWriters:1,exclusive:false,witness:"7".repeat(32),
    attempt:"uncertain",request:hash("other"),packageHash:hash("other"),observedFloor:future,owner:"adopted",
    managedLayout:null,database:35,snapshot:hash("changed"),stateVerified:false,verifiedUserAndPackage:false,
    previous:{...s.previous,app:{...s.previous.app}},
  })) checks("changed "+name,{...s,[name]:value},"hold");
  // An approved preliminary comparison can expire before registration. Only
  // the existing classifier receives this record, and only ever recommends review.
  const record={phase:"reserved",transaction:"a".repeat(32),offer:s.request,oldPackage:s.previous.app.sha256,
    original:snapshot,archive:backup,layout:s.owner,controller:row.controller,bridge:row.standard,
    plan:hash("planned"),evidence:hash("permission evidence"),retainedBeforeRestore:""};
  const reserved={...s,record,witness:record.transaction,planDigest:record.plan,controllerEvidence:record.evidence};
  const during=changes=>gate.decide(transfer,"before-registration",nonce=>({nonce,...reserved,...changes})).route;
  assert.equal(during({}),"review-registration");
  for (const drift of [{continuity:"unknown"},{controllerEvidence:hash("revoked")},{pending:1},{idle:false},
    {observedFloor:future},{managedLayout:"adopted"},{record:null}]) assert.notEqual(during(drift),"review-registration");
  checks("reservation cannot advance through offer inspection",reserved,"hold");
  report.preRegistration={reviewOnly:true,driftRefusals:7};
}

async function main() {
  typecheck();
  for (const v of [...Object.keys(data.clients),future]) raw.set(v,await daily(v));
  const built=buildChecks();
  eligibility(built);
  for (const v of Object.keys(data.clients)) report.clients[v]={
    isolated:await historical(v,built.template.description,false),
    ordinaryControl:await historical(v,built.template.description,true),
  };
  report.approvals=actual("./managed-releases").APPROVED.length;
  report.descriptorFields=Object.keys(JSON.parse(built.template.description));
  console.log(JSON.stringify(report));
}
main().catch(e=>{console.error(e);process.exitCode=1;});
