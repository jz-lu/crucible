// Proposal descriptions remain inert, private, and separate from live adapters.
const assert = require('node:assert/strict');
const {createApp, flush} = require('./frontend-dom.cjs');
const user = {id: 'owner', handle: 'owner'};
const digest = 'a'.repeat(64);
const spec = () => ({format:'crucible-kem-spec-v1',name:'Fixture KEM',version:'draft-1',summary:'An unreviewed fixture.',
  algorithms:{setup:'Set public parameters.',keygen:'<script>never_execute()</script>',encapsulate:'Encapsulate.',decapsulate:'Decapsulate.'},
  parameters:{tier_meaning:'A local fixture scale.',supported_tiers:{kind:'range',min:20,max:30,step:1},mapping:'Map each tier.',distribution:'Independent samples.',reuse:'Fresh parameters.'},
  encoding:{public_key:'Canonical bytes.',ciphertext:'Canonical bytes.',shared_secret:'Depends on tier; see mapping.',shared_secret_bytes:null},
  correctness:{kind:'unknown',failure_bound:null,argument:'Not proved.',scope:'Fixture.',evidence:null},
  security:{notion:'Shared-secret recovery.',model:'Classical.',claim:'No claim.',assumptions:'An unreviewed assumption.'},
  implementation:null,references:[{title:'Not fetched',url:'https://example.invalid/specification'}]});
const tierDesign = () => ({parameter_progression:'Increase the dimension.',cost_tradeoff:'Larger keys and ciphertexts.',
  fixed_correctness:'Keep the same zero-disagreement bound.',endpoint_status:'provisional',endpoint_target:'A declared research endpoint.',
  endpoint_evidence:'<script>never_execute_tier_plan()</script> No calibration yet.',intermediate_steps:'Each step increases the dimension.',
  parameter_selection:{objective:'Minimize wire bytes.',constraints:'Fixed correctness and construction.',security_model:'No calibrated target; research comparison only.',search_domain:'The declared parameter table.',comparison_evidence:'Compare exact byte lengths and known parameter restrictions.',tradeoffs_and_uncertainty:'Unsearched alternatives and computation costs remain uncertain.'}});
