const assert = require('node:assert/strict');
const vm = require('node:vm');
const {createApp, flush} = require('./frontend-dom.cjs');
const user = {id: 'owner', handle: 'alpha'};
const scheme = {id:'fixture',version:'2',name:'Fixture',profiles:[{id:'tier-4',instance_size:4}],next_profile_id:'tier-4'};
const person = handle => ({handle,points:20,records:[],recent_recoveries:[],accepted_proposal_count:0});
const people = {people:[person('alpha'),person('beta')],pagination:{limit:50,offset:0,has_more:false},scoring:{status:'active'}};
const submission = {id:'s1',scheme_id:'fixture',scheme_version:'2',profile_id:'tier-4',method_name:'Recorded method',received_at:100,status:'correct'};
const deferred = () => {let resolve;const promise=new Promise(r=>{resolve=r;});return{promise,resolve};};
const defaultData = (url, envelope) => url.pathname==='/api/people' ? envelope(people) : url.pathname.startsWith('/api/people/') ? envelope({person:person(decodeURIComponent(url.pathname.split('/').at(-1)))}) : url.pathname==='/api/me/submissions' ? envelope({submissions:[submission]}) : undefined;
async function boot(hook) { return createApp({schemes:[scheme],user,responder:(url,options,envelope)=>hook?.(url,options,envelope) ?? defaultData(url,envelope)}); }
let passed=0;async function test(name,run){await run();passed++;console.log('PASS '+name);}
(async()=>{
 await test('the grouped icon, wordmark and footer navigate home',async()=>{
  const app=await boot();await app.navigate('#about');const reads=app.requests.length;
  app.$('#brand-animate').click();await flush();assert.equal(app.location.hash,'#home');
  const logos=app.document.querySelectorAll('a.brand, a.brand-wordmark');assert.equal(logos.length,2);
  for(const logo of logos)assert.equal(logo.href,'#home');logos[0].click();await flush();
  assert.equal(app.location.hash,'#home');assert.equal(app.$('#home-workspace').hidden,false);
  assert.ok(app.requests.slice(reads).every(request=>request.options.method==='GET'));
 });
 await test('returning to People paints immediately, coalesces refreshes and preserves unchanged DOM',async()=>{
  const late=deferred();let slow=false;const app=await boot((url)=>url.pathname==='/api/people'&&slow?late.promise:undefined);
  await app.navigate('#people');const table=app.$('#people-content').firstChild;
  await app.navigate('#about');slow=true;await app.navigate('#people');
  assert.equal(app.$('#people-content').firstChild,table);assert.match(table.textContent,/alpha/);
  await app.navigate('#about');await app.navigate('#people');
  assert.equal(app.requests.filter(r=>r.url.pathname==='/api/people').length,2);
  late.resolve(app.envelope(people));await flush();assert.equal(app.$('#people-content').firstChild,table);
 });
 await test('profile revisits render their own cached data before network and keep disclosures open',async()=>{
  const late=deferred();let slow=false;const app=await boot(url=>url.pathname==='/api/people/alpha'&&slow?late.promise:undefined);
  await app.navigate('#person/alpha');const first=app.$('#person-content').firstChild;
  app.$('#personal-records').open=true;await app.navigate('#about');slow=true;await app.navigate('#person/alpha');
  assert.equal(app.$('#person-content').firstChild,first);assert.equal(app.$('#personal-records').open,true);
  late.resolve(app.envelope({person:person('alpha')}));await flush();assert.equal(app.$('#person-content').firstChild,first);
  await app.navigate('#person/beta');assert.equal(app.$('#person-title').textContent,'beta');
 });
 await test('My activity returns immediately but still revalidate before showing changed results',async()=>{
  const late=deferred();let slow=false;const app=await boot(url=>url.pathname==='/api/me/submissions'&&slow?late.promise:undefined);
  await app.navigate('#activity');await app.navigate('#about');slow=true;await app.navigate('#activity');
  const refresh=app.sandbox.showActivity();assert.match(app.$('#history-content').textContent,/Fixture \(Challenge level 4\)/);assert.equal(app.$('#history-content').querySelectorAll('.activity-item').length,1);
  late.resolve(app.envelope({submissions:[]}));await refresh;assert.match(app.$('#history-content').textContent,/No submissions yet/);
 });
 await test('a previously read recovery record survives a same-stage revisit while its GET is pending',async()=>{
  const late=deferred();let slow=false;const app=await boot(url=>url.pathname==='/api/leaderboard'&&slow?late.promise:undefined);
  const route='#challenge/fixture/2?profile=tier-4&view=leaderboard';await app.navigate(route);
  await app.navigate('#about');slow=true;await app.navigate(route);
  assert.equal(app.$('#leaderboard-title').textContent,'Unsolved');assert.doesNotMatch(app.$('#leaderboard-content').textContent,/Loading/);
  late.resolve(app.envelope({entries:[]}));await flush();
 });
 await test('a denied revalidation removes cached profile content rather than leaving a stale reader',async()=>{
  const app=await boot();await app.navigate('#person/alpha');await app.navigate('#about');
  const late=deferred(),fetch=app.sandbox.fetch;
  app.sandbox.fetch=(path,options)=>String(path).startsWith('/api/people/alpha')?late.promise:fetch(path,options);
  await app.navigate('#person/alpha');assert.match(app.$('#person-content').textContent,/Personal records/);
  late.resolve({ok:false,status:403,json:async()=>({detail:'Access denied'})});await flush();
  assert.doesNotMatch(app.$('#person-content').textContent,/Personal records/);assert.match(app.$('#person-content').textContent,/Access denied/);
 });
 await test('same-account session rotation evicts read caches and old pending responses',async()=>{
  const late=deferred();let slow=false;const app=await boot(url=>url.pathname==='/api/people/alpha'&&slow?late.promise:undefined);
  await app.navigate('#person/alpha');await app.navigate('#about');slow=true;await app.navigate('#person/alpha');
  app.sandbox.setSession(app.envelope({user,csrf_token:'rotated'}));await app.navigate('#about');await app.navigate('#person/alpha');
  assert.match(app.$('#person-content').textContent,/Loading profile/);
  app.sandbox.setSession(app.envelope({user:null,csrf_token:'signed-out',access:{mode:'beta',allowed:false,status:'anonymous'}}));
  late.resolve(app.envelope({person:person('alpha')}));await flush();assert.equal(app.$('#person-content').textContent,'');
 });
 await test('successful writes invalidate previously rendered read caches',async()=>{
  const late=deferred();let slow=false;const app=await boot((url,options,envelope)=>url.pathname==='/api/fixture-write'?envelope({ok:true}):url.pathname==='/api/people'&&slow?late.promise:undefined);
  await app.navigate('#people');await app.navigate('#about');await app.sandbox.api('/api/fixture-write',{value:'synthetic'});
  slow=true;await app.navigate('#people');assert.match(app.$('#people-content').textContent,/Loading participants/);
  late.resolve(app.envelope(people));await flush();
 });
 await test('memory retention is bounded and oversized results are not retained',async()=>{
  const app=await boot();for(let i=0;i<40;i++)app.sandbox.rememberRead('synthetic:'+i,{text:'x'.repeat(80000)});
  assert.ok(vm.runInContext('readViews.size',app.sandbox)<=25);
  app.sandbox.rememberRead('too-large',{text:'x'.repeat(500001)});assert.equal(app.sandbox.cachedRead('too-large'),null);
 });
 await test('scheme intent only prefetches exact read-only details, without issuing challenges',async()=>{
  const app=await boot();const before=app.requests.length;app.$('#kem-catalogue').querySelector('.kem-name').dispatchEvent({type:'pointerenter'});await flush();
  // The legacy full response already contains its description, but graph data
  // is prepared separately so entering this scheme does not start a new wait.
  const reads=app.requests.slice(before);assert.equal(reads.length,1);
  assert.equal(reads[0].url.pathname,'/api/protocol/resources');
  assert.equal(reads[0].url.searchParams.get('scheme_id'),'fixture');
  assert.equal(reads[0].url.searchParams.get('version'),'2');
  assert.equal(reads[0].url.searchParams.get('projection'),'charts');
  assert.equal(app.requests.some(r=>r.options.method==='POST'),false);
 });

 await test('People and profile intent reads are consumed once by their next visible route',async()=>{
  const app=await boot();app.$('#nav-people').dispatchEvent({type:'pointerenter'});await flush();
  assert.equal(app.requests.filter(r=>r.url.pathname==='/api/people').length,1);
  await app.navigate('#people');assert.equal(app.requests.filter(r=>r.url.pathname==='/api/people').length,1);
  app.$('#account-handle').dispatchEvent({type:'focus'});await flush();await app.navigate('#person/alpha');
  assert.equal(app.requests.filter(r=>r.url.pathname==='/api/people/alpha').length,1);
 });
 await test('a first profile overlaps label navigation and profile data without duplicate reads',async()=>{
  const nav=deferred(),profile=deferred();
  const app=await createApp({schemes:[scheme],user,hash:'#people',responder:(url,options,envelope)=>url.pathname==='/api/schemes'?nav.promise:url.pathname==='/api/people/alpha'?profile.promise:defaultData(url,envelope)});
  await app.navigate('#person/alpha');assert.equal(app.requests.filter(r=>r.url.pathname==='/api/schemes').length,1);
  assert.equal(app.requests.filter(r=>r.url.pathname==='/api/people/alpha').length,1);
  profile.resolve(app.envelope({person:person('alpha')}));nav.resolve(app.envelope({schemes:[scheme]}));await flush();
  assert.equal(app.requests.filter(r=>r.url.pathname==='/api/people/alpha').length,1);assert.match(app.$('#person-content').textContent,/Personal records/);
 });
 await test('prefetch is suppressed after beta access is lost',async()=>{
  const app=await boot();app.sandbox.setSession(app.envelope({user,csrf_token:'denied',access:{mode:'beta',allowed:false,status:'revoked'}}));
  const before=app.requests.length;app.$('#nav-people').dispatchEvent({type:'pointerenter'});app.$('#account-handle').dispatchEvent({type:'focus'});app.$('#nav-notebook').dispatchEvent({type:'pointerenter'});await flush();
  assert.equal(app.requests.length,before);assert.equal(app.document.querySelector('script[src="/notebook/notebook.js"]'),null);
 });
 await test('a session rotation restarts a pending People read and only the new response clears its busy controls',async()=>{
  const old=deferred(),fresh=deferred();let count=0;
  const app=await createApp({schemes:[scheme],user,hash:'#people',responder:url=>url.pathname==='/api/people'?(++count===1?old.promise:fresh.promise):undefined});
  const rotated=app.envelope({user,csrf_token:'rotated',access:{mode:'beta',allowed:true,status:'active'}});
  app.sandbox.setSession(rotated);assert.equal(count,2);
  old.resolve(app.envelope({...people,people:[person('old-response')]}));await flush();
  assert.equal(app.$('#people-content').getAttribute('aria-busy'),'true');assert.equal(app.$('#refresh-people').disabled,true);
  assert.doesNotMatch(app.$('#people-content').textContent,/old-response/);
  fresh.resolve(app.envelope(people));await flush();
  assert.equal(app.$('#people-content').getAttribute('aria-busy'),'false');assert.equal(app.$('#refresh-people').disabled,false);
  assert.deepEqual(app.$('#people-content').querySelectorAll('a.person-link').map(link=>link.textContent),['alpha','beta']);
  app.sandbox.setSession(rotated);assert.equal(count,2,'Unchanged session polling must not restart the reader');
 });
 await test('account and reviewer-scope changes also replace the People reader, while denial never restarts it',async()=>{
  for(const change of ['account','reviewer']){
   const old=deferred(),fresh=deferred();let count=0;
   const app=await createApp({schemes:[scheme],user,hash:'#people',responder:url=>url.pathname==='/api/people'?(++count===1?old.promise:fresh.promise):undefined});
   const nextUser=change==='account'?{id:'another-owner',handle:'beta'}:user;
   app.sandbox.setSession(app.envelope({user:nextUser,csrf_token:'test-csrf',access:{mode:'beta',allowed:true,status:'active'},
    capabilities:change==='reviewer'?{review_protocol_proposals:true}:undefined}));
   assert.equal(count,2);
   app.sandbox.setSession(app.envelope({user:nextUser,csrf_token:'revoked',access:{mode:'beta',allowed:false,status:'revoked'}}));
   assert.equal(count,2);
   old.resolve(app.envelope(people));fresh.resolve(app.envelope(people));await flush();
   assert.equal(app.$('#people-content').textContent,'');assert.equal(app.$('#access-workspace').hidden,false);
  }
 });
 await test('failed pagination preserves prior rows and retries the same offset without losing keyboard focus',async()=>{
  const later=deferred();let nextReads=0;
  const app=await createApp({schemes:[scheme],user,hash:'#people',responder:(url,options,envelope)=>{
   if(url.pathname!=='/api/people')return;
   if(url.searchParams.get('offset')==='0')return envelope({...people,pagination:{limit:2,offset:0,has_more:true}});
   if(++nextReads===1)throw new Error('Synthetic next-page interruption');
   return later.promise;
  }});
  const table=app.$('#people-content').firstChild;
  await app.sandbox.loadPeople(true);
  assert.equal(app.$('#people-content').firstChild,table);
  assert.deepEqual(table.querySelectorAll('a.person-link').map(link=>link.textContent),['alpha','beta']);
  assert.equal(app.$('#more-people').hidden,false);assert.equal(app.$('#more-people').disabled,false);
  const retry=app.$('#people-content').querySelector('.people-page-error').querySelector('button');retry.focus();retry.click();await flush();
  assert.ok(app.document.activeElement===app.$('#people-workspace'));
  assert.equal(app.$('#people-content').firstChild,table);assert.equal(app.$('#people-content').getAttribute('aria-busy'),'true');
  assert.deepEqual(app.requests.filter(row=>row.url.pathname==='/api/people').map(row=>row.url.searchParams.get('offset')),['0','2','2']);
  later.resolve(app.envelope({people:[person('beta'),person('gamma')],pagination:{limit:2,offset:2,has_more:false}}));await flush();
  assert.deepEqual(app.$('#people-content').querySelectorAll('a.person-link').map(link=>link.textContent),['alpha','beta','gamma']);
  assert.equal(app.$('#people-content').querySelector('.people-page-error'),null);assert.equal(app.$('#more-people').hidden,true);
 });
 await test('a forbidden next page clears existing rows instead of retaining their cached view',async()=>{
  const app=await createApp({schemes:[scheme],user,hash:'#people',responder:(url,options,envelope)=>url.pathname==='/api/people'?
   envelope({...people,pagination:{limit:2,offset:0,has_more:true}}):undefined});
  const fetch=app.sandbox.fetch;
  app.sandbox.fetch=(path,options)=>String(path).startsWith('/api/people?')?
   Promise.resolve({ok:false,status:403,json:async()=>({detail:'Access denied'})}):fetch(path,options);
  await app.sandbox.loadPeople(true);
  assert.equal(app.$('#people-content').querySelectorAll('a.person-link').length,0);
  assert.equal(app.$('#people-content').querySelector('.people-page-error'),null);
 });
 console.log(`${passed} render-first navigation checks passed.`);
})().catch(error=>{console.error(error);process.exitCode=1;});
