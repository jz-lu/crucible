const assert=require('node:assert/strict');
const {createApp,flush}=require('./frontend-dom.cjs');
const user={id:'reviewer',handle:'reviewer'},access={mode:'beta',allowed:true,status:'active'};
const row={id:'member',handle:'member',membership:'active',suspended:false,flagged:true,flag_note:'Private reviewer concern',flagged_by:'reviewer',flagged_at:1900000000,can_flag:true,can_suspend:true};
const state={type:'submit',preventDefault(){}};
async function boot(responder,allowed=true){return createApp({user,hash:'#invitations?tab=accounts',responder:(url,options,envelope)=>{
  if(url.pathname==='/api/session')return envelope({user,csrf_token:'csrf',access,capabilities:{moderate_accounts:allowed,invite_participants:allowed}});
  if(url.pathname==='/api/access/accounts')return {accounts:[row],next_offset:null};
  return responder?.(url,options,envelope);
}});}
(async()=>{
  const app=await boot();assert.match(app.$('#moderation-accounts-list').textContent,/Private reviewer concern/);
  assert.equal(app.$('#moderation-accounts-tab').hidden,false);
  app.sandbox.setSession(app.envelope({user:null,csrf_token:'new',access:{mode:'beta',allowed:false,status:'anonymous'}}));
  assert.equal(app.$('#moderation-accounts-list').textContent,'');assert.equal(app.$('#moderation-accounts-tab').hidden,true);
  const denied=await boot(null,false);assert.equal(denied.requests.some(r=>r.url.pathname==='/api/access/accounts'),false);
  const bodies=[];const retry=await boot((url,options)=>{if(url.pathname.endsWith('/moderation')){bodies.push(JSON.parse(options.body));if(bodies.length===1)throw new TypeError('offline');return {account:row};}});
  await retry.sandbox.submitAccountModeration('member','flag','Frozen note');await flush();
  await retry.sandbox.submitAccountModeration('member','suspend','Different input');await flush();
  assert.deepEqual(bodies[0],bodies[1]);assert.equal(bodies[1].action,'flag');
  assert.match(retry.$('#moderation-status').textContent,/@member/);
  console.log('PASS private flags clear on account change, participants cannot read accounts, and uncertain actions retain their exact payload');
})().catch(error=>{console.error(error);process.exitCode=1;});
