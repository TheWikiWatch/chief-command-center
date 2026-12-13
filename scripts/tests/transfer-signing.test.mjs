// Only invented inputs. The signing tool and filesystem are doubles.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import { createHash } from "node:crypto";

const build=path.resolve(import.meta.dirname,"../../apps/desktop/build");
const binary="ChiefTransferController.exe";
const folder=path.resolve(build,"../updater-helper/bin/Transfer/reviewed");
const pin="e680bd28af85989368f59ff2e15866e7acccbc7df22188118abea2623233bd7b";
const config="051099983b896673909e01a1f631b6652abb88da95c9f06f3efef4be033091fa";
const signature="C:\\sdk\\signtool.exe";

function load(fault) {
  const calls=[];
  const fs={
    readdirSync:p=>{assert.equal(p,folder);return [binary,binary+".config",...(fault==="extra"?["other"]:[])];},
    lstatSync:()=>({isFile:()=>true,isSymbolicLink:()=>fault==="link",nlink:fault==="shared"?2:1,size:15}),
    realpathSync:{native:p=>fault==="redirect"?p+"-elsewhere":p},
    readFileSync:p=>Buffer.from(path.basename(p)),
  };
  const hash=b=>createHash("sha256").update(b).digest("hex");
  const tool={spawnSync(file,args){
    assert.equal(file,signature);
    assert.equal(args.at(-1),path.join(folder,binary));
    calls.push(args);
    return {status:fault===args[0]?1:0};
  }};
  const mods={"node:fs":fs,"node:path":path,"node:crypto":{createHash},"node:child_process":tool};
  const processDouble={platform:"win32",env:{SIGNTOOL_PATH:fault==="unc"?"\\\\host\\sdk\\signtool.exe":signature,CHIEF_SIGN_PFX:fault==="relative"?"test.pfx":"D:\\stub\\synthetic.pfx"}};
  for(const name of ["transfer-input","sign"]){
    const module={exports:{}};
    let text=readFileSync(path.join(build,name+".cjs"),"utf8");
    if(name==="transfer-input"){
      assert(text.includes(pin)&&text.includes(config));
      if(fault!=="controller")text=text.replace(pin,hash(binary));
      if(fault!=="config")text=text.replace(config,hash(binary+".config"));
    }
    new Function("require","module","exports","process","__dirname","console",text)(
      key=>{assert(Object.hasOwn(mods,key));return mods[key];},module,module.exports,processDouble,build,{log(){}});
    mods["./"+name+".cjs"]=module.exports;
  }
  return {sign:mods["./sign.cjs"],calls};
}

test("Ordinary builds ignore the separate controller and third-party binaries",async()=>{
  const {sign,calls}=load();
  for(const name of [binary,"python.exe","node.exe","other.exe"]) await sign({path:path.join(folder,name)});
  assert.equal(calls.length,0);
  for(const name of ["Chief Command Center.exe","ChiefUpdater.exe","Chief.msix"]) {
    await assert.rejects(sign({path:name}),/No signing certificate/);
  }
});
test("Controller signing requires the exact pair and never skips timestamp verification",async()=>{
  for(const reason of ["unc","relative","extra","link","shared","redirect","config","controller","sign","verify"]){
    const {sign,calls}=load(reason);
    await assert.rejects(sign.signTransfer());
    assert.equal(calls.length,reason==="sign"?1:reason==="verify"?2:0);
  }
  const {sign,calls}=load();
  await sign.signTransfer();
  assert.deepEqual(calls.map(a=>a[0]),["sign","verify"]);
  assert.deepEqual(calls[0].slice(1,7),["/fd","sha256","/tr","http://timestamp.digicert.com","/td","sha256"]);
  assert.deepEqual(calls[1].slice(1,4),["/pa","/all","/tw"]);
});
