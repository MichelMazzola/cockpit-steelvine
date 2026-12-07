const fs=require('fs'), vm=require('vm'), assert=require('assert/strict');
class Element {
 constructor(tag='div'){this.tag=tag;this.children=[];this.listeners={};this.textContent='';this.hidden=false;this.disabled=false;this.checked=false;this.className='';}
 append(...e){this.children.push(...e);}
 replaceChildren(...e){this.children=e;}
 setAttribute(){}
 addEventListener(e,f){this.listeners[e]=f;}
 click(){if(this.disabled)return; if(this.tag==='checkbox'){this.checked=!this.checked;return this.listeners.change?.();}return this.listeners.click?.();}
}
const ids={};
for (const m of fs.readFileSync('src/steelvine/index.html','utf8').matchAll(/id="([^"]+)"/g)) ids[m[1]]=new Element();
ids.confirm.tag='checkbox';ids.read.disabled=true;ids.results.hidden=true;
const ctx=vm.createContext({document:{getElementById:id=>ids[id],createElement:tag=>new Element(tag)},console});
vm.runInContext(fs.readFileSync('tests/mock-cockpit.js','utf8'),ctx);
vm.runInContext(fs.readFileSync('src/steelvine/index.js','utf8'),ctx);
const run=code=>vm.runInContext(code,ctx);
const click=async()=>{ids.confirm.click();await ids.read.click();};
(async()=>{
assert.equal(run('calls'),0);assert(ids.read.disabled);assert(ids.results.hidden);
await click();assert.equal(run('calls'),1);assert(!ids.results.hidden);assert.equal(ids.members.textContent,'2 / 2');assert(ids.status.className.includes('good'));assert(ids.read.disabled);assert(!ids.confirm.checked);
assert(ids.disks.children[1].children.some(x=>x.textContent==='TEST-DISK-0002'));
run('sample.raid.state="member_offline";sample.disks[1].online=false');await click();assert.equal(ids.members.textContent,'1 / 2');assert(ids.status.className.includes('bad'));
run('sample.raid.state="progress_records_present";sample.raid.progress_records=[{slot:0,operation_raw:1,counter_percent:25}]');await click();assert.equal(ids.progress.children[0].children[1].value,25);
run('scenario="error"');await click();assert(ids.results.hidden);assert(ids.message.textContent.includes('disque monte'));
run('scenario="invalid"');await click();assert(ids.results.hidden);assert(ids.message.textContent.includes('JSON'));
console.log('PASS: manual-only, invocation and privilege, success, offline, progress, error, invalid JSON, no stale results');
})().catch(e=>{console.error(e);process.exitCode=1;});