const justify = value => { value.correctness.policy_id='crucible-honest-agreement-128-v1'; if(value.correctness.kind==='statistical')value.correctness.failure_bound_exponent=128; value.encoding.private_key='A fixed-width secret scalar, erased after use.'; value.correctness.justification={kind:'mathematical-proof',statement:'Honest outputs agree.',conditions:'Declared independent sampling.',configuration_coverage:'Every listed configuration.',derivation:'A fixture-only symbolic derivation.'}; return value; };
const receipt = (overrides={}) => ({id:'proposal-one',status:'submitted',revision:1,created_at:100,content_sha256:digest,specification:spec(),...overrides});
const deferred = () => {let resolve; const promise=new Promise(r=>{resolve=r;}); return {promise,resolve};};
async function boot({account=user,hash='#propose',canReview=false,canSelfReview=false,hook}={}) {
  return createApp({schemes:[],user:account,hash,responder:async(url,options,envelope)=>{
    if (hook) { const answer=await hook(url,options,envelope); if (answer!==undefined) return answer; }
    if (url.pathname==='/api/session') return envelope({user:account,csrf_token:'test-csrf',capabilities:{review_protocol_proposals:canReview,self_review_protocol_proposals:canSelfReview}});
    if (url.pathname==='/api/notebook/publication-policy') return envelope({mode:'disabled',screening_required:false});
    if (url.pathname==='/api/me/protocol-proposals') return envelope({proposals:[]});
    if (url.pathname==='/api/protocol/review-queue') return envelope({proposals:[]});
    if (url.pathname==='/api/protocol/proposals/validate') {
      const canonical=JSON.parse(options.body).specification; delete canonical._instructions;
      return envelope({specification:canonical,content_sha256:digest,validation:{status:'format-valid',scope:'Not verified.'}});
    }
    if (url.pathname==='/api/protocol/proposals') return envelope({proposal:receipt()});
    if (url.pathname==='/api/protocol/proposals/proposal-one') return envelope({proposal:receipt(),author:user});
  }});
}
async function upload(app, value=spec()) {
  const text=typeof value==='string'?value:JSON.stringify(value);
  app.$('#proposal-file').files=[{size:Buffer.byteLength(text),text:async()=>text}];
  app.$('#proposal-file').dispatchEvent({type:'change'}); await flush();
}
const saves=app=>app.requests.filter(r=>r.url.pathname==='/api/protocol/proposals'&&r.options.method==='POST');
const checks=app=>app.requests.filter(r=>r.url.pathname==='/api/protocol/proposals/validate');
const reviews=app=>app.requests.filter(r=>r.url.pathname.endsWith('/reviews')&&r.options.method==='POST');
const reviewer={id:'reviewer',handle:'reviewer'};
function fillReview(app,decision='changes_requested') {
  app.$('#proposal-decision').value=decision;
  app.$('#proposal-review-notes').value='Review the parameter mapping.';
  app.$('#proposal-review-evidence').value='Ran the pinned test vectors and checked their expected outputs.';
  for(const input of app.document.querySelectorAll('[data-proposal-check]'))input.checked=decision==='approved';
}
async function recordReview(app){app.$('#proposal-review-form').dispatchEvent({type:'submit'});await flush();}
let passed=0;
async function test(name,run){await run();console.log('PASS '+name);passed++;}
(async()=>{
  await test('proposal creation stays on its page while the agent intake and review route stay available',async()=>{
    const app=await boot({account:null,hash:'#propose'});
    const entry=app.$('#catalogue-workspace').querySelectorAll('a').find(link=>link.href==='#notebook?compose=proposal');
    assert.equal(entry,undefined);
    assert.equal(app.$('#proposal-workspace').hidden,false);
    const links=app.$('#proposal-workspace').querySelectorAll('a').map(a=>a.href);
    assert.ok(links.includes('/api/protocol/spec-template'));assert.ok(links.includes('/api/protocol/spec-schema'));
    assert.equal(app.$('#proposal-write-note').tagName,'BUTTON');
    assert.equal(app.requests.some(r=>r.url.pathname.includes('protocol')),false);
  });
  await test('My proposals combines saved drafts and publication requests with submitted schemes without duplicates',async()=>{
    const saved=(id,title,status='private')=>({id,revision:1,created_at:100,publication_status:status,
      revisions:[{revision:1,created_at:100,content:{title,claim:'Draft proposal',tags:['proposal','scheme-description']}}]});
    const app=await boot({hook:url=>{
      if(url.pathname==='/api/me/protocol-proposals')return{proposals:[receipt({source_note:{id:'submitted-note',revision:1,content_sha256:digest}})]};
      if(url.pathname==='/api/notebook/notes'&&url.searchParams.get('activity')==='scheme_proposals')return url.searchParams.has('after')?
        {notes:[saved('draft-two','Second saved proposal','submitted')],next_after:null}:
        {notes:[saved('submitted-note','Already submitted'),saved('draft-one','First saved proposal')],next_after:'next-notes-page'};
    }});
    const list=app.$('#proposal-list');
    assert.equal(list.querySelectorAll('.proposal-list-entry').length,2);assert.doesNotMatch(list.textContent,/Already submitted/);
    assert.match(list.textContent,/First saved proposal.*Draft/);
    list.querySelector('button').click();await flush();
    assert.equal(list.querySelectorAll('.proposal-list-entry').length,3);assert.match(list.textContent,/Second saved proposal.*Publish request pending/);
    assert.equal(list.querySelectorAll('a').find(link=>link.href.includes('draft-two')).href,'#notebook?note=draft-two&from=propose');
  });
  await test('anonymous agent preparation is explicit, copyable and inert, with creation handled by the note editor',async()=>{
    const app=await boot({account:null});let copied='';app.sandbox.navigator.clipboard={writeText:async text=>{copied=text;}};
    const before=app.requests.length;
    assert.equal(app.$('#proposal-use-agent').disabled,false);
    assert.equal(app.$('#proposal-manual-tools').open,false);
    assert.equal(app.$('#proposal-manual-tools').hidden,true);
    assert.equal(app.$('#proposal-agent-instructions').hidden,true);
    app.$('#proposal-use-agent').click();
    assert.equal(app.$('#proposal-agent-instructions').hidden,false);
    assert.equal(app.$('#proposal-use-agent').getAttribute('aria-expanded'),'true');
    assert.equal(copied,'');assert.equal(app.requests.length,before);
    app.sandbox.renderProposalDraft();assert.equal(app.$('#proposal-agent-instructions').hidden,false);
    app.$('#copy-proposal-agent').click();await flush();
    assert.ok(copied.includes('http://127.0.0.1:8000/api/protocol/proposal-guide?note=true'));
    assert.ok(copied.includes('http://127.0.0.1:8000/api/agent/pipeline'));
    assert.match(copied,/Only submit for publication and review when I ask/);
    assert.ok(copied.length < 650);
    assert.doesNotMatch(copied,/test-csrf|access_token|never_execute/);
    assert.match(app.$('#proposal-agent-followup').textContent,/prepare a new KEM proposal/);
    app.$('#proposal-use-agent').click();assert.equal(app.$('#proposal-agent-instructions').hidden,true);
    assert.equal(app.$('#proposal-use-agent').getAttribute('aria-expanded'),'false');
    app.$('#proposal-use-agent').click();app.sandbox.navigator.clipboard={writeText:async()=>{throw Error('blocked');}};
    app.$('#copy-proposal-agent').click();await flush();assert.equal(app.$('#proposal-agent-instructions').hidden,false);
    assert.equal(app.$('#proposal-agent-text').textContent,copied);assert.equal(app.requests.length,before);
    assert.equal(saves(app).length,0);assert.equal(checks(app).length,0);
    await upload(app);assert.equal(checks(app).length,1);assert.equal(app.$('#proposal-review').hidden,false);
  });
  await test('proposal prompts clear across account and route changes, including late clipboard failure',async()=>{
    const app=await boot();const pending=deferred();app.sandbox.navigator.clipboard={writeText:async()=>{await pending.promise;throw Error('blocked');}};
    app.$('#proposal-use-agent').click();app.$('#copy-proposal-agent').click();
    await app.navigate('#about');pending.resolve();await flush();
    assert.equal(app.$('#proposal-agent-instructions').hidden,true);assert.equal(app.$('#proposal-agent-text').textContent,'');
    await app.navigate('#propose');assert.equal(app.$('#proposal-use-agent').disabled,false);app.$('#proposal-use-agent').click();
    app.sandbox.setSession(app.envelope({user:null,csrf_token:'guest'}));
    assert.equal(app.$('#proposal-agent-instructions').hidden,true);assert.equal(app.$('#proposal-agent-text').textContent,'');
    assert.equal(app.$('#proposal-use-agent').disabled,false);
  });
  await test('owned revision handoff binds exact identity and hash without exposing review or submitting',async()=>{
    const app=await boot({hash:'#propose?proposal=proposal-one',hook:url=>url.pathname.endsWith('/proposal-one')?{proposal:receipt({revision:7,status:'changes_requested'}),author:user}:undefined});
    let copied='';app.sandbox.navigator.clipboard={writeText:async text=>{copied=text;}};const before=app.requests.length;
    assert.equal(app.$('#proposal-revise-agent').hidden,false);app.$('#proposal-revise-agent').click();
    app.$('#copy-proposal-revise-agent').click();await flush();
    assert.ok(copied.includes('/#propose?proposal=proposal-one'));assert.ok(copied.length < 950);assert.match(copied,/Expected base: revision 7/);
    assert.ok(copied.includes(digest));assert.match(copied,/If the fetched revision or hash differs/);
    assert.match(copied,/note link and review link from the receipt/);assert.doesNotMatch(copied,/never_execute|test-csrf/);
    assert.equal(app.requests.length,before);assert.equal(reviews(app).length,0);assert.equal(app.$('#proposal-review-form').hidden,true);
    app.$('#proposal-revise-agent').click();assert.equal(app.$('#proposal-revise-agent-instructions').hidden,true);
    app.$('#proposal-revise-agent').click();await app.navigate('#propose');
    assert.equal(app.$('#proposal-revise-agent-instructions').hidden,true);assert.equal(app.$('#proposal-revise-agent-text').textContent,'');
    assert.equal(app.$('#proposal-use-agent').disabled,false);
  });
  await test('deleted proposal sources retain history without dead source links or new review actions',async()=>{
    for (const account of [user,reviewer]) {
      const app=await boot({account,canReview:true,hash:'#propose?review=1&proposal=proposal-one',
        hook:url=>url.pathname.endsWith('/proposal-one')?{proposal:receipt({source_note:{id:'deleted-note',revision:1,deleted:true}}),author:user}:undefined});
      assert.match(app.$('#proposal-detail-content').textContent,/source note was deleted/);
      assert.equal(app.$('#revise-proposal').hidden,true);
      assert.equal(app.$('#proposal-revise-agent').hidden,true);
      assert.equal(app.$('#proposal-review-form').hidden,true);
      assert.equal(app.$('#proposal-detail-content').querySelectorAll('a').some(a=>a.href.includes('deleted-note')),false);
      assert.equal(reviews(app).length,0);
    }
  });
  await test('reviewer access does not grant the owner agent handoff and late revision data stays private',async()=>{
    const app=await boot({account:reviewer,canReview:true,hash:'#propose?review=1&proposal=proposal-one'});
    assert.equal(app.$('#proposal-revise-agent').hidden,true);app.$('#proposal-revise-agent').click();
    assert.equal(app.$('#proposal-revise-agent-instructions').hidden,true);
    const pending=deferred();const late=await boot({hash:'#propose?proposal=proposal-one',hook:url=>url.pathname.endsWith('/proposal-one')?pending.promise:undefined});
    late.sandbox.setSession(late.envelope({user:reviewer,csrf_token:'other'}));pending.resolve({proposal:receipt(),author:user});await flush();
    assert.equal(late.$('#proposal-revise-agent').hidden,true);assert.equal(late.$('#proposal-revise-agent-text').textContent,'');
  });
  await test('manual revision route offers the same exact agent context only after owned base loads',async()=>{
    const app=await boot({hash:'#propose?revise=proposal-one'});
    assert.equal(app.$('#proposal-use-agent').disabled,false);assert.match(app.$('#proposal-use-agent').textContent,/Work with an agent/);
    app.$('#proposal-use-agent').click();assert.match(app.$('#proposal-agent-text').textContent,/Expected base: revision 1/);
    assert.match(app.$('#proposal-agent-text').textContent,/#propose\?proposal=proposal-one/);
    const pending=deferred();const waiting=await boot({hash:'#propose?revise=proposal-one',hook:url=>url.pathname.endsWith('/proposal-one')?pending.promise:undefined});
    assert.equal(waiting.$('#proposal-use-agent').disabled,true);
    pending.resolve({proposal:receipt(),author:reviewer});await flush();assert.equal(waiting.$('#proposal-use-agent').disabled,true);
  });
  await test('scheme and research permissions describe separate submissions without reviewer authority',async()=>{
    const app=await boot();
    const scheme=app.sandbox.agentScopeList(['proposals:read','proposals:write']);
    const research=app.sandbox.agentScopeList(['research:submit']);
    assert.match(scheme.textContent,/Read your private proposals and reviewer feedback/);
    assert.match(scheme.textContent,/Submit your scheme proposals and revisions for human review/);
    assert.doesNotMatch(scheme.textContent,/proposals based on published notes/);
    assert.match(research.textContent,/Submit proposals based on published notes for human review/);
    assert.doesNotMatch(research.textContent,/scheme proposals|private proposals|reviewer feedback/);
    for(const list of [scheme,research]) assert.doesNotMatch(list.textContent,/approve proposals|review queue/i);
  });
  await test('anonymous import checks format only, renders the canonical description safely, and does not fetch references',async()=>{
    const app=await boot({account:null});const value=spec();value._instructions={name:'Remove these instructions.'};
    await upload(app,value);
    assert.equal(checks(app).length,1);assert.equal(saves(app).length,0);
    assert.equal(app.$('#proposal-review').hidden,false);
    const preview=app.$('#proposal-preview');
    assert.match(preview.textContent,/<script>never_execute\(\)<\/script>/);
    assert.equal(preview.querySelectorAll('script').length,0);
    assert.equal(preview.querySelectorAll('a').length,0);
    assert.doesNotMatch(preview.textContent,/Remove these instructions/);
    assert.match(preview.textContent,/20–30.*step 1/);
    assert.match(preview.textContent,/See shared-secret encoding/);
    assert.match(app.$('#proposal-review').textContent,/not been verified.*does not create a live challenge/);
    assert.equal(app.requests.some(r=>r.url.hostname==='example.invalid'),false);
    assert.equal(app.$('#submit-proposal').textContent,'Sign in to submit');
  });
  await test('malformed, nonobject, oversized, and dishonest file lengths cannot reach validation',async()=>{
    const app=await boot();
    for(const value of ['bad JSON','[]','null','7']) {await upload(app,value);assert.equal(checks(app).length,0);assert.equal(app.$('#proposal-review').hidden,true);assert.equal(app.$('#proposal-error').hidden,false);}
    let read=false;app.$('#proposal-file').files=[{size:49153,text:async()=>{read=true;return '{}';}}];
    app.$('#proposal-file').dispatchEvent({type:'change'});await flush();assert.equal(read,false);
    app.$('#proposal-file').files=[{size:1,text:async()=> ' '.repeat(49153)}];app.$('#proposal-file').dispatchEvent({type:'change'});await flush();
    assert.equal(checks(app).length,0);assert.match(app.$('#proposal-error').textContent,/48 KiB/);
  });
  await test('level-design plans appear in the format-only preview as inert labelled text',async()=>{
    const app=await boot();const value=spec();value.tier_design=tierDesign();await upload(app,value);
    const preview=app.$('#proposal-preview');
    for(const label of ['Default progression','Parameter progression','Resource costs','Common correctness requirement','Endpoint status','Endpoint target','Endpoint evidence','Intermediate steps'])assert.ok(preview.textContent.includes(label));
    assert.match(preview.textContent,/Provisional/);assert.match(preview.textContent,/<script>never_execute_tier_plan\(\)<\/script>/);
    assert.equal(preview.querySelector('script'),null);assert.equal(saves(app).length,0);
    assert.match(app.$('#proposal-status').textContent,/Format checked/);
    assert.deepEqual(JSON.parse(checks(app)[0].options.body).specification.tier_design,value.tier_design);
  });
  await test('server field paths appear as text and invalidate any previously valid preview',async()=>{
    const app=await boot();await upload(app);
    const original=app.sandbox.fetch;
    app.sandbox.fetch=async(path,options)=>String(path).includes('/validate')?{ok:false,status:422,json:async()=>({detail:'Check the protocol specification.',errors:[{path:'specification.algorithms.keygen',message:'Check this field’s format or required value.'},{path:'<script>path</script>',message:'Literal only.'}]})}:original(path,options);
    await upload(app);
    assert.equal(app.$('#proposal-review').hidden,true);
    assert.equal(app.$('#proposal-preview').textContent,'');
    assert.match(app.$('#proposal-field-errors').textContent,/specification.algorithms.keygen/);
    assert.equal(app.$('#proposal-field-errors').querySelector('script'),null);
    assert.equal(saves(app).length,0);
  });
  await test('incomplete validation responses cannot enable submission',async()=>{
    for(const result of [{},{specification:spec(),content_sha256:digest},{specification:spec(),content_sha256:'invalid',validation:{status:'format-valid'}},
      {specification:{name:'missing'},content_sha256:digest,validation:{status:'format-valid'}}]){
      const app=await boot({hook:(url)=>url.pathname.endsWith('/validate')?result:undefined});await upload(app);
      assert.equal(app.$('#proposal-review').hidden,true);assert.equal(app.$('#submit-proposal').disabled,true);assert.match(app.$('#proposal-error').textContent,/incomplete result/);
    }
  });
  await test('a completed anonymous preview survives first sign-in without automatic submission',async()=>{
    const app=await boot({account:null});await upload(app);app.$('#submit-proposal').click();await flush();
    assert.equal(app.$('#auth-dialog').open,true);assert.equal(saves(app).length,0);
    app.sandbox.setSession(app.envelope({user,csrf_token:'new-session'}));await flush();
    assert.equal(app.$('#proposal-review').hidden,false);assert.match(app.$('#proposal-preview').textContent,/Fixture KEM/);
    assert.equal(app.$('#submit-proposal').textContent,'Submit for publication and review');assert.equal(saves(app).length,0);
  });
  await test('only an explicit final click submits the canonical specification and leaves the catalogue unchanged',async()=>{
    const app=await boot();const value=spec();value._instructions={note:'Discard before storage.'};await upload(app,value);
    assert.equal(saves(app).length,0);app.$('#submit-proposal').click();await flush();
    assert.equal(saves(app).length,1);const payload=JSON.parse(saves(app)[0].options.body);
    assert.deepEqual(Object.keys(payload).sort(),['idempotency_key','specification']);
    assert.equal(Object.hasOwn(payload.specification,'_instructions'),false);
    assert.equal(app.$('#proposal-review').hidden,true);assert.match(app.$('#proposal-status').textContent,/Submitted for publication and review/);
    assert.equal(app.$('#proposal-status').querySelector('a').href,'#propose?proposal=proposal-one');
    assert.equal(app.requests.some(r=>r.url.pathname==='/api/challenges'&&r.options.method==='POST'),false);
    assert.equal(app.requests.filter(r=>r.url.pathname==='/api/schemes').length,1);
  });
  await test('double clicks serialize submission and uncertain retries preserve the exact key and payload',async()=>{
    const pending=deferred();let attempt=0;
    const app=await boot({hook:(url)=>{if(url.pathname==='/api/protocol/proposals'){attempt++;if(attempt===1)return pending.promise;}}});
    await upload(app);app.$('#submit-proposal').click();app.$('#submit-proposal').click();await flush();assert.equal(saves(app).length,1);
    pending.resolve({});await flush();assert.match(app.$('#proposal-status').textContent,/could not be confirmed/);
    assert.equal(app.$('#upload-proposal').disabled,true);assert.equal(app.$('#submit-proposal').textContent,'Retry submission');
    const first=saves(app)[0].options.body;app.$('#submit-proposal').click();await flush();assert.equal(saves(app).length,2);
    assert.equal(saves(app)[1].options.body,first);assert.match(app.$('#proposal-status').textContent,/Submitted for publication and review/);
  });
  await test('leaving the route discards late validation without submitting or changing the new page',async()=>{
    const pending=deferred();const app=await boot({hook:url=>url.pathname.endsWith('/validate')?pending.promise:undefined});
    const work=upload(app);await flush();await app.navigate('#about');pending.resolve({specification:spec(),content_sha256:digest,validation:{status:'format-valid'}});await work;
    assert.equal(app.$('#about-workspace').hidden,false);assert.equal(app.$('#proposal-preview').textContent,'');assert.equal(saves(app).length,0);
    await app.navigate('#propose');assert.equal(app.$('#proposal-review').hidden,true);
  });
  await test('late file reads and validation cannot populate another account',async()=>{
    for(const phase of ['file','validation']){
      const pending=deferred();const app=await boot({hook:url=>phase==='validation'&&url.pathname.endsWith('/validate')?pending.promise:undefined});
      if(phase==='file'){app.$('#proposal-file').files=[{size:100,text:()=>pending.promise}];app.$('#proposal-file').dispatchEvent({type:'change'});}
      else upload(app);
      await flush();app.sandbox.setSession(app.envelope({user:{id:'other',handle:'other'},csrf_token:'other'}));
      pending.resolve(phase==='file'?JSON.stringify(spec()):{specification:spec(),content_sha256:digest,validation:{status:'format-valid'}});await flush();
      assert.equal(app.$('#proposal-preview').textContent,'');assert.equal(app.$('#proposal-review').hidden,true);assert.equal(saves(app).length,0);
    }
  });
  await test('owner details are read-only and clear immediately on logout; late lists and details cannot return',async()=>{
    const app=await boot({hash:'#propose?proposal=proposal-one'});await flush();
    assert.equal(app.$('#proposal-draft').hidden,true);assert.match(app.$('#proposal-detail-content').textContent,/Fixture KEM.*not been approved/);
    assert.equal(app.$('#proposal-detail-content').querySelector('button'),null);
    app.sandbox.setSession(app.envelope({user:null,csrf_token:'guest'}));await flush();
    assert.doesNotMatch(app.$('#proposal-detail-content').textContent,/Fixture KEM|never_execute/);
    assert.equal(app.$('#proposal-list').textContent,'');
    for(const phase of ['list','detail']){
      const pending=deferred();const delayed=await boot({hash:'#propose?proposal=proposal-one',hook:url=>url.pathname===(phase==='list'?'/api/me/protocol-proposals':'/api/protocol/proposals/proposal-one')?pending.promise:undefined});
      delayed.sandbox.setSession(delayed.envelope({user:null,csrf_token:'guest'}));pending.resolve(phase==='list'?{proposals:[receipt()]}:{proposal:receipt()});await flush();
      assert.doesNotMatch(delayed.$('#proposal-list').textContent+delayed.$('#proposal-detail-content').textContent,/Fixture KEM|never_execute/);
    }
  });
  await test('a late successful submission cannot expose its receipt after an account switch',async()=>{
    const pending=deferred();const app=await boot({hook:url=>url.pathname==='/api/protocol/proposals'?pending.promise:undefined});
    await upload(app);app.$('#submit-proposal').click();await flush();app.sandbox.setSession(app.envelope({user:{id:'other',handle:'other'},csrf_token:'other'}));
    pending.resolve({proposal:receipt()});await flush();assert.equal(app.$('#proposal-preview').textContent,'');assert.equal(app.$('#proposal-status').textContent,'');assert.equal(app.$('#proposal-review').hidden,true);
  });
  await test('review navigation is capability-gated and self-review defaults off',async()=>{
    const ordinary=await boot({hash:'#propose?review=1'});
    assert.equal(ordinary.document.querySelector('#proposal-review-link'),null);
    assert.equal(ordinary.requests.some(r=>r.url.pathname==='/api/protocol/review-queue'),false);
    assert.match(ordinary.$('#review-access-message').textContent,/required reviewer or admin access/);
    assert.equal(ordinary.$('#proposal-workspace').hidden,true);
    const own=await boot({canReview:true,hash:'#propose?review=1&proposal=proposal-one'});
    assert.equal(own.document.querySelector('#proposal-review-link'),null);
    assert.equal(own.$('#review-workspace').hidden,false);
    assert.equal(own.$('#proposal-review-form').hidden,true);
    assert.equal(own.$('#proposal-detail-actions').hidden,false);
    assert.equal(own.$('#revise-proposal').hidden,false);
    assert.equal(own.$('#revise-proposal').href,'#propose?revise=proposal-one');
  });
  await test('ordinary proposal receipt links never open reviewer controls, including a late review response',async()=>{
    const direct=await boot({account:reviewer,canReview:true,hash:'#propose?proposal=proposal-one'});
    assert.equal(direct.$('#proposal-review-form').hidden,true);
    assert.equal(direct.$('#review-workspace').hidden,true);
    assert.equal(direct.requests.some(r=>r.url.pathname==='/api/protocol/review-queue'),false);
    const pending=deferred();const app=await boot({account:reviewer,canReview:true,hash:'#reviews?section=schemes&proposal=proposal-one',hook:url=>url.pathname.endsWith('/reviews')?pending.promise:undefined});
    fillReview(app);app.$('#proposal-review-form').dispatchEvent({type:'submit'});await flush();
    const body=JSON.parse(reviews(app)[0].options.body);
    await app.navigate('#propose?proposal=proposal-one');
    pending.resolve({proposal:receipt({status:'changes_requested'}),review:{revision:body.expected_revision,content_sha256:body.content_sha256,decision:body.decision}});await flush();
    assert.equal(app.$('#proposal-review-form').hidden,true);
    assert.equal(app.$('#review-workspace').hidden,true);
  });
  await test('development self-review requires its own capability and is visibly test-only',async()=>{
    const app=await boot({canReview:true,canSelfReview:true,hash:'#propose?review=1&proposal=proposal-one'});
    assert.equal(app.$('#proposal-review-form').hidden,false);
    assert.equal(app.$('#proposal-self-review-notice').hidden,false);
    assert.match(app.$('#proposal-self-review-notice').textContent,/cannot earn points or count as independent approval/);
    fillReview(app);await recordReview(app);assert.equal(reviews(app).length,1);
    assert.equal(JSON.parse(reviews(app)[0].options.body).checks.test_only_self_review,undefined);
    app.sandbox.setSession(app.envelope({user,csrf_token:'same',capabilities:{review_protocol_proposals:true,self_review_protocol_proposals:false}}));
    assert.equal(app.$('#proposal-review-form').hidden,true);
  });
  await test('legacy parameter selections are readable but new approval requires completed comparison evidence',async()=>{
    for(const selection of [undefined,{}, {...tierDesign().parameter_selection,comparison_evidence:' '}]) {
      const value=spec();value.tier_design=tierDesign();value.tier_design.parameter_selection=selection;
      value.correctness.kind='perfect';value.correctness.failure_bound='0';justify(value);value.implementation={sha256:'b'.repeat(64)};
      const app=await boot({account:reviewer,canReview:true,hash:'#propose?review=1&proposal=proposal-one',hook:url=>url.pathname.endsWith('/proposal-one')?{proposal:receipt({specification:value}),author:user}:undefined});
      fillReview(app,'approved');await recordReview(app);
      assert.equal(reviews(app).length,0);assert.match(app.$('#proposal-review-error').textContent,/parameter-selection plan/);
    }
  });
  await test('configured reviewers see the private queue and its author-labelled exact detail links',async()=>{
    const app=await boot({account:reviewer,canReview:true,hash:'#propose?review=1',hook:url=>url.pathname==='/api/protocol/review-queue'?{proposals:[{...receipt(),author:user}]}:undefined});
    const link=app.$('#review-schemes-list').querySelector('a');assert.equal(link.href,'#reviews?section=proposals&proposal=proposal-one&proposal_revision=1');
    assert.match(link.textContent,/Revision 1.*Review pending.*owner/);
    link.click();await flush();assert.equal(app.$('#proposal-review-form').hidden,false);
    assert.equal(app.$('#proposal-detail-actions').hidden,false);assert.equal(app.$('#revise-proposal').hidden,true);assert.equal(reviews(app).length,0);
    assert.match(app.$('#proposal-review-form').textContent,/Review proposal.*Everyone who can read this proposal.*Your name is hidden/s);
    assert.equal(app.$('#proposal-decision').value,'');
    app.$('#proposal-decision').value='approved';app.$('#proposal-decision').dispatchEvent({type:'change'});
    assert.match(app.$('#proposal-decision-help').textContent,/inactive until deployment/);
  });
  for (const conflict of [false,true]) await test('legacy scheme link keeps the displayed submission on '+(conflict?'a stale decision':'a return from its note'),async()=>{
    const first=receipt({source_note:{id:'source-note',revision:17,content_sha256:'a'.repeat(64)}});
    const updated=receipt({revision:2,content_sha256:'b'.repeat(64),source_note:{id:'source-note',revision:18,content_sha256:'c'.repeat(64)}});
    let current=first;
    const legacy='#reviews?section=proposals&proposal=proposal-one';
    const app=await boot({account:reviewer,canReview:true,hash:legacy,hook:url=>{
      if(url.pathname.endsWith('/proposal-one'))return{proposal:current,author:user,revisions:[first,updated].filter(r=>r.revision<=current.revision)};
    }});
    const pinned=app.location.hash;
    assert.match(app.$('#proposal-detail').textContent,/Proposal revision 1 · Note revision 17/);
    assert.equal(pinned,legacy+'&proposal_revision=1&source_note=source-note&source_revision=17&source_sha256='+'a'.repeat(64));
    assert.equal(app.$('#proposal-review-form').hidden,false);
    fillReview(app);
    app.$('#proposal-review-notes').dispatchEvent({type:'input',bubbles:true});
    current=updated;
    if(conflict){
      const original=app.sandbox.fetch;
      app.sandbox.fetch=async(path,options)=>String(path).endsWith('/proposal-one/reviews')?
        {ok:false,status:409,json:async()=>({detail:'The proposal changed.'})}:original(path,options);
      await recordReview(app);await flush();
    }else{
      await app.navigate('#notebook?note=source-note&revision=17&sha256='+'a'.repeat(64));
      await app.navigate(pinned);
    }
    assert.equal(app.location.hash,pinned);
    assert.equal(app.$('#proposal-review-form').hidden,true);
    assert.match(app.$('#proposal-detail-content').textContent,/A newer submission is available/);
    assert.match(app.$('#proposal-detail-content').textContent,/Your unsent feedback.*Review the parameter mapping/);
    await app.navigate(legacy);
    assert.equal(app.$('#proposal-review-form').hidden,false);
    assert.equal(app.$('#proposal-review-notes').value,'');
    assert.match(app.location.hash,/proposal_revision=2.*source_revision=18/);
  });
  for (const removed of [false,true]) await test('completed scheme review '+(removed?'clears text on a removed source':'keeps a private copy on the same revision'),async()=>{
    let current=receipt({source_note:{id:'proposal-source',revision:4,content_sha256:digest}});
    const app=await boot({account:reviewer,canReview:true,hash:'#reviews?section=proposals&proposal=proposal-one',
      hook:url=>url.pathname.endsWith('/proposal-one')?{proposal:current,author:user}:undefined});
    const pinned=app.location.hash;
    fillReview(app);app.$('#proposal-review-notes').dispatchEvent({type:'input',bubbles:true});
    await app.navigate('#about');
    current={...current,status:'declined',source_note:{...current.source_note,deleted:removed}};
    await app.navigate(pinned);
    assert.equal(app.$('#proposal-review-form').hidden,true);
    assert.equal(app.$('#proposal-detail-content').textContent.includes('Your unsent feedback'),!removed);
    assert.equal(app.$('#proposal-detail-content').textContent.includes('Review the parameter mapping.'),!removed);
    assert.equal(reviews(app).length,0);
  });
  await test('approval needs every check, an exact implementation artifact, and substantive evidence',async()=>{
    for(const missing of ['artifact','check','tier-check','evidence','correctness']){
      const value=justify(spec());value.tier_design=tierDesign();if(missing!=='artifact')value.implementation={url:'https://example.invalid/artifact',sha256:'b'.repeat(64)};
      if(missing!=='correctness'){value.correctness.kind='perfect';value.correctness.failure_bound='0';justify(value);}
      const app=await boot({account:reviewer,canReview:true,hash:'#propose?review=1&proposal=proposal-one',hook:url=>url.pathname.endsWith('/proposal-one')?{proposal:receipt({specification:value}),author:user}:undefined});
      fillReview(app,'approved');
      if(missing==='check')app.document.querySelector('[data-proposal-check]').checked=false;
      if(missing==='tier-check')app.document.querySelector('[data-proposal-check="tier_design"]').checked=false;
      if(missing==='evidence')app.$('#proposal-review-evidence').value='Too short';
      await recordReview(app);assert.equal(reviews(app).length,0);assert.match(app.$('#proposal-review-error').textContent,missing==='correctness'?/explicit correctness claim/:missing==='evidence'?/evidence supporting approval/:/all review checks/);
    }
  });
  await test('legacy or incomplete plans remain readable but cannot receive a new approval',async()=>{
    for(const plan of [undefined,null,{}, {...tierDesign(),fixed_correctness:' '}, {...tierDesign(),endpoint_status:'proved'}]){
      const value=spec();value.implementation={url:'https://example.invalid/artifact',sha256:'b'.repeat(64)};
      value.correctness.kind='perfect';value.correctness.failure_bound='0';justify(value);
      if(plan!==undefined)value.tier_design=plan;
      const app=await boot({account:reviewer,canReview:true,hash:'#propose?review=1&proposal=proposal-one',hook:url=>url.pathname.endsWith('/proposal-one')?{proposal:receipt({specification:value}),author:user}:undefined});
      assert.match(app.$('#proposal-detail-content').textContent,/Fixture KEM/);assert.equal(app.$('#proposal-review-form').hidden,false);
      if(plan==null)assert.match(app.$('#proposal-detail-content').textContent,/default-progression plan is required before approval/);
      fillReview(app,'approved');await recordReview(app);
      assert.equal(reviews(app).length,0);assert.match(app.$('#proposal-review-error').textContent,/new revision with the completed plan/);
    }
  });
  await test('explicit approval binds the decision and evidence to the displayed revision and hashes without activation',async()=>{
    const value=spec();value.tier_design=tierDesign();value.implementation={url:'https://example.invalid/artifact',sha256:'b'.repeat(64)};
    value.correctness.kind='perfect';value.correctness.failure_bound='0';justify(value);
    let current=receipt({specification:value,revision:3});let decision;
    const app=await boot({account:reviewer,canReview:true,hash:'#propose?review=1&proposal=proposal-one',hook:(url,options)=>{
      if(url.pathname.endsWith('/proposal-one'))return{proposal:current,author:user};
      if(url.pathname.endsWith('/reviews')){
        decision=JSON.parse(options.body);current={...current,status:decision.decision};
        return{proposal:current,review:{revision:3,content_sha256:digest,decision:decision.decision}};
      }
    }});
    fillReview(app,'approved');assert.equal(reviews(app).length,0);await recordReview(app);
    assert.equal(reviews(app).length,1);assert.equal(decision.expected_revision,3);assert.equal(decision.content_sha256,digest);
    assert.equal(decision.implementation_sha256,'b'.repeat(64));assert.equal(Object.values(decision.checks).every(Boolean),true);
    assert.equal(decision.checks.tier_design,true);assert.equal(decision.public_feedback,true);
    assert.match(decision.evidence,/pinned test vectors/);assert.ok(decision.idempotency_key);
    assert.equal(app.$('#proposal-review-form').hidden,true);
    assert.match(app.$('#proposal-detail-content').textContent,/Approved.*does not activate a challenge or certify security/);
    assert.equal(app.requests.some(r=>r.url.hostname==='example.invalid'||r.url.pathname==='/api/challenges'),false);
  });
  await test('historical correctness summaries remain readable but new approval needs a derivation and private encoding',async()=>{
    for(const missing of ['justification','conditions','configuration_coverage','private_key']){
      const value=justify(spec());value.tier_design=tierDesign();value.correctness.kind='perfect';value.correctness.failure_bound='0';value.implementation={sha256:'b'.repeat(64)};
      if(missing==='justification')delete value.correctness.justification;
      else if(missing==='private_key')delete value.encoding.private_key;
      else value.correctness.justification[missing]=' ';
      const app=await boot({account:reviewer,canReview:true,hash:'#propose?review=1&proposal=proposal-one',hook:url=>url.pathname.endsWith('/proposal-one')?{proposal:receipt({specification:value}),author:user}:undefined});
      assert.match(app.$('#proposal-detail-content').textContent,/Fixture KEM/);
      fillReview(app,'approved');await recordReview(app);
      assert.equal(reviews(app).length,0);assert.match(app.$('#proposal-review-error').textContent,/explicit correctness claim/);
    }
    const app=await boot();const value=justify(spec());value.correctness.justification.derivation='<script>not executable</script>';
    await upload(app,value);const preview=app.$('#proposal-preview');
    for(const label of ['Private key','Mathematical statement','Conditions','Configuration coverage','Derivation','Mathematical proof'])assert.ok(preview.textContent.includes(label));
    assert.match(preview.textContent,/<script>not executable<\/script>/);assert.equal(preview.querySelector('script'),null);
  });
  await test('conditional target claims can be reviewed while weaker or incomplete targets remain drafts',async()=>{
    for(const variant of ['missing-policy','weaker-bound','just-below-target','missing-exponent','boolean-exponent','model','stronger-bound','unknown']){
      const value=justify(spec());value.tier_design=tierDesign();value.implementation={sha256:'b'.repeat(64)};
      value.correctness.kind='statistical';value.correctness.failure_bound='2^-128';value.correctness.failure_bound_exponent=128;
      value.correctness.justification.kind=variant==='model'?'model-based-analysis':'conjectural-claim';
      value.correctness.justification.conditions='Explicit conjectural dependencies, independently motivated but not proved.';
      if(variant==='missing-policy')delete value.correctness.policy_id;
      if(variant==='weaker-bound'){value.correctness.failure_bound_exponent=64;value.correctness.failure_bound='2^-64';}
      if(variant==='just-below-target'){value.correctness.failure_bound_exponent=127;value.correctness.failure_bound='2^-127';}
      if(variant==='missing-exponent')delete value.correctness.failure_bound_exponent;
      if(variant==='boolean-exponent')value.correctness.failure_bound_exponent=true;
      if(variant==='stronger-bound'){value.correctness.failure_bound_exponent=138;value.correctness.failure_bound='2^-138';}
      if(variant==='unknown'){value.correctness.kind='unknown';value.correctness.failure_bound=null;delete value.correctness.failure_bound_exponent;}
      const app=await boot({account:reviewer,canReview:true,hash:'#propose?review=1&proposal=proposal-one',hook:url=>url.pathname.endsWith('/proposal-one')?{proposal:receipt({specification:value}),author:user}:undefined});
      assert.match(app.$('#proposal-detail-content').textContent,variant==='model'?/Model-based analysis/:/Conjectural claim/);
      fillReview(app,'approved');await recordReview(app);
      const accepted=['missing-policy','model','stronger-bound'].includes(variant);
      assert.equal(reviews(app).length,accepted?1:0);
      if(!accepted)assert.match(app.$('#proposal-review-error').textContent,/explicit correctness claim.*at most 2\^-128/);
    }
  });
  await test('changes require feedback but do not require an implementation or approval evidence',async()=>{
    let current=receipt();const app=await boot({account:reviewer,canReview:true,hash:'#propose?review=1&proposal=proposal-one',hook:(url,options)=>{
      if(url.pathname.endsWith('/proposal-one'))return{proposal:current,author:user};
      if(url.pathname.endsWith('/reviews')){const body=JSON.parse(options.body);current={...current,status:body.decision};return{proposal:current,review:{revision:1,content_sha256:digest,decision:body.decision}};}
    }});
    fillReview(app);app.$('#proposal-review-notes').value='';await recordReview(app);assert.equal(reviews(app).length,0);
    fillReview(app);app.$('#proposal-review-evidence').value='';await recordReview(app);const payload=JSON.parse(reviews(app)[0].options.body);
    assert.equal(payload.evidence,'');assert.equal(payload.public_feedback,true);
    assert.equal(payload.decision,'changes_requested');assert.equal(payload.implementation_sha256,null);assert.equal(Object.values(payload.checks).some(Boolean),false);
    assert.equal(app.$('#proposal-review-form').hidden,true);assert.match(app.$('#proposal-detail-content').textContent,/Changes requested/);
  });
  await test('decline closes a scheme proposal without approval checks or an implicit flag',async()=>{
    let current=receipt();
    const app=await boot({account:reviewer,canReview:true,hash:'#reviews?section=proposals&proposal=proposal-one',hook:(url,options)=>{
      if(url.pathname.endsWith('/proposal-one'))return{proposal:current,author:user};
      if(url.pathname.endsWith('/reviews')){
        const body=JSON.parse(options.body);current={...current,status:body.decision};
        return {proposal:current,review:{revision:1,content_sha256:digest,decision:body.decision}};
      }
    }});
    assert.equal(app.$('#proposal-decision').value,'');
    await recordReview(app);assert.equal(reviews(app).length,0);
    fillReview(app,'declined');app.$('#proposal-review-evidence').value='';
    app.$('#proposal-decision').dispatchEvent({type:'change'});
    assert.equal(app.$('#proposal-flag-option').hidden,false);
    await recordReview(app);
    const body=JSON.parse(reviews(app)[0].options.body);
    assert.equal(body.decision,'declined');assert.equal(body.public_feedback,true);assert.ok(!body.flag_author);
    assert.equal(app.$('#proposal-review-form').hidden,true);
    assert.match(app.$('#proposal-detail-content').textContent,/submission is closed/);
  });
  await test('an uncertain proposal review freezes the decision and retries the exact idempotent payload',async()=>{
    let count=0;const app=await boot({account:reviewer,canReview:true,hash:'#propose?review=1&proposal=proposal-one',hook:(url,options)=>{
      if(url.pathname.endsWith('/reviews')){count++;if(count===1)return{};const payload=JSON.parse(options.body);return{proposal:receipt({status:payload.decision}),review:{revision:1,content_sha256:digest,decision:payload.decision}};}
    }});
    fillReview(app);await recordReview(app);assert.equal(app.$('#proposal-review-fields').disabled,true);
    assert.equal(app.$('#submit-proposal-review').textContent,'Retry review');const first=reviews(app)[0].options.body;
    app.$('#proposal-review-notes').value='A script trying to alter a frozen field.';await recordReview(app);
    assert.equal(reviews(app)[1].options.body,first);
  });
  await test('author revision review context, previous review evidence, and optimistic guards stay exact',async()=>{
    let current=receipt({status:'changes_requested',revision:2});
    const audit={revision:2,decision:'changes_requested',reviewer,notes:'Clarify how parameters are sampled.',evidence:'Checked the old sampler source.'};
    const app=await boot({hash:'#propose?proposal=proposal-one',hook:(url,options)=>{
      if(url.pathname.endsWith('/proposal-one'))return{proposal:current,author:user,revisions:[{revision:2,created_at:100,content_sha256:digest,specification:spec()}],reviews:[audit]};
      if(url.pathname.endsWith('/proposal-one/revisions')&&options.method==='POST'){current=receipt({revision:3,specification:JSON.parse(options.body).specification});return{proposal:current};}
    }});
    assert.match(app.$('#proposal-detail-content').textContent,/Clarify how parameters are sampled.*Checked the old sampler source/);
    assert.match(app.$('#proposal-detail-content').textContent,/Default progression: not reviewed in this decision/);
    app.$('#revise-proposal').click();await flush();assert.match(app.$('#proposal-revision-context').textContent,/Replacing revision 2.*earlier revision and reviews remain/);
    await upload(app);assert.equal(app.$('#submit-proposal').textContent,'Submit for publication and review');app.$('#submit-proposal').click();await flush();
    const request=app.requests.find(r=>r.url.pathname.endsWith('/proposal-one/revisions')&&r.options.method==='POST');
    const payload=JSON.parse(request.options.body);assert.equal(payload.expected_revision,2);assert.equal(payload.content_sha256,digest);assert.ok(payload.idempotency_key);
    assert.equal(app.$('#proposal-review').hidden,true);assert.match(app.$('#proposal-revision-context').textContent,/Revision 3 submitted/);
    assert.equal(saves(app).length,0);
  });
  await test('revision history preserves the plan and distinguishes an explicit tier-design review',async()=>{
    const value=spec();value.tier_design=tierDesign();
    const app=await boot({hash:'#propose?proposal=proposal-one',hook:url=>url.pathname.endsWith('/proposal-one')?{
      proposal:receipt({specification:value}),author:user,revisions:[{revision:1,created_at:100,content_sha256:digest,specification:value}],
      reviews:[{revision:1,decision:'changes_requested',reviewer,notes:'Review completed.',evidence:'Inspected the parameter path.',checks:{tier_design:true}}]
    }:undefined});
    assert.match(app.$('#proposal-detail-content').textContent,/Default progression: reviewed/);
    assert.doesNotMatch(app.$('#proposal-detail-content').textContent,/Default progression: not reviewed/);
    assert.match(app.$('#proposal-detail-content').textContent,/Keep the same zero-disagreement bound/);
    assert.equal(app.$('#proposal-detail-content').querySelector('script'),null);
  });
  await test('another account cannot use an author revision route, including late ownership responses',async()=>{
    const app=await boot({account:reviewer,canReview:true,hash:'#propose?revise=proposal-one'});
    assert.equal(app.$('#upload-proposal').disabled,true);assert.equal(app.$('#submit-proposal').disabled,true);
    assert.match(app.$('#proposal-error').textContent,/Only the proposer/);
    const pending=deferred();const late=await boot({hash:'#propose?revise=proposal-one',hook:url=>url.pathname.endsWith('/proposal-one')?pending.promise:undefined});
    late.sandbox.setSession(late.envelope({user:reviewer,csrf_token:'other',capabilities:{review_protocol_proposals:true}}));
    pending.resolve({proposal:receipt(),author:user});await flush();
    assert.equal(late.$('#upload-proposal').disabled,true);assert.doesNotMatch(late.$('#proposal-revision-context').textContent,/Replacing revision 1 of Fixture/);
  });
  await test('losing reviewer capability clears private review content and discards a late decision response',async()=>{
    const pending=deferred();const app=await boot({account:reviewer,canReview:true,hash:'#propose?review=1&proposal=proposal-one',hook:url=>url.pathname.endsWith('/reviews')?pending.promise:undefined});
    fillReview(app);app.$('#proposal-review-form').dispatchEvent({type:'submit'});await flush();
    // The backend will now deny the private record as well.
    const original=app.sandbox.fetch;app.sandbox.fetch=async(path,options)=>String(path).endsWith('/proposal-one')?{ok:false,status:404,json:async()=>({detail:'Proposal not found.'})}:original(path,options);
    app.sandbox.setSession(app.envelope({user:reviewer,csrf_token:'same',capabilities:{review_protocol_proposals:false}}));
    pending.resolve({proposal:receipt({status:'changes_requested'}),review:{revision:1,content_sha256:digest,decision:'changes_requested'}});await flush();
    assert.equal(app.$('#proposal-review-form').hidden,true);assert.equal(app.$('#proposal-review-notes').value,'');
    assert.equal(app.document.querySelector('#proposal-review-link'),null);assert.doesNotMatch(app.$('#proposal-detail-content').textContent,/Fixture KEM|never_execute/);
  });
  await test('an uncertain committed review remains retryable after reopening a decided revision',async()=>{
    let current=receipt();let attempts=0;
    const app=await boot({account:reviewer,canReview:true,hash:'#propose?review=1&proposal=proposal-one',hook:(url,options)=>{
      if(url.pathname.endsWith('/proposal-one'))return{proposal:current,author:user};
      if(url.pathname.endsWith('/reviews')){const payload=JSON.parse(options.body);current={...current,status:payload.decision};attempts++;return attempts===1?{}:{proposal:current,review:{revision:1,content_sha256:digest,decision:payload.decision}};}
    }});
    fillReview(app);await recordReview(app);const payload=reviews(app)[0].options.body;
    await app.navigate('#about');await app.navigate('#propose?review=1&proposal=proposal-one');
    assert.equal(app.$('#proposal-review-form').hidden,false);assert.equal(app.$('#submit-proposal-review').textContent,'Retry review');
    assert.match(app.$('#proposal-review-status').textContent,/pending decision for revision 1/);
    await recordReview(app);assert.equal(reviews(app)[1].options.body,payload);assert.equal(app.$('#proposal-review-form').hidden,true);
  });
  await test('a stale author revision receives a conflict without silently targeting the newer revision',async()=>{
    const app=await boot({hash:'#propose?revise=proposal-one'});await upload(app);
    const original=app.sandbox.fetch;let attempted;
    app.sandbox.fetch=async(path,options)=>{
      if(String(path).endsWith('/proposal-one/revisions')){attempted=JSON.parse(options.body);return{ok:false,status:409,json:async()=>({detail:'The proposal changed. Review its latest revision.'})};}
      return original(path,options);
    };
    app.$('#submit-proposal').click();await flush();
    assert.equal(attempted.expected_revision,1);assert.equal(attempted.content_sha256,digest);
    assert.match(app.$('#proposal-error').textContent,/proposal changed/);assert.equal(app.$('#proposal-review').hidden,false);
    assert.equal(app.$('#upload-proposal').disabled,false);assert.equal(app.$('#submit-proposal').textContent,'Submit for publication and review');
    assert.equal(app.requests.filter(r=>r.url.pathname.endsWith('/proposal-one')).length,1,'No silent rebasing or retry');
  });
  await test('review queue pagination uses the server cursor and keeps one bounded page of private records',async()=>{
    const app=await boot({account:reviewer,canReview:true,hash:'#propose?review=1',hook:url=>{
      if(url.pathname==='/api/protocol/review-queue')return url.searchParams.has('after')?{proposals:[{...receipt({id:'proposal-two'}),author:user}],next_after:null}:{proposals:[{...receipt(),author:user}],next_after:'proposal-one'};
    }});
    const more=app.$('#review-schemes-pages').querySelectorAll('button').find(button=>button.textContent==='Next page');more.click();await flush();
    assert.equal(app.$('#review-schemes-list').querySelectorAll('a').length,1);
    assert.equal(app.$('#review-schemes-list').querySelector('a').href,'#reviews?section=proposals&proposal=proposal-two&proposal_revision=1');
    const requests=app.requests.filter(r=>r.url.pathname==='/api/protocol/review-queue');assert.equal(requests.length,2);assert.equal(requests[1].url.searchParams.get('after'),'proposal-one');
  });
  await test('author retraction reloads the trusted receipt and removes revision and approval actions',async()=>{
    let retracted=false;
    const detail=()=>({proposal:receipt({can_retract:!retracted,retracted,...(retracted?{retraction:{reason:'Withdrawn after a scoped counterexample.'}}:{})}),author:user,reviews:[]});
    const app=await boot({canReview:true,canSelfReview:true,hash:'#propose?proposal=proposal-one',hook:(url,options)=>{
      if(url.pathname==='/api/protocol/proposals/proposal-one/retraction'){retracted=true;return detail();}
      if(url.pathname==='/api/protocol/proposals/proposal-one')return detail();
    }});
    const host=app.$('#proposal-detail-content');
    assert.ok(host);assert.equal(app.$('#revise-proposal').hidden,false);
    host.querySelectorAll('button').find(button=>button.textContent==='Retract proposal').click();
    assert.equal(host.querySelector('dialog').open,true);
    host.querySelector('dialog').querySelector('form').dispatchEvent({type:'submit'});await flush();
    const call=app.requests.find(r=>r.url.pathname.endsWith('/retraction'));
    assert.equal(call.options.method,'POST');assert.equal(JSON.parse(call.options.body).expected_revision,1);
    assert.equal(JSON.parse(call.options.body).content_sha256,digest);
    assert.match(app.$('#proposal-detail-content').textContent,/Retracted/);
    assert.equal(app.$('#revise-proposal').hidden,true);assert.equal(app.$('#proposal-revise-agent').hidden,true);
    assert.equal(app.$('#proposal-review-form').hidden,true);
    assert.equal(app.$('#proposal-detail-content').querySelector('textarea'),null);
  });
  await test('historical approval remains visible but a retracted scheme cannot reopen revision or review controls',async()=>{
    const saved=receipt({status:'approved',retracted:true,can_retract:false,retraction:{reason:'A later analysis changed our recommendation.'}});
    const hook=url=>url.pathname==='/api/protocol/proposals/proposal-one'?{proposal:saved,author:user,reviews:[]}:undefined;
    const app=await boot({canReview:true,canSelfReview:true,hash:'#propose?proposal=proposal-one',hook});
    assert.match(app.$('#proposal-detail-content').textContent,/Retracted.*Earlier evidence and review decisions remain/);
    assert.doesNotMatch(app.$('#proposal-detail-content').textContent,/reviewer approved this revision/);
    assert.equal(app.$('#proposal-review-form').hidden,true);assert.equal(app.$('#revise-proposal').hidden,true);
    await app.navigate('#propose?revise=proposal-one');
    assert.match(app.$('#proposal-error').textContent,/retracted.*new proposal/);
    assert.equal(app.$('#submit-proposal').disabled,true);
  });
  await test('a late retraction acknowledgement cannot navigate or reveal a former account proposal',async()=>{
    const pending=deferred();const app=await boot({hash:'#propose?proposal=proposal-one',hook:url=>{
      if(url.pathname.endsWith('/retraction'))return pending.promise;
      if(url.pathname==='/api/protocol/proposals/proposal-one')return{proposal:receipt({can_retract:true}),author:user};
    }});
    const host=app.$('#proposal-detail-content');host.querySelectorAll('button').find(button=>button.textContent==='Retract proposal').click();host.querySelector('dialog form').dispatchEvent({type:'submit'});await flush();
    const priorReads=app.requests.filter(r=>r.url.pathname==='/api/protocol/proposals/proposal-one').length;
    app.sandbox.setSession(app.envelope({user:null,csrf_token:'guest'}));await app.navigate('#about');
    pending.resolve({proposal:receipt({retracted:true,retraction:{reason:'PRIVATE reason'}})});await flush();
    assert.equal(app.location.hash,'#about');assert.equal(app.requests.filter(r=>r.url.pathname==='/api/protocol/proposals/proposal-one').length,priorReads);
    assert.doesNotMatch(app.$('#proposal-detail-content').textContent,/PRIVATE reason/);
  });
  console.log(`\n${passed} protocol-proposal regressions passed.`);
})().catch(error=>{console.error(error);process.exitCode=1;});
