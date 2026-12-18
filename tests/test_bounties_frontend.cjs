// Synthetic records test the production component; no fixtures ship as assets.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const crypto = require('node:crypto');
const {parseHTML, flush} = require('./frontend-dom.cjs');
const id = '11111111-1111-4111-8111-111111111111';
const second = '22222222-2222-4222-8222-222222222222';
const note = '33333333-3333-4333-8333-333333333333';
const hash = 'a'.repeat(64);
const pin = {note_id: note, revision: 2, content_sha256: hash};
const policy = {id: 'bounty-test-v1', status: 'ready', monthly_units: 10, proposal_cost_units: 1, boost_cost_units: 1, points_per_boost: 100, default_base_reward_points: 100};
const wallet = {available_units: 10, monthly_units: 10, policy_id: policy.id, policy_status: 'ready', pending_grant_units: 0, version: 1};
function task(identifier = id, more = {}) {
  const terms = {title: 'Reproduce a bounded result', summary: 'A synthetic test brief.', background_tags: ['Reproduction'], scope: 5, completion_criteria: 'Reproduce the specified outcome.', verification_plan: 'Independent comparison of exact outputs.', source_notes: [pin]};
  return {id: identifier, ...terms, terms, status: 'open', version: 1, terms_sha256: hash, owner: {id: second, handle: 'poster'}, reward_points: 100, pending_claim_count: 0,
    capabilities: {edit: false, request_admission: false, withdraw: false, boost: true, submit: true, review_admission: false}, submissions: [], decisions: [], award: null, ...more};
}
const deferred = () => {let resolve, reject; const promise = new Promise((yes, no) => {resolve = yes; reject = no;}); return {promise, resolve, reject};};
function fixture({responder, reviewOnly = false} = {}) {
  const document = parseHTML('<body><section id="host" class="nb-root nb-bounties-panel"></section></body>');
  const proto = Object.getPrototypeOf(document.createElement('input'));
  for (const name of ['name', 'type']) if (!Object.getOwnPropertyDescriptor(proto, name)) Object.defineProperty(proto, name, {get() {return this.getAttribute(name) || '';}, set(value) {this.setAttribute(name, value);}});
  const listeners = new Map();
  const window = {location: {href: 'https://crucible.example/'}, navigator: {}, addEventListener(name, fn) {listeners.set(name, [...(listeners.get(name) || []), fn]);}, removeEventListener(name, fn) {listeners.set(name, (listeners.get(name) || []).filter(item => item !== fn));}};
  let current = true, routed = Promise.resolve(), model;
  const requests = [], routes = [];
  const sandbox = vm.createContext({window, document, URL, URLSearchParams, TextEncoder, crypto, setTimeout, clearTimeout, structuredClone});
  for (const file of ['bounties-api.js', 'bounties.js']) vm.runInContext(fs.readFileSync('web/notebook/' + file, 'utf8'), sandbox, {filename: file});
  const api = async (path, body, options) => {
    const url = new URL(path, window.location.href); requests.push({path, url, body, options});
    const custom = responder?.(url, body, requests);
    if (custom !== undefined) return custom;
    if (url.pathname === '/api/me/bounty-allowance') return {allowance: wallet, policy};
    if (url.pathname === '/api/bounties' || url.pathname === '/api/bounties/review-queue') return {bounties: [task()], pagination: {offset: Number(url.searchParams.get('offset')), limit: 6, has_more: false}, policy};
    if (url.pathname === '/api/bounties/' + id) return {bounty: task(), policy};
    throw Error('Unexpected test API call: ' + path);
  };
  const client = window.CrucibleBountyAPI.createClient(api, () => current);
  const host = document.querySelector('#host');
  model = window.CrucibleBounties.mount(host, {client, current: () => current, canWarm: () => false, reviewOnly,
    navigate(route) {routes.push(route); routed = model.show(new URLSearchParams(route.split('?')[1]));}});
  return {window, document, host, requests, routes, model, client, api, listeners,
    show: query => model.show(new URLSearchParams(query)), routed: () => routed,
    revoke() {current = false; model.destroy();}, close() {model.destroy();}};
}
const button = (host, text) => host.querySelectorAll('button').find(node => node.textContent === text);
function click(host, text) {const node = button(host, text); assert.ok(node, text); node.click(); return node;}
function fill(host, name, value) {const input = host.querySelector('[name="' + name + '"]'); assert.ok(input, name); input.value = value; input.dispatchEvent({type: 'input'}); return input;}
const submit = (host, submitter) => host.querySelector('form').dispatchEvent({type: 'submit', submitter, preventDefault() {}});
function sourceNote(identifier = note, number = 1, more = {}) {
  const revision = more.revision || 2, digest = more.content_sha256 || hash;
  return {id: identifier, number, revision, content_sha256: digest, publication_status: 'approved',
    revisions: [{revision, content_sha256: digest, content: {title: more.title || 'Alpha source note', claim: 'A synthetic source.', tags: []}}], ...more};
}
const sourceOptions = f => f.host.querySelectorAll('[role="option"]');
const sourceTags = f => f.host.querySelectorAll('.bty-source-id').map(node => node.textContent);
function focusSources(f) { const input = f.host.querySelector('[name="bounty-sources"]'); input.focus(); input.dispatchEvent({type: 'focus'}); return input; }
const searchPause = () => new Promise(resolve => setTimeout(resolve, 210));
let passed = 0, complete = false;
async function test(name, run) {await run(); console.log('PASS ' + name); passed++;}
process.once('beforeExit', () => {if (!complete && !process.exitCode) {console.error('Bounty checks did not finish'); process.exitCode = 1;}});
(async () => {
  await test('reviewer closure is explicit, retryable and separate from a private review', async () => {
    let writes=0;
    const closed=task(id,{status:'closed',version:2,closure:{id:'closure',reason:'The task has become obsolete.',created_at:100},capabilities:{close:false,submit:false,boost:false}});
    let value=task(id,{capabilities:{close:true,submit:true},pending_claim_count:1});
    const f=fixture({reviewOnly:true,responder:(url,body)=>{
      if(url.pathname==='/api/bounties/'+id+'/closures'&&body){
        value=closed;
        if(++writes===1)return Promise.reject(Object.assign(Error('Receipt lost'),{status:0}));
        return {bounty:closed,policy};
      }
      if(url.pathname==='/api/bounties/'+id)return{bounty:value,policy};
    }});
    try{
      await f.show('phase=active');
      assert.equal(f.requests.find(row=>row.url.pathname==='/api/bounties/review-queue').url.searchParams.get('kind'),'active');
      f.host.querySelector('.bty-management-row').click();await f.routed();
      click(f.host,'Close bounty');
      assert.match(f.host.textContent,/1 unresolved submission.*no award/);
      fill(f.host,'closure-reason','The task has become obsolete.');submit(f.host);await flush();
      assert.match(f.host.textContent,/Retry the same request/);
      await f.show('phase=active');await f.show('phase=active&bounty='+id);
      assert.match(f.host.textContent,/Why this bounty was closed/);
      click(f.host,'Resolve closure request');submit(f.host);await flush();await f.routed();
      const attempts=f.requests.filter(row=>row.url.pathname.endsWith('/closures'));
      assert.equal(attempts.length,2);assert.deepEqual(attempts[0].body,attempts[1].body);
      assert.equal(attempts[0].body.expected_version,1);
      assert.match(f.host.querySelector('.bty-closure').textContent,/Closed.*The task has become obsolete/);
      assert.equal(button(f.host,'Close bounty'),undefined);
    }finally{f.close();}
    const reader=fixture({responder:url=>url.pathname==='/api/bounties/'+id?{bounty:closed,policy}:undefined});
    try{
      await reader.show('status=past&bounty='+id);
      assert.match(reader.host.querySelector('.bty-closure').textContent,/The task has become obsolete/);
      assert.equal(button(reader.host,'Close bounty'),undefined);
      assert.equal(button(reader.host,'Submit a solution'),undefined);
      assert.equal(button(reader.host,'Boost this bounty'),undefined);
      assert.ok(button(reader.host,'← Past bounties'));
    }finally{reader.close();}
  });
  await test('an existing solution has an adjacent explanation and opens its review instead of another form', async () => {
    const own={id:second,claim:'solution',status:'pending',author:{id:note,handle:'solver'},contribution_note:pin};
    const value=task(id,{your_submission:own,submissions:[own],submit_blocked_reason:'awaiting_review',
      capabilities:{submit:false,boost:false}});
    const f=fixture({responder:url=>url.pathname==='/api/bounties/'+id?{bounty:value,policy}:undefined});
    try {
      await f.show('bounty='+id);
      assert.equal(button(f.host,'Submit a solution'),undefined);
      const notice=f.host.querySelector('.bty-submission-notice');
      assert.ok(notice,f.host.textContent);
      assert.match(notice.textContent,/Your solution is awaiting review/);
      assert.equal(notice.children[0].tagName,'P');
      assert.equal(button(f.host,'Solution already submitted').disabled,true);
      click(f.host,'View your solution');await f.routed();
      assert.match(f.routes.at(-1),/detail=contributions/);
      assert.equal(f.host.querySelectorAll('.bty-progress-item').length,1);
      await f.show('bounty='+id+'&detail=contribute');
      assert.equal(f.host.querySelector('.bty-contribution-form'),null);
      assert.match(f.host.textContent,/Your solution is awaiting review/);
      assert.equal(button(f.host,'Submissions').getAttribute('aria-pressed'),'true');
      assert.equal(f.requests.filter(row=>row.body).length,0);
    }finally{f.close();}
  });
  await test('Your solutions shows the solution decision while Your bounties keeps the task status', async () => {
    const submitted = {id:second,claim:'solution',status:'declined',note_title:'A complete proof of the claim'};
    const value = task(id,{your_submission:submitted,submissions:[{...submitted,author:{handle:'solver'},
      contribution_note:pin,explanation:'A proposed result.',capabilities:{read_reviews:true},
      pipeline_decision:{id:'decision',kind:'pipeline',decision:'declined',reason:'Please address the missing proof.'}}]});
    const f = fixture({responder:url=>url.pathname==='/api/bounties'?{bounties:[value],pagination:{offset:0,limit:6,has_more:false},policy}:
      url.pathname==='/api/bounties/'+id?{bounty:value,policy}:undefined});
    try {
      await f.show('status=mine');
      assert.equal(f.host.querySelector('.bty-management-status').textContent,'Active');
      assert.equal(f.requests.find(row=>row.url.pathname==='/api/bounties').url.searchParams.get('participation'),'proposed');
      click(f.host,'Your solutions'); await f.routed();
      assert.equal(f.requests.filter(row=>row.url.pathname==='/api/bounties').at(-1).url.searchParams.get('participation'),'solutions');
      assert.equal(f.host.querySelector('.bty-management-status').textContent,'Not accepted');
      assert.equal(f.host.querySelector('.bty-question-title').textContent,submitted.note_title);
      assert.equal(f.host.querySelector('.bty-management-context').textContent,'Bounty: '+value.title);
      assert.match(f.host.textContent,/Read feedback/);
      f.host.querySelector('.bty-management-row').click();await f.routed();
      assert.match(f.routes.at(-1),/detail=contributions/);
      assert.match(f.routes.at(-1),/status=solutions/);
      assert.ok(button(f.host,'← Your solutions'));
      assert.equal(f.host.querySelector('.bty-contribution-status').textContent,'Not accepted');
      assert.match(f.host.textContent,/Please address the missing proof/);
    } finally { f.close(); }
  });
  await test('withdrawn solutions have their own status filter after bounty closure', async () => {
    const value=task(id,{status:'closed',your_submission:{id:second,claim:'solution',status:'withdrawn'}});
    const f=fixture({responder:url=>url.pathname==='/api/bounties'?{bounties:[value],pagination:{offset:0,limit:6,has_more:false},policy}:undefined});
    try {
      await f.show('status=solutions');
      assert.equal(f.host.querySelector('.bty-management-status').textContent,'Withdrawn');
      const select=f.host.querySelector('[name="bounty-phase"]');
      assert.ok([...select.querySelectorAll('option')].some(option=>option.value==='withdrawn' && option.textContent==='Withdrawn'));
      select.value='withdrawn';select.dispatchEvent({type:'change'});await f.routed();
      const request=f.requests.filter(row=>row.url.pathname==='/api/bounties').at(-1);
      assert.equal(request.url.searchParams.get('participation'),'solutions');
      assert.equal(request.url.searchParams.get('phase'),'withdrawn');
      assert.equal(f.host.querySelector('.bty-management-status').textContent,'Withdrawn');
    } finally {f.close();}
  });
  await test('reviewers see pending claims in receipt order before compact history; participants see newest first', async () => {
    const old = {id:second,claim:'solution',status:'declined',author:{id:note,handle:'solver'},
      contribution_note:pin,explanation:'Earlier attempt.',capabilities:{read_reviews:true},
      pipeline_decision:{id:'decision',kind:'pipeline',decision:'declined',reason:'Earlier private feedback.'}};
    const latest = {...old,id:'new',status:'pending',explanation:'Revised evidence.',pipeline_decision:null,contribution_note_title:'Revised note title',
      contribution_note:{...pin,revision:3,content_sha256:'b'.repeat(64)}};
    const other={...latest,id:'other',author:{id:'another-person',handle:'another_solver'},capabilities:{read_reviews:false}};
    const value=task(id,{your_submission:{id:latest.id,claim:'solution',status:'pending'},submissions:[old,latest,other]});
    for(const reviewOnly of [false,true]) {
      const f=fixture({reviewOnly,responder:url=>url.pathname==='/api/bounties/'+id?{bounty:value,policy}:undefined});
      try {
        await f.show('status=mine&bounty='+id+'&detail=contributions');
        const rows=f.host.querySelectorAll('.bty-progress-item');
        assert.equal(rows.length,3);
        assert.match(f.host.querySelector('.bty-detail-heading').textContent,/Bounty: Active/);
        const ownRow=rows[reviewOnly?0:1];
        assert.match(rows[reviewOnly?1:0].textContent,/another_solver/);
        assert.match(ownRow.textContent,/Awaiting review.*solver.*Revision 3.*Revised evidence/);
        assert.equal(ownRow.querySelector('h3').textContent,reviewOnly?'Revised note titleRead submitted note':'Revised note title');
        assert.match(ownRow.querySelector('.bty-note-ref').getAttribute('href'),/revision=3&sha256=/);
        assert.doesNotMatch(ownRow.textContent,/Not accepted|Earlier private feedback/);
        assert.equal(Boolean(f.host.querySelector('.bty-submission-history-label')),reviewOnly);
        assert.doesNotMatch(f.host.textContent,/Your latest solution|Your earlier solution|Claimed solution/);
        assert.match(rows[2].textContent,/Not accepted.*Revision 2/);
        assert.match(rows[2].textContent,/Earlier private feedback/);
        assert.equal(value.submissions[0].id,old.id); // Rendering never mutates cached receipt order.
      } finally {f.close();}
    }
  });
  await test('another award closes the displayed review state without inventing a rejection', async () => {
    for(const [status,label] of [['pending','Not reviewed'],['qualified','Approved, no award'],['partial','Not reviewed']]) {
      const contribution={id:second,claim:status==='partial'?'partial':'solution',status,author:{id:note,handle:'solver'},
        contribution_note:pin,capabilities:{read_reviews:true},pipeline_decision:null};
      const value=task(id,{status:'completed',your_submission:contribution,submissions:[contribution],capabilities:{submit:false}});
      const f=fixture({responder:url=>url.pathname==='/api/bounties'?{bounties:[value],pagination:{offset:0,limit:6,has_more:false},policy}:
        url.pathname==='/api/bounties/'+id?{bounty:value,policy}:undefined});
      try{
        await f.show('status=solutions');
        const badge=f.host.querySelector('.bty-management-status');
        assert.match(badge.textContent,new RegExp(label));assert.equal(badge.classList.contains('nb-in-review'),false);
        assert.match(f.host.querySelector('.bty-management-explanation').textContent,/Another solution received the award/);
        f.host.querySelector('.bty-management-row').click();await f.routed();
        assert.equal(f.host.querySelector('.bty-contribution-status').textContent,label);
        assert.match(f.host.querySelector('.bty-contribution-explanation').textContent,/Another solution received/);
        if(status==='pending') assert.match(f.host.querySelector('.bty-contribution-explanation').textContent,/before this submission was reviewed/);
        if(status==='partial') assert.doesNotMatch(f.host.textContent,/Partial contribution|Historical partial/);
        assert.doesNotMatch(f.host.querySelector('.bty-progress-item').textContent,/Awaiting review|awaiting settlement|Not accepted/);
        assert.equal(contribution.status,status);
      }finally{f.close();}
    }
  });
  await test('private drafts offer deletion, retain one retry identity and disappear after the receipt', async () => {
    let attempts = 0, removed = false;
    const draft = task(id, {status:'draft',capabilities:{delete:true,edit:true,request_admission:true}});
    const f = fixture({responder:(url,body) => {
      if (url.pathname.endsWith('/deletions')) {
        attempts++; removed = true;
        if (attempts === 1) return Promise.reject(Object.assign(Error('Reply lost'),{status:0}));
        return {deleted:true,bounty_id:id,receipt:{action:'delete_draft',task_id:id,version:2}};
      }
      if (url.pathname === '/api/bounties/' + id) return {bounty:draft,policy};
      if (url.pathname === '/api/bounties') return {bounties:removed?[]:[draft],pagination:{offset:0,limit:6,has_more:false},policy};
    }});
    try {
      await f.show('status=mine&bounty=' + id);
      assert.equal(button(f.host,'Withdraw proposal'),undefined);
      click(f.host,'Delete draft');await flush();
      assert.match(f.host.textContent,/Linked notes are kept/);
      click(f.host,'Cancel');await flush();assert.equal(f.requests.filter(r=>r.body).length,0);
      click(f.host,'Delete draft');await flush();submit(f.host);await flush();
      assert.match(f.host.textContent,/Reply lost/);
      submit(f.host);await flush();await f.routed();
      assert.equal(attempts,2);assert.equal(f.host.querySelectorAll('.bty-card-open').length,0);
      const writes=f.requests.filter(r=>r.body);
      assert.deepEqual(writes[0].body,writes[1].body);
      assert.equal(writes[0].body.expected_version,1);
      assert.match(f.routes.at(-1),/#bounties\?status=mine$/);
    } finally {f.close();}
  });
  await test('deletion ignores a receipt for another bounty and clears cached reads only after verification',async()=>{
    const f=fixture({responder:(url,body)=>url.pathname.endsWith('/deletions')?{deleted:true,bounty_id:second,receipt:{action:'delete_draft',task_id:second,version:2}}:undefined});
    try {
      await f.client.detail(id);
      await assert.rejects(f.client.remove(id,{expected_version:1,idempotency_key:crypto.randomUUID()}),/receipt could not be verified/);
      assert.ok(f.client.cachedDetail(id));
    }finally{f.close();}
  });
  await test('solutions select a published owned note and preserve the exact pin on uncertain retry', async () => {
    let attempts = 0;
    let latest = task();
    const f = fixture({responder: (url, body) => {
      if (url.pathname === '/api/bounties/' + id) return {bounty:latest,policy};
      if (url.pathname === '/api/notebook/notes') {
        assert.equal(url.searchParams.get('scope'), 'mine');
        assert.equal(url.searchParams.get('include_curated'), 'false');
        return {notes: [sourceNote(), sourceNote(second, 2, {title: 'Unpublished idea', publication_status: 'private'})], next_after: null};
      }
      if (url.pathname.endsWith('/submissions')) {
        if (++attempts === 1) {
          latest=task(id,{version:2,capabilities:{submit:false},submit_blocked_reason:'awaiting_review'});
          return Promise.reject(Object.assign(Error('Reply lost'), {status: 0}));
        }
        return {bounty: task(), policy};
      }
    }});
    try {
      await f.show('bounty=' + id + '&detail=contribute');
      const input = f.host.querySelector('[name="contribution-note"]');
      assert.equal(input.tagName, 'INPUT'); assert.equal(input.getAttribute('role'), 'combobox');
      fill(f.host, 'contribution-explanation', 'Meets the completion criteria.');
      submit(f.host); await flush(); assert.match(f.host.textContent, /Choose your solution note/);
      assert.equal(f.requests.filter(r => r.body).length, 0);
      input.focus(); input.dispatchEvent({type: 'focus'}); await flush();
      const options = sourceOptions(f); assert.equal(options.length, 2); assert.equal(options[1].disabled, true);
      options[1].click(); assert.equal(input.dataset.noteSelected, 'false');
      options[0].click(); assert.equal(input.dataset.noteSelected, 'true');
      assert.equal(input.getAttribute('aria-expanded'), 'false');
      assert.deepEqual(sourceTags(f), ['Alpha source note']);
      submit(f.host); await flush(); assert.equal(input.disabled, true);
      await f.show('bounty='+id);
      await f.show('bounty='+id+'&detail=contribute');
      assert.ok(button(f.host,'Retry the same request'));
      submit(f.host); await flush(); await f.routed();
      const writes = f.requests.filter(r => r.url.pathname.endsWith('/submissions'));
      assert.equal(writes.length, 2); assert.deepEqual(writes[0].body, writes[1].body);
      assert.deepEqual(JSON.parse(JSON.stringify(writes[0].body.contribution_note)), pin);
    } finally {f.close();}
  });
  await test('a fresh solution uses current eligibility and preserves its draft through a definite version race', async () => {
    let latest=task(), attempts=0;
    const f=fixture({responder:(url,body)=>{
      if(url.pathname==='/api/bounties/'+id)return {bounty:latest,policy};
      if(url.pathname==='/api/notebook/notes')return {notes:[sourceNote()],next_after:null};
      if(url.pathname.endsWith('/submissions')) {
        if(++attempts===1) {
          assert.equal(body.expected_version,7);
          latest=task(id,{version:8});
          return Promise.reject(Object.assign(Error('This bounty changed. Read its current terms and retry deliberately.'),{status:409}));
        }
        assert.equal(body.expected_version,8);
        return {bounty:task(id,{version:9}),policy};
      }
    }});
    try {
      await f.show('bounty='+id+'&detail=contribute');
      const input=f.host.querySelector('[name="contribution-note"]');input.focus();input.dispatchEvent({type:'focus'});await flush();
      sourceOptions(f)[0].click();fill(f.host,'contribution-explanation','All completion criteria are met.');
      latest=task(id,{version:7});
      submit(f.host);await flush();
      assert.match(f.host.textContent,/Your draft is saved; select Submit solution again/);
      assert.equal(attempts,1);assert.equal(button(f.host,'Retry the same request'),undefined);
      assert.equal(f.host.querySelector('[name="contribution-explanation"]').value,'All completion criteria are met.');
      assert.deepEqual(sourceTags(f),['Alpha source note']);
      submit(f.host);await flush();await f.routed();
      assert.equal(attempts,2);
      const writes=f.requests.filter(row=>row.url.pathname.endsWith('/submissions'));
      assert.notEqual(writes[0].body.idempotency_key,writes[1].body.idempotency_key);
      assert.deepEqual(writes[0].body.contribution_note,writes[1].body.contribution_note);
      assert.match(f.routes.at(-1),/detail=contributions/);
    }finally{f.close();}
  });
  await test('work tags lead on cards while specialist topics stay inside the task', async () => {
    const tagged = task(id, {background_tags: ['Theory', 'linear algebra']});
    const f = fixture({responder: url => url.pathname === '/api/bounties' ? {bounties: [tagged], pagination: {offset: 0, limit: 6, has_more: false}, policy}
      : url.pathname === '/api/bounties/' + id ? {bounty: tagged, policy} : undefined});
    try {
      await f.show('view=bounties'); assert.match(f.host.textContent, /Theory/); assert.doesNotMatch(f.host.textContent, /linear algebra/);
      await f.show('bounty=' + id); assert.match(f.host.textContent, /linear algebra/); assert.equal(f.host.querySelector('.bty-scope-rating'), null);
      await f.show('compose=bounty'); assert.equal(f.host.querySelector('[name="bounty-scope"]'), null);
      fill(f.host, 'bounty-work', 'Theory');
      assert.equal(f.host.querySelector('[name="bounty-work"]').value, 'Theory');
    } finally {f.close();}
  });
  await test('cold board is neutral; warm same-query returns retain cards and focus; sorting stays server-owned', async () => {
    const pending = deferred(); let first = true;
    const f = fixture({responder: url => url.pathname === '/api/bounties' && first ? (first = false, pending.promise) : undefined});
    try {
      const initial = f.show('view=bounties'); await flush();
      assert.equal(f.host.querySelectorAll('[data-bounty]').length, 0);
      assert.doesNotMatch(f.host.textContent, /Example data|Loading|No active bounties yet/);
      pending.resolve({bounties: [task()], pagination: {offset: 0, limit: 6, has_more: false}, policy}); await initial;
      const card = f.host.querySelector('[data-bounty]'), open = card.querySelector('.bty-card-open'); open.focus();
      await f.show('view=bounties'); assert.equal(f.host.querySelector('[data-bounty]'), card); assert.equal(f.document.activeElement, open);
      assert.equal(f.requests.filter(r => r.url.pathname === '/api/bounties').length, 1);
      for (const sort of ['points-low']) await f.show('view=bounties&sort=' + sort);
      assert.deepEqual(f.requests.filter(r => r.url.pathname === '/api/bounties').map(r => r.url.searchParams.get('sort')), ['points-high', 'points-low']);
      assert.equal(f.host.querySelector('input[type="search"]'), null);
      assert.equal(f.host.querySelector('.bty-scope-rating'), null);
      assert.doesNotMatch(f.host.textContent, /More concrete|More open-ended/);
      assert.equal(button(f.host, 'Your activity'), undefined);
      assert.match(f.host.textContent, /Monthly bounty allowance10 of 10 remaining/);
    } finally {f.close();}
  });
  await test('open cards explain unavailable boosts and keep spending separate from navigation', async () => {
    const f = fixture({responder: url => url.pathname === '/api/bounties' ? {
      bounties: [task(), task(second, {capabilities: {boost: false}, boosted_by_you: false}), task(note, {capabilities: {boost: false}, boosted_by_you: true})],
      pagination: {offset: 0, limit: 6, has_more: false}, policy}
      : [second, note].some(identifier => url.pathname === '/api/bounties/' + identifier) ? {bounty: task(url.pathname.split('/').at(-1), {capabilities: {boost: false}, boosted_by_you: url.pathname.endsWith(note)}), policy} : undefined});
    try {
      await f.show('');
      const card = f.host.querySelector('[data-bounty="' + id + '"]');
      assert.equal(card.tagName, 'ARTICLE');
      assert.ok(card.querySelector('.bty-card-open'));
      assert.equal(card.querySelector('.bty-card-open').querySelector('button'), null);
      assert.equal(f.host.querySelectorAll('.bty-card-boost').length, 3);
      for (const [identifier,label,reason] of [[second,'Boost','You may not boost your own bounty'],[note,'Boosted','You have already boosted this bounty']]) {
        const unavailable = f.host.querySelector('[data-bounty="'+identifier+'"]').querySelector('.bty-boost-unavailable');
        assert.ok(unavailable); assert.equal(unavailable.disabled, true);
        assert.equal(unavailable.getAttribute('aria-label'),label);assert.equal(unavailable.title,reason);
        assert.equal(unavailable.getAttribute('aria-description'),reason);assert.ok(unavailable.textContent.length<12);
        assert.equal(Boolean(unavailable.querySelector('.bty-boost-check')),label==='Boosted');
        unavailable.click(); assert.equal(f.host.querySelector('dialog').open, false);
      }
      assert.equal(button(card, 'Boost').getAttribute('aria-label'), 'Boost bounty: Reproduce a bounded result');
      click(card, 'Boost'); await flush();
      assert.equal(f.model.route(), '#bounties'); assert.equal(f.routes.length, 0);
      assert.equal(f.host.querySelector('dialog').open, true);
      assert.equal(f.requests.filter(r => r.body).length, 0);
      assert.ok(button(f.host, 'Confirm boost'));
      assert.equal(f.document.activeElement.textContent, 'Confirm bounty boost');
      click(f.host.querySelector('.bty-action-panel'), 'Cancel'); await flush();
      assert.equal(f.host.querySelector('dialog').open, false);
      assert.equal(f.host.querySelector('.bty-action-panel'), null);
      assert.equal(f.document.activeElement, button(card, 'Boost'));
      for (const status of ['mine', 'past']) {
        await f.show('status=' + status);
        assert.equal(f.host.querySelector('.bty-card-boost'), null);
      }
      for (const [identifier, reason] of [[second, 'You may not boost your own bounty'], [note, 'You have already boosted this bounty']]) {
        await f.show('bounty=' + identifier);
        const unavailable=f.host.querySelector('.bty-reader').querySelector('.bty-boost-unavailable');
        assert.equal(unavailable.disabled,true);assert.equal(unavailable.title,reason);assert.ok(unavailable.textContent.length<12);
        assert.equal(f.host.querySelector('.bty-reader [data-boost-task]'), null);
      }
      assert.equal(f.requests.filter(r => r.body).length, 0);
    } finally { f.close(); }
  });
  await test('card boost refreshes the exact task and allowance before any confirmed spend', async () => {
    let fresh = false;
    const currentPolicy = {...policy, id: 'bounty-test-v2', boost_cost_units: 2, points_per_boost: 200};
    const f = fixture({responder: (url, body) => {
      if (!fresh) return;
      if (url.pathname === '/api/me/bounty-allowance') return {allowance: {...wallet, policy_id: currentPolicy.id, available_units: 7}, policy: currentPolicy};
      if (url.pathname === '/api/bounties/' + id || url.pathname.endsWith('/boosts')) return {
        bounty: task(id, {version: 3, terms_sha256: 'b'.repeat(64)}), policy: currentPolicy};
    }});
    try {
      await f.show(''); await f.client.detail(id); fresh = true;
      click(f.host, 'Boost'); await flush();
      assert.equal(f.requests.filter(r => r.body).length, 0);
      assert.match(f.host.textContent, /Use 2 of your monthly bounty allowance to add 200 reward points/);
      assert.equal(f.requests.filter(r => r.url.pathname === '/api/me/bounty-allowance').length, 2);
      submit(f.host); await flush(); await f.routed();
      const writes = f.requests.filter(r => r.body); assert.equal(writes.length, 1);
      assert.deepEqual(JSON.parse(JSON.stringify(writes[0].body)), {
        expected_version: 3, terms_sha256: 'b'.repeat(64), policy_id: currentPolicy.id,
        confirm_cost_units: 2, units: 1, idempotency_key: writes[0].body.idempotency_key});
      assert.ok(writes[0].body.idempotency_key);
    } finally { f.close(); }
  });
  await test('a stale card cannot open a spending form after the fresh capability is removed', async () => {
    const f = fixture({responder: url => url.pathname === '/api/bounties/' + id
      ? {bounty: task(id, {status: 'completed', capabilities: {boost: false}}), policy} : undefined});
    try {
      await f.show(''); click(f.host, 'Boost'); await flush();
      assert.match(f.host.textContent, /This bounty can no longer be boosted/);
      assert.equal(button(f.host, 'Confirm boost'), undefined);
      assert.equal(f.requests.filter(r => r.body).length, 0);
    } finally { f.close(); }
  });
  await test('allowance retry clears the failure even when the recovered balance is unchanged', async () => {
    let broken = false;
    const f = fixture({responder: url => url.pathname === '/api/me/bounty-allowance' && broken
      ? Promise.reject(Object.assign(Error('The monthly bounty allowance policy is unavailable.'), {status: 503})) : undefined});
    try {
      await f.show(''); await flush();
      assert.match(f.host.querySelector('.bty-allowance').textContent, /10 of 10 remaining/);
      broken = true; f.client.invalidateReads(); await f.show('status=past'); await flush();
      const allowance = f.host.querySelector('.bty-allowance');
      assert.match(allowance.textContent, /Monthly bounty allowanceUnavailableTry again/);
      broken = false; click(allowance, 'Try again'); await flush();
      assert.match(allowance.textContent, /10 of 10 remaining/);
      assert.doesNotMatch(allowance.textContent, /Unavailable|Try again/);
      assert.equal(f.requests.filter(r => r.body).length, 0);
    } finally { f.close(); }
  });
  await test('a failed fresh allowance read can be retried without spending or leaving controls disabled', async () => {
    let reads = 0;
    const f = fixture({responder: url => url.pathname === '/api/me/bounty-allowance' && ++reads === 2
      ? Promise.reject(Object.assign(Error('Allowance temporarily unavailable'), {status: 503})) : undefined});
    try {
      await f.show(''); click(f.host, 'Boost'); await flush();
      assert.match(f.host.textContent, /Allowance temporarily unavailable/);
      assert.equal(button(f.host, 'Confirm boost'), undefined);
      click(f.host.querySelector('dialog'), 'Try again'); await flush();
      assert.ok(button(f.host, 'Confirm boost'));
      assert.doesNotMatch(f.host.textContent, /Allowance temporarily unavailable/);
      assert.equal(f.requests.filter(r => r.body).length, 0);
    } finally { f.close(); }
  });
  await test('late boost preparation cannot reopen a confirmation after leaving the task', async () => {
    const pending = deferred(); let reads = 0;
    const f = fixture({responder: url => url.pathname === '/api/me/bounty-allowance' && ++reads === 2 ? pending.promise : undefined});
    try {
      await f.show(''); click(f.host, 'Boost'); await flush();
      assert.equal(f.host.querySelector('dialog').open, true);
      assert.equal(button(f.host, 'Confirm boost'), undefined);
      await f.show('status=past');
      pending.resolve({allowance: wallet, policy}); await flush();
      assert.equal(f.host.querySelector('dialog').open, false);
      assert.equal(f.host.querySelector('.bty-action-panel'), null);
      assert.equal(f.requests.filter(r => r.body).length, 0);
    } finally { f.close(); }
  });
  await test('Escape and a complete backdrop click close the confirmation without spending or navigation', async () => {
    const f = fixture();
    try {
      await f.show(''); const trigger = click(f.host, 'Boost'); await flush();
      const dialog = f.host.querySelector('dialog');
      dialog.dispatchEvent({type: 'cancel', preventDefault() {}});
      assert.equal(dialog.open, false); assert.equal(f.document.activeElement, trigger);
      click(f.host, 'Boost'); await flush();
      dialog.getBoundingClientRect = () => ({left: 50, right: 350, top: 100, bottom: 400});
      dialog.dispatchEvent({type: 'pointerdown', isPrimary: true, button: 0, clientX: 100, clientY: 150});
      dialog.dispatchEvent({type: 'click', clientX: 0, clientY: 0});
      assert.equal(dialog.open, true, 'Dragging from inside must not dismiss.');
      dialog.dispatchEvent({type: 'pointerdown', isPrimary: true, button: 0, clientX: 0, clientY: 0});
      dialog.dispatchEvent({type: 'click', clientX: 0, clientY: 0});
      assert.equal(dialog.open, false);
      assert.equal(f.routes.length, 0); assert.equal(f.requests.filter(r => r.body).length, 0);
    } finally { f.close(); }
  });
  await test('a closed or revoked confirmation cannot be restored by late reads', async () => {
    for (const revoke of [false, true]) {
      const pending = deferred();
      const f = fixture({responder: url => url.pathname === '/api/bounties/' + id ? pending.promise : undefined});
      try {
        await f.show(''); click(f.host, 'Boost'); await flush();
        const dialog = f.host.querySelector('dialog');
        if (revoke) f.revoke(); else dialog.dispatchEvent({type: 'cancel', preventDefault() {}});
        pending.resolve({bounty: task(), policy}); await flush();
        assert.equal(button(f.host, 'Confirm boost'), undefined);
        assert.equal(f.requests.filter(r => r.body).length, 0);
      } finally { f.close(); }
    }
  });
  await test('a boost finishing after navigation cannot turn an already reopened retry into a second spend', async () => {
    const pending = deferred();
    const f = fixture({responder: url => url.pathname.endsWith('/boosts') ? pending.promise : undefined});
    try {
      await f.show(''); click(f.host, 'Boost'); await flush(); submit(f.host); await flush();
      const dialog = f.host.querySelector('dialog');
      dialog.dispatchEvent({type: 'cancel', preventDefault() {}});
      assert.equal(dialog.open, true, 'The actual request must finish before dismissing.');
      await f.show('status=past'); await f.show(''); click(f.host, 'Boost'); await flush();
      assert.ok(button(f.host, 'Retry the same request'));
      pending.resolve({bounty: task(id, {version: 2, reward_points: 200}), policy}); await flush();
      assert.equal(dialog.open, true, 'An old completion must not close a replacement dialog.');
      submit(f.host); await flush();
      assert.equal(f.requests.filter(r => r.url.pathname.endsWith('/boosts')).length, 1);
      assert.equal(dialog.open, false); assert.match(f.host.textContent, /Bounty boost recorded/);
      assert.equal(f.routes.length, 0);
    } finally { f.close(); }
  });
  await test('an uncertain boost can recover its exact receipt even if the fresh task is now closed', async () => {
    let writes = 0;
    const f = fixture({responder: (url, body) => {
      if (url.pathname.endsWith('/boosts')) {
        if (++writes === 1) return Promise.reject(Object.assign(Error('Reply interrupted'), {status: 0}));
        return {bounty: task(id, {status: 'completed', capabilities: {boost: false}, version: 2}), policy};
      }
      if (writes && url.pathname === '/api/bounties/' + id) return {bounty: task(id, {status: 'completed', capabilities: {boost: false}, version: 2}), policy};
    }});
    try {
      await f.show(''); click(f.host, 'Boost'); await flush(); submit(f.host); await flush();
      const first = f.requests.find(r => r.body).body;
      click(f.host.querySelector('dialog'), 'Cancel'); click(f.host, 'Boost'); await flush();
      assert.match(f.host.textContent, /cannot spend allowance twice/);
      assert.ok(button(f.host, 'Retry the same request')); submit(f.host); await flush();
      const actual = f.requests.filter(r => r.body);
      assert.equal(actual.length, 2); assert.deepEqual(actual[1].body, first);
      assert.equal(f.host.querySelector('dialog').open, false);
    } finally { f.close(); }
  });
  await test('an uncertain admission dialog recovers the original reservation after the task becomes pending', async () => {
    let writes = 0;
    const draft = task(id, {status:'draft', capabilities:{request_admission:true, edit:true}});
    const pending = task(id, {status:'pending', version:2, capabilities:{request_admission:false}, reservation:{status:'held', units:1}});
    const f = fixture({responder:(url,body) => {
      if (url.pathname.endsWith('/admission-requests')) {
        if (++writes === 1) return Promise.reject(Object.assign(Error('Reply interrupted'), {status:0}));
        return {bounty:pending, policy};
      }
      if (url.pathname === '/api/bounties/' + id) return {bounty:writes ? pending : draft, policy};
    }});
    try {
      await f.show('bounty=' + id);click(f.host,'Submit for review');await flush();submit(f.host);await flush();
      const first=f.requests.find(r=>r.body).body, dialog=f.host.querySelector('dialog');
      click(dialog,'Cancel');click(f.host,'Submit for review');await flush();
      assert.ok(button(dialog,'Retry the same request'));submit(f.host);await flush();await f.routed();
      const actual=f.requests.filter(r=>r.body);
      assert.equal(actual.length,2);assert.deepEqual(actual[1].body,first);
      assert.equal(dialog.open,false);assert.match(f.host.textContent,/Awaiting review/);
      assert.equal(f.routes.length,1);
    } finally {f.close();}
  });
  await test('read ownership rejects late completions and a failed optional preparation does not poison retries', async () => {
    const old = deferred(); let calls = 0;
    const f = fixture({responder: url => url.pathname === '/api/bounties' ? ++calls === 1 ? old.promise : {bounties: [task(second)], pagination: {offset: 0, limit: 6, has_more: false}, policy} : undefined});
    try {
      const first = f.client.list({page: 1}); const joined = f.client.list({page: 1}); assert.equal(first, joined);
      f.client.invalidateReads();
      const fresh = await f.client.list({page: 1}); assert.equal(fresh.bounties[0].id, second);
      old.resolve({bounties: [task()], pagination: {offset: 0, limit: 6, has_more: false}, policy});
      await assert.rejects(first, error => error.retired); assert.equal(f.client.cachedList({page: 1}).bounties[0].id, second);
      f.client.invalidateReads();
      await assert.rejects(f.client.list({page: 2}), /another page/);
      assert.equal(f.client.cachedList({page: 2}), undefined);
    } finally {f.close();}
  });
  await test('note citations accept the actual notebook link and citation JSON without accepting another website', async () => {
    const f = fixture();
    try {
      const parse = f.window.CrucibleBountyAPI.parseReferences;
      const link = '/#notebook?' + new URLSearchParams({note, revision: '2', sha256: hash});
      assert.deepEqual(JSON.parse(JSON.stringify(parse(link))), [pin]);
      assert.deepEqual(JSON.parse(JSON.stringify(parse(JSON.stringify({title: 'Source', url: link, scope: '', relation: 'cites'})))), [pin]);
      assert.throws(() => parse('https://other.example' + link), /this Crucible website/);
      assert.throws(() => parse(JSON.stringify({...pin, revision: 1.5})), /revision/);
      assert.throws(() => parse('/#notebook?note=' + note), /pin a revision/);
    } finally {f.close();}
  });
  await test('the main page keeps Bounties as its title across collections', async () => {
    const f = fixture();
    try {
      for (const status of ['open', 'mine', 'past']) {
        await f.show('status=' + status);
        assert.equal(f.host.querySelector('h1').textContent, 'Bounties');
        assert.equal(f.host.querySelector('.bty-count').textContent, status === 'mine' ? 'Your bounties' : status === 'past' ? 'Past bounties' : 'Active bounties');
      }
    } finally { f.close(); }
  });
  await test('curated revisions can be cited in a brief but cannot become solution notes', async () => {
    const curated = sourceNote('curated:article', 3, {title:'Public article', publication_status:'curated'});
    const unpublished = sourceNote(second, 2, {publication_status:'private', can_edit:true});
    const f = fixture({responder: url => {
      if (url.pathname === '/api/notebook/notes') return {notes:[curated, unpublished], next_after:null};
      if (url.pathname === '/api/bounties/' + id) return {bounty:task(), policy};
    }});
    try {
      await f.show('compose=bounty');
      const input = focusSources(f); await flush();
      const [citation, draft] = sourceOptions(f);
      assert.equal(citation.disabled, false); assert.match(citation.textContent, /Revision 2/);
      assert.equal(draft.disabled, true); assert.match(draft.textContent, /Publish this note/);
      input.dispatchEvent({type:'keydown', key:'ArrowDown'});
      input.dispatchEvent({type:'keydown', key:'Enter'}); await flush();
      assert.deepEqual(sourceTags(f), ['#0003']);
      await f.show('bounty=' + id + '&detail=contribute');
      const solution = f.host.querySelector('[name="contribution-note"]');
      solution.focus(); solution.dispatchEvent({type:'focus'}); await flush();
      const [reference, own] = sourceOptions(f);
      assert.equal(reference.disabled, true);
      reference.click(); assert.equal(solution.dataset.noteSelected, 'false');
      assert.equal(own.disabled, false); assert.match(own.textContent, /Private · publishes if accepted/);
    } finally { f.close(); }
  });
  await test('the source picker opens on focus and adds, removes and saves multiple exact pins', async () => {
    const alpha = sourceNote(), beta = sourceNote(second, 2, {title: 'Beta source note'});
    let saved;
    const f = fixture({responder: (url, body) => {
      if (url.pathname === '/api/notebook/notes') return {notes: [alpha, beta], next_after: null};
      if (url.pathname === '/api/bounties/proposals' && body) { saved = task(id, {...body.terms, terms: body.terms, status: 'draft'}); return {bounty: saved, policy}; }
      if (url.pathname === '/api/bounties/' + id && saved) return {bounty: saved, policy};
    }});
    try {
      await f.show('compose=bounty');
      assert.equal(f.requests.some(r => r.url.pathname === '/api/notebook/notes'), false);
      const summary = f.host.querySelector('[name="bounty-summary"]');
      assert.equal(summary.maxLength, 180);
      assert.equal(f.host.querySelector('.bty-character-count').textContent, '0 / 180 characters');
      const input = focusSources(f); await flush();
      assert.equal(input.getAttribute('role'), 'combobox'); assert.equal(input.getAttribute('aria-expanded'), 'true');
      assert.equal(sourceOptions(f).length, 2);
      sourceOptions(f)[0].click(); await flush();
      sourceOptions(f)[0].click(); await flush();
      assert.deepEqual(sourceTags(f), ['#0001', '#0002']);
      assert.equal(sourceOptions(f).length, 0);
      f.host.querySelectorAll('button').find(node => node.getAttribute('aria-label') === 'Remove source #0001, revision 2').click(); await flush();
      assert.deepEqual(sourceTags(f), ['#0002']);
      sourceOptions(f)[0].click(); await flush();
      for (const [name, value] of [['bounty-title','A task'],['bounty-summary','A summary'],['bounty-completion','Criteria'],['bounty-verification','Verification']]) fill(f.host, name, value);
      assert.equal(f.host.querySelector('.bty-character-count').textContent, '9 / 180 characters');
      submit(f.host); await flush(); await f.routed();
      const pins = JSON.parse(JSON.stringify(f.requests.find(r => r.body).body.terms.source_notes));
      assert.deepEqual(pins, [{note_id: second, revision: 2, content_sha256: hash}, pin]);
      const read = f.requests.find(r => r.url.pathname === '/api/notebook/notes');
      assert.equal(read.url.searchParams.get('limit'), '25'); assert.equal(read.url.searchParams.get('include_curated'), 'true');
    } finally { f.close(); }
  });
  await test('source search is server-owned, ignores an older response and supports keyboard selection', async () => {
    const old = deferred(), beta = sourceNote(second, 2, {title: 'Beta source note'});
    const f = fixture({responder: url => url.pathname === '/api/notebook/notes'
      ? url.searchParams.get('q') === 'Beta' ? {notes: [beta], next_after: null} : old.promise : undefined});
    try {
      await f.show('compose=bounty'); const input = focusSources(f);
      fill(f.host, 'bounty-sources', 'Beta'); await searchPause(); await flush();
      assert.equal(sourceOptions(f).length, 1); assert.match(sourceOptions(f)[0].textContent, /Beta/);
      old.resolve({notes: [sourceNote()], next_after: null}); await flush();
      assert.equal(sourceOptions(f).length, 1); assert.match(sourceOptions(f)[0].textContent, /Beta/);
      input.dispatchEvent({type: 'keydown', key: 'ArrowDown'});
      assert.equal(input.getAttribute('aria-activedescendant'), sourceOptions(f)[0].id);
      input.dispatchEvent({type: 'keydown', key: 'Enter'}); await flush();
      assert.deepEqual(sourceTags(f), ['#0002']);
      input.dispatchEvent({type: 'keydown', key: 'Escape'});
      assert.equal(input.getAttribute('aria-expanded'), 'false');
      assert.equal(f.requests.filter(r => r.body).length, 0);
    } finally { f.close(); }
  });
  await test('note search failure has an explicit retry and preserves selected tags', async () => {
    let fail = true;
    const f = fixture({responder: url => {
      if (url.pathname !== '/api/notebook/notes') return;
      if (url.searchParams.get('q') === 'Beta') {
        if (fail) return Promise.reject(Object.assign(Error('Search temporarily unavailable'), {status: 503}));
        return {notes: [sourceNote(second, 2, {title: 'Beta source note'})], next_after: null};
      }
      return {notes: [sourceNote()], next_after: null};
    }});
    try {
      await f.show('compose=bounty'); focusSources(f); await flush(); sourceOptions(f)[0].click(); await flush();
      fill(f.host, 'bounty-sources', 'Beta'); await searchPause(); await flush();
      assert.match(f.host.textContent, /Search temporarily unavailable/); assert.deepEqual(sourceTags(f), ['#0001']);
      fail = false; click(f.host, 'Try note search again'); await flush();
      assert.equal(sourceOptions(f).length, 1); sourceOptions(f)[0].click(); await flush();
      assert.deepEqual(sourceTags(f), ['#0001', '#0002']);
    } finally { f.close(); }
  });
  await test('source note paging appends results without duplicating notes', async () => {
    const f = fixture({responder: url => url.pathname === '/api/notebook/notes' ? url.searchParams.has('after')
      ? {notes: [sourceNote(), sourceNote(second, 2, {title: 'Beta source note'})], next_after: null}
      : {notes: [sourceNote()], next_after: 'next-source-page'} : undefined});
    try {
      await f.show('compose=bounty'); focusSources(f); await flush(); click(f.host, 'Show more notes'); await flush();
      assert.equal(sourceOptions(f).length, 2);
      assert.equal(f.requests.filter(r => r.url.pathname === '/api/notebook/notes').at(-1).url.searchParams.get('after'), 'next-source-page');
    } finally { f.close(); }
  });
  await test('editing resolves source ID labels without replacing an older selected revision', async () => {
    const latest = sourceNote(note, 8, {revision: 3, content_sha256: 'b'.repeat(64)});
    const f = fixture({responder: (url, body) => {
      if (url.pathname === '/api/notebook/notes') return {format: 'crucible-notebook-summary-index-v1', scope: 'all', include_curated: true, complete: true, notes: [latest], next_after: null};
      if (url.pathname === '/api/bounties/' + id || url.pathname.endsWith('/proposals')) return {bounty: task(id, {status: 'draft', capabilities: {edit: true}}), policy};
    }});
    try {
      await f.show('bounty=' + id + '&compose=bounty'); await flush();
      assert.deepEqual(sourceTags(f), ['#0008']);
      submit(f.host); await flush(); await f.routed();
      assert.deepEqual(JSON.parse(JSON.stringify(f.requests.find(r => r.body).body.terms.source_notes)), [pin]);
    } finally { f.close(); }
  });
  await test('late note results cannot restore a revoked picker', async () => {
    const pending = deferred();
    const f = fixture({responder: url => url.pathname === '/api/notebook/notes' ? pending.promise : undefined});
    await f.show('compose=bounty'); focusSources(f); await flush(); f.revoke();
    pending.resolve({notes: [sourceNote()], next_after: null}); await flush();
    assert.equal(f.host.textContent, ''); assert.equal(sourceOptions(f).length, 0);
  });
  await test('the picker enforces twelve sources and freezes tag removal for an uncertain save', async () => {
    const notes = Array.from({length: 13}, (_, index) => sourceNote('source-' + index, index + 1, {title: 'Source ' + (index + 1)}));
    const f = fixture({responder: (url, body) => url.pathname === '/api/notebook/notes' ? {notes, next_after: null}
      : url.pathname === '/api/bounties/proposals' && body ? Promise.reject(Object.assign(Error('Save reply lost'), {status: 0})) : undefined});
    try {
      await f.show('compose=bounty'); focusSources(f); await flush();
      for (let index = 0; index < 12; index++) { sourceOptions(f)[0].click(); await flush(); }
      assert.equal(sourceTags(f).length, 12); assert.equal(sourceOptions(f).length, 0);
      assert.match(f.host.textContent, /12 notes selected/);
      fill(f.host, 'bounty-title', 'Task'); fill(f.host, 'bounty-summary', 'Summary'); fill(f.host, 'bounty-completion', 'Criteria'); fill(f.host, 'bounty-verification', 'Plan');
      submit(f.host); await flush();
      const remove = f.host.querySelector('.bty-source-remove'); assert.equal(remove.disabled, true); remove.click();
      assert.equal(sourceTags(f).length, 12); assert.equal(f.host.querySelector('[name="bounty-sources"]').disabled, true);
      assert.ok(button(f.host, 'Retry the same request'));
    } finally { f.close(); }
  });
  await test('legacy saved drafts still confirm exact admission terms without being resaved', async () => {
    let draft = task(id, {status:'draft',capabilities:{edit:true,request_admission:true,withdraw:true}});
    const f = fixture({responder: (url,body) => {
      if(url.pathname === '/api/bounties/' + id) return {bounty:draft,policy};
      if(url.pathname.endsWith('/admission-requests')) {draft={...draft,status:'pending',version:2,capabilities:{withdraw:true}};return {bounty:draft,policy};}
    }});
    try {
      await f.show('bounty='+id+'&page=3'); click(f.host,'Submit for review'); await flush();
      assert.match(f.host.textContent,/Reserve 1 of your monthly bounty allowance/);
      submit(f.host); await flush(); await f.routed();
      const writes=f.requests.filter(r=>r.body); assert.equal(writes.length,1);
      assert.equal(writes[0].body.policy_id,policy.id); assert.equal(writes[0].body.confirm_cost_units,1);
      assert.equal(writes[0].body.expected_version,1); assert.equal(writes[0].body.terms_sha256,hash);
      assert.equal(new URLSearchParams(f.model.route().split('?')[1]).get('page'),null);
    } finally {f.close();}
  });
  await test('composing confirms allowance upfront and navigates once after one complete submission', async () => {
    let saved;
    const f=fixture({responder:(url,body)=>{
      if(url.pathname==='/api/bounties/proposals'&&body){saved=task(id,{...body.terms,terms:body.terms,status:'pending',capabilities:{withdraw:true}});return{bounty:saved,policy};}
      if(url.pathname==='/api/bounties/'+id&&saved)return{bounty:saved,policy};
    }});
    try {
      await f.show('compose=bounty'); await flush();
      for(const [key,value] of Object.entries({'bounty-title':'Useful task','bounty-summary':'A bounded result','bounty-completion':'A reproducible artifact','bounty-verification':'Independent comparison'}))fill(f.host,key,value);
      assert.equal(button(f.host,'Save private draft'),undefined);
      assert.match(f.host.textContent,/Submitting reserves 1 of your monthly bounty allowance/);
      submit(f.host,button(f.host,'Submit for approval'));await flush();await f.routed();
      const writes=f.requests.filter(r=>r.body); assert.equal(writes.length,1);
      assert.equal(writes[0].path,'/api/bounties/proposals');
      assert.equal(writes[0].body.policy_id,policy.id);assert.equal(writes[0].body.confirm_cost_units,1);
      assert.equal(f.routes.length,1);assert.match(f.host.textContent,/Awaiting review/);
      assert.equal(f.host.querySelector('.bty-action-panel'),null);
    }finally{f.close();}
  });
  await test('a cold allowance read keeps writing available but cannot submit an undisclosed cost', async () => {
    const pending=deferred();
    const f=fixture({responder:url=>url.pathname==='/api/me/bounty-allowance'?pending.promise:undefined});
    try {
      await f.show('compose=bounty');
      const input=fill(f.host,'bounty-title','Writing while the allowance loads');
      assert.equal(button(f.host,'Submit for approval').disabled,true);assert.equal(input.disabled,false);
      assert.doesNotMatch(f.host.textContent,/could not be loaded/);
      submit(f.host);await flush();assert.equal(f.requests.filter(r=>r.body).length,0);
      pending.resolve({policy,allowance:wallet});await flush();
      assert.equal(button(f.host,'Submit for approval').disabled,false);
      assert.equal(input.value,'Writing while the allowance loads');
    }finally{f.close();}
  });
  await test('an uncertain free draft stays a free draft when retried through the primary button', async () => {
    let attempts=0,saved;
    const f=fixture({responder:(url,body)=>{
      if(url.pathname==='/api/me/bounty-allowance')return{allowance:{...wallet,available_units:0},policy};
      if(url.pathname==='/api/bounties'&&body){
        if(++attempts===1)return Promise.reject(Object.assign(Error('Reply lost'),{status:0}));
        saved=task(id,{terms:body.terms,status:'draft',capabilities:{edit:true,request_admission:true,withdraw:true}});return{bounty:saved,policy};
      }
      if(url.pathname==='/api/bounties/'+id&&saved)return{bounty:saved,policy};
    }});
    try {
      await f.show('compose=bounty');await flush();
      for(const [key,value] of Object.entries({'bounty-title':'Task','bounty-summary':'Summary','bounty-completion':'Criteria','bounty-verification':'Plan'}))fill(f.host,key,value);
      assert.equal(button(f.host,'Submit for approval').disabled,true);
      const draft=button(f.host,'Save draft');assert.equal(draft.disabled,false);
      submit(f.host,draft);await flush();assert.equal(f.routes.length,0);
      assert.equal(button(f.host,'Save draft').disabled,true);
      assert.equal(button(f.host,'Retry the same request').disabled,false);
      submit(f.host);await flush();await f.routed();
      const writes=f.requests.filter(r=>r.body);assert.equal(writes.length,2);
      assert.deepEqual(writes[0].body,writes[1].body);
      assert.ok(writes.every(row=>row.url.pathname==='/api/bounties'&&!('policy_id' in row.body)));
      assert.match(f.model.route(),/status=mine/);assert.equal(f.routes.length,1);
    }finally{f.close();}
  });
  await test('personal status pages have distinct cached reads and preserve their filter', async () => {
    const f=fixture();
    try {
      await f.client.list({status:'mine',phase:'pending'});
      await f.client.list({status:'mine',phase:'draft'});
      await f.client.list({status:'mine',phase:'pending'});
      const reads=f.requests.filter(row=>row.url.pathname==='/api/bounties');
      assert.deepEqual(reads.map(row=>row.url.searchParams.get('phase')),['pending','draft']);
      await f.show('status=mine&phase=draft');
      assert.match(f.model.route(),/phase=draft/);
      assert.doesNotMatch(f.host.querySelector('[name="bounty-phase"]').textContent,/Finished or closed/);
      assert.match(f.host.querySelector('[name="bounty-phase"]').textContent,/Closed/);
      await f.show('status=mine&phase=closed_bounty');
      assert.equal(f.requests.filter(row=>row.url.pathname==='/api/bounties').at(-1).url.searchParams.get('phase'),'closed_bounty');
      await f.show('status=solutions&phase=declined');
      assert.match(f.model.route(),/status=solutions&phase=declined/);
      assert.doesNotMatch(f.host.querySelector('[name="bounty-phase"]').textContent,/Drafts/);
      assert.match(f.host.querySelector('[name="bounty-phase"]').textContent,/Withdrawn/);
    }finally{f.close();}
  });
  await test('an uncertain complete proposal retries its original terms and cost without another route', async () => {
    let attempts=0,saved;
    const f=fixture({responder:(url,body)=>{
      if(url.pathname==='/api/bounties/proposals'&&body){
        if(++attempts===1)return Promise.reject(Object.assign(Error('Reply lost'),{status:0}));
        saved=task(id,{terms:body.terms,status:'pending',capabilities:{withdraw:true}});return{bounty:saved,policy};
      }
      if(url.pathname==='/api/bounties/'+id&&saved)return{bounty:saved,policy};
    }});
    try {
      await f.show('compose=bounty');await flush();
      for(const [key,value] of Object.entries({'bounty-title':'Task','bounty-summary':'Summary','bounty-completion':'Criteria','bounty-verification':'Plan'}))fill(f.host,key,value);
      submit(f.host);await flush();assert.equal(f.routes.length,0);
      assert.equal(f.host.querySelector('[name="bounty-title"]').disabled,true);
      submit(f.host);await flush();await f.routed();
      const writes=f.requests.filter(r=>r.body);assert.equal(writes.length,2);
      assert.deepEqual(writes[0].body,writes[1].body);assert.equal(f.routes.length,1);
    }finally{f.close();}
  });
  await test('uncertain boost retries its exact payload and cannot silently become a second spend', async () => {
    let attempts = 0;
    const f = fixture({responder: (url, body) => {
      if (url.pathname.endsWith('/boosts')) {
        if (++attempts === 1) return Promise.reject(Object.assign(Error('Synthetic connection interruption'), {status: 0}));
        return {bounty: task(id, {version: 2, reward_points: 200}), policy};
      }
    }});
    try {
      await f.show('view=bounties&bounty=' + id); click(f.host, 'Boost this bounty'); await flush();
      submit(f.host); await flush();
      assert.ok(button(f.host, 'Retry the same request'));
      submit(f.host); await flush(); await f.routed();
      const writes = f.requests.filter(r => r.url.pathname.endsWith('/boosts'));
      assert.equal(new URLSearchParams(f.model.route().split('?')[1]).get('status'), null);
      assert.equal(writes.length, 2); assert.deepEqual(writes[0].body, writes[1].body);
      assert.equal(writes[0].body.units, 1); assert.equal(writes[0].body.policy_id, policy.id);
    } finally {f.close();}
  });
  await test('explicit action panels focus their heading and cancel returns to the trigger without refresh theft', async () => {
    const f = fixture({responder: url => url.pathname === '/api/bounties/' + id ? {bounty: task(id, {
      capabilities: {boost: true, request_admission: true, cancel: true, withdraw: true}}), policy} : undefined});
    try {
      await f.show('view=bounties&bounty=' + id);
      for (const [trigger, heading, confirmation] of [
        ['Boost this bounty', 'Confirm bounty boost', 'Confirm boost'],
        ['Submit for review', 'Submit for review?', 'Submit for review'],
        ['Withdraw proposal', 'Withdraw bounty proposal', 'Confirm withdrawal']
      ]) {
        button(f.host, trigger).focus(); click(f.host, trigger); await flush();
        const panel = f.host.querySelector('.bty-action-panel');
        assert.equal(f.document.activeElement, panel.closest('dialog')?.querySelector('h2') || panel.querySelector('h3'));
        assert.equal(f.document.activeElement.textContent, heading);
        const confirm = button(panel, confirmation); confirm.focus();
        await f.show('view=bounties&bounty=' + id);
        assert.equal(f.document.activeElement, confirm, 'Quiet reads must not steal action focus.');
        click(panel, 'Cancel');
        assert.equal(f.document.activeElement, button(f.host, trigger));
        assert.equal(f.host.querySelector('.bty-action-panel'), null);
      }
      assert.equal(button(f.host, 'Cancel bounty'), undefined, 'Even an older cancellation capability must not expose the removed action.');
    } finally {f.close();}
  });
  await test('a rejection after a lost boost reply cannot mint a replacement spend', async () => {
    let attempts = 0;
    const f = fixture({responder: url => {
      if (url.pathname.endsWith('/boosts')) {
        attempts++;
        if (attempts < 3) return Promise.reject(Object.assign(Error('Synthetic interrupted retry'), {status: attempts === 1 ? 0 : 409}));
        return {bounty: task(id, {version: 2, reward_points: 200}), policy};
      }
    }});
    try {
      await f.show('view=bounties&bounty=' + id); click(f.host, 'Boost this bounty'); await flush();
      submit(f.host); await flush(); submit(f.host); await flush();
      assert.ok(button(f.host, 'Retry the same request'));
      submit(f.host); await flush(); await f.routed();
      const writes = f.requests.filter(r => r.url.pathname.endsWith('/boosts'));
      assert.equal(writes.length, 3);
      assert.deepEqual(writes[0].body, writes[1].body);
      assert.deepEqual(writes[0].body, writes[2].body);
    } finally {f.close();}
  });
  await test('a definite first rejection allows a deliberate new boost request', async () => {
    let attempts = 0;
    const f = fixture({responder: url => {
      if (url.pathname.endsWith('/boosts')) {
        if (++attempts === 1) return Promise.reject(Object.assign(Error('Synthetic stale version'), {status: 409}));
        return {bounty: task(id, {version: 2, reward_points: 200}), policy};
      }
    }});
    try {
      await f.show('view=bounties&bounty=' + id); click(f.host, 'Boost this bounty'); await flush();
      submit(f.host); await flush();
      assert.equal(button(f.host, 'Retry the same request'), undefined);
      submit(f.host); await flush(); await f.routed();
      const writes = f.requests.filter(r => r.url.pathname.endsWith('/boosts'));
      assert.equal(writes.length, 2);
      assert.notEqual(writes[0].body.idempotency_key, writes[1].body.idempotency_key);
    } finally {f.close();}
  });
  await test('a revoked component cannot paint old data, preserve drafts or perform writes', async () => {
    const pending = deferred();
    const f = fixture({responder: url => url.pathname === '/api/bounties' ? pending.promise : undefined});
    const loading = f.show('view=bounties'); await flush(); f.revoke();
    pending.resolve({bounties: [task()], pagination: {offset: 0, limit: 6, has_more: false}, policy}); await loading;
    assert.equal(f.host.textContent, '');
    await assert.rejects(f.client.boost(id, {units: 1}), error => error.status === 403);
    assert.equal(f.requests.filter(r => r.body).length, 0);
    assert.equal(f.listeners.get('beforeunload').length, 0);
  });
  await test('missing or denied detail has a retry and never substitutes another bounty', async () => {
    const f = fixture({responder: url => url.pathname === '/api/bounties/' + id ? Promise.reject(Object.assign(Error('Bounty unavailable'), {status: 404})) : undefined});
    try {await f.show('view=bounties&bounty=' + id); assert.match(f.host.textContent, /Bounty unavailable/); assert.ok(button(f.host, 'Try again')); assert.equal(f.host.querySelector('.bty-detail'), null);} finally {f.close();}
  });
  await test('review queues are explicit and negative decisions alone offer a flag',async()=>{
    let row=task(id,{status:'pending',capabilities:{review_admission:true,boost:true,submit:true}});
    const f=fixture({reviewOnly:true,responder:(url,body)=>url.pathname==='/api/bounties/'+id?{bounty:row,policy}:undefined});
    try{
      await f.show('section=bounties');assert.equal(f.requests.find(r=>r.url.pathname==='/api/bounties/review-queue').url.searchParams.get('kind'),'proposals');
      await f.show('section=bounties&phase=solutions');assert.equal(f.requests.filter(r=>r.url.pathname==='/api/bounties/review-queue').at(-1).url.searchParams.get('kind'),'solutions');
      await f.show('section=bounties&bounty='+id);
      assert.equal(button(f.host,'Boost this bounty'),undefined);assert.equal(button(f.host,'Submit solution'),undefined);
      assert.equal(button(f.host,'Submissions'),undefined);
      const flag=f.host.querySelector('[name="flag_author"]'),decision=f.host.querySelector('[name="admission-decision"]');
      assert.equal(flag.closest('label').hidden,true);
      decision.value='declined';decision.dispatchEvent({type:'input'});decision.dispatchEvent({type:'change'});assert.equal(flag.closest('label').hidden,false);
      flag.checked=true;flag.dispatchEvent({type:'change'});
      decision.value='approved';decision.dispatchEvent({type:'input'});decision.dispatchEvent({type:'change'});assert.equal(flag.checked,false);assert.equal(flag.closest('label').hidden,true);
    }finally{f.close();}
  });
  await test('approval checks and text stay with one exact bounty revision and cannot move to a resubmission',async()=>{
    let row=task(id,{status:'pending',revision:1,capabilities:{review_admission:true}});
    const f=fixture({reviewOnly:true,responder:url=>url.pathname==='/api/bounties/'+id?{bounty:row,policy}:undefined});
    const route='section=bounties&bounty='+id;
    const field=name=>f.host.querySelector('[name="admission-'+name+'"]');
    const boxes=()=>f.host.querySelector('.bty-review-checklist').querySelectorAll('input');
    try {
      await f.show(route);assert.equal(field('decision').value,'');
      fill(f.host,'admission-reason','Feedback on the earlier six values.');
      submit(f.host);await flush();assert.equal(f.requests.filter(item=>item.body).length,0);
      fill(f.host,'admission-decision','approved').dispatchEvent({type:'change'});
      assert.equal(boxes().length,4);
      for(const input of boxes()){input.checked=true;input.dispatchEvent({type:'change'});}
      f.model.hide();await f.show(route);
      assert.equal(field('decision').value,'approved');assert.ok(boxes().every(input=>input.checked));
      const stale=f.host.querySelector('form');
      await f.show(route+'&detail=notes');
      row={...row,revision:2,version:4,terms_sha256:'a'.repeat(64)};
      await f.show(route);assert.equal(field('decision').value,'');assert.equal(field('reason').value,'');
      assert.ok(boxes().every(input=>!input.checked));
      assert.match(f.host.querySelector('.bty-earlier-draft').textContent,/Feedback on the earlier six values/);
      stale.dispatchEvent({type:'submit',preventDefault(){}});await flush();assert.equal(f.requests.filter(item=>item.body).length,0);
      click(f.host,'Discard earlier draft');assert.equal(f.host.querySelector('.bty-earlier-draft'),null);
    }finally{f.close();}
  });
  await test('empty later review pages return to real pending work, preserving the selected queue',async()=>{
    const f=fixture({reviewOnly:true,responder:url=>url.pathname==='/api/bounties/review-queue' && Number(url.searchParams.get('offset'))>0?
      {bounties:[],pagination:{offset:6,limit:6,has_more:false},policy}:undefined});
    try {
      const replacements=[];
      f.window.history={replaceState:(_state,_title,route)=>replacements.push(route)};
      await f.show('section=bounties&phase=solutions&page=2');await f.routed();
      assert.deepEqual(replacements,[f.routes.at(-1)]);
      assert.match(f.routes.at(-1),/phase=solutions/);assert.doesNotMatch(f.routes.at(-1),/page=2/);
      assert.match(f.host.textContent,/Reproduce a bounded result/);
      assert.doesNotMatch(f.host.textContent,/No solution submissions awaiting review/);
      await f.show('section=bounties&bounty='+id+'&detail=contributions');
      click(f.host,'← Solution submissions');await f.routed();assert.match(f.routes.at(-1),/phase=solutions/);
    }finally{f.close();}
  });
  await test('solution review queue labels the pending solutions, then keeps the task status distinct',async()=>{
    const submission={id:second,claim:'solution',status:'pending',author:{id:note,handle:'solver'},
      contribution_note:pin,capabilities:{qualify:true}};
    const value=task(id,{submissions:[submission],pending_claim_count:1});
    const f=fixture({reviewOnly:true,responder:url=>url.pathname==='/api/bounties/review-queue'
      ? {bounties:[value],pagination:{offset:0,limit:6,has_more:false},policy}
      : url.pathname==='/api/bounties/'+id?{bounty:value,policy}:undefined});
    try {
      await f.show('section=bounties&phase=solutions');
      const badge=f.host.querySelector('.bty-management-status');
      assert.equal(badge.textContent,'Solutions · Awaiting review');
      assert.equal(badge.classList.contains('nb-in-review'),true);
      f.host.querySelector('.bty-management-row').click();await f.routed();
      assert.match(f.routes.at(-1),/phase=solutions.*detail=contributions/);
      assert.equal(f.host.querySelector('.bty-detail-heading').querySelector('.bty-status').textContent,'Bounty: Active');
      assert.equal(f.host.querySelector('.bty-contribution-status').textContent,'Awaiting review');
      assert.ok(f.host.querySelector('[name="bounty-decision"]'));
      assert.equal(button(f.host,'Submit a solution'),undefined);
      assert.equal(button(f.host,'Boost this bounty'),undefined);
    } finally {f.close();}
  });
  await test('review UI consumes separate server capabilities and never displays editable base awards', async () => {
    const f = fixture({reviewOnly: true, responder: url => url.pathname === '/api/bounties/' + id ? {bounty: task(id, {status: 'pending', capabilities: {review_admission: true}}), policy} : undefined});
    try {await f.show('section=bounties&bounty=' + id); assert.match(f.host.textContent, /Admission review/); assert.equal(f.host.querySelector('[name="admission-base"]'), null); assert.equal(button(f.host, 'Boost this bounty'), undefined);} finally {f.close();}
  });
  await test('readers without visible submissions have no empty Submissions tab', async () => {
    for(const status of ['draft','pending','changes_requested','declined','withdrawn','open','frozen','completed','closed','cancelled']) {
      const value=task(id,{status,capabilities:{read_reviews:true,review_admission:status==='pending'}});
      const f=fixture({reviewOnly:true,responder:url=>url.pathname==='/api/bounties/'+id?{bounty:value,policy}:undefined});
      try {
        await f.show('section=bounties&bounty='+id+'&detail=contributions');
        assert.equal(Boolean(button(f.host,'Submissions')),false);
        {
          assert.match(f.host.textContent,/Completion criteria/);
          assert.equal(button(f.host,'The task').getAttribute('aria-pressed'),'true');
          assert.doesNotMatch(f.host.textContent,/No solutions submitted yet/);
          if(status==='pending') assert.ok(f.host.querySelector('[name="admission-decision"]'));
        }
      }finally{f.close();}
    }
  });
  await test('completion has no proposer action or pending signoff, while historical assessments remain readable', async () => {
    const submission = {id: second, claim: 'solution', status: 'pending', author: {handle: 'solver'}, contribution_note: pin,
      poster_decision: 'approved', capabilities: {accept: true, reject: true, qualify: true}};
    const f = fixture({responder: url => url.pathname === '/api/bounties/' + id ? {bounty: task(id, {
      submissions: [submission], decisions: [{kind: 'poster', decision: 'approved', reason: 'An earlier recorded assessment.'}]}), policy} : undefined});
    try {
      await f.show('bounty=' + id + '&detail=contributions');
      assert.match(f.host.textContent, /Awaiting review/);
      assert.equal(button(f.host, 'Contributions'), undefined);
      assert.doesNotMatch(f.host.textContent, /Poster ·|Pipeline ·|pending|Record .* decision/);
      assert.equal(f.host.querySelector('form'), null, 'Legacy proposer capabilities must not restore an action.');
      await f.show('bounty=' + id);
      assert.equal(f.host.querySelector('.bty-decision-history'),null);
      const review = fixture({reviewOnly:true,responder:url=>url.pathname==='/api/bounties/'+id ? {bounty:task(id,{capabilities:{read_reviews:true},decisions:[{kind:'poster',decision:'approved',reason:'An earlier recorded assessment.'}]}),policy}:undefined});
      try {await review.show('bounty='+id+'&detail=reviews');assert.match(review.host.querySelector('.bty-review-history').textContent,/Historical proposer assessmentApprovedAn earlier recorded assessment\./);} finally {review.close();}
      assert.equal(f.requests.filter(r => r.body).length, 0);
    } finally {f.close();}
  });
  await test('public readers have no review tab or private submission feedback, including direct review routes', async () => {
    const privateText='Private reviewer explanation';
    const row=task(id,{decisions:[{kind:'admission',decision:'approved',reason:privateText}],submissions:[{
      id:second,claim:'solution',status:'awarded',author:{handle:'solver'},contribution_note:pin,
      pipeline_decision:{id:'private',decision:'approved',reason:privateText},
      review_history:[{id:'private',kind:'pipeline',decision:'approved',reason:privateText}],capabilities:{read_reviews:false}}]});
    const f=fixture({responder:url=>url.pathname==='/api/bounties/'+id?{bounty:row,policy}:undefined});
    try{
      await f.show('bounty='+id+'&detail=reviews');
      assert.equal(button(f.host,'Reviews'),undefined);assert.match(f.host.textContent,/Completion criteria/);
      assert.doesNotMatch(f.host.textContent,/Private reviewer explanation|Review history/);
      await f.show('bounty='+id+'&detail=contributions');
      assert.match(f.host.textContent,/Awarded/);assert.doesNotMatch(f.host.textContent,/Private reviewer explanation/);
    }finally{f.close();}
  });
  await test('a solver reads their feedback in Submissions without exposing an admission review tab', async () => {
    const decision={id:'assessment',kind:'pipeline',decision:'declined',reason:'Explain the missing experiment.'};
    const f=fixture({responder:url=>url.pathname==='/api/bounties/'+id?{bounty:task(id,{submissions:[{
      id:second,claim:'solution',status:'declined',author:{handle:'solver'},contribution_note:pin,
      pipeline_decision:decision,review_history:[decision],capabilities:{read_reviews:true}}]}),policy}:undefined});
    try{
      await f.show('bounty='+id+'&detail=contributions');
      assert.equal(button(f.host,'Reviews'),undefined);
      assert.equal((f.host.textContent.match(/Explain the missing experiment\./g)||[]).length,1);
      assert.match(f.host.textContent,/Reviewer feedback/);
      assert.equal(f.host.querySelector('.bty-review-decision'),null);
      assert.equal(f.host.querySelector('.bty-contribution-status').textContent,'Not accepted');
      assert.equal(f.host.querySelector('.bty-review-more'),null);
      assert.equal(f.host.querySelector('.bty-approvals'),null);
    }finally{f.close();}
  });
  await test('lengthy feedback has a safe excerpt and retains the complete exact text with its decision',async()=>{
    const reason='The revised proof needs one more reproducible check.\n\n'+
      'Please supply the exact input, the command, and its output. '.repeat(24)+'\n\n<img src=x onerror=alert(1)> is literal review text.';
    const decision={id:'assessment',kind:'pipeline',decision:'declined',reason,created_at:1796601600};
    const value=task(id,{submissions:[{id:second,claim:'solution',status:'declined',contribution_note:pin,
      pipeline_decision:decision,review_history:[decision],capabilities:{read_reviews:true}}]});
    const f=fixture({responder:url=>url.pathname==='/api/bounties/'+id?{bounty:value,policy}:undefined});
    try{
      await f.show('bounty='+id+'&detail=contributions');
      const block=f.host.querySelector('.bty-review-feedback'),details=block.querySelector('details'),excerpt=block.querySelector('.bty-review-excerpt');
      assert.equal(f.host.querySelectorAll('.bty-review-feedback').length,1);
      assert.match(excerpt.textContent,/^The revised proof/);assert.ok(excerpt.textContent.length<=281);
      assert.equal(block.querySelector('.bty-review-copy').textContent,reason);
      assert.equal(block.querySelector('img'),null);
      assert.equal(block.querySelector('time').getAttribute('datetime'),'2026-12-07T00:00:00.000Z');
      details.open=true;details.dispatchEvent({type:'toggle'});
      assert.equal(excerpt.hidden,true);assert.equal(details.querySelector('summary').textContent,'Show less');
      details.open=false;details.dispatchEvent({type:'toggle'});
      assert.equal(excerpt.hidden,false);assert.equal(details.querySelector('summary').textContent,'Read full review');
    }finally{f.close();}
  });
  await test('only the review workspace submits a pipeline decision and shows the resulting award without proposer approval', async () => {
    let current = task(id, {submissions: [{id: second, claim: 'solution', status: 'pending', author: {handle: 'solver'},
      contribution_note: pin, capabilities: {qualify: true}}]});
    const f = fixture({reviewOnly: true, responder: (url, body) => {
      if (url.pathname.endsWith('/decisions')) {
        current = {...current, status: 'completed', version: 2, award: {submission_id: second, points: 100},
          submissions: [{...current.submissions[0], status: 'awarded', pipeline_decision: 'approved', capabilities: {qualify: false, read_reviews: true}}]};
        return {bounty: current, policy};
      }
      if (url.pathname === '/api/bounties/' + id) return {bounty: current, policy};
    }});
    try {
      await f.show('bounty=' + id + '&detail=contributions');
      assert.ok(button(f.host, 'Record reviewer decision'));
      assert.equal(f.host.querySelector('[name="bounty-decision"]').value,'');
      fill(f.host, 'bounty-decision-reason', 'Exact criteria and cited evidence verified.');
      submit(f.host); await flush(); assert.equal(f.requests.filter(r=>r.body).length,0);
      fill(f.host,'bounty-decision','approved').dispatchEvent({type:'change'});
      submit(f.host); await flush(); await f.routed();
      const writes = f.requests.filter(r => r.body);
      assert.equal(writes.length, 1);
      assert.equal(writes[0].path, '/api/bounties/' + id + '/submissions/' + second + '/decisions');
      assert.equal(writes[0].body.kind, 'pipeline');
      assert.equal(writes[0].body.expected_version, 1);
      assert.equal(writes[0].body.decision, 'approved');
      await f.show('bounty=' + id + '&detail=contributions');
      assert.match(f.host.textContent, /Awarded/);
      assert.match(f.host.textContent, /Reviewer · approved/);
      assert.doesNotMatch(f.host.querySelector('.bty-reader').textContent, /pending|Awaiting|Poster ·|Record reviewer decision/);
      assert.equal(f.host.querySelector('form'), null);
    } finally {f.close();}
  });
  await test('review controls are available only for the first pending solution with an accurate later-claim explanation', async () => {
    const f = fixture({reviewOnly:true,responder:url=>url.pathname==='/api/bounties/'+id?{bounty:task(id,{submissions:[
      {id:second,claim:'solution',status:'pending',contribution_note:pin,capabilities:{qualify:true}},
      {id:note,claim:'solution',status:'pending',contribution_note:pin,review_blocked_reason:'earlier_submission',capabilities:{qualify:false}},
    ]}),policy}:undefined});
    try {
      await f.show('bounty='+id+'&detail=contributions');
      const rows=f.host.querySelectorAll('.bty-progress-item');
      assert.ok(rows[0].querySelector('form')); assert.equal(rows[1].querySelector('form'),null);
      assert.match(rows[0].textContent,/Approving this solution awards the bounty and marks it completed/);
      assert.match(rows[1].textContent,/An earlier solution must be reviewed first/);
      assert.doesNotMatch(rows[1].textContent,/your own solution|awaiting settlement/);
    } finally {f.close();}
  });
  await test('previous submissions use the solution queue while old approvals retain their recorded decision', async () => {
    const f = fixture({reviewOnly: true, responder: url => url.pathname === '/api/bounties/' + id ? {bounty: task(id, {status: 'frozen', submissions: [
      {id: second, claim: 'solution', status: 'pending', contribution_note: pin},
      {id: note, claim: 'solution', status: 'qualified', contribution_note: pin, pipeline_decision: {decision: 'approved'}, capabilities: {read_reviews:true}}]}), policy} : undefined});
    try {
      await f.show('bounty=' + id + '&detail=contributions');
      const rows = f.host.querySelectorAll('.bty-progress-item');
      assert.equal(rows[0].querySelector('.bty-approvals'), null);
      assert.match(rows[0].textContent, /Awaiting review/);
      assert.match(rows[1].textContent, /Previously approved/);
      assert.match(rows[1].textContent, /earlier submission still needs review/);
      assert.doesNotMatch(rows[1].textContent, /awaiting settlement/);
      assert.match(rows[1].textContent, /Reviewer · approved/);
      assert.doesNotMatch(f.host.textContent, /Historical partial|Partial contribution|Poster|Qualified for completion review/);
    } finally {f.close();}
  });
  await test('invalidation stays passive before selection and after hiding; warming never shows a board', async () => {
    const f = fixture();
    try {
      f.model.invalidateReads(); assert.equal(f.requests.length, 0);
      assert.equal(f.model.route(), '#bounties');
      await f.show('view=bounties'); f.model.hide();
      const count = f.requests.length; f.model.invalidateReads(); await flush(); assert.equal(f.requests.length, count);
    } finally {f.close();}
  });
  await test('transport invalidation during a write retains its successful receipt and navigation', async () => {
    let f;
    f = fixture({responder: (url, body) => {
      if (url.pathname === '/api/bounties/proposals' && body) {
        f.model.invalidateReads();
        return {bounty: task(id, {status: 'pending', capabilities: {withdraw: true}}), policy};
      }
    }});
    try {
      await f.show('view=bounties&compose=bounty'); await flush();
      fill(f.host, 'bounty-title', 'Task'); fill(f.host, 'bounty-summary', 'Summary'); fill(f.host, 'bounty-completion', 'Criteria'); fill(f.host, 'bounty-verification', 'Plan');
      submit(f.host); await flush(); await f.routed();
      assert.ok(f.routes.at(-1).includes('bounty=' + id));
      assert.equal(f.requests.filter(r => r.body).length, 1);
      assert.match(f.host.textContent, /Bounty submitted for approval/);
    } finally {f.close();}
  });
  await test('a successful hidden save shows its receipt when returning instead of duplicating a proposal', async () => {
    const pending = deferred();
    const f = fixture({responder: (url, body) => url.pathname === '/api/bounties/proposals' && body ? pending.promise : undefined});
    try {
      await f.show('view=bounties&compose=bounty'); await flush();
      fill(f.host, 'bounty-title', 'Task'); fill(f.host, 'bounty-summary', 'Summary'); fill(f.host, 'bounty-completion', 'Criteria'); fill(f.host, 'bounty-verification', 'Plan');
      submit(f.host); await flush(); await f.show('view=bounties');
      pending.resolve({bounty: task(id, {status: 'draft'}), policy}); await flush();
      await f.show('view=bounties&compose=bounty'); await flush();
      assert.match(f.host.textContent, /saved while you were browsing/);
      assert.equal(button(f.host, 'Save private draft'), undefined);
      click(f.host, 'View bounty'); await f.routed();
      assert.equal(new URLSearchParams(f.model.route().split('?')[1]).get('status'), 'mine');
      assert.equal(f.requests.filter(r => r.body).length, 1);
    } finally {f.close();}
  });
  await test('an uncertain boost keeps its identity when a new task version arrives before retry', async () => {
    let version = 1, attempts = 0;
    const f = fixture({responder: (url, body) => {
      if (url.pathname.endsWith('/boosts')) {
        if (++attempts === 1) {version = 2; return Promise.reject(Object.assign(Error('Reply lost'), {status: 0}));}
        return {bounty: task(id, {version}), policy};
      }
      if (url.pathname === '/api/bounties/' + id) return {bounty: task(id, {version}), policy};
    }});
    try {
      await f.show('view=bounties&bounty=' + id); click(f.host, 'Boost this bounty'); await flush();
      submit(f.host); await flush();
      await f.show('view=bounties'); await f.show('view=bounties&bounty=' + id);
      click(f.host, 'Boost this bounty'); await flush();
      assert.ok(button(f.host, 'Retry the same request')); submit(f.host); await flush(); await f.routed();
      const writes = f.requests.filter(r => r.url.pathname.endsWith('/boosts'));
      assert.equal(writes.length, 2); assert.deepEqual(writes[0].body, writes[1].body); assert.equal(writes[1].body.expected_version, 1);
    } finally {f.close();}
  });
  await test('withdrawn exact notes are tombstones and do not become replacement links', async () => {
    const f = fixture({responder: url => url.pathname === '/api/bounties/' + id ? {bounty: task(id, {sources: [{...pin, unavailable: true}]}), policy} : undefined});
    try {
      await f.show('view=bounties&bounty=' + id + '&detail=notes');
      const ref = f.host.querySelector('.bty-note-ref'); assert.match(ref.textContent, /Unavailable note/); assert.equal(ref.getAttribute('href'), null);
    } finally {f.close();}
  });
  await test('missing reward-policy terms fail closed before showing a spending action', async () => {
    const f = fixture({responder: url => url.pathname === '/api/bounties/' + id ? {bounty: task(), policy:{status:'ready',id:'incomplete',monthly_units:10}} : undefined});
    try {
      await f.show('view=bounties&bounty=' + id);
      assert.equal(button(f.host, 'Boost this bounty'), undefined);
      assert.match(f.host.textContent, /terms could not be verified/);
    } finally {f.close();}
  });
  await test('a valid zero monthly allowance pauses new allocation without hiding the board', async () => {
    const f = fixture({responder: url => url.pathname === '/api/bounties' ? {bounties:[task()],pagination:{offset:0,limit:6,has_more:false},policy:{...policy,monthly_units:0}} : undefined});
    try {await f.show('view=bounties'); assert.equal(f.host.querySelectorAll('[data-bounty]').length, 1);} finally {f.close();}
  });
  await test('exhausted allowance disables spending but still allows writing a free draft', async () => {
    let remaining = 0;
    const f = fixture({responder: url => url.pathname === '/api/me/bounty-allowance' ? {allowance:{...wallet,available_units:remaining},policy} : undefined});
    try {
      await f.show(''); await flush();
      assert.equal(button(f.host,'Propose a bounty').disabled,false);
      assert.equal(button(f.host,'Boost').disabled,true);
      assert.match(button(f.host,'Boost').title,/No monthly bounty allowance/);
      remaining = 1; f.client.invalidateReads(); await f.show(''); await flush();
      assert.equal(button(f.host,'Propose a bounty').disabled,false);
      assert.equal(button(f.host,'Boost').disabled,false);
    } finally {f.close();}
  });
  await test('ordinary bounty pages omit agent prompts and reviewer history', async () => {
    const f = fixture({responder: url => url.pathname === '/api/bounties/' + id ? {bounty:task(id,{decisions:[{kind:'admission',decision:'approved',reason:'Test review.'}]}),policy} : undefined});
    try {
      await f.show(''); assert.equal(button(f.host,'Copy agent prompt'),undefined);
      await f.show('bounty=' + id);
      assert.equal(button(f.host,'Copy agent prompt'),undefined);
      assert.equal(f.host.querySelector('.bty-decision-history'),null);
      assert.equal(f.requests.filter(r=>r.body).length,0);
    } finally {f.close();}
  });
  complete = true; console.log(passed + ' bounty production frontend checks passed');
})().catch(error => {console.error(error); process.exitCode = 1;});
