const assert = require('node:assert/strict');
const vm = require('node:vm');
const {createApp, flush} = require('./frontend-dom.cjs');
const users = Object.fromEntries(['alice','bob','carol'].map(handle => [handle, {id:handle + '-id',handle}]));
const profile = handle => ({handle,points:0,accepted_proposal_count:0,records:[],recent_recoveries:[],researcher_profile:null});
const state = app => vm.runInContext('state', app.sandbox);
const deferred = () => {let resolve;const promise = new Promise(done => {resolve=done;});return {promise,resolve};};

async function fixture({hash='#person/alice',actor='alice'}={}) {
  let current = actor, held = null;
  const app = await createApp({schemes:[],user:users[actor] || null,hash,responder:(url,options,envelope)=>{
    if (url.pathname === '/api/auth/login') current = JSON.parse(options.body).handle;
    if (url.pathname === '/api/auth/logout') current = null;
    if (['/api/session','/api/auth/login','/api/auth/logout'].includes(url.pathname)) return envelope({
      user:users[current] || null,csrf_token:'csrf-' + current,access:{mode:'beta',allowed:Boolean(current),status:current?'active':'anonymous'}});
    if (url.pathname.startsWith('/api/people/')) {
      const handle = decodeURIComponent(url.pathname.split('/').at(-1));
      if (held?.handle === handle) {const response=held.response;held=null;return response.promise;}
      return envelope({person:profile(handle)});
    }
  }});
  return {app,switchTo:actor=>{current=actor;},holdProfile:handle=>{const response=deferred();held={handle,response};return response;}};
}
async function login(app, handle) {
  app.sandbox.openAuth(app.$('#access-sign-in'));
  app.$('#auth-handle').value=handle;app.$('#auth-password').value='Synthetic fixture password';
  app.$('#auth-form').dispatchEvent({type:'submit'});await flush();
  assert.equal(state(app).user.handle,handle);
}
let passed=0;
async function test(name,run){await run();passed++;console.log('PASS '+name);}
(async()=>{
  await test('logging out of your profile then signing in as another account opens Home and updates the account link',async()=>{
    const {app}=await fixture();
    assert.equal(app.$('#person-title').textContent,'alice');
    await app.sandbox.logout();
    assert.equal(app.$('#person-content').textContent,'');
    assert.equal(app.$('#person-workspace').hidden,true);
    await login(app,'bob');
    assert.equal(app.location.hash,'#home');
    assert.equal(app.$('#person-workspace').hidden,true);
    assert.equal(app.$('#account-handle').getAttribute('href'),'#person/bob');
    await app.navigate('#person/bob');
    assert.equal(app.$('#person-title').textContent,'bob');
    assert.equal(app.$('#account-handle').getAttribute('aria-current'),'page');
    assert.equal(app.$('#edit-researcher-profile').hidden,false);
  });
  await test('a signed-out profile reload signs in to Home with the new account link',async()=>{
    const original=await fixture();await original.app.sandbox.logout();
    const {app}=await fixture({actor:null,hash:original.app.location.hash});
    assert.equal(app.$('#person-workspace').hidden,true);
    await login(app,'bob');
    assert.equal(app.location.hash,'#home');
    assert.equal(app.$('#person-workspace').hidden,true);
    assert.equal(app.$('#account-handle').getAttribute('href'),'#person/bob');
  });
  await test('signing in from another researcher opens Home and leaves explicit profile navigation available',async()=>{
    const {app}=await fixture({hash:'#person/carol'});
    await app.sandbox.logout();await login(app,'bob');
    assert.equal(app.location.hash,'#home');
    await app.navigate('#person/carol');
    assert.equal(app.location.hash,'#person/carol');
    assert.equal(app.$('#person-title').textContent,'carol');
    assert.equal(app.$('#edit-researcher-profile').hidden,true);
    assert.equal(app.$('#account-handle').getAttribute('href'),'#person/bob');
  });
  await test('the self-profile alias resolves on an authenticated reload while provider sign-in returns Home',async()=>{
    const {app}=await fixture({actor:'bob',hash:'#person'});
    assert.equal(app.location.hash,'#person/bob');
    await app.navigate('#about');await app.sandbox.finishAuthentication('#person');await flush();
    assert.equal(app.location.hash,'#home');
    assert.equal(app.$('#person-workspace').hidden,true);
    assert.equal(app.$('#account-handle').getAttribute('href'),'#person/bob');
  });
  await test('an anonymous self-profile alias on an open site has a valid home destination',async()=>{
    const app=await createApp({schemes:[],hash:'#person'});
    assert.equal(app.location.hash,'#home');
    assert.equal(app.$('#global-message').hidden,true);
  });
  await test('a session change in another tab follows your profile and rejects the previous account response',async()=>{
    const f=await fixture(),{app}=f,held=f.holdProfile('alice');
    const oldRead=app.sandbox.loadPerson('alice',{preserve:true});await flush();
    f.switchTo('bob');await app.sandbox.synchronizeSession();await flush();
    assert.equal(app.location.hash,'#person/bob');
    assert.equal(app.$('#person-title').textContent,'bob');
    held.resolve(app.envelope({person:{...profile('alice'),researcher_profile:{affiliation:'Old account metadata'}}}));
    await oldRead;await flush();
    assert.equal(app.$('#person-title').textContent,'bob');
    assert.doesNotMatch(app.$('#person-workspace').textContent,/Old account metadata/);
  });
  console.log(passed+' profile account-switch checks passed.');
})().catch(error=>{console.error(error);process.exitCode=1;});
