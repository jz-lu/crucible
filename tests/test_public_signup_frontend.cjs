const assert = require('node:assert/strict');
const {createApp, flush} = require('./frontend-dom.cjs');
const token = 'crs_' + 'a'.repeat(43);
const signup = {url:'http://127.0.0.1:8000/#signup?token=' + token, expires_at:Date.now()/1000 + 86400};
const access = status => ({mode:'beta',status,allowed:status === 'active'});
const user = {id:'pending-user',handle:'pending'};
let passed = 0;
async function test(name, run) { await run(); console.log('PASS ' + name); passed++; }
function make(overrides={}) {
  const status = overrides.status || 'anonymous';
  const payload = {user:status === 'anonymous' ? null : user, access:access(status), csrf_token:'csrf',
    public_signup:Object.hasOwn(overrides,'signup') ? overrides.signup : signup};
  return createApp({user:payload.user, hash:overrides.hash || '#home', responder:(url, options, envelope) => {
    if (url.pathname === '/api/session') return envelope(payload);
    if (url.pathname === '/api/access/signup-links/inspect') return {status:'available', label:'Public signup',expires_at:signup.expires_at,single_use:false};
  }});
}
(async () => {
  await test('Join reuses email verification without asking for an invitation', async () => {
    const app = await make();
    assert.equal(app.$('#access-title').textContent,'Open beta');
    assert.equal(app.document.title,'Open beta — Crucible');
    assert.equal(app.$('#access-request-join').hidden,true);
    assert.equal(app.$('#access-create-account').textContent,'Join');
    app.$('#access-create-account').click(); await flush();
    assert.equal(app.location.hash,'#signup?token=' + token);
    assert.equal(app.$('#auth-title').textContent,'Join Crucible');
    assert.equal(app.$('#auth-signup-form').hidden,false);
    assert.equal(app.requests.some(r=>r.url.pathname === '/api/schemes'),false);
    assert.equal(app.requests.some(r=>r.url.pathname === '/api/access/signup-links/inspect'),false);
    assert.match(app.$('#auth-description').textContent,/create your account.*code after that/);
  });
  await test('a redeemed email leads to sign-in without creating or verifying another account', async () => {
    const app = await make();
    const original = app.sandbox.fetch;
    app.sandbox.fetch = (path, options) => path === '/api/access/signup-links/invitations'
      ? Promise.resolve({ok:false,status:410,json:async()=>({detail:{code:'invitation_redeemed',message:'Already used.'}})})
      : original(path, options);
    app.$('#access-create-account').click(); await flush();
    app.$('#auth-signup-form').reportValidity = () => true;
    app.$('#auth-signup-email').value = 'returning@example.org';
    app.$('#auth-signup-form').dispatchEvent({type:'submit'}); await flush();
    assert.equal(app.$('#auth-title').textContent,'Welcome back');
    assert.equal(app.$('#auth-signup-form').hidden,true);
    assert.equal(app.$('#auth-form').hidden,false);
    assert.equal(app.$('#auth-signup-submit').disabled,false);
    assert.equal(app.requests.some(r=>['/api/auth/register','/api/access/invitations/verify/start'].includes(r.url.pathname)),false);
  });
  await test('a public link revoked after session discovery still fails closed at issuance', async () => {
    const app = await make();
    const original = app.sandbox.fetch;
    app.sandbox.fetch = (path, options) => path === '/api/access/signup-links/invitations'
      ? Promise.resolve({ok:false,status:410,json:async()=>({detail:{code:'invitation_unavailable',message:'This signup link is no longer available.'}})})
      : original(path, options);
    app.$('#access-create-account').click(); await flush();
    app.$('#auth-signup-form').reportValidity = () => true;
    app.$('#auth-signup-email').value = 'new@example.org';
    app.$('#auth-signup-form').dispatchEvent({type:'submit'}); await flush();
    assert.match(app.$('#auth-signup-error').textContent,/no longer available/);
    assert.equal(app.$('#auth-signup-submit').disabled,false);
    assert.equal(app.requests.some(r=>r.url.pathname === '/api/auth/register'),false);
  });
  await test('separately shared signup links retain server inspection', async () => {
    const app = await make({hash:'#signup?token=crs_' + 'b'.repeat(43)});
    await flush();
    assert.equal(app.requests.filter(r=>r.url.pathname === '/api/access/signup-links/inspect').length,1);
    assert.equal(app.$('#auth-signup-form').hidden,false);
  });
  await test('old request entry points lead to public Join during the window', async () => {
    const app = await make({hash:'#request-to-join'}); await flush();
    assert.equal(app.location.hash,'#signup?token=' + token);
    assert.equal(app.$('#join-request-dialog').open,false);
    assert.equal(app.$('#auth-signup-form').hidden,false);
  });
  await test('a pending account can verify an email through the public window', async () => {
    const app = await make({status:'pending'});
    app.$('#access-resume').click(); await flush();
    assert.equal(app.$('#auth-signup-form').hidden,false);
  });
  await test('closed, expired and malformed discovery preserve invitation-only access', async () => {
    for (const data of [null,{...signup,expires_at:0},{...signup,url:'https://elsewhere.invalid/#signup?token='+token},
      {...signup,url:'http://127.0.0.1:8000/unrelated#signup?token='+token}, {...signup,url:'javascript:alert(1)'}]) {
      const app = await make({signup:data});
      assert.equal(app.$('#access-title').textContent,'Private beta');
      assert.equal(app.$('#access-request-join').hidden,false);
      app.$('#access-create-account').click(); await flush();
      assert.equal(app.$('#auth-invitation-form').hidden,false);
    }
  });
  await test('revoked and suspended accounts never get Join controls', async () => {
    for (const status of ['revoked','suspended']) {
      const app = await make({status});
      assert.equal(app.$('#access-title').textContent,'Access unavailable');
      assert.equal(app.$('#access-auth-actions').hidden,true);
      assert.equal(app.$('#access-request-join').hidden,true);
      assert.equal(app.$('#access-resume').hidden,true);
    }
  });
  await test('refreshed closed-window discovery restores the request link', async () => {
    const app = await make();
    app.sandbox.setSession(app.envelope({user:null,access:access('anonymous'),public_signup:null,csrf_token:'csrf'}));
    await flush();
    assert.equal(app.$('#access-title').textContent,'Private beta');
    assert.equal(app.document.title,'Private beta — Crucible');
    assert.equal(app.$('#access-request-join').hidden,false);
    assert.equal(app.$('#access-create-account').textContent,'Create an account');
  });
  console.log(passed + ' public signup frontend checks passed.');
})().catch(error=>{ console.error(error); process.exitCode=1; });
