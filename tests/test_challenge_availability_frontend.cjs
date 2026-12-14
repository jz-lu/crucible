const assert = require('node:assert/strict');
const vm = require('node:vm');
const {createApp, flush} = require('./frontend-dom.cjs');
const user = {id:'alice',handle:'alice'};
const yes = {admitted:true,reason:null}, no = {admitted:false,reason:'release_not_admitted'};
const profiles = ['level-1','level-2'].map((id,index)=>({id,instance_size:index+1,parameter_bits:index+1,stage_number:index+1,
  stage_label:'Stage '+(index+1),shared_secret_bytes:32,encoding:{shared_secret_bytes:32},parameters:{},correctness:{}}));
const release = admission => ({id:'fixture',version:'2',name:'Fixture KEM',profiles,protocol:{construction:'Fixture'},
  next_profile_id:'level-1',size_parameter:{meaning:'Fixture'},generation_admission:admission});
const route = (view='leaderboard',profile='level-1',version='2')=>`#challenge/fixture/${version}?profile=${profile}&view=${view}`;
const postCount = app=>app.requests.filter(r=>r.url.pathname==='/api/challenges'&&r.options.method==='POST').length;
const reads = app=>app.requests.filter(r=>r.url.pathname==='/api/challenges'&&r.options.method!=='POST');
function challenge(envelope, profile='level-1') {
  const clock=envelope({});return {id:'existing',scheme_id:'fixture',scheme_version:'2',profile_id:profile,round_id:clock.round.id,
    issued_at:clock.server_time,ends_at:clock.round.ends_at,status:'open',public:{encoding:{shared_secret_bytes:32}}};
}
async function boot({admission=no,exact=admission,view='leaderboard',existing=false,started=false,extra,schemeOverride}={}) {
  let current=admission;
  const app=await createApp({hash:route(view),responder:(url,options,envelope)=>{
    const override=extra?.(url,options,envelope);if(override!==undefined)return override;
    if(url.pathname==='/api/session')return envelope({user,csrf_token:'csrf',access:{mode:'beta',status:'active',allowed:true}});
    if(url.pathname==='/api/schemes')return envelope({schemes:[schemeOverride||release(current)]});
    if(url.pathname==='/api/challenges'){
      if(options.method==='POST')return envelope({challenge:challenge(envelope,JSON.parse(options.body).profile_id)});
      return envelope({challenge:existing?challenge(envelope,url.searchParams.get('profile_id')):null,generation_admission:exact,
        round_started:started,round_started_round_id:started?envelope({}).round.id:null});
    }
  }});
  return {...app,setAdmission:value=>{current=value;}};
}
let count=0;
async function test(name,run){await run();console.log('PASS '+name);count++;}
(async()=>{
  await test('disabled releases explain availability before the record action without an extra read',async()=>{
    const app=await boot();
    assert.match(app.$('#leaderboard-content').textContent,/New challenges are not enabled for this release\./);
    assert.equal(app.$('.tier-record-challenge').textContent,'View existing challenges');assert.equal(reads(app).length,0);
    app.$('.tier-record-challenge').click();await flush();
    assert.equal(reads(app).length,1);assert.equal(postCount(app),0);assert.equal(app.$('#issue-button').disabled,true);
    assert.equal(app.$('#empty-title').textContent,'Challenges not enabled');assert.equal(app.$('#challenge-error').hidden,true);
    assert.equal(app.$('#scheme-clock').hidden,true);assert.equal(app.$('#challenge-instance-rule').hidden,true);
  });
  await test('admitted release keeps the deliberate one-click issue path',async()=>{
    const app=await boot({admission:yes});app.$('.tier-record-challenge').click();await flush();
    assert.equal(reads(app).length,1);assert.equal(postCount(app),1);assert.equal(app.$('#challenge-active').hidden,false);
  });
  await test('Take on transfers only departing Record focus to the selected Challenge tab',async()=>{
    const app=await boot({admission:yes});const action=app.$('.tier-record-challenge');
    action.focus();action.click();await flush();
    assert.equal(app.$('#panel-leaderboard').hidden,true);
    assert.equal(app.document.activeElement,app.$('#tab-challenge'));
    const moved=await boot({admission:yes});const second=moved.$('.tier-record-challenge');
    second.focus();second.click();moved.$('#nav-about').focus();await flush();
    assert.equal(moved.document.activeElement,moved.$('#nav-about'));
  });
  await test('exact profile denial overrides stale release permission and cancels explicit intent',async()=>{
    const app=await boot({admission:yes,exact:no});app.$('.tier-record-challenge').click();await flush();
    assert.equal(postCount(app),0);assert.equal(app.$('#issue-button').disabled,true);
    assert.equal(vm.runInContext('state.challengeStartIntent',app.sandbox),null);
    await app.sandbox.issueChallenge();assert.equal(postCount(app),0,'Programmatic retry uses the same denial');
    await app.navigate(route());assert.match(app.$('.tier-record-challenge').textContent,/View existing/);
  });
  await test('mixed development release defers to the exact profile without guessing eligibility',async()=>{
    const app=await boot({admission:{admitted:null,reason:'profile_specific'},exact:no});
    assert.match(app.$('.tier-record-challenge').textContent,/Take on/);app.$('.tier-record-challenge').click();await flush();
    assert.equal(reads(app).length,1);assert.equal(postCount(app),0);assert.equal(app.$('#issue-button').disabled,true);
  });
  await test('an already-started round cannot automatically issue an unadmitted profile',async()=>{
    const app=await boot({view:'challenge',admission:yes,exact:no,started:true});
    assert.equal(postCount(app),0);assert.equal(app.$('#challenge-error').hidden,true);
  });
  await test('existing issued instances retain download, agent and submission controls',async()=>{
    const app=await boot({view:'challenge',existing:true});
    assert.equal(app.$('#challenge-active').hidden,false);assert.equal(app.$('#manual-instance-tools').hidden,false);
    assert.equal(app.$('#use-agent').disabled,false);assert.equal(app.$('#open-submission').disabled,false);
    assert.equal(app.$('#download-button').href,'/api/challenges/existing/download');assert.equal(postCount(app),0);
    assert.equal(app.$('#scheme-clock').hidden,false);
  });
  await test('a late denied profile response cannot disable the next selected profile',async()=>{
    let finish;
    const pending=new Promise(resolve=>{finish=resolve;});
    const app=await boot({view:'challenge',admission:yes,extra:(url)=>url.pathname==='/api/challenges'&&url.searchParams.get('profile_id')==='level-1'?pending:undefined});
    await app.navigate(route('challenge','level-2'));assert.equal(app.$('#issue-button').disabled,false);
    finish(app.envelope({challenge:null,generation_admission:no}));await flush();
    assert.equal(app.$('#issue-button').disabled,false);assert.equal(app.$('#empty-title').textContent,'Ready?');
  });
  await test('a normal catalogue refresh updates visible controls without another challenge read',async()=>{
    const app=await boot({admission:yes});const oldReads=reads(app).length;
    app.setAdmission(no);await app.sandbox.refreshProfiles({background:true});await flush();
    assert.equal(reads(app).length,oldReads);assert.match(app.$('.tier-record-challenge').textContent,/View existing/);
    assert.doesNotMatch(app.$('#leaderboard-content').textContent,/Set the first record/);
    app.setAdmission(yes);await app.sandbox.refreshProfiles({background:true});await flush();
    assert.match(app.$('.tier-record-challenge').textContent,/Take on/);
  });
  await test('compact progress refresh propagates settings changes into cached release detail',async()=>{
    let admission=yes;const progress=()=>({participant_count:0,recovered_profile_ids:[],largest_recovered_profile_id:null,next_profile_id:'level-1',first_recovery:null,generation_admission:admission});
    const app=await boot({admission:yes,extra:(url,options,envelope)=>{
      if(url.pathname!=='/api/schemes')return undefined;
      const scheme={...release(admission),...progress()};
      if(url.searchParams.has('progress_only'))return envelope({projection:'progress',catalogue_revision:'fixed',releases:[{id:'fixture',version:'2',...progress()}]});
      if(url.searchParams.get('projection')==='release')return envelope({projection:'release',catalogue_revision:'fixed',scheme,current_version:'2'});
      delete scheme.protocol;return envelope({projection:'navigation',catalogue_revision:'fixed',schemes:[scheme]});
    }});
    const details=()=>app.requests.filter(r=>r.url.searchParams.get('projection')==='release').length;
    assert.equal(details(),1);assert.match(app.$('.tier-record-challenge').textContent,/Take on/);
    admission=no;await app.sandbox.refreshProfiles({background:true});await flush();
    assert.equal(details(),1);assert.equal(reads(app).length,0);assert.match(app.$('.tier-record-challenge').textContent,/View existing/);
    assert.equal(vm.runInContext('selectedScheme().generation_admission.admitted',app.sandbox),false);
    admission=yes;await app.sandbox.refreshProfiles({background:true});await flush();assert.match(app.$('.tier-record-challenge').textContent,/Take on/);
  });
  await test('archived releases keep history and a working route to the current challenge',async()=>{
    const archived={admitted:false,reason:'archived_release'};
    const scheme={...release(yes),previous_releases:[{...release(archived),version:'1'}]};
    const app=await boot({admission:yes,schemeOverride:scheme,extra:(url,options,envelope)=>url.pathname==='/api/challenges'&&url.searchParams.get('scheme_version')==='1'?envelope({challenge:null,generation_admission:archived}):undefined});
    await app.navigate(route('challenge','level-1','1'));
    assert.equal(app.$('#empty-title').textContent,'Archived release');assert.equal(app.$('#issue-button').disabled,false);
    app.$('#issue-button').click();await flush();assert.match(app.location.hash,/#challenge\/fixture\/2/);assert.equal(postCount(app),0);
  });
  await test('overview remains browsable and carries the same disabled-release message',async()=>{
    const app=await boot();await app.navigate('#scheme/fixture/2');
    assert.equal(app.$('#overview-generation-status').hidden,false);assert.match(app.$('#overview-generation-status').textContent,/not enabled/);
    assert.equal(app.$('#overview-challenges').hidden,false);assert.equal(reads(app).length,0);
    assert.equal(app.$('#overview-challenges').textContent,'View challenge details');
    const here='#scheme/fixture/2?profile=level-2';
    const tips=app.sandbox.orientationHelpSteps(here);
    assert.equal(tips.length,7);
    assert.ok(tips.every(tip=>tip.route===here));
    assert.equal(tips.at(-1).target,'#overview-challenges');
    assert.match(tips.at(-1).body,/View challenge details/);
    assert.doesNotMatch(tips.at(-1).body,/Solve a challenge|back on/);
    const map=app.sandbox.orientationHelpSteps('#challenge?view=map');
    assert.equal(map.length,1);
    assert.equal(map[0].target,'[data-scheme]');
    const active=await boot({admission:yes});await active.navigate('#scheme/fixture/2');
    assert.equal(active.$('#overview-challenges').textContent,'Solve a challenge');
    assert.match(active.sandbox.orientationHelpSteps(here).at(-1).body,/Solve a challenge/);
  });
  await test('malformed explicit exact admission fails closed rather than authorizing a POST',async()=>{
    const app=await boot({admission:yes,exact:{admitted:'true'},view:'challenge',started:true});
    assert.equal(postCount(app),0);assert.equal(app.$('#issue-button').disabled,true);
  });
  await test('a paused scheme hides recovery levels and markers while retaining direct history and counts',async()=>{
    const pause={admitted:false,reason:'deployed_scheme',history_retained:true};
    const scheme={...release(pause),participant_count:11,largest_recovered_profile_id:'level-1',
      recovered_profile_ids:['level-1'],first_recovery:{profile_id:'level-1',handle:'prior_solver'}};
    const app=await boot({admission:pause,schemeOverride:scheme});
    const point={profileId:'level-1',tier:1,label:'Level 1'};
    for (const named of [false,true]) {
      const recovery=app.sandbox.overviewRecovery(scheme,[point],named);
      assert.equal(recovery.tier,null);assert.equal(recovery.label,'');assert.equal(recovery.points.length,0);
    }
    assert.equal(app.sandbox.overviewRecovery({...scheme,generation_admission:{...pause,history_retained:false}},[point],false).tier,null);
    await app.navigate('#challenge');
    assert.equal(app.$('.kem-participants').textContent,'11');
    assert.equal(app.document.querySelector('.kem-progress'),null);
    assert.equal(app.document.querySelector('.kem-first-handle'),null);
    await app.navigate('#scheme/fixture/2');
    assert.equal(app.$('#overview-progress').hidden,true);
    assert.equal(app.$('#overview-progress').textContent,'');
    assert.equal(app.$('#overview-safety').hidden,false);
    assert.equal(app.$('#overview-stage-control').hidden,false);
    await app.navigate(route());
    await app.sandbox.refreshProfiles({background:true});
    await flush();
    assert.equal(app.location.hash,route());
    assert.equal(app.$('#workspace').hidden,false);
    assert.equal(app.document.querySelector('.tier-record-challenge'),null);
    await app.navigate(route('challenge'));
    assert.match(app.location.hash,/#scheme\/fixture\/2/);
    assert.equal(postCount(app),0);
  });
  await test('a shared lock notice updates when switching between retired and paused schemes',async()=>{
    const retired=release({admitted:false,reason:'deployed_scheme'});
    const paused={...release({...retired.generation_admission,history_retained:true}),name:'Another scheme'};
    const app=await boot(), notice=app.$('#overview-safety');
    app.sandbox.renderParticipationNotice(notice,retired);
    notice.open=true;
    app.sandbox.renderParticipationNotice(notice,paused);
    assert.equal(notice.open,false);
    assert.match(notice.textContent,/Past solves and points are preserved/);
    assert.doesNotMatch(notice.textContent,/protects widely deployed systems/);
    app.sandbox.renderParticipationNotice(notice,retired);
    assert.match(notice.textContent,/protects widely deployed systems/);
    assert.doesNotMatch(notice.textContent,/Past solves/);
    assert.equal(notice.childElementCount,2);
  });
  await test('participation locks replace controls and records but retain scheme parameters',async()=>{
    const locked={admitted:false,reason:'deployed_scheme'};
    const app=await boot({admission:locked,view:'challenge',existing:true});
    assert.match(app.location.hash,/#scheme\/fixture\/2/);
    assert.equal(app.$('#workspace').hidden,true);
    assert.equal(app.$('#overview-safety').hidden,false);
    assert.match(app.$('#overview-safety').textContent,/protects widely deployed systems/);
    assert.ok(reads(app).length<=1,'Only the read-only route prefetch may precede catalogue policy');assert.equal(postCount(app),0);
    await app.sandbox.issueChallenge();assert.equal(postCount(app),0);
    await app.navigate('#scheme/fixture/2');
    assert.equal(app.$('#overview-challenges').hidden,true);
    assert.equal(app.$('#overview-safety').hidden,false);
    assert.equal(app.$('#overview-generation-status').hidden,true);
    assert.equal(app.$('#overview-stage-label').textContent,'Level 1');
    assert.equal(app.$('#overview-stage-first').textContent,'Level 1');
    assert.equal(app.$('#overview-stage-last').textContent,'Level 2');
    assert.match(app.$('#overview-stage-help').textContent,/Each level selects/);
    assert.doesNotMatch(app.$('#overview-chart-security').textContent,/Parameter setting/);
    assert.ok(app.$('#overview-safety').querySelector('svg'));
    const slider=app.$('#overview-stage-slider');slider.value='1';slider.dispatchEvent({type:'input'});
    assert.equal(app.$('#overview-stage-label').textContent,'Level 2');
    assert.equal(postCount(app),0,'Browsing numbered levels must never enable a locked challenge');
    const ending=app.sandbox.orientationHelpSteps('#scheme/fixture/2').at(-1);
    assert.equal(ending.target,'#overview-safety');
    assert.doesNotMatch(ending.body,/Solve a challenge/);
    await app.navigate(route());
    assert.equal(app.document.querySelector('.tier-record-challenge'),null);
    assert.match(app.location.hash,/#scheme\/fixture\/2/);
    await app.navigate('#challenge');
    const link=app.$('.kem-name');
    assert.equal(link.href,'#scheme/fixture/2');
    assert.equal(link.querySelector('.kem-lock'),null,'the lock is not part of the navigation link');
    const notice=app.$('.kem-lock');
    assert.match(notice.querySelector('summary').getAttribute('aria-label'),/Why challenges are locked/);
    assert.match(notice.textContent,/protects widely deployed systems/);
    notice.open=true; notice.querySelector('summary').focus();
    app.document.dispatchEvent({type:'keydown',key:'Escape',preventDefault(){}});
    assert.equal(notice.open,false);
    assert.equal(app.document.activeElement,notice.querySelector('summary'));
    assert.equal(app.document.querySelector('.kem-progress'),null);
  });
  await test('locked historical instances are not submittable while ordinary admission denial still permits them',async()=>{
    const app=await boot();const old=challenge(app.envelope);
    app.sandbox.old=old;
    assert.equal(vm.runInContext('canSubmitChallenge(old)',app.sandbox),true);
    old.participation_locked=true;
    assert.equal(vm.runInContext('canSubmitChallenge(old)',app.sandbox),false);
  });
  await test('the tour prefers Frodo and never selects a participation-locked scheme',async()=>{
    const app=await boot({admission:yes});
    app.sandbox.examples=[{...release({admitted:false,reason:'deployed_scheme'}),id:'teaching-dh-kem',name:'Finite-field Diffie–Hellman'},
      {...release(yes),id:'hqc',name:'HQC'}, {...release(yes),id:'frodokem',name:'FrodoKEM'}];
    assert.equal(vm.runInContext('state.schemes=examples; tutorialScheme().id',app.sandbox),'frodokem');
    const journey=app.sandbox.gettingStartedSteps();
    assert.match(journey.steps[1].body,/FrodoKEM/);
    assert.ok(journey.steps.filter(step=>step.section==='scheme').every(step=>step.route.startsWith('#scheme/frodokem/')));
    assert.equal(vm.runInContext('state.schemes=examples.slice(0,1); tutorialScheme()',app.sandbox),null);
  });
  console.log(`${count} challenge availability checks passed.`);
})().catch(error=>{console.error(error);process.exitCode=1;});
