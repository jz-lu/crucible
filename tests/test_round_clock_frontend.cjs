const assert = require('node:assert/strict');
const vm = require('node:vm');
const {createApp, flush} = require('./frontend-dom.cjs');
const user = {id: 'alice', handle: 'alice'};
const admitted = {admitted: true, reason: null};
const profile = {id: 'level-1', instance_size: 1, parameter_bits: 1, stage_number: 1,
  shared_secret_bytes: 32, parameters: {}, encoding: {shared_secret_bytes: 32}, correctness: {}};
const scheme = {id: 'fixture', version: '2', name: 'Fixture KEM', profiles: [profile],
  next_profile_id: profile.id, protocol: {}, generation_admission: admitted, size_parameter: {meaning: 'Fixture'}};
const challengeRoute = '#challenge/fixture/2?profile=level-1&view=challenge';
const deferred = () => { let resolve; const promise = new Promise(yes => { resolve = yes; }); return {promise, resolve}; };
const posts = app => app.requests.filter(request => request.options.method === 'POST');
async function boot({selected = scheme, route = '#scheme/fixture/2', pendingSession = null} = {}) {
  const server = {roundId: 1000, second: 1200, sessionGate: pendingSession, allowed: true};
  server.envelope = payload => ({server_time: server.roundId * 3600 + server.second,
    round: {id: server.roundId, starts_at: server.roundId * 3600, ends_at: (server.roundId + 1) * 3600}, ...payload});
  server.session = () => server.envelope({user, csrf_token: 'fixture-csrf',
    access: {mode: 'beta', allowed: server.allowed, status: server.allowed ? 'active' : 'revoked'}});
  const app = await createApp({hash: route, responder: (url) => {
    if (url.pathname === '/api/session') return server.sessionGate?.promise || server.session();
    if (url.pathname === '/api/schemes') return server.envelope({schemes: [selected]});
    if (url.pathname === '/api/protocol/benchmarks') return server.envelope({method: {id: 'fixture-timings'}, report: null});
    if (url.pathname === '/api/leaderboard') return server.envelope({entries: []});
    if (url.pathname === '/api/challenges') return server.envelope({challenge: null, generation_admission: admitted,
      round_started: false, round_started_round_id: server.roundId});
  }});
  return {app, server};
}
let passed = 0;
async function test(name, run) { await run(); console.log('PASS ' + name); passed++; }
(async () => {
  await test('scheme overview has no round timer and does not read or issue an instance', async () => {
    const {app} = await boot();
    assert.equal(app.document.querySelector('#overview-clock'), null);
    assert.equal(app.document.querySelector('#overview-countdown'), null);
    assert.doesNotMatch(app.$('#overview-workspace').textContent, /Round ends in/);
    assert.equal(app.$('#countdown').textContent, '40:00');
    assert.equal(app.document.querySelectorAll('#countdown').length, 1);
    assert.equal(app.$('#scheme-clock').closest('[aria-live]'), null, 'The per-second display must not announce every tick');
    assert.equal(app.requests.filter(request => request.url.pathname === '/api/challenges').length, 0);
    assert.equal(posts(app).length, 0);
  });
  await test('the challenge timer uses the server deadline beside the level controls and hides on records', async () => {
    const {app, server} = await boot({route:challengeRoute});
    server.second = 3590;
    app.sandbox.absorbClock(server.envelope({}));
    assert.equal(app.$('#countdown').textContent, '00:10');
    assert.equal(app.$('#countdown').classList.contains('urgent'), true);
    assert.match(app.$('#countdown').getAttribute('aria-label'), /10 seconds until the challenge round resets/);
    const clock=app.$('#scheme-clock'), back=app.$('#scheme-back');
    assert.equal(clock.parentElement,back.parentElement);
    assert.ok(clock.parentElement.children.indexOf(clock)<clock.parentElement.children.indexOf(back));
    const colon=app.$('#countdown-separator');
    server.second=3591;app.sandbox.absorbClock(server.envelope({}));
    assert.equal(app.$('#countdown-separator'),colon);assert.equal(colon.classList.contains('is-ticking'),true);
    assert.equal(app.$('#scheme-clock').hidden, false);
    await app.navigate(challengeRoute.replace('view=challenge','view=leaderboard'));
    assert.equal(clock.hidden,true);
    await app.navigate(challengeRoute);assert.equal(clock.hidden,false);
    assert.equal(posts(app).length, 0, 'Following View challenges remains a read-only navigation');
  });
  await test('at zero the clock waits for a confirmed new round instead of inventing a new hour or generating', async () => {
    const {app, server} = await boot();
    const gate = deferred(); server.sessionGate = gate;
    server.second = 3600;
    app.sandbox.absorbClock(server.envelope({}));
    await flush();
    assert.equal(app.$('#countdown').textContent, '00:00');
    assert.equal(posts(app).length, 0);
    server.roundId++; server.second = 1200; server.sessionGate = null;
    gate.resolve(server.session()); await flush();
    assert.equal(app.$('#countdown').textContent, '40:00');
    assert.equal(app.$('#countdown').classList.contains('urgent'), false);
    assert.equal(posts(app).length, 0);
  });
  await test('pending access never displays a live countdown or requests private data', async () => {
    const gate = deferred(), {app, server} = await boot({pendingSession: gate});
    assert.equal(app.$('#countdown').textContent, '—:—');
    assert.deepEqual(app.requests.map(request => request.url.pathname), ['/api/session']);
    server.allowed = false; gate.resolve(server.session()); await flush();
    assert.equal(app.document.querySelector('#overview-clock'),null);
    assert.equal(posts(app).length, 0);
  });
  await test('missing round and revoked access clear a previously displayed countdown', async () => {
    const {app, server} = await boot();
    vm.runInContext('state.round = null', app.sandbox);
    app.sandbox.updateClock();
    assert.equal(app.$('#countdown').textContent, '—:—');
    app.sandbox.absorbClock(server.envelope({}));
    assert.equal(app.$('#countdown').textContent, '40:00');
    server.allowed = false; app.sandbox.setSession(server.session());
    app.sandbox.updateClock();
    assert.equal(app.$('#countdown').textContent, '—:—');
  });
  await test('unavailable, archived and empty releases do not advertise an actionable round deadline', async () => {
    const unavailable = {...scheme, generation_admission: {admitted: false, reason: 'release_not_admitted'}};
    const archived = {...scheme, version: '1', generation_admission: {admitted: false, reason: 'archived_release'}};
    for (const options of [{selected: unavailable},
      {selected: {...scheme, previous_releases: [archived]}, route: '#scheme/fixture/1'},
      {selected: {...scheme, profiles: [], next_profile_id: null}}]) {
      const {app} = await boot(options);
      assert.equal(app.document.querySelector('#overview-clock'),null);
      assert.equal(posts(app).length, 0);
    }
  });
  await test('a submission keeps its exact deadline through round rollover and a pending retry keeps its exact target', async () => {
    const {app, server} = await boot();
    const original = {id: 'old-instance', round_id: server.roundId, ends_at: server.roundId * 3600 + 1300,
      status: 'open', public: {encoding: {shared_secret_bytes: 32}}};
    app.sandbox.exactInstance = original;
    vm.runInContext('state.submissionChallenge = exactInstance', app.sandbox);
    app.$('#submission-dialog').showModal();
    app.sandbox.updateClock();
    assert.equal(app.$('#submission-time').textContent, '01:40 until this instance closes');
    assert.equal(app.$('#countdown').textContent, '40:00');
    assert.equal(app.$('#submit-answer').disabled, false);
    server.roundId++; server.second = 1;
    app.sandbox.absorbClock(server.envelope({}));
    assert.equal(app.$('#countdown').textContent, '59:59');
    assert.equal(app.$('#submission-time').textContent, 'This instance has closed.');
    assert.equal(app.$('#submit-answer').disabled, true);
    assert.match(app.$('#submission-error').textContent, /draft is kept/);
    vm.runInContext("state.pendingAttempt = {challengeId:'old-instance',payload:{candidate:'frozen',idempotency_key:'one-answer'}}", app.sandbox);
    const pending = vm.runInContext('JSON.stringify(state.pendingAttempt)', app.sandbox);
    app.sandbox.updateClock();
    assert.equal(app.$('#submit-answer').disabled, false);
    assert.match(app.$('#submission-time').textContent, /closed.*original answer’s receipt/);
    app.$('#submission-dialog').close();
    await app.sandbox.openSubmission();
    assert.equal(vm.runInContext('state.submissionChallenge.id', app.sandbox), 'old-instance');
    assert.equal(vm.runInContext('JSON.stringify(state.pendingAttempt)', app.sandbox), pending);
    assert.equal(app.$('#submit-answer').textContent, 'Retry the same answer →');
    assert.equal(posts(app).length, 0);
    vm.runInContext('state.round = null', app.sandbox);
    app.sandbox.updateClock();
    assert.match(app.$('#submission-time').textContent, /closed.*original answer’s receipt/);
  });
  console.log(`\n${passed} shared round-clock checks passed.`);
})().catch(error => { console.error(error); process.exitCode = 1; });
