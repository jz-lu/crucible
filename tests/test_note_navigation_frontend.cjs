// Exercise the normal app router and native history, rather than a special
// proposal return route. All accounts and responses are in-memory fixtures.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {createApp, flush} = require('./frontend-dom.cjs');
const root = path.resolve(__dirname, '..');
const hash = 'a'.repeat(64), reviewer = {id:'reviewer',handle:'reviewer'};
const reviewRoute = '#reviews?section=proposals&research_request=proposal-one';
const noteRoute = '#notebook?note=note-one&revision=1&sha256=' + hash;
const content = {title:'A proposal to read',claim:'A bounded change',conditions:'Synthetic fixture',body:'The complete proposed change.',tags:['human-written'],kind:'research-note',extensions:{note_type:'proposal'}};
const plain = value => JSON.parse(JSON.stringify(value));

async function boot({reader=false,status='submitted',implementation,assessmentResponse}={}) {
  let user = reader ? {id:'reader',handle:'reader'} : reviewer, writes=[];
  const summary = {id:'proposal-one',kind:'general_proposal',status,...(implementation ? {implementation:{status:implementation}} : {}),...(reader ? {can_read_review:false} : {})};
  const revision = {revision:1,content_sha256:hash,content,publication_status:'approved',requests:[summary]};
  const note = {id:'note-one',number:1,owner:{id:'author',handle:'author'},can_edit:false,can_review:!reader,can_read_reviews:!reader,revision:1,content_sha256:hash,publication_status:'approved',revisions:[revision],proposal_revision:{revision:1,content_sha256:hash,requests:[summary]}};
  let record = {id:'proposal-one',title:content.title,purpose:'general_proposal',question:'Please assess the proposal and supporting evidence in this exact note revision.',packet_sha256:'b'.repeat(64),sources:[{note_id:note.id,revision:1,content_sha256:hash,content}],can_review:true,review_available:true,can_retract:false,assessment:null};
  const app = await createApp({schemes:[],user,hash:'#about',responder:async(url,options,envelope)=>{
    if(url.pathname==='/api/session')return envelope({user,csrf_token:'navigation-session-'+user.id,access:{mode:'beta',allowed:true,status:'active'},capabilities:{review_protocol_proposals:!reader,curated_notes:false}});
    if(url.pathname==='/notebook/request-types.json')return JSON.parse(fs.readFileSync(path.join(root,'web/notebook/request-types.json'),'utf8'));
    if(url.pathname==='/api/notebook/notes')return{notes:[note],next_after:null,capabilities:{curated_notes:false}};
    if(url.pathname==='/api/notebook/notes/note-one')return{note,capabilities:{curated_notes:false}};
    if(url.pathname==='/api/notebook/research-requests/proposal-one')return{request:record};
    if(url.pathname==='/api/notebook/research-requests/proposal-one/assessments'){
      const body=JSON.parse(options.body);writes.push(body);
      if(assessmentResponse)return assessmentResponse(body,writes.length);
      record={...record,can_review:false,assessment:{outcome:body.outcome,findings:body.findings,limitations:body.limitations,checks:body.checks}};
      return{request:record};
    }
    if(url.pathname==='/api/notebook/curated-note-numbers')return{numbers:{}};
  }});
  app.sandbox.crypto.subtle=require('node:crypto').webcrypto.subtle;
  for(const file of ['store.js','seed.js','notebook.js'])vm.runInContext(fs.readFileSync(path.join(root,'web/notebook',file),'utf8'),app.sandbox,{filename:file});
  return {...app,writes,setUser:next=>{user=next;},setRecord:next=>{record={...record,...next};},note};
}
let passed=0;async function test(name,run){await run();console.log('PASS '+name);passed++;}
(async()=>{
  await test('Open note uses normal history and Back restores unfinished review text',async()=>{
    const app=await boot();await app.navigate(reviewRoute);
    const review=app.$('#review-notebook-workspace'),form=review.querySelector('.nb-proposal-review-form');assert.ok(form,review.textContent);
    form.querySelector('[name="assessment-outcome"]').value='recommend';
    const feedback=form.querySelector('[name="assessment-findings"]');feedback.value='My unfinished assessment.';feedback.dispatchEvent({type:'input'});
    const open=review.querySelector('.nb-proposal-open');assert.notEqual(open.target,'_blank');assert.equal(open.href,noteRoute);
    open.click();await flush();assert.equal(app.location.hash,noteRoute);assert.match(app.$('#notebook-workspace').textContent,/The complete proposed change/);
    app.history.back();await flush();assert.equal(app.location.hash,reviewRoute);
    assert.equal(review.querySelector('[name="assessment-findings"]').value,'My unfinished assessment.');
    assert.equal(review.querySelector('[name="assessment-outcome"]').value,'recommend');assert.equal(app.writes.length,0);
    review.querySelector('.nb-proposal-review-form').dispatchEvent({type:'submit'});await flush();
    assert.equal(app.writes.length,1);assert.equal(app.writes[0].findings,'My unfinished assessment.');assert.equal(app.writes[0].start_implementation,true);
  });
  await test('normal note-list navigation also returns through native history without a special return parameter',async()=>{
    const app=await boot({reader:true});await app.navigate('#notebook');
    app.$('#notebook-workspace').querySelector('.nb-title').click();await flush();assert.match(app.location.hash,/^#notebook\?note=note-one/);
    app.history.back();await flush();assert.equal(app.location.hash,'#notebook');assert.ok(app.$('#notebook-workspace').querySelector('.nb-title'));
  });
  for(const [status,implementation,label] of [['submitted',null,'Awaiting review'],['changes_requested',null,'Needs revision'],['recommend','in_progress','Implementation in progress'],['recommend','completed','Implemented']]) {
    await test('ordinary readers see '+label+' in the list and note without private review controls',async()=>{
      const app=await boot({reader:true,status,implementation});await app.navigate('#notebook');
      const workspace=app.$('#notebook-workspace');assert.equal(workspace.querySelector('.nb-request-label').textContent,'Proposal — '+label);
      await app.navigate(noteRoute);assert.equal(workspace.querySelector('.nb-request-label').textContent,'Proposal — '+label);
      assert.equal(workspace.querySelector('.nb-note-reviews'),null);assert.equal(workspace.querySelector('.nb-proposal-link'),null);
      assert.equal(app.requests.some(request=>request.url.pathname==='/api/notebook/research-requests/proposal-one'),false);
    });
  }
  console.log(passed+' note navigation checks passed.');
})().catch(error=>{console.error(error);process.exitCode=1;});
