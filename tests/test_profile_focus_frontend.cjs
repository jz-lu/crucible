const assert = require('node:assert/strict');
// Scope dynamic profile classes away from the inert initial-access preview.
const profileElement = (app, selector) => selector.startsWith('.')
  ? app.$('#person-content').querySelector(selector) : app.$(selector);
const {createApp} = require('./frontend-dom.cjs');

const user = {id: 'owner', handle: 'alpha'};
const record = (id, scheme = 'fixture') => ({scheme_id: scheme, scheme_name: scheme,
  scheme_version: '1', profile_id: 'level-1', tier: 1, place: 1, submission_id: id,
  received_at: 100, is_current: true, scoring_eligible: true, score: {total: 10}});
const profile = () => ({handle: 'alpha', points: 20, accepted_proposal_count: 0,
  score_breakdown: {progress: 20}, records: [record('one'), record('two', 'other')],
  first_records: [record('one'), record('two', 'other')],
  recent_recoveries: [record('one'), record('two', 'other')]});
const schemes = ['fixture', 'other'].map(id => ({id, version: '1', name: id,
  profiles: [{id: 'level-1', instance_size: 1}], next_profile_id: 'level-1'}));
const deferred = () => {let resolve; const promise = new Promise(done => {resolve = done;}); return {promise, resolve};};

async function boot() {
  let data = profile(), pending = null;
  const app = await createApp({schemes, user, hash: '#person/alpha', responder: (url, options, envelope) => {
    if (url.pathname === '/api/people/alpha') return pending?.promise || envelope({person: data});
  }});
  return {app, change: update => {data = {...data, ...update};}, hold: () => (pending = deferred()),
    refresh: () => app.sandbox.loadPerson('alpha', {preserve: true})};
}

let passed = 0;
async function test(name, run) {await run(); passed++; console.log('PASS ' + name);}
(async () => {
  await test('changed points preserve focus and disclosure state for each profile summary', async () => {
    for (const selector of ['#first-records', '#personal-records', '#recent-solves']) {
      const {app, change, refresh} = await boot();
      const section = profileElement(app, selector); section.open = true;
      const old = section.querySelector('summary'); old.focus();
      change({points: 25}); await refresh();
      const next = profileElement(app, selector);
      assert.ok(next !== section, 'Changed data really replaced the section');
      assert.equal(next.open, true);
      assert.ok(app.document.activeElement === next.querySelector('summary'), 'Focus follows the same summary');
    }
  });
  await test('receipt focus follows identity when records reorder in all three lists', async () => {
    for (const [selector, field] of [['#first-records', 'first_records'], ['#personal-records', 'records'], ['#recent-solves', 'recent_recoveries']]) {
      const {app, change, refresh} = await boot();
      const section = profileElement(app, selector); section.open = true;
      section.querySelectorAll('[data-submission-id]')[1].focus();
      change({[field]: [record('two', 'other'), record('one')]}); await refresh();
      const buttons = profileElement(app, selector).querySelectorAll('[data-submission-id]');
      assert.ok(app.document.activeElement === buttons[0], 'Focus follows the receipt, not its old row');
      assert.equal(app.document.activeElement.dataset.submissionId, 'two');
    }
  });
  await test('a removed receipt falls back to its own disclosure summary', async () => {
    const {app, change, refresh} = await boot();
    app.$('#personal-records').open = true;
    app.$('#personal-records').querySelector('[data-submission-id]').focus();
    change({records: [record('two', 'other')]}); await refresh();
    assert.ok(app.document.activeElement === app.$('#personal-records').querySelector('summary'));
    assert.equal(app.$('#personal-records').open, true);
  });
  await test('profile scheme links retain focus by destination after a reorder', async () => {
    const {app, change, refresh} = await boot();
    app.$('#personal-records').open = true;
    app.$('#personal-records').querySelectorAll('a')[1].focus();
    change({records: [record('two', 'other'), record('one')]}); await refresh();
    assert.ok(app.document.activeElement === app.$('#personal-records').querySelector('a'));
    assert.equal(app.document.activeElement.href, '#scheme/other/1');
  });
  await test('a focused receipt falls back to the profile workspace when its entire disclosure is removed', async () => {
    for (const selector of ['#first-records', '#personal-records', '#recent-solves']) {
      const {app, change, refresh} = await boot();
      const section = profileElement(app, selector); section.open = true;
      const receipt = section.querySelector('[data-submission-id]'); receipt.focus();
      assert.ok(app.document.activeElement === receipt);
      // A reviewer has no achievement disclosures, even while an old record
      // projection is present in the response. There is no summary to restore.
      change({score_status: 'reviewer', rank: null, points: 0}); await refresh();
      assert.equal(receipt.isConnected, false);
      assert.equal(app.$('#person-content').querySelector(selector), null);
      assert.ok(app.document.activeElement === app.$('#person-workspace'));
      assert.equal(app.$('#person-content').querySelector('.inline-error'), null);
    }
  });
  await test('becoming a reviewer removes achievements without leaving focus or an error behind', async () => {
    for (const selector of ['#person-leaderboard-rank', '#first-records', '#personal-records', '#recent-solves']) {
      const {app, change, refresh} = await boot();
      const control = profileElement(app, selector);
      (control.querySelector('summary') || control).focus();
      change({score_status:'reviewer', rank:null, points:0}); await refresh();
      assert.equal(app.$('#person-content').querySelector('#person-leaderboard-rank'), null);
      assert.equal(app.$('#person-content').querySelector('.person-points-stat'), null);
      assert.equal(app.$('#person-content').querySelector('.person-section'), null);
      assert.equal(app.$('#person-content').querySelector('.person-proposals-stat'), null);
      assert.equal(app.$('#person-content').querySelector('.person-role-stat').querySelector('dd').textContent, 'Reviewer');
      assert.ok(app.document.activeElement === app.$('#person-workspace'));
      assert.equal(app.$('#person-content').querySelector('.inline-error'), null);
    }
  });
  await test('moving focus outside the profile during a read prevents focus restoration', async () => {
    const {app, hold, refresh} = await boot();
    app.$('#personal-records').querySelector('summary').focus();
    const pending = hold(), request = refresh();
    const outside = app.$('#history-button'); outside.focus();
    pending.resolve(app.envelope({person: {...profile(), points: 25}})); await request;
    assert.ok(app.document.activeElement === outside);
  });
  await test('a dialog opened during a read keeps its focus', async () => {
    const {app, hold, refresh} = await boot();
    app.$('#personal-records').querySelector('summary').focus();
    const pending = hold(), request = refresh();
    const dialog = app.$('#recovery-dialog'); dialog.showModal();
    const close = dialog.querySelector('[data-close]'); close.focus();
    pending.resolve(app.envelope({person: {...profile(), points: 25}})); await request;
    assert.equal(dialog.open, true); assert.ok(app.document.activeElement === close);
  });
  await test('unchanged data preserves the original DOM and focused control', async () => {
    const {app, refresh} = await boot();
    const section = app.$('#personal-records'), summary = section.querySelector('summary');
    section.open = true; summary.focus(); await refresh();
    assert.ok(app.$('#personal-records') === section);
    assert.ok(app.document.activeElement === summary);
  });
  console.log(`${passed} profile-focus regression checks passed.`);
})().catch(error => {console.error(error); process.exitCode = 1;});
