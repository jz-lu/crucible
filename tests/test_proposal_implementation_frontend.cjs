// No real accounts or requests: exercise the shared progress reader and mutation receipt.
const assert = require('node:assert/strict');
const {createApp, flush} = require('./frontend-dom.cjs');
const digest = 'a'.repeat(64);
const base = changes => ({kind:'scheme',target_id:'proposal-one',title:'Proposal',decision_id:'decision-one',decision_sha256:digest,
  status:'awaiting_implementation',eligible:true,can_update:true,head_event_id:null,actor:null,events:[],...changes});
const plain = value => JSON.parse(JSON.stringify(value));
const deferred = () => {let resolve,reject; const promise = new Promise((yes,no) => {resolve=yes;reject=no;});return {promise,resolve,reject};};
async function mount({initial=base(),api}={}) {
  const app = await createApp({schemes:[],hash:'#about'}), host = app.document.createElement('section'), calls = [];
  app.document.body.append(host); let active = true, sequence = 0, changes = 0;
  app.sandbox.crypto.randomUUID = () => 'update-' + (++sequence);
  const receipt = body => ({implementation:base({status:body.status,head_event_id:'event-one',actor:{handle:'reviewer'},
    events:[{id:'event-one',status:body.status,summary:body.summary,evidence:body.evidence,actor:{handle:'reviewer'}}]}),
    event:{id:'event-one',status:body.status,summary:body.summary,evidence:body.evidence}});
  app.window.CrucibleImplementation.mount(host,{initial,kind:'scheme',targetId:'proposal-one',current:()=>active,onChange:()=>changes++,api:async(path,body)=>{
    calls.push({path,body:body === undefined ? undefined : plain(body)});return api ? api(path,body,receipt) : receipt(body);
  }});
  const control = name => host.querySelector('[name="implementation-' + name + '"]');
  return {...app,host,calls,changes:()=>changes,setCurrent:value=>{active=value;},control,
    submit:async()=>{if(!host.querySelector('dialog').open)host.querySelector('.implementation-complete').click();host.querySelector('form').dispatchEvent({type:'submit'});await flush();}};
}
let passed=0; async function test(name,fn) {await fn(); console.log('PASS '+name);passed++;}
(async()=>{
  await test('one status vocabulary preserves review outcomes, implementation and withdrawals',async()=>{
    const app=await createApp({schemes:[],hash:'#about'}), state=app.window.CrucibleImplementation.status;
    assert.equal(state({assessment:null}),'awaiting_review');
    assert.equal(state({assessment:{outcome:'recommend'}}),'awaiting_implementation');
    for(const status of ['in_progress','completed'])assert.equal(state({assessment:{outcome:'recommend'},implementation:{status}}),status);
    assert.equal(state({assessment:{outcome:'changes_requested'},implementation:{status:'completed'}}),'changes_requested');
    assert.equal(state({assessment:{outcome:'decline'}}),'declined');
    assert.equal(state({status:'approved',implementation:{status:'in_progress'}},'scheme'),'in_progress');
    assert.equal(state({status:'approved',test_only_self_review:true},'scheme'),'test_review');
    assert.equal(state({retracted:true,status:'approved',test_only_self_review:true},'scheme'),'retracted');
    assert.equal(state({withdrawn_source:true,retracted:true}),'withheld');
  });
  await test('a pending proposal has a clear read-only panel without speculative progress requests',async()=>{
    const app=await createApp({schemes:[],hash:'#about'}), host=app.document.createElement('section');app.document.body.append(host);
    app.window.CrucibleImplementation.mountStatus(host,{record:{id:'request-one',assessment:null},kind:'research',current:()=>true,api:()=>{throw Error('No request is needed');}});
    assert.match(host.textContent,/Awaiting review/);assert.doesNotMatch(host.textContent,/No action is needed/);
    assert.equal(host.querySelector('form'),null);assert.equal(host.querySelector('[aria-current="step"]'),null);
  });
  await test('returned feedback is visible, inert, and links to the source without granting review powers',async()=>{
    const app=await createApp({schemes:[],hash:'#about'}), host=app.document.createElement('section');app.document.body.append(host);
    app.window.CrucibleImplementation.mountStatus(host,{record:{id:'request-one',assessment:{outcome:'changes_requested',findings:'<script>literal feedback</script>',limitations:'Specify the units.',reviewer:{handle:'reviewer'}}},kind:'research',current:()=>true,
      action:{label:'Open source note',href:'#notebook?note=source'},api:()=>{throw Error('No mutation');}});
    assert.match(host.textContent,/Needs revision.*literal feedback.*To address.*Specify the units/);
    assert.equal(host.querySelector('script'),null);assert.equal(host.querySelector('form'),null);
    assert.equal(host.querySelector('a').href,'#notebook?note=source');
  });
  await test('completion presents the latest evidence while retaining the review and earlier work',async()=>{
    const app=await createApp({schemes:[],hash:'#about'}), host=app.document.createElement('section');app.document.body.append(host);
    const implementation=base({status:'completed',can_update:false,head_event_id:'done',events:[{id:'start',status:'in_progress',summary:'Preparing the implementation.',evidence:[]},{id:'done',status:'completed',summary:'The agreed change is complete.',evidence:[{label:'Validation report',url:'https://example.org/report'}]}]});
    app.window.CrucibleImplementation.mountStatus(host,{record:{id:'proposal-one',status:'approved',implementation},kind:'scheme',review:{notes:'Approved for integration.'},current:()=>true,api:()=>{throw Error('No mutation');}});
    assert.match(host.textContent,/Implemented.*The agreed change is complete/);assert.equal(host.querySelector('a').href,'https://example.org/report');
    assert.equal(host.querySelector('.proposal-feedback').tagName,'DETAILS');assert.equal(host.querySelector('.proposal-feedback').open,false);
    assert.match(host.querySelector('.implementation-history').textContent,/Preparing the implementation/);assert.equal(host.querySelector('form'),null);
  });
  await test('author progress is read-only and does not grant authority from an authored label',async()=>{
    for(const can_update of [false,undefined,'true']) {
      const app=await mount({initial:base({can_update})});assert.equal(app.host.querySelector('form'),null);assert.equal(app.calls.length,0);
    }
    const app=await mount({initial:base({can_update:false})});assert.match(app.host.textContent,/Accepted/);
    assert.match(app.host.textContent,/does not certify research/);assert.equal(app.host.querySelector('form'),null);
  });
  await test('completion binds one explicit confirmation to the approved decision',async()=>{
    const app=await mount();assert.equal(app.calls.length,0);assert.equal(app.host.querySelector('dialog').open,false);
    assert.equal(app.host.querySelector('textarea'),null);assert.equal(app.host.querySelector('select'),null);await app.submit();
    assert.deepEqual(app.calls[0],{path:'/api/proposal-implementations/scheme/proposal-one/events',body:{decision_id:'decision-one',expected_event_id:null,status:'completed',summary:'Marked implemented.',evidence:[],idempotency_key:'update-1'}});
    assert.equal(app.changes(),1);assert.match(app.host.textContent,/Implemented/);assert.equal(app.host.querySelector('.implementation-complete'),null);
  });
  await test('completion preserves the latest event pin without asking for a progress report',async()=>{
    const app=await mount({initial:base({status:'in_progress',head_event_id:'started'})});await app.submit();
    assert.equal(app.calls[0].body.expected_event_id,'started');assert.equal(app.calls[0].body.status,'completed');assert.deepEqual(app.calls[0].body.evidence,[]);
  });
  await test('historical evidence accepts exact section passages without changing their selector',async()=>{
    const app=await mount();const url='/#notebook?note=note-one&revision=2&sha256='+digest+'&passage=p1-b-3-8';
    assert.equal(app.window.CrucibleImplementation.evidenceLink(url),url);
  });
  await test('canceling completion makes no request and restores the trigger',async()=>{
    const app=await mount(),trigger=app.host.querySelector('.implementation-complete');trigger.click();
    assert.equal(app.host.querySelector('dialog').open,true);app.host.querySelector('dialog').querySelectorAll('button').find(button=>button.textContent==='Cancel').click();
    assert.equal(app.calls.length,0);assert.equal(app.host.querySelector('dialog').open,false);
  });
  await test('unsafe and unpinned evidence cannot become links or writes',async()=>{
    const app=await mount();
    for(const link of ['javascript:alert(1)','http://external.invalid/x','https://user:password@example.org','#notebook?note=x','#notebook?note=x&revision=2&sha256='+digest+'&review=1']) {
      assert.throws(()=>app.window.CrucibleImplementation.evidenceLink(link));assert.equal(app.calls.length,0,link);
    }
    const rendered=await mount({initial:base({status:'completed',can_update:false,head_event_id:'done',events:[{id:'done',status:'completed',summary:'<img onerror=attack()>',evidence:[{label:'<script>evil</script>',url:'javascript:alert(1)'},{label:'<b>valid</b>',url:'https://example.org/evidence'}]}]})});
    assert.equal(rendered.host.querySelector('img'),null);assert.equal(rendered.host.querySelector('script'),null);assert.equal(rendered.host.querySelector('a').textContent,'<b>valid</b>');
    assert.match(rendered.host.textContent,/Evidence link unavailable/);
  });
  await test('ambiguous failures retry the same frozen completion',async()=>{
    let tries=0;const app=await mount({api:async(path,body,receipt)=>{if(++tries===1)throw Error('Response lost');return receipt(body);}});
    await app.submit();assert.match(app.host.textContent,/Retry to confirm the same action/);
    await app.submit();assert.deepEqual(app.calls[0],app.calls[1]);assert.equal(app.changes(),1);
  });
  await test('definite rejection gets a new identity while a conflict requires refresh',async()=>{
    const app=await mount({api:async()=>{throw Object.assign(Error('No longer eligible'),{status:422});}});await app.submit();await app.submit();
    assert.notEqual(app.calls[0].body.idempotency_key,app.calls[1].body.idempotency_key);
    const conflicted=await mount({api:async()=>{throw Object.assign(Error('Updated by another reviewer'),{status:409});}});await conflicted.submit();
    assert.equal(conflicted.host.querySelector('form').querySelectorAll('button').find(button=>button.type==='submit').disabled,true);assert.match(conflicted.host.textContent,/Refresh/);
  });
  await test('mismatched receipt is never announced as successful',async()=>{
    const app=await mount({api:async(path,body,receipt)=>{const result=receipt(body);result.event.summary='Different update';return result;}});
    await app.submit();assert.equal(app.changes(),0);assert.match(app.host.textContent,/Completion could not be confirmed.*Retry/);
  });
  await test('an exact retry receipt is accepted when another reviewer has already advanced progress',async()=>{
    const app=await mount({api:async(path,body,receipt)=>{const result=receipt(body);result.implementation.status='completed';result.implementation.head_event_id='later';result.implementation.events.push({id:'later',status:'completed',summary:'Completed afterward',evidence:[]});return result;}});
    await app.submit();assert.equal(app.changes(),1);assert.match(app.host.textContent,/Completed afterward/);assert.doesNotMatch(app.host.textContent,/Retry to confirm/);
  });
  await test('late replies and duplicate clicks cannot mutate a departed reader',async()=>{
    const pending=deferred(),app=await mount({api:()=>pending.promise});await app.submit();await app.submit();assert.equal(app.calls.length,1);
    app.setCurrent(false);app.host.replaceChildren();pending.resolve({implementation:base({status:'in_progress'})});await flush();assert.equal(app.changes(),0);assert.equal(app.host.textContent,'');
    const departed=await mount();departed.setCurrent(false);await departed.submit();assert.equal(departed.calls.length,0);
  });
  await test('compact progress loads its pinned history before enabling edits',async()=>{
    const pending=deferred(),initial=base();delete initial.events;
    const app=await mount({initial,api:()=>pending.promise});assert.equal(app.host.querySelector('form'),null);assert.match(app.calls[0].path,/decision_id=decision-one/);
    pending.resolve({implementation:base()});await flush();assert.ok(app.host.querySelector('form'));
  });
  await test('a permission loss removes previously visible progress',async()=>{
    const initial=base();delete initial.events;
    const app=await mount({initial,api:async()=>{throw Object.assign(Error('No access'),{status:403});}});await flush();
    assert.doesNotMatch(app.host.textContent,/Accepted/);assert.match(app.host.textContent,/no longer available/);
  });
  console.log(`${passed} implementation frontend tests passed`);
})().catch(error=>{console.error(error);process.exitCode=1;});
