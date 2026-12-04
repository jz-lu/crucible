const assert = require('node:assert/strict');
const {createApp, flush} = require('./frontend-dom.cjs');
const user = {id:'reviewer',handle:'reviewer'};
const access = {mode:'beta',allowed:true,status:'active'};
const row = {id:'invite-1',email:'person@example.org',status:'available',expires_at:2000000000,delivery:{status:'sent'}};
let passed = 0;
async function test(name, run) { await run(); console.log('PASS '+name); passed++; }
async function appFor(responder, allowed=true) {
  return createApp({user, hash:'#invitations', responder:(url, options, envelope) => {
    if (url.pathname === '/api/session') return envelope({user,csrf_token:'csrf',access,capabilities:{invite_participants:allowed}});
    if (url.pathname === '/api/access/invitations') return {invitations:[row],next_offset:null};
    return responder?.(url, options, envelope);
  }});
}
(async () => {
  await test('reviewers see invitations and participants cannot fetch the queue', async () => {
    const app = await appFor();
    assert.equal(app.$('#invitations-workspace').hidden,false);
    assert.equal(app.$('#review-center-button').hidden,false);
    assert.match(app.$('#participant-invitations-list').textContent,/person@example.org/);
    assert.equal(app.requests.some(r=>r.url.pathname==='/api/access/invitation-links'),false);
    const denied = await appFor(null,false);
    assert.equal(denied.$('#review-center-button').hidden,true);
    assert.equal(denied.$('#participant-invitation-form').hidden,true);
    assert.equal(denied.requests.some(r => r.url.pathname === '/api/access/invitations'),false);
  });
  await test('send has an exact request key and reports sent separately from joined', async () => {
    let sent;
    const app = await appFor((url, options) => {
      if (url.pathname === '/api/access/invitations/send') { sent=JSON.parse(options.body); return {invitation:row}; }
    });
    app.$('#participant-invitation-email').value='person@example.org';
    app.$('#participant-invitation-form').dispatchEvent({type:'submit',preventDefault(){}}); await flush();
    assert.equal(sent.email,'person@example.org'); assert.ok(sent.request_id);
    assert.match(app.$('#participant-invitation-status').textContent,/Email sent/);
    assert.equal(app.$('#participant-invitation-email').value,'');
    assert.match(app.$('#participant-invitations-list').textContent,/Pending/);
  });
  await test('uncertain send retries the original request and keeps its email frozen', async () => {
    const bodies=[];
    const app = await appFor((url, options) => {
      if (url.pathname === '/api/access/invitations/send') { bodies.push(JSON.parse(options.body)); if (bodies.length===1) throw new TypeError('offline'); return {invitation:row}; }
    });
    app.$('#participant-invitation-email').value='person@example.org';
    const submit = () => app.$('#participant-invitation-form').dispatchEvent({type:'submit',preventDefault(){}});
    submit(); await flush();
    assert.equal(app.$('#participant-invitation-email').disabled,true);
    assert.equal(app.$('#participant-invitation-send').textContent,'Retry same request');
    submit(); await flush(); assert.deepEqual(bodies[0],bodies[1]);
    assert.equal(app.$('#participant-invitation-email').disabled,false);
  });
  await test('account change clears invitation details and drafts', async () => {
    const app = await appFor();
    app.$('#participant-invitation-email').value='private@example.org';
    app.sandbox.setSession(app.envelope({user:null,csrf_token:'new',access:{mode:'beta',allowed:false,status:'anonymous'}}));
    assert.equal(app.$('#participant-invitation-email').value,'');
    assert.equal(app.$('#participant-invitations-list').textContent,'');
    assert.equal(app.$('#review-center-button').hidden,true);
  });
  console.log(`\n${passed} reviewer invitation frontend checks passed.`);
})().catch(error => {console.error(error);process.exitCode=1;});
