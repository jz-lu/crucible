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
  const app=await boot();assert.doesNotMatch(app.$('#moderation-accounts-list').textContent,/Private reviewer concern/);
  assert.equal(app.$('#moderation-accounts-tab').hidden,false);
  app.sandbox.setSession(app.envelope({user:null,csrf_token:'new',access:{mode:'beta',allowed:false,status:'anonymous'}}));
  assert.equal(app.$('#moderation-accounts-list').textContent,'');assert.equal(app.$('#moderation-accounts-tab').hidden,true);
  const denied=await boot(null,false);assert.equal(denied.requests.some(r=>r.url.pathname==='/api/access/accounts'),false);
  const bodies=[];const retry=await boot((url,options)=>{if(url.pathname.endsWith('/moderation')){bodies.push(JSON.parse(options.body));if(bodies.length===1)throw new TypeError('offline');return {account:row};}});
  await retry.sandbox.submitAccountModeration('member','flag','Frozen note');await flush();
  await retry.sandbox.submitAccountModeration('member','suspend','Different input');await flush();
  assert.deepEqual(bodies[0],bodies[1]);assert.equal(bodies[1].action,'flag');
  assert.equal(retry.$('#moderation-status').textContent,'');
  assert.equal(retry.$('#moderation-accounts-list').querySelector('.moderation-flag-button').getAttribute('aria-pressed'),'true');
  let resolveHistory;const historyResponse=new Promise(resolve=>{resolveHistory=resolve;});
  const historyApp=await boot(url=>url.pathname==='/api/access/accounts/member'?historyResponse:undefined);
  const card=historyApp.$('#moderation-accounts-list').querySelector('.moderation-account');
  assert.equal(card.querySelector('.moderation-username').href,'#person/member');
  assert.match(card.querySelector('.moderation-badges').textContent,/Active/);assert.equal(card.querySelector('.moderation-flag-button').getAttribute('aria-pressed'),'true');
  assert.doesNotMatch(card.textContent,/Beta membership|View profile|Beta/);
  const toggle=card.querySelector('.moderation-history-toggle'),history=card.querySelector('.moderation-history');
  assert.equal(history.hidden,true);toggle.click();assert.equal(toggle.getAttribute('aria-expanded'),'true');
  toggle.click();assert.equal(history.hidden,true);assert.equal(toggle.textContent,'History');
  resolveHistory({history:[{action:'flag',actor:'admin',created_at:1900000000,note:'Private history note'}],next_offset:null});await flush();
  assert.equal(history.hidden,true);assert.doesNotMatch(history.textContent,/Private history note/);
  toggle.click();await flush();assert.match(history.textContent,/Private history note/);assert.equal(history.hidden,false);
  const readCount=historyApp.requests.filter(r=>r.url.pathname==='/api/access/accounts/member').length;
  toggle.click();assert.equal(history.hidden,true);toggle.click();await flush();
  assert.equal(historyApp.requests.filter(r=>r.url.pathname==='/api/access/accounts/member').length,readCount);
  const revoked=await createApp({schemes:[],user,hash:'#reviews?section=accounts&status=revoked',responder:(url,options,envelope)=>{
    if(url.pathname==='/api/session')return envelope({user,csrf_token:'csrf',access,capabilities:{moderate_accounts:true}});
    if(url.pathname==='/api/access/accounts')return{accounts:[{...row,membership:'revoked'}],next_offset:null};
  }});
  assert.equal(revoked.$('#moderation-accounts-list').querySelector('.moderation-suspend-button'),null);
  assert.match(revoked.$('#moderation-accounts-list').textContent,/Access revoked/);
  const pages=await createApp({schemes:[],user,hash:'#reviews?section=accounts',responder:(url,options,envelope)=>{
    if(url.pathname==='/api/session')return envelope({user,csrf_token:'csrf',access,capabilities:{moderate_accounts:true,invite_participants:true}});
    if(url.pathname==='/api/access/accounts'){
      assert.equal(url.searchParams.get('limit'),'10');const offset=Number(url.searchParams.get('offset'));
      return {accounts:Array.from({length:offset===0?10:2},(_,i)=>({...row,id:'page-'+(offset+i),handle:'page_'+(offset+i)})),total:12,next_offset:offset===0?10:null};
    }
  }});
  assert.equal(pages.$('#moderation-accounts-list').querySelectorAll('.moderation-account').length,10);
  assert.equal(pages.$('#moderation-page').textContent,'Page 1 of 2');assert.equal(pages.$('#moderation-pagination').hidden,false);
  pages.$('#moderation-next').click();await flush();assert.equal(pages.$('#moderation-page').textContent,'Page 2 of 2');
  assert.equal(pages.$('#moderation-accounts-list').querySelectorAll('.moderation-account').length,2);
  pages.$('#moderation-previous').click();await flush();assert.equal(pages.$('#moderation-page').textContent,'Page 1 of 2');
  const deletedBodies=[];let deleted=false,holdSession=false,resolveSession;
  const cleanup=await createApp({schemes:[],user,hash:'#reviews?section=accounts&status=pending',responder:(url,options,envelope)=>{
    if(url.pathname==='/api/session'){
      const result=envelope({user,csrf_token:'csrf',access,capabilities:{moderate_accounts:true}});
      return holdSession?new Promise(resolve=>{resolveSession=()=>resolve(result);}):result;
    }
    if(url.pathname==='/api/access/accounts')return {accounts:deleted?[]:[{...row,membership:'pending',can_delete:true}],next_offset:null};
    if(url.pathname.endsWith('/delete')){
      deletedBodies.push(JSON.parse(options.body));if(deletedBodies.length===1)throw new TypeError('Response lost');
      deleted=true;return {deleted:true,receipt_id:deletedBodies.at(-1).request_id,retention:'removed'};
    }
  }});
  let pendingCard=cleanup.$('#moderation-accounts-list').querySelector('.moderation-account');
  cleanup.sandbox.rememberRead('people',{people:[{handle:'member'}]});
  assert.equal(pendingCard.querySelector('.moderation-username').tagName,'SPAN');
  assert.doesNotMatch(pendingCard.textContent,/Discard registration/);
  [...pendingCard.querySelectorAll('button')].find(button=>button.textContent==='Delete account').click();
  const form=cleanup.$('#account-delete-form');
  assert.equal(cleanup.$('#account-delete-submit').disabled,true);
  cleanup.$('#account-delete-confirmation').value='member';
  cleanup.$('#account-delete-confirmation').dispatchEvent({type:'input'});
  holdSession=true;const sessionRead=cleanup.sandbox.synchronizeSession();await flush();
  form.dispatchEvent(state);await flush();
  assert.equal(deletedBodies.length,0,'Deletion must wait for the already in-flight session read.');
  await cleanup.sandbox.synchronizeSession();
  assert.equal(cleanup.requests.filter(r=>r.url.pathname==='/api/session').length,2,'Deletion holds new session reads.');
  holdSession=false;resolveSession();await sessionRead;await flush();
  assert.equal(deletedBodies.length,1);assert.deepEqual(Object.keys(deletedBodies[0]).sort(),['expected_handle','request_id']);
  assert.equal(cleanup.$('#account-delete-confirmation').disabled,true);
  assert.equal(cleanup.$('#account-delete-submit').textContent,'Check deletion');
  form.dispatchEvent(state);await flush();
  assert.deepEqual(deletedBodies[1],deletedBodies[0]);assert.equal(deletedBodies[0].expected_handle,'member');
  assert.equal(cleanup.sandbox.cachedRead('people'),null);
  assert.equal(cleanup.$('#account-delete-dialog').open,false);
  assert.equal(cleanup.$('#moderation-accounts-list').querySelector('.moderation-account'),null);
  console.log('PASS history toggles during loading, ignores a collapsed late response, and reopens cached history; usernames link to profiles and status badges replace membership text');
  console.log('PASS private flags clear on account change, participants cannot read accounts, and uncertain actions retain their exact payload');
  console.log('PASS account deletion waits for session refresh, retries its exact receipt, and clears cached profile identities');
})().catch(error=>{console.error(error);process.exitCode=1;});
