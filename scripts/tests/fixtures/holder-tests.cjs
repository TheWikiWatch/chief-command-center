'use strict';
// CI-only. Run the compiled synthetic holder fixture, never a deployment helper.
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const cp = require('node:child_process');
const {setTimeout: pause} = require('node:timers/promises');

async function exercise(executable, parent) {
  const exe = fs.realpathSync(executable), base = fs.realpathSync(parent);
  assert.equal(process.platform,'win32');
  assert.equal(path.basename(exe).toLowerCase(),'holderprobe.exe');
  const root = fs.mkdtempSync(path.join(base,'dw-'));
  const results = { synthetic:true, realFileProtection:true, authority:false, registration:false,
    processes:0, cases:0, races:0, acceptedComparisons:0, refusalChecks:0, scenarios:[] };
  const options = cwd => ({
    cwd, windowsHide:true, shell:false, encoding:'utf8',
    env:{ SystemRoot:process.env.SystemRoot, WINDIR:process.env.WINDIR,
          PATH:path.join(process.env.SystemRoot,'System32'), TEMP:cwd, TMP:cwd,
          HOME:cwd, USERPROFILE:cwd, APPDATA:cwd, LOCALAPPDATA:cwd }
  });
  function fresh(label,start=Date.now()) {
    const dir=path.join(root,'t'+(++results.cases));
    fs.mkdirSync(dir);
    results.scenarios.push(label);
    const args=(mode,side,nonce)=>[mode,side,String(start),nonce];
    function verify(mode,expected,status,output,error) {
      assert.equal(error,'',mode+' wrote an error');
      assert.equal(status,expected==='held'?3:0,mode+' unexpected process exit');
      const result=output.trim();
      if(expected==='nonce') assert.match(result,/^[a-f0-9]{64}$/);
      else assert.equal(result,expected,mode);
      if(result==='held') results.refusalChecks++;
      if(result==='matched-stop') results.acceptedComparisons++;
      return result;
    }
    function run(mode,expected='held',side='F',nonce='') {
      results.processes++;
      const p=cp.spawnSync(exe,args(mode,side,nonce),options(dir));
      if(p.error) throw p.error;
      return verify(mode,expected,p.status,p.stdout,p.stderr);
    }
    async function race(mode,success,nonce='') {
      const workers=[];
      let ready=0;
      function release() {
        for(const p of workers) if(!p.stdin.destroyed) p.stdin.end('continue\n');
      }
      const tasks=[0,1].map(()=>new Promise((resolve,reject)=>{
        const p=cp.spawn(exe,args(mode,'F',nonce),options(dir));
        workers.push(p);
        results.processes++;
        let out='',err='',waiting=false;
        p.stdout.setEncoding('utf8').on('data',s=>{
          out+=s;
          if(!waiting && /^ready\r?\n/.test(out)) {
            waiting=true;
            if(++ready===2) release();
          }
        });
        p.stderr.setEncoding('utf8').on('data',s=>{err+=s;});
        p.stdin.on('error',reject);
        p.on('error',reject);
        p.on('close',status=>{
          if(!waiting) { release(); reject(new Error('fixture did not reach barrier')); return; }
          try {
            resolve(verify(mode,status===0?success:'held',status,out.replace(/^ready\r?\n/,''),err));
          } catch(e) { reject(e); }
        });
      }));
      const outcomes=await Promise.all(tasks);
      assert.equal(ready,2);
      assert.deepEqual(outcomes.sort(),[success,'held'].sort());
      results.races++;
    }
    const open=()=>{run('provision','provisioned');run('prepare','prepared');};
    const finish=(side='F')=>{
      run('claim','claiming',side);run('spend','spent',side);run('record','recorded',side);
    };
    const full=()=>{open();run('reserve','reserved');finish();};
    return {dir,run,race,open,finish,full};
  }

  try {
    const expires=Date.now()+15000;
    const timed=fresh('expired receipt cannot be used',expires-1200000);
    timed.full();
    const expiredNonce=timed.run('challenge','nonce');

    const sessions=fresh('consumed receipt under continuous lease');
    sessions.full();
    sessions.run('session-verified','observed');
    for(const mode of ['lease','offer','package','desktop','measurement','scope','lost','nonce',
                       'foreign','cleared','conflict','uncertain','twice','replay','reuse','revoked']){
      const one=fresh('session '+mode);
      one.full();
      one.run('session-'+mode,'closed');
    }
    const superseded=fresh('consumed challenge superseded');
    superseded.full();
    superseded.run('session-superseded','closed');
    const unusedSession=fresh('unspent cannot be observed as consumed');
    unusedSession.full();
    unusedSession.run('session-unused');
    const a=fresh('durable compare and receipt races, independent restart and return');
    a.run('latest');
    a.run('provision','provisioned');
    a.run('provision');
    a.run('latest');
    a.run('floor');
    a.run('expired');
    a.run('prepare','prepared');
    a.run('latest','clear');
    for(const fault of ['prepare','wrong-root','wrong-owner','wrong-install','other-tx','lost',
                         'blank','seal-drift','claim','spend','challenge','record']) a.run(fault);
    a.run('prepare','held','R');
    await a.race('reserve-race','reserved');
    a.run('latest','reserved');
    a.run('reserve');
    a.run('claim','claiming');
    a.run('claim');
    a.run('challenge');
    a.run('spend','spent');
    a.run('challenge');
    a.run('record','recorded');
    for(const fault of ['record','future','late','old','no-measurement']) a.run(fault);
    const nonce=a.run('challenge','nonce');
    a.run('challenge');
    for(const fault of ['old-nonce','healthy-receipt','scope-drift','digest-drift','altered']) {
      a.run(fault,'held','F',nonce);
    }
    await a.race('receipt-race','matched-stop',nonce);
    a.run('receipt','held','F',nonce);
    const healthy=a.run('healthy','nonce');
    assert.notEqual(nonce,healthy);
    a.run('healthy-receipt','matched-stop','F',healthy);
    a.run('healthy-receipt','held','F',healthy);
    a.run('challenge');
    const pending=a.run('healthy','nonce');
    a.run('wrong-prior','held','R');
    a.run('prepare','prepared','R');
    a.run('healthy-receipt','held','F',pending);
    a.run('healthy');
    a.run('inspect','recorded');
    a.run('reserve','reserved','R');
    a.finish('R');
    a.run('inspect','recorded','R');
    a.run('record','held','R');
    a.run('prepare','held','R');
    a.run('challenge','held','R');

    const revoke=fresh('revocation across process restart');
    revoke.full();
    const unused=revoke.run('challenge','nonce');
    revoke.run('revoke','revoked');
    revoke.run('receipt','held','F',unused);
    revoke.run('challenge');
    revoke.run('prepare');
    const r=fresh('change and restore local account without rolling back retained witness');
    r.open();
    const home=path.join(r.dir,'restored'), marker=path.join(home,'account.bin');
    fs.writeFileSync(marker,'synthetic');
    r.run('account-issue','reserved');
    fs.writeFileSync(marker,'other');
    r.run('account-spend');
    fs.writeFileSync(marker,'synthetic');
    r.run('account-spend','spent');
    r.run('account-check','status-spent');
    fs.renameSync(path.join(home,'local','spend.bin'),path.join(home,'retained.bin'));
    r.run('account-check','status-held');
    r.run('account-spend');
    r.run('latest','spent');
    r.run('inspect','recorded');

    const bad=fresh('overlapping store and restored tree');
    bad.run('nested');
    const copied=fresh('another directory cannot assume the original store identity');
    copied.open();
    fs.cpSync(path.join(copied.dir,'private'),path.join(copied.dir,'copy'),{recursive:true});
    copied.run('other-root');
    for(const [file,action] of [['events.bin','truncated'],['chain.bin','truncated'],['events.bin','bitflip'],
                                ['chain.bin','bitflip'],['identity.bin','bitflip'],['events.bin','trailing'],
                                ['chain.bin','trailing'],['chain.bin','missing'],['events.bin','untracked']]) {
      const b=fresh(file+' '+action);
      b.open(); b.run('reserve','reserved');
      const member=path.join(b.dir,'private',file);
      const raw=fs.readFileSync(member);
      if(action==='truncated') fs.truncateSync(member,raw.length-1);
      if(action==='bitflip') { raw[raw.length-1]^=1; fs.writeFileSync(member,raw); }
      if(action==='trailing') fs.appendFileSync(member,Buffer.from([1]));
      if(action==='missing') fs.renameSync(member,path.join(b.dir,'retained.bin'));
      if(action==='untracked') fs.writeFileSync(path.join(b.dir,'private','extra'),'x');
      const snapshot=fs.readFileSync(path.join(b.dir,'private','events.bin'));
      b.run('latest');
      b.run('prepare');
      assert.deepEqual(fs.readFileSync(path.join(b.dir,'private','events.bin')),snapshot);
    }
    await pause(Math.max(1,expires-Date.now()+1));
    timed.run('receipt','held','F',expiredNonce);
    assert.equal(results.races,2);
    assert.equal(results.acceptedComparisons,2);
  } finally {
    assert.equal(path.dirname(root),base);
    assert.equal(fs.realpathSync(root),root);
    assert.match(path.basename(root),/^dw-[a-zA-Z0-9]{6}$/);
    fs.rmSync(root,{recursive:true,maxRetries:3,retryDelay:100});
  }
  assert.ok(!fs.existsSync(root));
  return results;
}

module.exports={exercise};
if(require.main===module) {
  exercise(process.argv[2],process.argv[3]).then(report=>console.log(JSON.stringify(report)))
    .catch(error=>{console.error(error.message);process.exitCode=1;});
}
