const assert = require('node:assert/strict');
const vm = require('node:vm');
const {createApp, flush} = require('./frontend-dom.cjs');
const user = {id:'alice',handle:'alice'};
const scheme = {id:'fixture',version:'1',name:'Fixture',profiles:[{id:'level-1',instance_size:1}]};
const submission = {id:'receipt',scheme_id:'fixture',scheme_version:'1',scheme_name:'Fixture public name',profile_id:'level-1',method_name:'Attack method',received_at:100,status:'incorrect'};
const note = (id,tags=[],extra={}) => ({id,revision:2,created_at:100,publication_status:'private',
  revisions:[{revision:2,created_at:101,content:{title:'Note '+id,claim:'Summary '+id,tags,body:'PRIVATE FULL BODY'},requests:[]}],...extra});
const task = (id,extra={}) => ({id,title:'Bounty '+id,summary:'Task summary '+id,status:'open',owner:user,created_at:100,...extra});
const bountyPage = (bounties,offset=0,has_more=false) => ({bounties,pagination:{offset,limit:25,has_more}});
const deferred = () => {let resolve;const promise=new Promise(r=>{resolve=r;});return {promise,resolve};};
async function boot({hash='#activity',hook,features}={}) {
  const app=await createApp({schemes:[scheme],user,hash,bootstrap:true,responder:async(url,options,envelope)=>{
    const overridden=await hook?.(url,options,envelope);if(overridden!==undefined)return overridden;
    if(url.pathname==='/api/me/submissions')return envelope({submissions:[submission],next_after:null});
    if(url.pathname==='/api/notebook/notes')return envelope({notes:url.searchParams.get('activity')==='scheme_proposals'?[note('scheme',['proposal','scheme-description'])]:[note('attack',['attack-analysis'])],next_after:null});
    if(url.pathname==='/api/bounties')return envelope(bountyPage([task('own'),task('contributed',{owner:{id:'bob'},your_submission:{id:'solution',status:'declined',claim:'solution',note_title:'Exact submitted evidence'}})]));
  }});if(features)app.window.CrucibleFeatures=features;return app;
}
const select=(app,kind)=>app.navigate('#activity?kind='+kind);
const rows=(app,kind)=>app.$(kind==='schemes'?'#history-content':'#activity-'+kind).querySelectorAll('.activity-item');
const reads=(app,path)=>app.requests.filter(row=>row.url.pathname===path&&row.url.searchParams.get('activity')!=='scheme_proposals');
const cache=(app,kind)=>vm.runInContext(`cachedRead(activityPageKey('${kind}',activityFirstPath('${kind}')))`,app.sandbox);
function historyEntry(app,route,marked=true) {
 let entry=null;const replace=app.history.replaceState;
 Object.defineProperty(app.history,'state',{get:()=>entry});
 app.history.replaceState=(data,title,url)=>{entry=data;if(url!==undefined)replace(data,title,url);};
 app.history.replaceState(marked?{crucibleRoute:route}:null,'',route);
}
let passed=0;async function test(name,run){await run();console.log('PASS '+name);passed++;}
(async()=>{
 await test('saved proposals restore only expanded pages and retire late restoration after an account change',async()=>{
  let hold = null;
  const app=await boot({hash:'#propose',hook:(url,options,envelope)=>{
   if(url.pathname==='/api/me/protocol-proposals')return envelope({proposals:[]});
   if(url.searchParams.get('activity')!=='scheme_proposals')return;
   const cursor=url.searchParams.get('after');
   if(cursor && hold)return hold.promise;
   return envelope({notes:[note(cursor||'first')],next_after:cursor==='third'?null:cursor?'third':'second'});
  }});
  const list=app.$('#proposal-list'),more=()=>list.querySelectorAll('button').find(button=>button.textContent==='Load more proposals');
  assert.equal(list.querySelectorAll('.proposal-list-entry').length,1);
  more().click();await flush();assert.equal(list.querySelectorAll('.proposal-list-entry').length,2);
  await app.navigate('#about');await app.navigate('#propose');
  assert.equal(list.querySelectorAll('.proposal-list-entry').length,2);assert.ok(more());
  assert.equal(app.requests.some(row=>row.url.searchParams.get('after')==='third'),false);
  await app.navigate('#about');hold=deferred();await app.navigate('#propose');
  assert.equal(list.querySelectorAll('.proposal-list-entry').length,1);
  await app.navigate('#about');
  app.sandbox.setSession(app.envelope({user:{id:'bob',handle:'bob'},csrf_token:'other-csrf',access:{mode:'beta',allowed:true,status:'active'}}));
  hold.resolve(app.envelope({notes:[note('STALE_OLD_ACCOUNT')],next_after:null}));await flush();hold=null;
  await app.navigate('#propose');
  assert.equal(list.querySelectorAll('.proposal-list-entry').length,1);
  assert.doesNotMatch(list.textContent,/STALE_OLD_ACCOUNT/);
 });
 await test('scheme proposals have their own bounded pages and never replace challenge attempt pages',async()=>{
  const app=await boot({hook:(url,options,envelope)=>url.searchParams.get('activity')==='scheme_proposals'?envelope({
   notes:[note(url.searchParams.has('after')?'later-proposal':'first-proposal')],next_after:url.searchParams.has('after')?null:'proposal-cursor'}):undefined});
  assert.equal(rows(app,'schemes')[0].dataset.activityId,'receipt');
  assert.equal(app.$('#activity-pagination').hidden,true);
  assert.equal(app.$('#activity-proposals-pagination').hidden,false);
  app.$('#activity-proposals-next').click();await flush();
  assert.equal(rows(app,'proposals')[0].dataset.activityId,'later-proposal');
  assert.equal(rows(app,'schemes')[0].dataset.activityId,'receipt');
  assert.equal(app.$('#activity-proposals-next').disabled,true);
  assert.equal(app.$('#activity-page-select').value,'0');
  await select(app,'notes');assert.equal(app.$('#activity-proposals-section').hidden,true);
  assert.doesNotMatch(app.$('#activity-notes').textContent,/proposal/);
  await select(app,'schemes');assert.equal(app.$('#activity-proposals-page-select').value,'1');
  assert.doesNotMatch(JSON.stringify(cache(app,'proposals')),/PRIVATE FULL BODY/);
 });
 await test('activity selects one compact category without fetching the two hidden lists',async()=>{
  const app=await boot();assert.equal(app.$('#activity-pagination').hidden,true);assert.equal(app.$('#activity-proposals-pagination').hidden,true);assert.equal(app.$('#activity-workspace').hidden,false);assert.equal(app.$('#history-button').getAttribute('aria-current'),'page');
  assert.equal(app.document.title,'My activity — Crucible');assert.equal(app.$('#activity-tab-schemes').getAttribute('aria-pressed'),'true');
  assert.equal(app.$('#activity-notes-section').hidden,true);assert.equal(app.$('#activity-bounties-section').hidden,true);
  assert.equal(reads(app,'/api/notebook/notes').length,0);assert.equal(reads(app,'/api/bounties').length,0);
  assert.equal(reads(app,'/api/me/submissions')[0].url.searchParams.get('limit'),'25');
  const row=rows(app,'schemes')[0];assert.match(row.textContent,/Fixture public name.*Incorrect/);
  assert.equal(row.querySelector('.activity-preview'),null);
  assert.equal(row.querySelector('.activity-toggle').getAttribute('aria-haspopup'),'dialog');
  assert.equal(app.$('#activity-proposals-section').hidden,false);
  assert.match(rows(app,'proposals')[0].textContent,/Note scheme.*Proposed scheme/);
  assert.equal(rows(app,'proposals')[0].querySelector('.activity-toggle').href,'#notebook?note=scheme&revision=2');
  assert.equal(app.requests.filter(row=>row.url.searchParams.get('activity')==='scheme_proposals').length,1);
  assert.equal(app.requests.some(row=>row.options.method==='POST'),false);
 });
 await test('notes exclude scheme proposals and preserve status and direct-reader links without caching full bodies',async()=>{
  const app=await boot({hash:'#activity?kind=notes',hook:(url,options,envelope)=>url.pathname==='/api/notebook/notes'?envelope({notes:[
    note('proposal',[],{proposal_revision:{requests:[{kind:'scheme_admission'}]},publication_status:'approved'}),
    note('ordinary',[],{publication_status:'cancelled'})],next_after:null}):undefined});
  const entries=rows(app,'notes');assert.equal(entries.length,1);assert.match(entries[0].textContent,/Publish request cancelled/);
  assert.equal(entries[0].querySelector('.activity-toggle').href,'#notebook?note=ordinary&revision=2');
  assert.equal(reads(app,'/api/notebook/notes')[0].url.searchParams.get('summary'),'true');
  assert.doesNotMatch(JSON.stringify(cache(app,'notes')),/PRIVATE FULL BODY/);
  assert.equal(reads(app,'/api/me/submissions').length,0);
 });
 await test('bounties retain authorship and contribution context with stable full-detail routes',async()=>{
  const app=await boot();await select(app,'bounties');
  assert.equal(app.$('#activity-schemes-section').hidden,true);assert.equal(app.$('#activity-bounties-section').hidden,false);
  assert.match(rows(app,'bounties')[0].textContent,/Proposed by you/);assert.equal(rows(app,'bounties')[0].querySelector('.activity-preview'),null);assert.match(rows(app,'bounties')[1].textContent,/You submitted a solution/);
  assert.equal(rows(app,'bounties')[0].querySelector('a.activity-toggle').href,'#bounties?status=mine&bounty=own');
  assert.equal(rows(app,'bounties')[1].querySelector('a.activity-toggle').href,'#bounties?status=solutions&bounty=contributed&detail=contributions');
  assert.match(rows(app,'bounties')[1].textContent,/Not accepted/);
  assert.equal(rows(app,'bounties')[1].querySelector('.history-item-title').textContent,'Exact submitted evidence');
  assert.match(rows(app,'bounties')[1].textContent,/Bounty: Bounty contributed/);
  assert.equal(app.$('#activity-bounties-section').querySelector('a[href="#bounties?status=solutions"]').textContent,'All your solutions');
 });
 await test('cold rows use an inert quiet placeholder and failures retry only the selected list',async()=>{
  const held=deferred();let hold=true;const app=await boot({hash:'#activity?kind=notes',hook:url=>hold&&url.pathname==='/api/notebook/notes'?held.promise:undefined});
  const placeholder=app.$('#activity-notes').querySelector('.history-preview');assert.ok(placeholder);assert.equal(placeholder.getAttribute('aria-hidden'),'true');
  assert.equal(placeholder.querySelectorAll('button,a').length,0);assert.doesNotMatch(app.$('#activity-notes').textContent,/loading/i);
  held.resolve(app.envelope({notes:null,next_after:null}));await flush();assert.match(app.$('#activity-notes').textContent,/could not be loaded/);
  hold=false;app.$('#activity-notes').querySelector('button').click();await flush();assert.equal(rows(app,'notes').length,1);
  assert.equal(reads(app,'/api/bounties').length,0);assert.equal(reads(app,'/api/me/submissions').length,0);
 });
 await test('paging replaces rows, preserves category positions, and refreshes only the current page on return',async()=>{
  const app=await boot({hash:'#activity?kind=notes',hook:(url,options,envelope)=>url.pathname==='/api/notebook/notes'?envelope({
    notes:[note(url.searchParams.get('after')||'first')],next_after:url.searchParams.get('after')==='third'?null:url.searchParams.get('after')?'third':'second+cursor'}):undefined});
  app.$('#activity-next').click();await flush();assert.equal(rows(app,'notes').length,1);assert.match(rows(app,'notes')[0].textContent,/second\+cursor/);
  app.$('#activity-next').click();await flush();assert.match(rows(app,'notes')[0].textContent,/third/);assert.equal(app.$('#activity-next').disabled,true);
  const before=reads(app,'/api/notebook/notes').length;await select(app,'schemes');await select(app,'notes');
  assert.equal(app.$('#activity-page-select').value,'2');assert.equal(reads(app,'/api/notebook/notes').length,before+1);
  assert.equal(reads(app,'/api/notebook/notes').at(-1).url.searchParams.get('after'),'third');
  app.$('#activity-page-select').value='0';app.$('#activity-page-select').dispatchEvent({type:'change',target:app.$('#activity-page-select')});await flush();
  assert.match(rows(app,'notes')[0].textContent,/Note first/);assert.equal(app.$('#activity-previous').disabled,true);
 });
 await test('scheme history uses cursor pages rather than dropping rows after the old cap',async()=>{
  const app=await boot({hook:(url,options,envelope)=>url.pathname==='/api/me/submissions'?envelope({submissions:[{...submission,id:url.searchParams.get('after')?'second':'first'}],next_after:url.searchParams.has('after')?null:'first'}):undefined});
  app.$('#activity-next').click();await flush();assert.equal(rows(app,'schemes')[0].dataset.activityId,'second');
  assert.equal(reads(app,'/api/me/submissions').at(-1).url.searchParams.get('after'),'first');
  app.$('#activity-previous').click();await flush();assert.equal(rows(app,'schemes')[0].dataset.activityId,'first');
 });
 await test('a rolling old server remains readable without claiming pagination it does not support',async()=>{
  const values=Array.from({length:50},(_,i)=>({...submission,id:'legacy-'+i}));
  const app=await boot({hook:(url,options,envelope)=>url.pathname==='/api/me/submissions'?envelope({submissions:values}):undefined});
  assert.equal(rows(app,'schemes').length,50);assert.equal(app.$('#activity-next').disabled,true);
  assert.throws(()=>vm.runInContext("activityCollectionPage('schemes',{submissions:Array.from({length:26},(_,i)=>({id:String(i)})),next_after:null},activityFirstPath('schemes'))",app.sandbox),/could not be loaded/);
 });
 await test('warming an old-server first fifty preserves its missing pagination marker',async()=>{
  const values=Array.from({length:50},(_,i)=>({...submission,id:'legacy-warm-'+i}));
  const app=await boot({hash:'#about',hook:(url,options,envelope)=>url.pathname==='/api/me/submissions'?envelope({submissions:values}):undefined});
  await vm.runInContext("warmActivityPage('schemes',activityFirstPath('schemes'))",app.sandbox);
  assert.equal(vm.runInContext("Object.hasOwn(warmedReads.get(activityPageKey('schemes',activityFirstPath('schemes'))).data,'next_after')",app.sandbox),false);
  await app.navigate('#activity');
  assert.equal(rows(app,'schemes').length,50);assert.equal(app.$('#activity-next').disabled,true);
  assert.equal(reads(app,'/api/me/submissions').length,1);
  assert.equal(app.$('#history-content').querySelector('.activity-read-error'),null);
  assert.doesNotMatch(app.$('#history-content').textContent,/could not be loaded/);
 });
 await test('cached unchanged rows keep identity and focus during a quiet refresh',async()=>{
  const held=deferred();let slow=false;const app=await boot({hash:'#activity?kind=notes',hook:url=>slow&&url.pathname==='/api/notebook/notes'?held.promise:undefined});
  const row=rows(app,'notes')[0],toggle=row.querySelector('.activity-toggle');assert.match(toggle.href,/#notebook\?note=attack/);await app.navigate('#about');slow=true;await select(app,'notes');toggle.focus();
  assert.equal(rows(app,'notes')[0],row);assert.equal(row.querySelector('.activity-preview'),null);
  held.resolve(app.envelope({notes:[note('attack',['attack-analysis']),note('scheme',['proposal','scheme-description'])],next_after:null}));await flush();
  assert.equal(rows(app,'notes')[0],row);assert.equal(app.document.activeElement,toggle);
 });
 await test('history return paints the cached destination before native scroll restoration and refreshes only once',async()=>{
  const held=deferred();let slow=false;const route='#activity?kind=notes';
  const app=await boot({hash:route,hook:url=>slow&&url.pathname==='/api/notebook/notes'?held.promise:undefined});
  const row=rows(app,'notes')[0];await app.navigate('#about');slow=true;
  // The small DOM harness has no native history state or layout. Reproduce the
  // browser's ordering explicitly: popstate, scroll restoration, hashchange.
  let scroll=0;historyEntry(app,route);
  app.window.scrollTo=({top})=>{scroll=top;};
  const before=reads(app,'/api/notebook/notes').length;
  app.window.dispatchEvent({type:'popstate'});
  assert.equal(app.$('#activity-workspace').hidden,false,'destination is visible before the browser restores its scroll');
  assert.equal(rows(app,'notes')[0],row);
  scroll=1310;app.window.dispatchEvent({type:'hashchange'});await flush();
  assert.equal(scroll,1310);assert.equal(reads(app,'/api/notebook/notes').length,before+1);
  held.resolve(app.envelope({notes:[note('attack',['attack-analysis']),note('scheme',['proposal','scheme-description'])],next_after:null}));await flush();
  assert.equal(rows(app,'notes')[0],row);assert.equal(scroll,1310);
 });
 await test('canonicalizing a visited route keeps native restoration and consumes the following hashchange',async()=>{
  const app=await boot({hash:'#about'});historyEntry(app,'#notebook?view=map');
  let scroll=0;app.window.scrollTo=({top})=>{scroll=top;};
  app.window.dispatchEvent({type:'popstate'});
  assert.equal(app.location.hash,'#challenge?view=map');assert.equal(app.history.state,null);
  const request=vm.runInContext('workspaceLoadRequest',app.sandbox);
  scroll=420;app.window.dispatchEvent({type:'hashchange'});
  assert.equal(scroll,420);assert.equal(vm.runInContext('workspaceLoadRequest',app.sandbox),request);
  assert.equal(app.history.state.crucibleRoute,'#challenge?view=map');await flush();
 });
 await test('an unmarked new entry waits for hashchange and keeps ordinary top-of-page navigation',async()=>{
  const app=await boot({hash:'#about'});historyEntry(app,'#activity?kind=notes',false);
  let scroll=420;app.window.scrollTo=({top})=>{scroll=top;};
  app.window.dispatchEvent({type:'popstate'});assert.equal(app.$('#activity-workspace').hidden,true);assert.equal(scroll,420);
  app.window.dispatchEvent({type:'hashchange'});await flush();
  assert.equal(app.$('#activity-workspace').hidden,false);assert.equal(scroll,0);assert.equal(reads(app,'/api/notebook/notes').length,1);
 });
 await test('a later unmarked entry cannot inherit a prepared same-hash traversal',async()=>{
  const route='#activity?kind=notes',app=await boot({hash:route});historyEntry(app,route);
  app.window.dispatchEvent({type:'popstate'}); // Same fragment: no hashchange follows.
  app.history.replaceState(null,'','#about');app.sandbox.applyRoute();
  app.history.replaceState(null,'',route);let scroll=420;app.window.scrollTo=({top})=>{scroll=top;};
  app.window.dispatchEvent({type:'popstate'});assert.equal(app.$('#activity-workspace').hidden,true);
  app.window.dispatchEvent({type:'hashchange'});await flush();
  assert.equal(app.$('#activity-workspace').hidden,false);assert.equal(scroll,0);
 });
 await test('changed rows restore focus after repaint',async()=>{
  let changed=false;const app=await boot({hash:'#activity?kind=notes',hook:(url,options,envelope)=>url.pathname==='/api/notebook/notes'?envelope({notes:[note('same',[],{publication_status:changed?'submitted':'private'})],next_after:null}):undefined});
  const row=rows(app,'notes')[0];row.querySelector('.activity-toggle').focus();changed=true;
  await app.sandbox.showActivity();const updated=rows(app,'notes')[0];assert.notEqual(updated,row);assert.equal(updated.querySelector('.activity-preview'),null);
  assert.equal(app.document.activeElement,updated.querySelector('.activity-toggle'));assert.match(updated.textContent,/Publish request pending/);
 });
 await test('expired page data revalidates only the selected cursor, without restoring all earlier pages',async()=>{
  const app=await boot({hash:'#activity?kind=notes',hook:(url,options,envelope)=>url.pathname==='/api/notebook/notes'?envelope({notes:[note(url.searchParams.has('after')?'next':'first')],next_after:url.searchParams.has('after')?null:'cursor'}):undefined});
  app.$('#activity-next').click();await flush();await app.navigate('#about');
  vm.runInContext("for(const [key,value] of readViews) if(key.startsWith('activity:'))value.at=Date.now()-300001",app.sandbox);
  const before=reads(app,'/api/notebook/notes').length;await select(app,'notes');assert.equal(reads(app,'/api/notebook/notes').length,before+1);
  assert.equal(app.$('#activity-page-select').value,'1');assert.match(rows(app,'notes')[0].textContent,/Note next/);
 });
 await test('new first-page snapshots discard old continuation and repeated cursors cannot loop',async()=>{
  let fresh=false;const app=await boot({hash:'#activity?kind=notes',hook:(url,options,envelope)=>url.pathname==='/api/notebook/notes'?envelope({
    notes:[note('record')],next_after:fresh?'changed':url.searchParams.get('after')||'original'}):undefined});
  app.$('#activity-next').click();await flush();assert.equal(app.$('#activity-next').disabled,true);
  fresh=true;app.$('#activity-previous').click();await flush();
  assert.equal(vm.runInContext("activityPageState('notes').paths[1]",app.sandbox),'/api/notebook/notes?scope=mine&summary=true&limit=25&activity=notes&after=changed');
 });
 await test('account change, access loss and departure prevent late private results from repainting or filling caches',async()=>{
  for(const mode of ['depart','denied','account']){
   const held=deferred();const app=await boot({hash:'#activity?kind=notes',hook:url=>url.pathname==='/api/notebook/notes'?held.promise:undefined});
   if(mode==='depart')await app.navigate('#about');
   else app.sandbox.setSession(app.envelope({user:mode==='account'?{id:'bob',handle:'bob'}:null,csrf_token:'new',access:{mode:'beta',allowed:mode==='account',status:mode==='account'?'active':'anonymous'}}));
   if(mode==='account')await app.navigate('#about');
   held.resolve(app.envelope({notes:[note('PRIVATE-LATE')],next_after:null}));await flush();
   assert.doesNotMatch(app.$('#activity-notes').textContent,/PRIVATE-LATE/);assert.equal(app.$('#activity-workspace').hidden,true);assert.equal(cache(app,'notes'),null);
   if(mode==='denied')for(const id of ['history-content','activity-bounties','activity-notes'])assert.equal(app.$('#'+id).textContent,'');
  }
 });
 await test('known mutations invalidate the relevant activity pages while unknown writes and session rotation clear all',async()=>{
  const app=await boot({hook:(url,options,envelope)=>options.method==='POST'?envelope({saved:true}):undefined});
  await select(app,'bounties');await select(app,'notes');assert.ok(cache(app,'schemes'));assert.ok(cache(app,'bounties'));
  await app.sandbox.api('/api/challenges/fixture/submit',{});assert.equal(cache(app,'schemes'),null);assert.ok(cache(app,'notes'));assert.ok(cache(app,'bounties'));
  await app.sandbox.api('/api/notebook/notes',{});assert.equal(cache(app,'notes'),null);assert.equal(cache(app,'bounties'),null);assert.equal(cache(app,'proposals'),null);
  await select(app,'schemes');await app.sandbox.api('/api/future-operation',{});assert.equal(cache(app,'schemes'),null);
  await select(app,'schemes');app.sandbox.setSession(app.envelope({user,csrf_token:'rotated'}));assert.equal(cache(app,'schemes'),null);
 });
 await test('idle warmup requests only selected first and next summaries, never chains through history',async()=>{
  const app=await boot({hash:'#activity?kind=notes',hook:(url,options,envelope)=>url.pathname==='/api/notebook/notes'?envelope({notes:[note(url.searchParams.get('after')||'first')],next_after:url.searchParams.has('after')?'third':'second'}):undefined});
  await vm.runInContext("Promise.all(browseWarmJobs().filter(job=>job.key.startsWith('activity:')).map(job=>job.run()))",app.sandbox);
  assert.equal(reads(app,'/api/notebook/notes').length,2);assert.equal(reads(app,'/api/me/submissions').length,0);assert.equal(reads(app,'/api/bounties').length,0);
  const serialized=vm.runInContext('JSON.stringify([...readViews])+JSON.stringify([...warmedReads])',app.sandbox);assert.doesNotMatch(serialized,/PRIVATE FULL BODY/);
  assert.ok(vm.runInContext("cachedRead(activityPageKey('notes',activityPageState('notes').paths[1]))",app.sandbox));
 });
 await test('returned note and bounty proposals keep their actual review status',async()=>{
  const app=await boot({hash:'#activity?kind=notes',hook:(url,options,envelope)=>url.pathname==='/api/notebook/notes'?
    envelope({notes:[note('returned',[],{publication_status:'changes_requested'})],next_after:null}):url.pathname==='/api/bounties'?
    envelope(bountyPage([task('review',{status:'under_review'}),task('declined',{status:'declined'})])):undefined});
  assert.match(rows(app,'notes')[0].textContent,/Changes requested/);await select(app,'bounties');
  assert.match(rows(app,'bounties')[0].textContent,/Under assessment/);assert.match(rows(app,'bounties')[1].textContent,/Not accepted/);
 });
 await test('expired rows move focus to a connected category control while their replacement is pending',async()=>{
  const held=deferred();let slow=false;const app=await boot({hash:'#activity?kind=notes',hook:url=>slow&&url.pathname==='/api/notebook/notes'?held.promise:undefined});
  rows(app,'notes')[0].querySelector('.activity-toggle').focus();
  vm.runInContext("for(const [key,value] of readViews) if(key.startsWith('activity:'))value.at=Date.now()-300001",app.sandbox);
  slow=true;const pending=app.sandbox.showActivity();assert.equal(app.document.activeElement,app.$('#activity-tab-notes'));
  held.resolve(app.envelope({notes:[],next_after:null}));await pending;
 });
 await test('disabled bounty capability falls back to schemes and makes no bounty reads',async()=>{
  const app=await boot({hash:'#about',features:{bounties:false}});await select(app,'bounties');
  assert.equal(app.$('#activity-tab-bounties').hidden,true);assert.equal(app.$('#activity-bounties-section').hidden,true);assert.equal(reads(app,'/api/bounties').length,0);
 });
 console.log(`${passed} activity checks passed.`);
})().catch(error=>{console.error(error);process.exitCode=1;});
