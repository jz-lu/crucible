const assert = require('node:assert/strict');
const vm = require('node:vm');
const {createApp,flush}=require('./frontend-dom.cjs');
const user={id:'member',handle:'alice'};
const schemes=[{id:'frodokem',version:'1',name:'Fixture scheme',participant_count:2,largest_recovered_profile_id:'p2',recovered_profile_ids:['p1','p2'],profiles:[{id:'p1',instance_size:1},{id:'p2',instance_size:2},{id:'p3',instance_size:3}]}];
const bounties=[{id:'task',title:'Investigate a test construction',status:'open',reward_points:300}];
const access=status=>({mode:'beta',status,allowed:status==='active'});
const deferred=()=>{let resolve;const promise=new Promise(r=>{resolve=r;});return{promise,resolve};};
async function boot({actor=null,status=actor?'active':'anonymous',hash='',hook}={}){
 return createApp({schemes,user:actor,hash,bootstrap:true,responder:async(url,options,envelope)=>{
  const data=await hook?.(url,options,envelope);if(data!==undefined)return data;
  if(url.pathname==='/api/session')return envelope({user:actor,csrf_token:'csrf',access:access(status)});
  if(url.pathname==='/api/bounties')return envelope({bounties});
  if(url.pathname==='/api/me/submissions')return envelope({submissions:[]});
 }});
}
let passed=0;async function test(name,run){await run();console.log('PASS '+name);passed++;}
(async()=>{
 for(const route of ['#person','#person/alice'])await test('password sign-in from '+route+' opens Home and My account remains available',async()=>{
  const app=await boot({hash:route,hook:(url,options,envelope)=>url.pathname==='/api/auth/login'?
   envelope({user,csrf_token:'signed-in',access:access('active')}):undefined});
  app.$('#access-sign-in').click();app.$('#auth-handle').value='alice';app.$('#auth-password').value='Synthetic local password';
  app.$('#auth-form').dispatchEvent({type:'submit'});await flush();
  assert.equal(app.location.hash,'#home');assert.equal(app.$('#home-workspace').hidden,false);
  assert.equal(app.$('#account-button').hidden,false);
  assert.deepEqual(app.$('#account-menu-panel').children.filter(item=>!item.hidden).map(item=>item.textContent),['My activity','My account','Feedback','Sign out']);
  assert.equal(app.$('#review-center-button').hidden,true);
  app.$('#account-button').click();await flush();assert.equal(app.location.hash,'#person/alice');
 });
 await test('anonymous background session interruptions stay quiet and recovered checks clear only their own error',async()=>{
  let failure=null;
  const app=await boot({hook:(url,options,envelope)=>{
   if(url.pathname!=='/api/session'||!failure)return;
   if(failure==='network')throw new TypeError('Synthetic browser interruption');
  }});
  const fetch=app.sandbox.fetch;
  app.sandbox.fetch=(url,options)=>failure==='server'&&url==='/api/session'?
   Promise.resolve({ok:false,status:503,json:async()=>({detail:'Synthetic session outage'})}):fetch(url,options);
  failure='network';await app.sandbox.synchronizeSession();
  assert.equal(app.$('#global-message').hidden,true);assert.equal(app.$('#access-workspace').hidden,false);
  failure='server';await app.sandbox.synchronizeSession();
  assert.equal(app.$('#global-message').hidden,false);
  failure=null;await app.sandbox.synchronizeSession();assert.equal(app.$('#global-message').hidden,true);
  app.sandbox.globalError('Keep this independent message');await app.sandbox.synchronizeSession();
  assert.equal(app.$('#global-message-text').textContent,'Keep this independent message');
 });
 await test('members still see failed session checks and successful revalidation clears the warning',async()=>{
  let fail=false;
  const app=await boot({actor:user,hook:url=>{if(fail&&url.pathname==='/api/session')throw new TypeError('Synthetic interruption');}});
  fail=true;await app.sandbox.synchronizeSession();assert.equal(app.$('#global-message').hidden,false);
  fail=false;await app.sandbox.synchronizeSession();assert.equal(app.$('#global-message').hidden,true);
 });
 await test('the menu shows the confirmed account balance on every member page and clears it on sign-out',async()=>{
  const app=await boot({actor:user,hook:(url,options,envelope)=>url.pathname==='/api/me/points'?envelope({account_points:{user_id:user.id,points:1240,score_status:'active'}}):undefined});
  assert.equal(app.$('#account-points-value').textContent,'1.2K');assert.match(app.$('#account-handle').getAttribute('aria-label'),/1,240/);
  assert.equal(app.$('#account-points').parentElement,app.$('#account-handle'));
  assert.match(app.$('#account-handle').getAttribute('aria-label'),/Researcher profile: alice/);
  app.$('#account-handle').click();await flush();
  assert.equal(app.$('#points-help-dialog').open,false);assert.equal(app.location.hash,'#person/alice');
  await app.navigate('#about');assert.equal(app.$('#account-points').hidden,false);assert.equal(app.$('#account-points-value').textContent,'1.2K');
  assert.equal(app.requests.filter(r=>r.url.pathname==='/api/me/points').length,1);
  app.sandbox.setSession(app.envelope({user:null,csrf_token:'bye',access:access('anonymous')}));
  assert.equal(app.$('#account-points').hidden,true);assert.equal(app.$('#account-points-value').textContent,'—');
 });
 await test('late balances cannot replace a new account balance',async()=>{
  const pending=deferred();let reads=0;const next={id:'second-account',handle:'bob'};
  const app=await boot({actor:user,hook:(url,options,envelope)=>url.pathname==='/api/me/points'?(++reads===1?pending.promise:envelope({account_points:{user_id:next.id,points:23,score_status:'active'}})):undefined});
  assert.equal(app.$('#account-points-value').textContent,'—');
  app.sandbox.setSession(app.envelope({user:next,csrf_token:'new-session',access:access('active')}));await flush();
  assert.equal(app.$('#account-points-value').textContent,'23');
  pending.resolve(app.envelope({account_points:{user_id:user.id,points:999,score_status:'active'}}));await flush();
  assert.equal(app.$('#account-points-value').textContent,'23');assert.equal(app.$('#account-handle').href,'#person/bob');
 });
 await test('a failed first balance read shows unavailable rather than invented zero points',async()=>{
  const app=await boot({actor:user,hook:url=>{if(url.pathname==='/api/me/points')throw Error('Temporary test failure');}});
  assert.equal(app.$('#account-points').hidden,false);assert.equal(app.$('#account-points-value').textContent,'—');
  assert.match(app.$('#account-handle').getAttribute('aria-label'),/unavailable/);assert.equal(app.$('#account-handle').getAttribute('aria-busy'),'false');
 });
 await test('the root stays gated before and after anonymous access resolves without reading site content',async()=>{
  const pending=deferred();const app=await boot({hook:url=>url.pathname==='/api/session'?pending.promise:undefined});
  assert.equal(app.$('#home-workspace').hidden,true);assert.equal(app.$('#access-workspace').hidden,false);
  assert.equal(app.$('#home-title').textContent,'Build new cryptography.');
  assert.deepEqual(app.requests.map(r=>r.url.pathname),['/api/session']);
  pending.resolve(app.envelope({user:null,csrf_token:'csrf',access:access('anonymous')}));await flush();
  assert.equal(app.$('#home-workspace').hidden,true);assert.equal(app.$('#access-workspace').hidden,false);
  assert.equal(app.$('#access-title').textContent,'Private beta');assert.equal(app.$('#access-branding').hidden,false);assert.match(app.$('#access-branding').textContent,/Build new cryptography./);
  assert.equal(app.$('#access-description').textContent,'An invitation is required to join.');
  assert.equal(app.$('#access-create-account').hidden,false);assert.equal(app.$('#access-sign-in').hidden,false);
  assert.deepEqual(app.requests.map(r=>r.url.pathname),['/api/session']);
 });
 await test('signed-out visitors see only account entry on every home alias and other site routes',async()=>{
  const app=await boot();
  for(const hash of ['#home','#','#challenge','#about','#notebook','#bounties','#people','#scheme/frodokem/1','#home']){
   await app.navigate(hash);assert.equal(app.$('#access-workspace').hidden,false);assert.equal(app.$('#home-workspace').hidden,true);
   assert.equal(app.$('.primary-nav').hidden,true);
  }
  assert.deepEqual(app.requests.map(r=>r.url.pathname),['/api/session']);
  app.$('#access-sign-in').focus();app.$('#access-sign-in').click();assert.equal(app.$('#auth-dialog').open,true);
  assert.equal(app.$('#auth-title').textContent,'Welcome back');
  app.$('#auth-dialog').querySelector('[data-close]').click();await flush();assert.equal(app.document.activeElement,app.$('#access-sign-in'));
 });
 await test('create account distinguishes malformed and wrong-site invitations before resuming a local invitation',async()=>{
  const app=await boot();app.$('#access-create-account').click();
  assert.equal(app.$('#auth-title').textContent,'Create an account');assert.match(app.$('#auth-description').textContent,/invitation-only/);
  assert.equal(app.$('#auth-invitation-form').hidden,false);assert.equal(app.$('#auth-sign-in-methods').hidden,true);
  app.$('#auth-invitation-link').value='https://elsewhere.invalid/#join?token=cri_vvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvv';
  app.$('#auth-invitation-form').dispatchEvent({type:'submit'});await flush();
  assert.equal(app.location.hash,'');assert.match(app.$('#auth-invitation-error').textContent,/different site/);
  app.$('#auth-invitation-link').value='https://crucible.fail/#join?token=cri_'+'e'.repeat(43);
  app.$('#auth-invitation-form').dispatchEvent({type:'submit'});await flush();
  assert.match(app.$('#auth-invitation-error').textContent,/for crucible.fail/);
  assert.match(app.$('#auth-invitation-error').textContent,/local preview/);
  assert.doesNotMatch(app.$('#auth-invitation-error').textContent,/expired|full Crucible invitation/);
  for(const bad of ['not an invitation','https://name:secret@127.0.0.1:8000/#join?token=abc','javascript:alert(1)#join?token=abc']){
   app.$('#auth-invitation-link').value=bad;app.$('#auth-invitation-form').dispatchEvent({type:'submit'});await flush();
   assert.match(app.$('#auth-invitation-error').textContent,/full Crucible invitation/);
  }
  app.$('#auth-invitation-link').value='http://127.0.0.1:8000/#join?token=cri_vvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvv';
  app.$('#auth-invitation-form').dispatchEvent({type:'submit'});await flush();
  assert.equal(app.location.hash,'#join?token=cri_vvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvv');assert.equal(app.$('#auth-dialog').open,true);
  assert.equal(app.$('#auth-title').textContent,'Create an account');assert.equal(app.$('#auth-invitation-link').value,'');
  assert.deepEqual(app.requests.map(r=>r.url.pathname),['/api/session','/api/access/invitations/inspect']);
 });
 await test('landing layout links select a bounded presentation and admission restores the app header',async()=>{
  const app=await boot({hash:'#home?layout=left'});
  assert.equal(app.$('html').getAttribute('data-beta-landing'),'left');
  await app.navigate('#home?layout=unrecognized');
  assert.equal(app.$('html').getAttribute('data-beta-landing'),'centered');
  app.sandbox.setSession(app.envelope({user,csrf_token:'signed-in',access:access('active')}));
  await app.sandbox.loadAuthorizedWorkspace();await flush();
  assert.equal(app.$('html').getAttribute('data-beta-landing'),null);
  assert.equal(app.$('#home-workspace').hidden,false);
 });
 await test('members get two opportunity panels and a single primary starting action',async()=>{
  const app=await boot({actor:user});
  assert.equal(app.$('#home-entry').hidden,false);assert.equal(app.$('#home-walkthrough').hidden,true);
  assert.equal(app.document.querySelector('#home-challenge-guide'),null);
  assert.equal(app.$('#home-highlights').querySelectorAll('section').length,2);
  assert.equal(app.document.querySelector('#home-tour'),null);
  assert.ok(app.requests.some(r=>r.url.pathname==='/api/schemes'));assert.ok(app.requests.some(r=>r.url.pathname==='/api/bounties'&&r.url.searchParams.get('sort')==='points-high'));
  assert.equal(app.requests.some(r=>r.options.method==='POST'||r.url.pathname.includes('/challenges')),false);
  assert.equal(app.$('#home-get-started').getAttribute('aria-describedby'),'home-intro-label');
 });
 await test('the challenge guide starts in the real catalogue and opens its first level without issuing an instance',async()=>{
  const app=await boot({actor:user,hash:'#home?guide=challenge'});await flush();
  assert.equal(app.requests.some(r=>r.options.method==='POST'),false);
  assert.equal(app.location.hash,'#challenge');assert.equal(app.$('#catalogue-workspace').hidden,false);
  assert.equal(app.$('#live-guide-title').textContent,'Choose a scheme.');
  app.$('.kem-name').click();await flush();
  assert.equal(app.location.hash,'#scheme/frodokem/1?profile=p1');
  assert.equal(app.$('#live-guide-title').textContent,'Open the challenge.');
  app.$('#participation-guide').querySelector('.button-primary').click();await flush();
  assert.equal(app.location.hash,'#challenge/frodokem/1?profile=p1&view=challenge');
  assert.match(app.$('#live-guide-title').textContent,/Get your challenge/);
  assert.equal(app.requests.some(r=>r.options.method==='POST'),false);
  app.sandbox.endLiveGuide();assert.equal(app.$('#participation-guide').hidden,true);
 });
 await test('weekly challenges open directly without a guide, choice dialog or issuance',async()=>{
  const app=await boot({actor:user});app.$('.home-weekly-card').click();await flush();
  assert.equal(app.$('#challenge-start-dialog').open,false);
  assert.match(app.location.hash,/#challenge\/frodokem\/1\?profile=p3/);assert.equal(app.$('#participation-guide').hidden,true);
  assert.equal(app.requests.some(r=>r.options.method==='POST'),false);
  await app.navigate('#home');app.sandbox.startLiveGuide('challenge',{schemeId:'frodokem',schemeVersion:'1',profileId:'p1'});
  app.$('.home-weekly-card').click();await flush();
  assert.equal(vm.runInContext('liveGuide',app.sandbox),null);assert.equal(app.$('#challenge-start-dialog').open,false);
 });
 await test('weekly stage exploration changes the destination, not recorded progress or challenge state',async()=>{
  const app=await boot({actor:user});await flush();
  const card=app.$('.home-weekly-card'),track=card.querySelector('.home-stage-track');
  const original=card.href,progress=track.getAttribute('aria-valuenow');
  card.dispatchEvent({type:'keydown',key:'Home'});
  assert.match(card.href,/profile=p1/);assert.equal(card.querySelector('.weekly-stage-preview').textContent,'Level 1');
  card.dispatchEvent({type:'keydown',key:'ArrowRight'});assert.match(card.href,/profile=p2/);
  card.dispatchEvent({type:'keydown',key:'End'});assert.match(card.href,/profile=p3/);
  assert.equal(track.getAttribute('aria-valuenow'),progress);
  card.dispatchEvent({type:'blur'});assert.equal(card.href,original);assert.equal(card.querySelector('.weekly-stage-preview').hidden,true);
  card.dispatchEvent({type:'keydown',key:'Home'});card.click();await flush();
  assert.match(app.location.hash,/#challenge\/frodokem\/1\?profile=p1/);
  assert.equal(app.requests.some(r=>r.options.method==='POST'),false);
 });
 await test('background challenge reads keep the current prompt and action nodes stable',async()=>{
  const app=await boot({actor:user,hash:'#challenge/frodokem/1?profile=p1&view=challenge'});
  vm.runInContext("state.challenge={id:'owned',profile_id:'p1',shared_secret_bytes:32,status:'open',ends_at:999999999999};state.challengeLoading=false;",app.sandbox);
  app.sandbox.startLiveGuide('challenge',{schemeId:'frodokem',schemeVersion:'1',profileId:'p1',approach:'agent',toolsReady:true,challengeStep:'work'});
  vm.runInContext('liveGuidePollAt=Number.MAX_SAFE_INTEGER;',app.sandbox);
  const title=app.$('#live-guide-title'),action=app.$('#participation-guide').querySelector('.guide-next');
  assert.equal(title.textContent,'Waiting for your result.');
  vm.runInContext('state.challengeLoading=true;',app.sandbox);app.sandbox.renderLiveGuide();
  assert.equal(app.$('#live-guide-title'),title);assert.equal(app.$('#participation-guide').querySelector('.guide-next'),action);assert.equal(action.disabled,true);
  vm.runInContext('state.challengeLoading=false;',app.sandbox);app.sandbox.renderLiveGuide();
  assert.equal(app.$('#live-guide-title'),title);assert.equal(app.$('#participation-guide').querySelector('.guide-next'),action);assert.equal(action.disabled,false);
 });
 await test('sign-out invalidates an open challenge choice',async()=>{
  const app=await boot({actor:user});app.$('.home-weekly-card').click();await flush();
  app.sandbox.setSession(app.envelope({user:null,csrf_token:'bye',access:access('anonymous')}));
  assert.equal(app.$('#challenge-start-dialog').open,false);app.$('#challenge-start-guided').click();await flush();
  assert.equal(app.$('#participation-guide').hidden,true);assert.equal(app.requests.some(r=>r.options.method==='POST'),false);
 });
 await test('tagline previews toggle panel highlights without navigation or writes',async()=>{
  const app=await boot({actor:user});
  for(const feature of ['bounties']){
   const control=app.$('[data-home-feature="'+feature+'"]');assert.equal(control.tagName,'BUTTON');
   control.click();await flush();assert.equal(app.location.hash,'');assert.equal(control.getAttribute('aria-pressed'),'true');
   control.click();assert.equal(control.getAttribute('aria-pressed'),'false');
  }
  app.sandbox.startLiveGuide('note');app.$('[data-home-feature="bounties"]').click();await flush();
  assert.equal(app.$('[data-home-feature="bounties"]').getAttribute('aria-pressed'),'true');
  assert.equal(app.$('#participation-guide').hidden,true);
  assert.equal(vm.runInContext('liveGuide.kind',app.sandbox),'note');
  assert.equal(app.requests.some(r=>r.options.method==='POST'),false);
 });
 await test('weekly points describe the live challenge reward even when the viewer is a reviewer',async()=>{
  const scoring={policy_id:'fixture-policy',record_advance_points:137,enrolled_releases:[{id:'frodokem',version:'1'}]};
  const app=await boot({actor:user,hook:(url,options,envelope)=>url.pathname==='/api/schemes'?envelope({schemes:[{...schemes[0],recovered_profile_ids:['p1'],largest_recovered_profile_id:'p1'}],recovery_scoring:scoring}):url.pathname==='/api/people/alice'?envelope({person:{handle:'alice',score_status:'reviewer',records:[]}}):undefined});
  assert.equal(app.$('.home-weekly-points').querySelector('strong').textContent,'137');
  assert.equal(app.$('.home-stage-track').getAttribute('aria-valuenow'),'0');assert.equal(app.$('.home-stage-track').getAttribute('aria-valuemax'),'3');
  assert.match(app.$('.home-stage-labels').textContent,/Your best: no solves yet/);assert.match(app.$('.home-stage-labels').textContent,/Record: Level 1/);assert.match(app.$('.home-weekly-card').href,/profile=p2/);
  app.$('.home-weekly-card').click();await flush();assert.equal(app.$('#challenge-start-dialog').open,false);
  app.$('#challenge-start-guided').click();await flush();assert.match(app.location.hash,/#challenge\/frodokem\/1\?profile=p2/);
  assert.equal(app.requests.some(r=>r.options.method==='POST'),false);
 });
 await test('weekly rewards survive compact progress reads and match Home after returning from Schemes',async()=>{
  const scoring={policy_id:'unit-policy',record_advance_points:137,enrolled_releases:[{id:'frodokem',version:'1'}]};
  let progress=false;
  const app=await boot({actor:user,hook:(url,options,envelope)=>url.pathname==='/api/schemes'?envelope(progress?
   {projection:'progress',catalogue_revision:'same-release',recovery_scoring:scoring,releases:[{id:'frodokem',version:'1',participant_count:3,recovered_profile_ids:['p1'],largest_recovered_profile_id:'p1',next_profile_id:'p2',first_recovery:null}]}:
   {schemes,catalogue_revision:'same-release',recovery_scoring:scoring}):undefined});
  assert.equal(app.$('.home-weekly-points').querySelector('strong').textContent,'137');
  progress=true;await app.sandbox.refreshProfiles({background:true});await flush();
  assert.equal(app.$('.home-weekly-points').querySelector('strong').textContent,'137');
  assert.match(app.$('.home-weekly-card').href,/profile=p2/);
  await app.navigate('#challenge');
  assert.equal(app.$('#catalogue-weekly').hidden,false);assert.equal(app.$('.catalogue-weekly-points').querySelector('strong').textContent,'137');
  assert.equal(app.$('.catalogue-weekly-card').href,app.$('.home-weekly-card').href);
  await app.navigate('#home');assert.equal(app.$('.home-weekly-points').querySelector('strong').textContent,'137');
  vm.runInContext("installNavigation({schemes:state.schemes,catalogue_revision:'same-release'})",app.sandbox);
  app.sandbox.renderHomeHighlights();assert.equal(app.$('.home-weekly-points').querySelector('strong').textContent,'137');
  vm.runInContext("installNavigation({schemes:state.schemes,catalogue_revision:'new-release'})",app.sandbox);
  app.sandbox.renderHomeHighlights();assert.equal(app.document.querySelector('.home-weekly-points'),null);
 });
 await test('weekly personal progress uses the owned record without a completed-reward badge',async()=>{
  const scoring={policy_id:'unit-policy',record_advance_points:137,enrolled_releases:[{id:'frodokem',version:'1'}]};
  const completed={...schemes[0],recovered_profile_ids:['p1','p2','p3'],largest_recovered_profile_id:'p3'};
  const app=await boot({actor:user,hook:(url,options,envelope)=>url.pathname==='/api/schemes'?envelope({schemes:[completed],recovery_scoring:scoring}):url.pathname==='/api/people/alice'?envelope({person:{handle:'alice',score_status:'active',records:[{scheme_id:'frodokem',scheme_version:'1',profile_id:'p2'}],first_records:[{scheme_id:'frodokem'}]}}):undefined});
  await flush();assert.equal(app.$('.home-stage-track').getAttribute('aria-valuenow'),'2');assert.match(app.$('.weekly-personal-progress').textContent,/Your best: Level 2/);assert.equal(app.$('.home-stage-fill').style.width,(200/3)+'%');assert.equal(app.document.querySelector('.home-weekly-points'),null);assert.equal(app.$('.home-weekly-card').querySelector('.weekly-reward').children.length,0);
  await app.navigate('#challenge');assert.equal(app.$('.catalogue-weekly-card').querySelector('.weekly-reward').children.length,0);
 });
 await test('a failed weekly personal read stays unavailable without inventing completion',async()=>{
  const app=await boot({actor:user,hook:url=>{if(url.pathname==='/api/people/alice')throw Error('Synthetic unavailable own profile');}});await flush();assert.equal(app.$('.weekly-personal-progress').textContent,'Your progress: unavailable');assert.equal(app.$('.home-stage-track').getAttribute('aria-valuenow'),null);
 });
 await test('a late personal record cannot replace a new account’s weekly progress',async()=>{
  const pending=deferred(),bob={id:'another-member',handle:'bob'};
  const app=await boot({actor:user,hook:(url,options,envelope)=>url.pathname==='/api/people/alice'?pending.promise:url.pathname==='/api/people/bob'?envelope({person:{handle:'bob',score_status:'active',records:[],first_records:[]}}):undefined});
  assert.equal(app.$('.home-stage-track').getAttribute('aria-valuenow'),null);app.sandbox.setSession(app.envelope({user:bob,csrf_token:'bob-session',access:access('active')}));await flush();
  pending.resolve(app.envelope({person:{handle:'alice',score_status:'active',records:[{scheme_id:'frodokem',scheme_version:'1',profile_id:'p3'}],first_records:[]}}));await flush();assert.equal(app.$('.weekly-personal-progress').textContent,'Your best: no solves yet');assert.equal(app.$('.home-stage-track').getAttribute('aria-valuenow'),'0');
 });
 await test('level labels normalize server presentation without changing challenge metadata',async()=>{
  const app=await boot({actor:user}),profile={stage_number:7,stage_label:'Stage 7'};
  assert.equal(app.sandbox.profileLabel(profile),'Level 7');assert.equal(profile.stage_label,'Stage 7');assert.equal(profile.stage_number,7);
  assert.equal(app.sandbox.profileLabel({profile_label:'ML-KEM-768'},{selection_kind:'parameter-set'}),'ML-KEM-768');
 });
 for (const leave of [false,true]) await test('a slow initial catalogue does not skip the fixed tour or reopen after navigation: '+leave,async()=>{
  const pending=deferred();
  const app=await boot({actor:user,hook:url=>url.pathname==='/api/schemes'?pending.promise:undefined});
  const starting=app.sandbox.startGettingStarted();await flush();
  assert.equal(app.$('#home-get-started').disabled,true);assert.equal(app.document.querySelector('.orientation-card'),null);
  assert.equal(app.requests.filter(r=>r.url.pathname==='/api/schemes').length,1);
  if(leave)await app.navigate('#about');
  pending.resolve(app.envelope({schemes}));await starting;await flush();
  assert.equal(app.$('#home-get-started').disabled,false);
  if(leave){assert.equal(app.document.querySelector('.orientation-card'),null);assert.equal(app.location.hash,'#about');}
  else{
   assert.equal(app.$('.orientation-title').textContent,'Welcome to Crucible');
   app.$('.orientation-card').querySelector('.guide-next').click();await flush();
   app.$('.orientation-card').querySelector('.guide-next').click();await flush();
   assert.match(app.location.hash,/#scheme\/frodokem\/1/);
   assert.equal(app.$('.orientation-title').textContent,'Establishing a shared secret');
  }
 });
 await test('Getting started begins on Home and uses FrodoKEM even when another scheme appears first without issuing a challenge',async()=>{
  const intro={...schemes[0],id:'frodokem',name:'FrodoKEM'};
  const app=await boot({actor:user,hook:(url,options,envelope)=>url.pathname==='/api/schemes'?envelope({schemes:[{...schemes[0],id:'other-kem'},intro]}):undefined});
  app.sandbox.startGettingStarted();await flush();
  assert.equal(app.location.hash,'#home');assert.equal(app.$('.orientation-title').textContent,'Welcome to Crucible');
  assert.equal(app.$('.orientation-progress').textContent,'1 / 22');
  app.$('.orientation-card').querySelector('.guide-next').click();await flush();
  assert.equal(app.location.hash,'#challenge');assert.equal(app.$('.orientation-title').textContent,'Schemes');
  assert.equal(app.$('.orientation-card').querySelector('.guide-next').disabled,false);
  app.$('.orientation-card').querySelector('.guide-next').click();await flush();
  assert.match(app.location.hash,/#scheme\/frodokem\/1/);assert.equal(app.$('.orientation-title').textContent,'Establishing a shared secret');
  assert.equal(app.$('.orientation-progress').textContent,'3 / 22');assert.equal(vm.runInContext('liveGuide',app.sandbox),null);
  const sharedCopy=app.$('.orientation-body').textContent;
  for(const title of ['Parameters and levels','Reading the security graph','Security assumptions','Resource estimates','How it works']){
   app.$('.orientation-card').querySelector('.guide-next').click();await flush();assert.equal(app.$('.orientation-title').textContent,title);
  }
  assert.equal(app.$('#overview-resources').open,true);assert.equal(app.$('#overview-construction').open,true);
  const route=app.location.hash;
  app.$('.orientation-card').querySelector('.guide-next').click();await flush();assert.equal(app.$('.orientation-title').textContent,'The challenge page');
  app.$('.orientation-card').querySelector('.guide-next').click();await flush();assert.equal(app.$('.orientation-title').textContent,'Choose a level');assert.equal(app.$('.orientation-card').querySelector('.guide-next').textContent,'Generate a challenge');assert.equal(app.$('.orientation-card').querySelector('.guide-next').disabled,false);
  app.$('.orientation-card').querySelector('.guide-close').click();await app.navigate(route);app.$('#how-it-works').click();await flush();
  assert.equal(app.$('.orientation-body').textContent,sharedCopy);assert.equal(app.$('.orientation-progress').textContent,'1 / 8');assert.equal(app.location.hash,route);
  assert.equal(app.requests.some(r=>r.options.method==='POST'),false);
  assert.equal(app.$('#home-get-started').disabled,false);
 });
 await test('the tour offers Next for an existing challenge while its status is rechecked, but not for an empty stage',async()=>{
  const pending=deferred();let hold=false;
  const app=await boot({actor:user,hook:(url,options,envelope)=>{
   if(url.pathname!=='/api/challenges')return;
   if(url.searchParams.get('profile_id')!=='p1')return envelope({challenge:null});
   if(hold)return pending.promise;
   const clock=envelope({});return envelope({challenge:{id:'existing',scheme_id:'frodokem',scheme_version:'1',profile_id:'p1',shared_secret_bytes:32,status:'open',issued_at:clock.server_time,ends_at:clock.round.ends_at,round_id:clock.round.id}});
  }});
  const control=name=>app.$('.orientation-card').querySelector(name);
  app.sandbox.startGettingStarted();await flush();control('.guide-next').click();await flush();
  control('.guide-next').click();await flush();
  for(let step=0;step<7;step++){control('.guide-next').click();await flush();}
  assert.equal(app.$('.orientation-title').textContent,'Choose a level');
  assert.equal(control('.guide-next').textContent,'Next');assert.equal(control('.guide-next').disabled,false);
  hold=true;const loading=app.sandbox.loadChallenge();await flush();
  assert.equal(vm.runInContext('state.challengeLoading',app.sandbox),true);
  // Back/Next renders the actual step while the held read is still pending.
  control('.guide-back').click();control('.guide-next').click();await flush();
  assert.equal(control('.guide-next').textContent,'Next');assert.equal(control('.guide-next').disabled,false);
  control('.guide-next').click();await flush();assert.equal(app.$('.orientation-title').textContent,'Work on the challenge');
  await app.navigate('#challenge/frodokem/1?profile=p2&view=challenge');control('.guide-back').click();await flush();
  assert.equal(control('.guide-next').textContent,'Generate a challenge');assert.equal(control('.guide-next').disabled,false);
  pending.resolve(app.envelope({challenge:null}));await loading;
  assert.equal(app.requests.some(r=>r.options.method==='POST'),false);control('.guide-close').click();
 });
 await test('the tour skips unavailable families and keeps records when only an exact profile becomes unavailable',async()=>{
  for(const initiallyAvailable of [false,true]){
   const no={admitted:false,reason:'release_not_admitted'},release={...schemes[0],generation_admission:initiallyAvailable?{admitted:true,reason:null}:no};
   const app=await boot({actor:user,hook:(url,options,envelope)=>{
    if(url.pathname==='/api/schemes')return envelope({schemes:[release]});
    if(url.pathname==='/api/challenges')return envelope({challenge:null,generation_admission:no});
   }});
   const next=()=>app.$('.orientation-card').querySelector('.guide-next');
   app.sandbox.startGettingStarted();await flush();next().click();await flush();
   next().click();await flush();
   if(!initiallyAvailable){assert.equal(app.$('.orientation-title').textContent,'Notes');assert.equal(app.requests.some(r=>r.options.method==='POST'),false);app.$('.orientation-card').querySelector('.guide-close').click();continue;}
   for(let step=0;step<6;step++){next().click();await flush();}
   assert.equal(app.$('.orientation-title').textContent,'The challenge page');
   next().click();await flush();assert.equal(next().disabled,false);
   next().click();await flush();assert.equal(app.$('.orientation-title').textContent,'Recovery records');
   assert.equal(app.$('.orientation-progress').textContent,'11 / 21');
   for(const title of ['Notes','Add a note','Publish a note','Proposals','Leaderboard','Bounties','Boost a bounty','Bounty requirements','Submit a solution','Propose a bounty']){
    next().click();await flush();assert.equal(app.$('.orientation-title').textContent,title);
    if(title==='Bounties'){
     // This source-only harness does not load the external bounty module.
     const workspace=app.$('#notebook-workspace');workspace.replaceChildren();vm.runInContext('newcomerOrientation.refresh()',app.sandbox);
     assert.equal(next().disabled,true);const root=app.document.createElement('div');root.className='bty-root';root.setAttribute('data-bounty-workspace','');const grid=app.document.createElement('div');grid.className='bty-grid';root.append(grid);workspace.append(root);
     grid.setAttribute('aria-busy','true');vm.runInContext('newcomerOrientation.refresh()',app.sandbox);assert.equal(next().disabled,true);
     grid.removeAttribute('aria-busy');vm.runInContext('newcomerOrientation.refresh()',app.sandbox);assert.equal(next().disabled,false);
    }
   }
   assert.equal(app.$('.orientation-progress').textContent,'21 / 21');next().click();
   assert.equal(app.document.querySelector('.orientation-card'),null);assert.equal(app.requests.some(r=>r.options.method==='POST'),false);
  }
 });
 await test('Getting started restarts on Home without resuming an existing challenge',async()=>{
  for(const status of ['open','solved','incorrect','expired']){
   const intro={...schemes[0],id:'frodokem',name:'FrodoKEM'};
   const app=await boot({actor:user,hook:(url,options,envelope)=>{
    if(url.pathname==='/api/schemes')return envelope({schemes:[intro]});
    if(url.pathname==='/api/challenges'){const clock=envelope({});return envelope({challenge:{id:'owned-'+status,scheme_id:intro.id,scheme_version:'1',profile_id:'p1',projection:'summary',shared_secret_bytes:32,status,issued_at:clock.server_time,ends_at:status==='expired'?clock.server_time-1:clock.round.ends_at,round_id:clock.round.id}});}
   }});
   app.sandbox.startGettingStarted();await flush();
   assert.equal(app.$('.orientation-title').textContent,'Welcome to Crucible');assert.equal(app.$('.orientation-progress').textContent,'1 / 22');
   app.$('.orientation-card').querySelector('.guide-next').click();await flush();
   await app.navigate('#home');app.sandbox.startGettingStarted();await flush();
   assert.equal(app.$('.orientation-title').textContent,'Welcome to Crucible');assert.equal(app.$('.orientation-progress').textContent,'1 / 22');
   assert.equal(vm.runInContext('liveGuide',app.sandbox),null);assert.equal(app.requests.some(r=>r.options.method==='POST'),false);
  }
 });
 await test('bounty tour copy follows current policy and does not invent missing amounts',async()=>{
  const app=await boot({actor:user});
  const terms=app.document.createElement('span');terms.className='bty-allowance';app.$('#notebook-workspace').append(terms);
  assert.doesNotMatch(app.sandbox.orientationBoostCopy(),/100|10 per month/);
  Object.assign(terms.dataset,{boostPoints:'75',monthlyUnits:'12',boostCost:'2',proposalCost:'3'});
  const copy=app.sandbox.orientationBoostCopy();assert.match(copy,/75 points/);assert.match(copy,/12 per month/);assert.match(copy,/Boosts use \*\*2\*\*/);assert.match(copy,/proposals use \*\*3\*\*/);
  terms.dataset.boostPoints='';assert.doesNotMatch(app.sandbox.orientationBoostCopy(),/75|100/);
  app.window.CrucibleFeatures={bounties:false};assert.equal(app.sandbox.gettingStartedSteps().total,17);
  assert.equal(app.sandbox.gettingStartedResearchSteps().some(step=>step.route==='#bounties'),false);
  assert.equal(app.requests.some(r=>r.options.method==='POST'),false);
 });
 await test('a late clipboard success cannot advance a replacement guide',async()=>{
  const app=await boot({actor:user,hash:'#challenge/frodokem/1?profile=p1&view=challenge'}),pending=deferred();
  vm.runInContext("state.challenge={id:'owned',profile_id:'p1',shared_secret_bytes:32,status:'open',ends_at:999999999999};state.challengeLoading=false;",app.sandbox);
  app.sandbox.navigator.clipboard={writeText:()=>pending.promise};
  const selection={schemeId:'frodokem',schemeVersion:'1',profileId:'p1',approach:'agent'};app.sandbox.startLiveGuide('challenge',selection);
  const copy=app.sandbox.copyAgentInstructions();app.sandbox.startLiveGuide('challenge',{...selection,challengeStep:'choice'});
  pending.resolve();await copy;await flush();
  assert.equal(app.$('#live-guide-title').textContent,'Connect your agent.');assert.notEqual(vm.runInContext('liveGuide.toolsReady',app.sandbox),true);
  const second=deferred();app.sandbox.navigator.clipboard={writeText:()=>second.promise};app.sandbox.startLiveGuide('challenge',selection);
  const again=app.sandbox.copyAgentInstructions();app.$('#participation-guide').querySelector('.guide-back').click();assert.equal(app.$('#live-guide-title').textContent,'Let’s try a challenge.');
  second.resolve();await again;await flush();assert.equal(app.$('#live-guide-title').textContent,'Let’s try a challenge.');
 });
 await test('a background status check preserves the active prompt and leaves Back usable',async()=>{
  const pending=deferred();let hold=false;const challenge={id:'owned',profile_id:'p1',shared_secret_bytes:32,status:'open',ends_at:999999999999};
  const app=await boot({actor:user,hash:'#challenge/frodokem/1?profile=p1&view=challenge',hook:(url,options,envelope)=>url.pathname==='/api/challenges'?(hold?pending.promise:envelope({challenge})):undefined});
  app.sandbox.startLiveGuide('challenge',{schemeId:'frodokem',schemeVersion:'1',profileId:'p1',approach:'agent',toolsReady:true,challengeStep:'work'});await flush();
  const title=app.$('#live-guide-title'),button=app.$('#participation-guide').querySelector('.guide-back');hold=true;const loading=app.sandbox.loadChallenge({background:true});await flush();
  assert.equal(app.$('#live-guide-title'),title);assert.equal(button.disabled,false);assert.equal(vm.runInContext('state.challengeLoading',app.sandbox),false);
  pending.resolve(app.envelope({challenge}));await loading;assert.equal(app.$('#live-guide-title'),title);assert.equal(button.disabled,false);
 });
 await test('the introduction works without a teaching scheme and never opens the weekly challenge',async()=>{
  const app=await boot({actor:user});app.sandbox.startGettingStarted();await flush();
  assert.equal(app.$('.orientation-title').textContent,'Welcome to Crucible');assert.equal(app.location.hash,'#home');
  assert.equal(app.$('#home-intro-status').hidden,true);assert.equal(vm.runInContext('liveGuide',app.sandbox),null);
  assert.equal(app.requests.some(r=>r.options.method==='POST'),false);
 });
 await test('Home, About and profiles have no help launcher; Notes replays its local tour',async()=>{
  const app=await boot({actor:user});
  for(const route of ['', '#', '#home', '#home?preview=1', '#about', '#person/alice', '#person/bob']){
   await app.navigate(route);assert.equal(app.$('#how-it-works').hidden,true);app.sandbox.startSiteTutorial();await flush();assert.equal(app.document.querySelector('.orientation-card'),null);
  }
  for(const route of ['#review']){
   await app.navigate(route);assert.equal(app.$('#how-it-works').hidden,false);assert.equal(app.$('#how-it-works').disabled,true);
   assert.equal(app.$('#how-it-works').getAttribute('aria-disabled'),'true');app.sandbox.startSiteTutorial();await flush();assert.equal(app.document.querySelector('.orientation-card'),null);
  }
  await app.navigate('#notebook');assert.equal(app.$('#how-it-works').hidden,false);assert.equal(app.$('#how-it-works').disabled,false);app.$('#how-it-works').click();await flush();
  assert.equal(app.location.hash,'#notebook');assert.equal(app.$('.orientation-title').textContent,'Notes');
  app.$('.orientation-card').querySelector('.guide-next').click();await flush();
  assert.equal(app.location.hash,'#notebook');assert.equal(app.$('.orientation-title').textContent,'Add a note');
  assert.equal(app.document.querySelector('.orientation-directory'),null);
  assert.equal(app.requests.some(r=>r.options.method==='POST'),false);
 });
 await test('the live result coach waits for real fields and does not finish on typing',async()=>{
  const app=await boot({actor:user,hash:'#challenge/frodokem/1?profile=p1&view=challenge'});
  app.sandbox.startLiveGuide('challenge',{schemeId:'frodokem',schemeVersion:'1',profileId:'p1',approach:'manual'});
  vm.runInContext("liveGuidePollAt=Number.MAX_SAFE_INTEGER; state.challenge={id:'owned',projection:'summary',shared_secret_bytes:32,status:'open',ends_at:999999999999}; state.challengeLoading=false; state.submissionChallenge=state.challenge;",app.sandbox);
  app.$('#submission-dialog').showModal();app.$('#method-select').value='new';app.sandbox.renderLiveGuide();
  assert.equal(app.$('#live-guide-title').textContent,'Enter your recovered key.');
  app.$('#candidate').value='0'.repeat(64);app.sandbox.renderLiveGuide();assert.equal(app.$('#live-guide-title').textContent,'Enter your recovered key.');
  app.$('#participation-guide').querySelector('.guide-next').click();assert.equal(app.$('#live-guide-title').textContent,'Choose your method.');
  app.$('#participation-guide').querySelector('.guide-next').click();assert.equal(app.$('#live-guide-title').textContent,'Name your method.');
  app.$('#method-name').value='Unit test';app.$('#method-pseudocode').value='Unit test, not an actual recovery';app.sandbox.renderLiveGuide();
  app.$('#participation-guide').querySelector('.guide-next').click();app.$('#participation-guide').querySelector('.guide-next').click();
  assert.equal(app.$('#live-guide-title').textContent,'Record your hardware.');
  for(const [id,value] of [['hardware','unit fixture'],['precomputation','None'],['peak-memory','Not measured'],['workers','1'],['wall-seconds','0']])app.$('#'+id).value=value;
  for(let i=0;i<5;i++)app.$('#participation-guide').querySelector('.guide-next').click();
  app.sandbox.renderLiveGuide();assert.equal(app.$('#live-guide-title').textContent,'Review and submit your answer.');
  assert.equal(app.requests.some(r=>r.options.method==='POST'),false);
  app.$('#submission-dialog').close();vm.runInContext("state.challenge.submission={id:'receipt',status:'incorrect'};",app.sandbox);app.sandbox.renderLiveGuide();
  assert.equal(app.$('#live-guide-title').textContent,'Answer recorded.');assert.match(app.$('#participation-guide').textContent,/did not match.*locked/);
 });
 await test('the contribution chooser offers real note, bounty and scheme workflows',async()=>{
  const app=await boot({actor:user,hash:'#home?guide=tour'});
  assert.match(app.$('#home-guide-title').textContent,/What would you like to contribute/);
  assert.deepEqual(app.$('#home-guide-content').querySelectorAll('[data-contribution]').map(node=>node.dataset.contribution),['note','bounty','scheme']);
  assert.equal(app.$('#participation-guide').hidden,true);
  assert.equal(vm.runInContext('liveGuide',app.sandbox),null);
  assert.equal(app.requests.some(r=>r.options.method==='POST'),false);
  app.$('[data-contribution="note"]').click();await flush();
  assert.equal(vm.runInContext('liveGuide.kind',app.sandbox),'note');assert.equal(app.$('#participation-guide').hidden,false);
 });
 await test('the scheme guide waits for reader actions and activates the current control after a refresh',async()=>{
  const app=await boot({actor:user,hash:'#notebook?note=owned-note'});
  app.sandbox.startLiveGuide('scheme',{noteId:'owned-note'});
  const guide=vm.runInContext('liveGuide',app.sandbox);
  const note={id:'owned-note',owner:user,revision:1,revisions:[{revision:1,content_sha256:'a'.repeat(64),publication_status:'private',content:{extensions:{kem_specification:{}}}}]};
  app.sandbox.observeLiveGuide('/api/notebook/notes/owned-note','GET',{note},guide);app.sandbox.renderLiveGuide();
  assert.equal(app.$('#live-guide-title').textContent,'Publish and submit your proposal.');
  assert.equal(app.$('#participation-guide').querySelector('.button-primary').disabled,true);
  const old=app.document.createElement('button');old.textContent='Publish and submit proposal';old.disabled=true;
  app.$('#notebook-workspace').append(old);app.sandbox.renderLiveGuide();
  assert.equal(app.$('#participation-guide').querySelector('.button-primary').disabled,true);
  old.disabled=false;app.sandbox.renderLiveGuide();
  assert.equal(app.$('#participation-guide').querySelector('.button-primary').disabled,false);
  let staleClicks=0,currentClicks=0;old.addEventListener('click',()=>staleClicks++);old.remove();
  const fresh=app.document.createElement('button');fresh.textContent='Publish and submit proposal';fresh.addEventListener('click',()=>currentClicks++);app.$('#notebook-workspace').append(fresh);
  vm.runInContext('liveGuideCurrentView.run()',app.sandbox);
  assert.equal(staleClicks,0);assert.equal(currentClicks,1);
  note.revisions[0].publication_status='submitted';app.sandbox.observeLiveGuide('/api/notebook/notes/owned-note','GET',{note},guide);app.sandbox.renderLiveGuide();
  assert.equal(app.$('#live-guide-title').textContent,'Publish and submit your proposal.');
  note.revisions[0].publication_status='approved';app.sandbox.observeLiveGuide('/api/notebook/notes/owned-note','GET',{note},guide);app.sandbox.renderLiveGuide();
  assert.equal(app.$('#live-guide-title').textContent,'Submit your scheme for review.');
 });
 await test('a scheme guide cannot replace its proposal destination while catalogue metadata is pending',async()=>{
  const pending=deferred();
  const app=await boot({actor:user,hash:'#home?guide=tour',hook:url=>url.pathname==='/api/schemes'?pending.promise:undefined});
  app.$('[data-contribution="scheme"]').click();await flush();
  assert.equal(app.location.hash,'#propose');
  assert.equal(app.$('#live-guide-title').textContent,'Write your proposal note.');
  assert.equal(app.$('#participation-guide').querySelector('.button-primary').disabled,true);
  vm.runInContext('liveGuideCurrentView.run()',app.sandbox);await flush();
  assert.equal(app.location.hash,'#propose','A stale action cannot choose the separate Notes composer');
  pending.resolve(app.envelope({schemes}));await flush();app.sandbox.renderLiveGuide();
  assert.equal(app.$('#proposal-workspace').hidden,false);
  assert.equal(app.$('#participation-guide').querySelector('.button-primary').disabled,false);
  assert.equal(app.requests.some(r=>r.options.method==='POST'),false);
 });
 await test('a private note save is distinct from a confirmed publication submission',async()=>{
  const app=await boot({actor:user,hash:'#notebook'});app.sandbox.startLiveGuide('note');
  const guide=vm.runInContext('liveGuide',app.sandbox),note={id:'owned-note',owner:user,revision:1,revisions:[{revision:1,content_sha256:'a'.repeat(64),publication_status:'private',content:{}}]};
  app.sandbox.observeLiveGuide('/api/notebook/notes','POST',{note},guide);app.sandbox.renderLiveGuide();
  assert.equal(app.$('#live-guide-title').textContent,'Submit your saved note.');
  note.revisions[0].publication_status='submitted';note.revisions[0].publication={id:'publication-receipt'};
  app.sandbox.observeLiveGuide('/api/notebook/notes/owned-note/publication-requests','POST',{note},guide);app.sandbox.renderLiveGuide();
  assert.equal(app.$('#live-guide-title').textContent,'Publication request recorded.');assert.doesNotMatch(app.$('#participation-guide').textContent,/has been approved/);
  app.sandbox.setSession(app.envelope({user:null,csrf_token:'bye',access:access('anonymous')}));
  app.sandbox.observeLiveGuide('/api/notebook/notes/owned-note/publication-requests','POST',{note},guide);
  assert.equal(app.$('#participation-guide').hidden,true);
 });
 await test('a guide can return home while the catalogue is unavailable',async()=>{
  const app=await boot({actor:user,hash:'#home?guide=challenge',hook:(url,options,envelope)=>url.pathname==='/api/schemes'?envelope({schemes:null}):undefined});
  assert.equal(app.location.hash,'#challenge');
  await app.navigate('#home');assert.equal(app.$('#home-entry').hidden,false);
  app.sandbox.endLiveGuide();assert.equal(app.$('#participation-guide').hidden,true);
 });
 await test('an expired pinned instance is revalidated without issuing a replacement',async()=>{
  const app=await boot({actor:user,hash:'#challenge/frodokem/1?profile=p1&view=challenge'});
  app.sandbox.startLiveGuide('challenge',{schemeId:'frodokem',schemeVersion:'1',profileId:'p1',approach:'manual',challengeId:'old-instance'});
  const guide=vm.runInContext('liveGuide',app.sandbox);
  vm.runInContext('liveGuidePollAt=Number.MAX_SAFE_INTEGER; state.challenge=null; state.challengeLoading=false;',app.sandbox);
  app.sandbox.observeLiveGuide('/api/challenges/old-instance/download','GET',{challenge:{id:'old-instance',status:'expired',ends_at:1}},guide);
  app.sandbox.renderLiveGuide();assert.equal(app.$('#live-guide-title').textContent,'This round has ended.');
  assert.equal(app.requests.some(r=>r.options.method==='POST'),false);
 });
 await test('a bounty evidence publication request waits for actual publication before linking',async()=>{
  const app=await boot({actor:user});app.sandbox.startLiveGuide('bounty',{bountyId:'task'});
  const guide=vm.runInContext('liveGuide',app.sandbox);vm.runInContext("state.screen='notebook';liveGuidePollAt=Number.MAX_SAFE_INTEGER;",app.sandbox);
  const note={id:'evidence',owner:user,revision:1,revisions:[{revision:1,content_sha256:'b'.repeat(64),publication_status:'submitted',publication:{id:'publication'},content:{}}]};
  app.sandbox.observeLiveGuide('/api/notebook/notes','POST',{note},guide);app.sandbox.renderLiveGuide();
  assert.equal(app.$('#live-guide-title').textContent,'Your note is awaiting publication.');assert.equal(guide.receipt,undefined);
  note.revisions[0].publication_status='approved';app.sandbox.observeLiveGuide('/api/notebook/notes/evidence','GET',{note},guide);app.sandbox.renderLiveGuide();
  assert.equal(app.$('#live-guide-title').textContent,'Link your published contribution.');assert.equal(guide.receipt,undefined);
 });
 await test('leaving a slow guide or signing out retires late scheme renders',async()=>{
  for(const signOut of [false,true]){
   const pending=deferred();const app=await boot({actor:user,hash:'#home?guide=challenge',hook:url=>url.pathname==='/api/schemes'?pending.promise:undefined});
   if(signOut)app.sandbox.setSession(app.envelope({user:null,csrf_token:'bye',access:access('anonymous')}));
   else await app.navigate('#home');
   pending.resolve(app.envelope({schemes}));await flush();
   assert.equal(app.$('#home-guide-content').textContent,'');
   assert.equal(app.$('#home-workspace').hidden,signOut);
  }
 });
 await test('password sign-in opens the two choices and loads member highlights',async()=>{
  const app=await boot({hook:(url,options,envelope)=>url.pathname==='/api/auth/login'?envelope({user,csrf_token:'signed-in',access:access('active')}):undefined});
  app.$('#access-sign-in').click();app.$('#auth-handle').value='alice';app.$('#auth-password').value='Synthetic local password';app.$('#auth-form').dispatchEvent({type:'submit'});await flush();
  assert.equal(app.$('#auth-dialog').open,false);assert.equal(app.$('#home-workspace').hidden,false);assert.equal(app.$('#home-get-started').hidden,false);
  assert.equal(app.requests.some(r=>r.url.pathname==='/api/schemes'),true);
  assert.equal(app.sandbox.safeAuthReturnRoute('#home'),'#home');assert.equal(app.sandbox.safeAuthReturnRoute('https://external.invalid'),'#home');
 });
 await test('pending accounts cannot open either guide',async()=>{
  const app=await boot({actor:user,status:'pending',hash:'#home?guide=challenge'});
  assert.equal(app.$('#home-workspace').hidden,true);assert.equal(app.$('#access-workspace').hidden,false);
  assert.deepEqual(app.requests.map(r=>r.url.pathname),['/api/session']);
 });
 await test('disabled bounties omit that contribution and empty catalogues stay usable',async()=>{
  const app=await boot({actor:user});app.window.CrucibleFeatures={bounties:false};await app.navigate('#home?guide=tour');
  assert.deepEqual(app.$('#home-guide-content').querySelectorAll('[data-contribution]').map(node=>node.dataset.contribution),['note','scheme']);
  const empty=await boot({actor:user,hash:'#home?guide=challenge',hook:(url,options,envelope)=>url.pathname==='/api/schemes'?envelope({schemes:[]}):undefined});
  assert.equal(empty.$('#live-guide-title').textContent,'No challenges available.');assert.equal(empty.requests.some(r=>r.options.method==='POST'),false);
 });
 await test('home ranks real point totals and uses Frodo when MinRank is absent',async()=>{
  const rows=[{id:'low',title:'Low',status:'open',reward_points:100},{id:'high',title:'High',status:'open',reward_points:500},{id:'middle',title:'Middle',status:'frozen',reward_points:300}];
  const app=await boot({actor:user,hook:(url,options,envelope)=>url.pathname==='/api/bounties'?envelope({bounties:rows}):undefined});
  assert.deepEqual(app.$('#home-bounty-list').querySelectorAll('h3').map(item=>item.textContent),['High','Middle','Low']);
  assert.match(app.$('#home-bounty-list').textContent,/Under review/);
  vm.runInContext('state.schemes.push({...state.schemes[0],id:"second",name:"Second"})',app.sandbox);
  const monday=Date.UTC(2026,10,23)/1000;
  assert.equal(app.sandbox.featuredHomeScheme(monday).id,app.sandbox.featuredHomeScheme(monday+6*86400).id);
  assert.equal(app.sandbox.featuredHomeScheme(monday+7*86400).id,'frodokem');
  assert.equal(app.requests.some(r=>r.options.method==='POST'),false);
 });
 await test('both weekly cards feature the next MinRank level and skip locked releases',async()=>{
  const mr39={...schemes[0],id:'mr39',version:'mr39-ladder-v1',name:'MinRank (MR39)',largest_recovered_profile_id:'p1',recovered_profile_ids:['p1']};
  const app=await boot({actor:user,hook:(url,options,envelope)=>url.pathname==='/api/schemes'?envelope({schemes:structuredClone([...schemes,mr39])}):undefined});
  for(const [hash,selector] of [['#home','.home-weekly-card'],['#challenge','.catalogue-weekly-card']]){
   await app.navigate(hash);await flush();
   const card=app.$(selector);
   assert.equal(card.dataset.weeklyScheme,'mr39');
   assert.equal(card.href,'#challenge/mr39/mr39-ladder-v1?profile=p2&view=challenge');
  }
  vm.runInContext('state.schemes.find(s=>s.id==="mr39").generation_admission={admitted:false,reason:"release_not_admitted"}',app.sandbox);
  assert.equal(app.sandbox.featuredHomeScheme().id,'frodokem');
  vm.runInContext('state.schemes.find(s=>s.id==="frodokem").generation_admission={admitted:false,reason:"deployed_scheme"}',app.sandbox);
  assert.equal(app.sandbox.featuredHomeScheme(),null);
  assert.equal(app.requests.some(r=>r.options.method==='POST'),false);
 });
 await test('a failed bounty read leaves the challenge usable and offers a real retry',async()=>{
  let broken=true;const app=await boot({actor:user,hook:(url,options,envelope)=>url.pathname==='/api/bounties'?envelope({bounties:broken?null:bounties}):undefined});
  assert.ok(app.$('#home-featured-challenge').querySelector('a'));assert.match(app.$('#home-bounty-list').textContent,/Bounties unavailable/);
  broken=false;await app.sandbox.loadHomeHighlights({refresh:true});
  assert.match(app.$('#home-bounty-list').textContent,/Investigate a test construction/);
 });
 await test('sign-out retires a slow featured bounty response and clears its content',async()=>{
  const pending=deferred(),app=await boot({actor:user,hook:url=>url.pathname==='/api/bounties'?pending.promise:undefined});
  app.sandbox.setSession(app.envelope({user:null,csrf_token:'bye',access:access('anonymous')}));
  pending.resolve(app.envelope({bounties}));await flush();
  assert.equal(app.$('#home-bounty-list').textContent,'');assert.equal(app.$('#home-workspace').hidden,true);
  assert.equal(app.$('#how-it-works').hidden,true);
 });
 await test('the optional site tour preserves an existing guide and performs no writes',async()=>{
  const app=await boot({actor:user,hash:'#notebook'});assert.equal(app.$('#participation-guide').hidden,true);
  app.sandbox.startLiveGuide('note');const previous=vm.runInContext('liveGuide',app.sandbox);
  app.$('#how-it-works').click();await flush();assert.equal(app.$('.orientation-title').textContent,'Notes');
  vm.runInContext('newcomerOrientation.cancel()',app.sandbox);await flush();
  assert.equal(vm.runInContext('liveGuide',app.sandbox),previous);assert.equal(app.requests.some(r=>r.options.method==='POST'),false);
 });
 console.log(`${passed} home-page checks passed.`);
})().catch(error=>{console.error(error);process.exitCode=1;});
