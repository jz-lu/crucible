const assert = require('node:assert/strict');
const vm = require('node:vm');
const {createApp,flush} = require('./frontend-dom.cjs');
const user = {id:'cleanup-member',handle:'cleanup'};
const schemes = [{id:'fixture',version:'1',name:'Fixture',profiles:[{id:'p1',instance_size:1}]}];
let passed = 0;
async function test(name,run) { await run(); console.log('PASS '+name); passed++; }
function challenge(app,status='open') {
  const clock=app.envelope({});
  return {id:'cleanup-instance',scheme_id:'fixture',scheme_version:'1',profile_id:'p1',round_id:clock.round.id,
    ends_at:clock.round.ends_at,status,submission:status==='solved'?{id:'receipt-one',status:'correct'}:null};
}
(async()=>{
  await test('points animate only confirmed positive changes, not initial totals or unchanged balances',async()=>{
    let points=100;
    const app=await createApp({schemes,user,responder:(url,options,envelope)=>url.pathname==='/api/me/points'?envelope({account_points:{user_id:user.id,points,score_status:'active'}}):undefined});
    assert.equal(app.document.querySelector('.points-increase'),null);
    await app.sandbox.loadAccountPoints({refresh:true});assert.equal(app.document.querySelector('.points-increase'),null);
    points=200;await app.sandbox.loadAccountPoints({refresh:true});assert.equal(app.$('.points-increase').textContent,'+100');
    app.sandbox.clearPointsAnimation();points=100;await app.sandbox.loadAccountPoints({refresh:true});assert.equal(app.document.querySelector('.points-increase'),null);
    app.sandbox.setSession(app.envelope({user:null,csrf_token:'signed-out'}));assert.equal(app.document.querySelector('.points-increase'),null);
  });
  await test('an agent result opens its exact Record tab after leaving the challenge without replaying celebration',async()=>{
    let result;
    const app=await createApp({schemes,user,responder:(url,options,envelope)=>url.pathname==='/api/challenges'?envelope({challenge:result||null}):undefined});
    const open=challenge(app);app.sandbox.watchChallenge(open);await app.navigate('#people');
    result=challenge(app,'solved');await app.sandbox.pollWatchedChallenges();
    await flush();assert.equal(app.location.hash,'#challenge/fixture/1?profile=p1&view=leaderboard');assert.equal(app.$('#panel-leaderboard').hidden,false);assert.equal(app.$('#challenge-celebration').hidden,false);
    assert.match(app.$('#challenge-celebration').textContent,/Congratulations/);
    const banner=app.$('#challenge-celebration').firstChild;
    app.sandbox.announceChallengeResult(result);assert.equal(app.$('#challenge-celebration').firstChild,banner);
    assert.equal(vm.runInContext('watchedChallenges.size',app.sandbox),0);
    assert.equal(app.requests.filter(request=>request.options.method==='POST').length,0);
  });
  await test('an off-page accepted result replaces the cached unsolved recovery snapshot',async()=>{
    const snapshot = winner => ({format:'crucible-recovery-summary-v1',complete:true,
      scheme_id:'fixture',scheme_version:'1',profiles:{p1:{winner,includes_compatible_versions:[]}}});
    let current={...schemes[0],recovery_summary:snapshot(null)},result;
    const app=await createApp({schemes:[current],user,hash:'#challenge/fixture/1?profile=p1&view=leaderboard',responder:(url,options,envelope)=>{
      if(url.pathname==='/api/schemes')return envelope({schemes:[current]});
      if(url.pathname==='/api/challenges')return envelope({challenge:result||null});
    }});
    assert.equal(app.$('#tier-record').getAttribute('data-state'),'unsolved');
    app.sandbox.watchChallenge(challenge(app));await app.navigate('#notebook');
    current={...current,recovery_summary:snapshot({rank:1,submission_id:'receipt-one',handle:user.handle,
      profile_id:'p1',scheme_id:'fixture',scheme_version:'1',instance_size:1,is_inherited:false,
      received_at:1700000000,method:{name:'Recorded recovery'}})};
    result=challenge(app,'solved');await app.sandbox.pollWatchedChallenges();await flush();
    assert.equal(app.location.hash,'#challenge/fixture/1?profile=p1&view=leaderboard');
    assert.equal(app.$('#tier-record').getAttribute('data-state'),'solved');
    assert.equal(app.$('.tier-winner-name').textContent,user.handle);
    assert.equal(app.requests.filter(request=>request.url.pathname==='/api/leaderboard').length,0,'fresh complete metadata supplies the record');
  });
  await test('a receipt just before the hour is resolved by exact instance after the round changes',async()=>{
    let result;
    const app=await createApp({schemes,user,responder:(url,options,envelope)=>{
      if(url.pathname==='/api/challenges')return envelope({challenge:null,round:{id:0}});
      if(url.pathname==='/api/challenges/cleanup-instance/download')return envelope({challenge:result});
    }});
    const open=challenge(app);result=challenge(app,'solved');app.sandbox.watchChallenge(open);await app.navigate('#people');
    await app.sandbox.pollWatchedChallenges();assert.equal(app.$('#challenge-celebration').hidden,false);
    assert.match(app.$('#challenge-celebration').textContent,/Congratulations/);
    assert.equal(app.requests.filter(request=>request.url.pathname.endsWith('/cleanup-instance/download')).length,1);
  });
  await test('a late agent result cannot celebrate in a different account',async()=>{
    let resolve;const pending=new Promise(done=>resolve=done);
    const app=await createApp({schemes,user,responder:url=>url.pathname==='/api/challenges'?pending:undefined});
    app.sandbox.watchChallenge(challenge(app));await app.navigate('#people');const polling=app.sandbox.pollWatchedChallenges();await flush();
    app.sandbox.setSession(app.envelope({user:{id:'another',handle:'other'},csrf_token:'other-session'}));
    resolve(app.envelope({challenge:challenge(app,'solved')}));await polling;
    assert.equal(app.$('#challenge-celebration').hidden,true);assert.equal(app.location.hash,'#people');assert.equal(vm.runInContext('watchedChallenges.size',app.sandbox),0);
  });
  await test('incorrect answers receive a receipt notice without congratulations or points',async()=>{
    const app=await createApp({schemes,user});const open=challenge(app);app.sandbox.watchChallenge(open);
    app.sandbox.observeChallengeResult({...open,status:'incorrect',submission:{id:'wrong',status:'incorrect'}});
    assert.match(app.$('#challenge-celebration').textContent,/key did not match/);assert.doesNotMatch(app.$('#challenge-celebration').textContent,/Congratulations/);
    await flush();assert.equal(app.location.hash,'#challenge/fixture/1?profile=p1&view=leaderboard');
    assert.equal(app.document.querySelector('.recovery-confetti'),null);assert.equal(app.document.querySelector('.points-increase'),null);
  });
  console.log(passed+' onboarding cleanup checks passed.');
})().catch(error=>{console.error(error);process.exitCode=1;});
