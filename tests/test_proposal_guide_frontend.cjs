const assert=require('node:assert/strict');
const {createApp,flush}=require('./frontend-dom.cjs');
const user={id:'guide-reader',handle:'reader'};
const guide={id:'curated:proposal-advice',revision:1,content_sha256:'a'.repeat(64),content:{title:'Proposal advice',body:'## What you are proposing\nUse a saved note. <script>inert()</script>'}};
const deferred=()=>{let resolve;const promise=new Promise(r=>{resolve=r;});return {promise,resolve};};
async function boot(responder){return createApp({schemes:[],user,hash:'#propose',responder:(url,options,envelope)=>url.pathname==='/api/protocol/proposal-guide'?responder?.(url,options,envelope)||envelope({note:guide}):undefined});}
(async()=>{
 const app=await boot();assert.equal(app.requests.some(r=>r.url.pathname==='/api/protocol/proposal-guide'),false);
 app.$('#proposal-read-guide').click();await flush();
 assert.equal(app.$('#proposal-guide-dialog').open,true);assert.equal(app.location.hash,'#propose');
 assert.equal(app.$('#proposal-guide-title').textContent,'Proposal advice');
 assert.equal(app.$('#proposal-guide-content').querySelector('script'),null);
 assert.equal(app.requests.filter(r=>r.options.method==='POST').length,0);
 app.$('#proposal-guide-done').click();assert.equal(app.$('#proposal-guide-dialog').open,false);assert.equal(app.$('#proposal-guide-content').textContent,'');
 for(const retire of ['close','route','account']){
  const pending=deferred(),app=await boot(()=>pending.promise);
  app.$('#proposal-read-guide').click();await flush();
  if(retire==='close')app.$('#proposal-guide-done').click();
  if(retire==='route')await app.navigate('#about');
  if(retire==='account')app.sandbox.setSession(app.envelope({user:{id:'other-reader',handle:'other'},csrf_token:'other'}));
  pending.resolve(app.envelope({note:guide}));await flush();
  assert.equal(app.$('#proposal-guide-dialog').open,false);assert.equal(app.$('#proposal-guide-content').textContent,'');
 }
 let reads=0;
 const retry=await boot((url,options,envelope)=>envelope({note:++reads===1?{...guide,content_sha256:'invalid'}:guide}));
 retry.$('#proposal-read-guide').click();await flush();assert.match(retry.$('#proposal-guide-content').textContent,/could not be verified/);
 retry.$('#proposal-guide-content').querySelector('button').click();await flush();assert.equal(retry.$('#proposal-guide-title').textContent,'Proposal advice');
 console.log('PASS proposal guide is explicit, inert, retryable and retired on dismissal, navigation or account changes');
})().catch(error=>{console.error(error);process.exitCode=1;});
