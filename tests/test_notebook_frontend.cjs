const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const {createApp, flush} = require('./frontend-dom.cjs');
const rootPath = path.resolve(__dirname, '..');
const research = JSON.parse(fs.readFileSync(path.join(rootPath,'web/map/notes.json'),'utf8'));
const literatureCount = research.notes.filter(n=>n.revisions.at(-1).tags.includes('literature')).length;
const requestTypes = JSON.parse(fs.readFileSync(path.join(rootPath,'web/notebook/request-types.json'),'utf8'));
const emptyResearch = {format:'crucible-theory-local-v1',notes:[],views:[]};
const timeline = (overrides={}) => ({format:'crucible-notebook-timeline-v1',date_basis:'recorded_creation_utc',audience:'currently_visible_notes',as_of:'2026-10-18',total:3,undated_count:0,
 points:[{date:'2026-10-16',created:2,total:2},{date:'2026-10-18',created:1,total:3}],server_time:Date.parse('2026-10-18T12:00:00Z')/1000,...overrides});
const user = {id:1,handle:'alice'};
const content = (title='Private claim') => ({title,claim:'A precise claim',conditions:'Scope',body:'Argument as text',tags:['algebra','ai-written'],kind:'conjecture'});
const revision = (number=1,title='Private claim',status='private') => ({revision:number,content_sha256:'hash-'+number,created_at:100,content:content(title),publication_status:status,...(status==='submitted'?{publication:{requested_at:99}}:{})});
const note = (overrides={}) => {const rev={...revision(),...Object.fromEntries(Object.entries(overrides).filter(([key])=>['revision','content_sha256','content','publication_status','publication'].includes(key)))};const{content:ignored,...metadata}=overrides;return{id:'note-one',owner:user,can_edit:true,created_at:100,revision:rev.revision,content_sha256:rev.content_sha256,publication_status:rev.publication_status,revision_count:1,revisions:[rev],...metadata};};
const deferred = () => {let resolve,reject;const promise=new Promise((a,b)=>{resolve=a;reject=b;});return{promise,resolve,reject};};
const proposalRecord = (id='proposal-one',kind='visualization_nomination') => ({id,kind,status:'submitted',effective:false,test_only_self_review:false});
const proposalNote = (title='A submitted proposal',overrides={}) => {
 const current={...revision(1,title),content_sha256:'a'.repeat(64)};
 return note({...current,revisions:[current],proposal_revision:{revision:1,content_sha256:current.content_sha256,requests:[proposalRecord()]},...overrides});
};
const canonicalContent = value => Array.isArray(value)?'['+value.map(canonicalContent).join(',')+']':value&&typeof value==='object'?'{'+Object.keys(value).sort().map(key=>JSON.stringify(key)+':'+canonicalContent(value[key])).join(',')+'}':JSON.stringify(value);
const curatedHash = r => require('node:crypto').createHash('sha256').update(canonicalContent(Object.fromEntries(['title','claim','conditions','body','tags','kind','references','artifacts','extensions','sections','statements','arguments'].filter(key=>r[key]!==undefined).map(key=>[key,r[key]])))).digest('hex');
const curatedFixture = (id,title,revisions=1) => ({id,revisions:Array.from({length:revisions},(_,index)=>({revision:index+1,createdAt:1000+index,...content(title+(revisions>1?' '+(index+1):''))}))});
const curatedRequest = (source,number=1,overrides={}) => ({id:'request-'+source.id,purpose:'visualization_nomination',primary_source:{note_id:'curated:'+source.id,revision:number,content_sha256:curatedHash(source.revisions[number-1])},assessment:null,...overrides});
const curatedSummary = source => {
 const latest=source.revisions.at(-1),summary={title:latest.title,claim:latest.claim,tags:latest.tags,kind:latest.kind};
 const r={revision:latest.revision,content_sha256:curatedHash(latest),created_at:latest.createdAt/1000,content:summary,publication_status:'curated',summary:true};
 return{id:'curated:'+source.id,source_kind:'curated-research',owner:null,can_edit:false,can_review:false,...r,revisions:[r],revision_count:source.revisions.length};
};
const listQuery = url => new URLSearchParams(url.split('?')[1]);
const cardActions = app => app.q('list').querySelectorAll('.nb-card-actions').flatMap(group=>group.querySelectorAll('button'));
function summaryPage(url,records){
 const query=listQuery(url),term=(query.get('q')||'').toLowerCase(),tag=query.get('tag');
 const filtered=records.filter(record=>{const r=record.revisions.find(rev=>rev.revision===record.revision)?.content||record.revisions.at(-1).content;return(query.get('scope')!=='mine'||record.owner?.id===user.id)&&(query.get('scope')!=='shared'||record.private_shared===true)&&(query.get('scope')!=='literature'||r.tags.includes('literature'))&&(query.get('scope')!=='human'||r.tags.includes('human-written'))&&(!query.has('proposals_only')||record.proposal_revision?.requests.some(row=>['scheme_admission','visualization_nomination','procedure','scoring_nomination','map_nomination','highlight_nomination'].includes(row.kind)))&&(!tag||r.tags.includes(tag))&&(!term||[r.title,r.claim,...r.tags].join(' ').toLowerCase().includes(term));});
 const offset=Number((query.get('after')||'page:0').split(':')[1]),limit=Number(query.get('limit')||25);
 return{notes:filtered.slice(offset,offset+limit),next_after:offset+limit<filtered.length?'page:'+(offset+limit):null};
}
async function filterNotes(app,value){const select=app.root.querySelector('[name="visibility"]');select.value=value;select.dispatchEvent({type:'change'});await flush();}
async function searchNotes(app,value){app.q('search').value=value;app.q('search').dispatchEvent({type:'input'});await app.advanceTimers(250);}
async function boot({account=user,respond,stored=null,mapFactory,currentReleases,noteOrigin,session,digest,reviewOnly=false,readerTools=false,composerOnly=false,onSaved,researchWorkspace=emptyResearch,initialParams=new URLSearchParams(),onMount}={}) {
  const app=await createApp({schemes:[],hash:'#about'});let current=account;const requests=[],storage=[];
  const timers=new Map();let timerId=0;
  app.sandbox.setTimeout=(fn,delay=0)=>{const id=++timerId;timers.set(id,{fn,delay});return id;};
  app.sandbox.clearTimeout=id=>timers.delete(id);
  const advanceTimers=async(ms=250)=>{for(const[id,timer]of [...timers])if(timer.delay<=ms){timers.delete(id);await timer.fn();}await flush();};
  app.sandbox.window.localStorage={getItem:key=>{storage.push(['get',key]);return stored;},setItem:()=>{throw Error('Never write local storage');},removeItem:()=>{throw Error('Never remove local storage');}};
  app.sandbox.crypto.subtle=digest?{digest}:require('node:crypto').webcrypto.subtle;
  app.sandbox.window.confirm=()=>true;app.sandbox.crypto.randomUUID=(()=>{let i=0;return()=>`key-${++i}`;})();
  for(const file of ['store.js','seed.js','notebook.js'])vm.runInContext(fs.readFileSync(path.join(rootPath,'web/notebook',file),'utf8'),app.sandbox,{filename:file});
  const root=app.$('#notebook-workspace');
  const api=async(url,body,options)=>{requests.push({url,body,options});if(respond){const result=await respond(url,body,options);if(result!==undefined)return url==='/map/notes.json'?vm.runInContext('('+JSON.stringify(result)+')',app.sandbox):result;}if(url==='/notebook/request-types.json')return requestTypes;if(url==='/api/notebook/curated-note-numbers')return{numbers:Object.fromEntries(researchWorkspace.notes.map((source,index)=>['curated:'+source.id,index+1]))};if(url.startsWith('/api/notebook/research-requests?source_note_id='))return{requests:[],next_after:null};if(url==='/map/notes.json')return vm.runInContext('('+JSON.stringify(researchWorkspace)+')',app.sandbox);if(url.startsWith('/api/notebook/notes?'))return summaryPage(url,researchWorkspace.notes.map(curatedSummary));if(url.startsWith('/api/notebook/notes/note-one'))return{note:note()};throw Error('Unexpected '+url);};
  let controller,navigationTask=Promise.resolve();
  const navigate=route=>{app.history.pushState(null,'',route);navigationTask=controller.show(new URLSearchParams(route.split('?')[1]||''));return navigationTask;};
  controller=app.sandbox.window.CrucibleNotebook.mount(root,{api,account:()=>current,navigate,mapFactory,currentReleases,noteOrigin,session,reviewOnly,readerTools,composerOnly,onSaved});
  const q=name=>root.querySelector(`[data-nb="${name}"]`);
  onMount?.({root,q});
  if(composerOnly)controller.composeProposal();else await controller.show(initialParams);
  return{...app,root,controller,q,requests,storage,advanceTimers,whenNavigated:()=>navigationTask,setAccount:value=>{current=value;controller.setAccount(value);},show:async(id,rev)=>controller.show(new URLSearchParams(id?{note:id,...(rev?{revision:String(rev)}:{})}:{}))};
}
// Retained auxiliary workflow coverage opts in explicitly; production mounts omit this option.
const bootWithReaderTools = (options={}) => boot({...options,readerTools:true});
function fill(app,title='New mathematical claim'){for(const [key,value]of Object.entries(content(title))){const field=key!=='tags'&&app.root.querySelector(`[name="${key}"]`);if(field)field.value=value;}app.root.querySelector('[name="tags"]').value=JSON.stringify(['algebra','ai-written']);}
const byText=(root,label)=>root.querySelectorAll('button').find(n=>n.textContent===label);
let passed=0;const selectedTests=process.env.CRUCIBLE_NOTE_TEST_PATTERN?new RegExp(process.env.CRUCIBLE_NOTE_TEST_PATTERN):null;async function test(name,fn){if(selectedTests&&!selectedTests.test(name))return;await fn();console.log('PASS '+name);passed++;}
(async()=>{
 for (const managed of [true,false]) await test('general proposal review discloses the correct audience for '+(managed?'author proposals':'nominations'),async()=>{
  let sent;const source={note_id:'note-one',revision:3,content_sha256:'a'.repeat(64),content:content('Long proposal')};
  source.content.body='LONG_BODY_MUST_USE_NOTE_READER';
  let record={id:'mvp-review',title:'Long proposal',purpose:'general_proposal',question:'Please assess the proposal and supporting evidence in this exact note revision.',packet_sha256:'b'.repeat(64),sources:[source],can_review:true,review_available:true,can_retract:false,assessment:null};
  if(managed)record.proposal_case={note_id:source.note_id,current_request_id:record.id,is_current:true,closed:null};
  const app=await boot({reviewOnly:true,initialParams:new URLSearchParams('section=research&research_request=mvp-review'),respond:(url,body)=>{
   if(url.endsWith('/assessments')&&body){sent=JSON.parse(JSON.stringify(body));record={...record,can_review:false,assessment:{outcome:'recommend',findings:body.findings,limitations:body.limitations,checks:body.checks}};return{request:record};}
   if(url.endsWith('/mvp-review'))return{request:record};
  }});
  const full=app.q('full'),open=full.querySelector('.nb-proposal-open');
  assert.ok(open);assert.equal(open.textContent,'Open note');assert.notEqual(open.target,'_blank');
  assert.equal(open.href,'#notebook?note=note-one&revision=3&sha256='+'a'.repeat(64));
  assert.doesNotMatch(full.textContent,/LONG_BODY_MUST_USE_NOTE_READER|Frozen source|Download review packet|Review scope|What reviewers/);
  const form=full.querySelector('.nb-proposal-review-form');assert.ok(form);
  assert.equal(form.querySelectorAll('textarea').length,1);assert.equal(form.querySelectorAll('select').length,1);
  form.querySelector('[name="assessment-outcome"]').value='recommend';form.querySelector('[name="assessment-findings"]').value='Accepted for implementation.';
  form.dispatchEvent({type:'submit'});await flush();
  assert.equal(sent.start_implementation,true);assert.equal(sent.public_feedback,managed ? true : undefined);assert.equal(sent.packet_sha256,'b'.repeat(64));
  assert.match(form.textContent,managed ? /Everyone who can read this proposal/ : /Only the requester and reviewers/);
  assert.deepEqual(sent.checks,{sources:'not_checked',mathematics:'not_checked',reproduction:'not_checked'});
 });
 await test('unfinished proposal feedback follows the account and exact packet across multiple review pages',async()=>{
  const params=id=>new URLSearchParams({section:'research',research_request:id});
  const source={note_id:'note-one',revision:2,content_sha256:'a'.repeat(64),content:content()};
  let digest='a'.repeat(64);
  const app=await boot({reviewOnly:true,initialParams:params('first'),respond:url=>{
   const id=url.split('/').pop();
   if(['first','second'].includes(id))return{request:{id,title:id,purpose:'general_proposal',sources:[source],can_review:true,review_available:true,packet_sha256:digest}};
  }});
  const field=name=>app.q('full').querySelector('[name="assessment-'+name+'"]');
  const fill=(name,value)=>{field(name).value=value;field(name).dispatchEvent({type:'input'});};
  assert.match(app.q('full').textContent,/Submitted note · Revision 2/);
  fill('outcome','decline');fill('findings','Earlier feedback for A.');
  await app.controller.show(params('second'));assert.equal(field('findings').value,'');assert.equal(field('outcome').value,'');
  fill('outcome','changes_requested');fill('findings','Feedback for B.');
  await app.controller.show(params('first'));assert.equal(field('outcome').value,'decline');assert.equal(field('findings').value,'Earlier feedback for A.');
  await app.controller.show(params('second'));assert.equal(field('outcome').value,'changes_requested');assert.equal(field('findings').value,'Feedback for B.');
  digest='d'.repeat(64);await app.controller.show(params('second'));assert.equal(field('findings').value,'');
  digest='a'.repeat(64);app.setAccount({id:2,handle:'reviewer_two'});await app.controller.show(params('first'));
  assert.equal(field('findings').value,'');assert.equal(field('outcome').value,'');
 });
 for (const state of ['superseded','withheld','changed']) await test('only the same readable proposal can show unsent feedback on return – '+state,async()=>{
  const params=id=>new URLSearchParams({section:'research',research_request:id});
  const source={note_id:'note-one',revision:2,content_sha256:'a'.repeat(64),content:content()};
  let replaced=false;
  const app=await boot({reviewOnly:true,initialParams:params('first'),respond:url=>{
   const id=url.split('/').pop(),old=replaced&&id==='first';
   if(['first','second'].includes(id))return{request:{id,title:id,purpose:'general_proposal',sources:[source],
    can_review:!old,review_available:true,packet_sha256:(old&&state==='changed'?'b':'a').repeat(64),
    withdrawn_source:old&&state==='withheld',proposal_case:{is_current:!old,current_request_id:'second'}}};
  }});
  const text=app.q('full').querySelector('[name="assessment-findings"]');
  text.value='Private unsent observation.';text.dispatchEvent({type:'input'});
  await app.controller.show(params('second'));
  replaced=true;await app.controller.show(params('first'));
  assert.equal(app.q('full').querySelector('.nb-proposal-review-form'),null);
  assert.equal(app.q('full').textContent.includes('Private unsent observation.'),state==='superseded');
  await app.controller.show(params('second'));
  assert.equal(app.q('full').querySelector('[name="assessment-findings"]').value,'');
  assert.doesNotMatch(app.q('full').textContent,/unsent observation/);
 });
 await test('declined proposals show the published note, not a request for revisions',async()=>{
  const record={id:'declined',title:'A proposal',purpose:'general_proposal',packet_sha256:'b'.repeat(64),sources:[{note_id:'note-one',revision:1,content_sha256:'a'.repeat(64),content:content()}],can_review:false,can_retract:true,assessment:{outcome:'decline',findings:'Not in scope.'}};
  const app=await boot({initialParams:new URLSearchParams('research_request=declined'),respond:url=>url.endsWith('/declined')?{request:record}:undefined});
  assert.equal(app.q('full').querySelector('.nb-proposal-open').textContent,'View published note');
  assert.match(app.q('full').textContent,/This submission is closed/);assert.equal(app.q('full').querySelector('.nb-proposal-actions'),null);
 });
 await test('MVP author proposal actions match and retract uses a compact confirmation',async()=>{
  const record={id:'mvp-author',title:'A proposal',purpose:'general_proposal',packet_sha256:'b'.repeat(64),sources:[{note_id:'note-one',revision:1,content_sha256:'a'.repeat(64),content:content()}],can_review:false,can_retract:true,assessment:{outcome:'changes_requested',findings:'Please revise the wording.'}};
  const app=await boot({initialParams:new URLSearchParams('research_request=mvp-author'),respond:url=>url.endsWith('/mvp-author')?{request:record}:undefined});
  const actions=app.q('full').querySelector('.nb-proposal-actions'),revise=actions.querySelector('a'),retract=byText(actions,'Retract proposal');
  assert.equal(revise.textContent,'Revise note');assert.equal(revise.className,retract.className);
  retract.click();const dialog=actions.querySelector('dialog');assert.equal(dialog.open,true);assert.equal(dialog.classList.contains('nb-publish-dialog'),true);
  assert.equal(dialog.querySelectorAll('input,textarea,select').length,0);byText(dialog,'Cancel').click();assert.equal(dialog.open,false);
  assert.equal(app.requests.some(row=>row.body),false);
 });
 await test('MVP an implemented proposal keeps its note and history without revision or retraction actions',async()=>{
  const record={id:'mvp-completed',title:'An implemented proposal',purpose:'general_proposal',packet_sha256:'b'.repeat(64),sources:[{note_id:'note-one',revision:1,content_sha256:'a'.repeat(64),content:content()}],can_review:false,can_retract:true,assessment:{outcome:'recommend',findings:'Accepted.'},implementation:{status:'completed'}};
  const app=await boot({initialParams:new URLSearchParams('research_request=mvp-completed'),respond:url=>url.endsWith('/mvp-completed')?{request:record}:undefined});
  const full=app.q('full');assert.ok(full.querySelector('.nb-proposal-open'));assert.match(full.textContent,/Proposal — Implemented/);
  assert.equal(full.querySelector('.nb-proposal-actions'),null);assert.equal(byText(full,'Retract proposal'),undefined);assert.equal(byText(full,'Mark implemented'),undefined);
 });
 await test('MVP publication already requested uses Submit proposal',async()=>{
  for(const state of ['private','submitted','cancelled','changes_requested','approved']){
   const stored=note({publication_status:state,content:{...content(),extensions:{note_type:'proposal'}}});
   const app=await boot({respond:url=>url.startsWith('/api/notebook/notes/note-one')?{note:stored}:undefined});await app.show('note-one');
   assert.equal(Boolean(byText(app.q('full'),'Submit proposal')),['approved','submitted'].includes(state),state);
   assert.equal(Boolean(byText(app.q('full'),'Publish and submit proposal')),['private','cancelled'].includes(state),state);
  }
 });
 await test('note cards distinguish returned screening and proposal feedback from private drafts',async()=>{
  const returned=note({...revision(1,'Returned by screening','changes_requested')});
  const draft=note({id:'draft',...revision(1,'Unsubmitted draft')});
  const proposal=proposalNote('Returned scheme proposal',{id:'proposal',publication_status:'approved',revisions:[revision(1,'Returned scheme proposal','approved')],
   proposal_revision:{revision:1,content_sha256:'a'.repeat(64),requests:[{...proposalRecord('scheme','scheme_admission'),status:'changes_requested'}]}});
  const retracted=proposalNote('Retracted proposal',{id:'retracted',proposal_revision:{revision:1,content_sha256:'a'.repeat(64),requests:[{...proposalRecord(),status:'changes_requested',retracted:true}]}});
  const records=[returned,draft,proposal,retracted];
  const app=await boot({respond:url=>url.startsWith('/api/notebook/notes?')?summaryPage(url,records):undefined});
  for(const [id,label]of[['note-one','Changes requested'],['draft','Private'],['retracted','Private']]){
   assert.equal(app.q('list').querySelector('[data-note-id="'+id+'"]').querySelector('.nb-row-state').textContent,label);
  }
  assert.match(app.q('list').querySelector('[data-note-id="proposal"]').textContent,/Proposal — Needs revision/);
 });
 await test('proposal feedback retains its Reviews tab with an attention marker and exact source history',async()=>{
  const returned={...revision(1,'A returned note','changes_requested'),publication:{reason:'First detailed finding.\n\nSecond detailed finding.',decision_source:'automated'}};
  returned.content.extensions={note_type:'proposal'};
  returned.content.references=[{title:'A cited source',url:'https://example.com/research'}];
  const saved=note({...returned,revisions:[returned]});
  const app=await boot({respond:url=>url.startsWith('/api/notebook/notes/note-one')?{note:saved}:undefined});
  await app.show('note-one');
  const full=app.q('full'),reviews=full.querySelector('.nb-note-reviews'),button=byText(full,'Reviews');
  assert.ok(button);assert.ok(button.querySelector('.nb-review-alert'));assert.equal(reviews.hidden,true);
  assert.equal(full.querySelector('.nb-author-feedback'),null);
  button.click();assert.equal(reviews.hidden,false);assert.equal(full.querySelector('.nb-readable-view').hidden,true);
  assert.equal(full.querySelector('.nb-full-text').hidden,true);assert.equal(full.querySelector('.nb-citations').hidden,true);
  assert.match(reviews.textContent,/Changes requested.*Automatic screening.*First detailed finding.*Second detailed finding/s);
  assert.ok(byText(reviews,'Revise note'));
  byText(full,'Human Explanation').click();assert.equal(reviews.hidden,true);assert.equal(full.querySelector('.nb-citations').hidden,false);
  assert.equal(saved.revisions[0].publication.reason,returned.publication.reason);
 });
 for(const state of ['approved','submitted','changes_requested']) await test('ordinary '+state+' notes omit Reviews while preserving actionable publication feedback',async()=>{
  const returned={...revision(1,'An ordinary note',state),publication:{reason:state==='changes_requested'?'Please remove the accidentally included address.':'',decision_source:'automated'}};
  const saved=note({...returned,revisions:[returned]});
  const app=await boot({respond:url=>url.startsWith('/api/notebook/notes/note-one')?{note:saved}:undefined});
  await app.show('note-one');const full=app.q('full');
  assert.equal(byText(full,'Reviews'),undefined);assert.equal(full.querySelector('.nb-note-reviews'),null);
  assert.ok(byText(full,'Human Explanation'));assert.ok(byText(full,'Research details'));
  if(state==='changes_requested') {
   assert.match(full.textContent,/Changes requested.*Please remove the accidentally included address/s);
   assert.ok(byText(full,'Edit'));
  }
 });
 const exactLoc = (alias='P.3',noteId='source-note') => '/#notebook?loc='+alias+'&note='+noteId+'&revision=2&sha256='+'a'.repeat(64)+'&passage=p1-b-1-3';
 await test('editing shortens guarded links and saves the exact original pins without resolving again',async()=>{
  const link=exactLoc(),body='See [premise]('+link+').\n\n`[example]('+link+')`\n\n```md\n[example]('+link+')\n```';
  const original=content();original.body=body;original.sections=[{id:'idea',title:'Idea',body:'Use [P.3]('+link+').'}];
  let saved;const app=await boot({respond:(url,payload)=>url.endsWith('/revisions')&&payload?(saved=payload,{note:note()}):url.startsWith('/api/notebook/notes/note-one')?{note:note({content:original})}:undefined});
  original.sections=vm.runInContext('('+JSON.stringify(original.sections)+')',app.sandbox);
  await app.show('note-one');byText(app.q('full'),'Edit').click();
  assert.equal(app.root.querySelector('[name="body"]').value,'See [premise](loc:P.3).\n\n`[example]('+link+')`\n\n```md\n[example]('+link+')\n```');
  assert.ok(app.q('dialog-body').querySelectorAll('textarea').some(field=>field.value==='Use [P.3](loc:P.3).'));
  app.root.querySelector('.nb-form').dispatchEvent({type:'submit'});await flush();
  assert.ok(saved,app.q('dialog-body').textContent);assert.equal(saved.content.body,body);assert.deepEqual(JSON.parse(JSON.stringify(saved.content.sections)),JSON.parse(JSON.stringify(original.sections)));
  assert.equal(app.requests.some(request=>request.url.startsWith('/api/notebook/locs')),false);
 });
 await test('new short loc links resolve once, freeze editing while pending, and persist a guarded citation',async()=>{
  const waiting=deferred(),link=exactLoc();let saved;
  const app=await boot({respond:(url,payload)=>url==='/api/notebook/locs/P.3'?waiting.promise:url==='/api/notebook/notes'&&payload?(saved=payload,{note:note()}):undefined});
  app.q('new').click();fill(app);const body=app.root.querySelector('[name="body"]');body.value='Use [premise](loc:P.3), then [again](loc:P.3).';
  const form=app.root.querySelector('.nb-form');form.dispatchEvent({type:'submit'});await flush();assert.equal(body.disabled,true);assert.equal(saved,undefined);
  waiting.resolve({loc:'P.3',url:link,reference:{note_id:'source-note',revision:2,content_sha256:'a'.repeat(64),passage:'p1-b-1-3'}});await flush();
  assert.equal(saved.content.body,'Use [premise]('+link+'), then [again]('+link+').');assert.equal(app.requests.filter(request=>request.url==='/api/notebook/locs/P.3').length,1);
 });
 await test('unavailable and inconsistent short locs leave the draft editable without a save',async()=>{
  for(const response of [null,{loc:'P.3',url:exactLoc(),reference:{note_id:'different',revision:2,content_sha256:'a'.repeat(64),passage:'p1-b-1-3'}}]){
   let saved;const app=await boot({respond:(url,payload)=>{if(url==='/api/notebook/locs/P.3'){if(response===null)throw Object.assign(Error('Note not found.'),{status:404});return response;}if(url==='/api/notebook/notes'&&payload){saved=payload;return{note:note()};}}});
   app.q('new').click();fill(app);const body=app.root.querySelector('[name="body"]');body.value='Use [premise](loc:P.3).';app.root.querySelector('.nb-form').dispatchEvent({type:'submit'});await flush();
   assert.equal(saved,undefined);assert.equal(body.value,'Use [premise](loc:P.3).');assert.equal(body.disabled,false);assert.match(app.q('dialog-body').textContent,/draft is still here/);
  }
 });
 await test('derived section shorthand saves portable pins for headings, legacy statements and companion sections',async()=>{
  for(const [anchor,key,id] of [['passage','passage','p1-b-1-3'],['statement','statement_id','premise'],['note_section','section_id','explanation']]){
   const loc='56.2.1@3',digest='a'.repeat(64),link='/#notebook?'+new URLSearchParams({loc,note:'source-note',revision:'3',sha256:digest,[anchor]:id});let saved;
   const app=await boot({respond:(url,payload)=>url==='/api/notebook/locs/'+loc?{loc,url:link,reference:{note_id:'source-note',revision:3,content_sha256:digest,[key]:id}}:url==='/api/notebook/notes'&&payload?(saved=payload,{note:note()}):undefined});
   app.q('new').click();fill(app);app.root.querySelector('[name="body"]').value='Use [Assumption 56.2.1](loc:'+loc+').';
   app.root.querySelector('.nb-form').dispatchEvent({type:'submit'});await flush();
   assert.equal(saved.content.body,'Use [Assumption 56.2.1]('+link+').');
   assert.equal(app.requests.filter(r=>r.url==='/api/notebook/locs/'+loc).length,1);
  }
 });
 await test('ambiguous and foreign loc links stay full and are never silently retargeted',async()=>{
  const links=[exactLoc(),exactLoc('P.3','another-note'),'https://different.example'+exactLoc('P.7')];
  const original={...content(),body:links.map((link,i)=>'[source '+i+']('+link+')').join('\n')};let saved;
  const app=await boot({respond:(url,payload)=>url.endsWith('/revisions')&&payload?(saved=payload,{note:note()}):url.startsWith('/api/notebook/notes/note-one')?{note:note({content:original})}:undefined});
  await app.show('note-one');byText(app.q('full'),'Edit').click();assert.equal(app.root.querySelector('[name="body"]').value,original.body);
  app.root.querySelector('.nb-form').dispatchEvent({type:'submit'});await flush();assert.equal(saved.content.body,original.body);assert.equal(app.requests.some(row=>row.url.startsWith('/api/notebook/locs')),false);
 });
 await test('loc resolution cannot save after the editor is closed or identity changes',async()=>{
  const waiting=deferred();let saved;const app=await boot({respond:(url,payload)=>url==='/api/notebook/locs/P.3'?waiting.promise:url==='/api/notebook/notes'&&payload?(saved=payload,{note:note()}):undefined});
  app.q('new').click();fill(app);app.root.querySelector('[name="body"]').value='[premise](loc:P.3)';app.root.querySelector('.nb-form').dispatchEvent({type:'submit'});await flush();
  app.setAccount({id:9,handle:'different'});waiting.resolve({loc:'P.3',url:exactLoc(),reference:{note_id:'source-note',revision:2,content_sha256:'a'.repeat(64),passage:'p1-b-1-3'}});await flush();assert.equal(saved,undefined);
 });
 await test('unlabelled historical notes can request publication without editing',async()=>{
  const original={...content(),tags:['algebra']};const app=await boot({respond:url=>url.startsWith('/api/notebook/notes/note-one')?{note:note({content:original})}:undefined});await app.show('note-one');byText(app.q('full'),'Publish').click();
  assert.ok(byText(app.q('dialog-body'),'Send publish request'));assert.equal(byText(app.q('dialog-body'),'Choose authorship'),undefined);assert.equal(app.requests.some(row=>row.url.includes('/publication-requests')),false);
 });
 await test('ordinary authoring requires title and prose, not a prescribed outline',async()=>{
  let saved;const app=await boot({respond:(url,body)=>url==='/api/notebook/notes'&&body?(saved=body,{note:note({content:body.content})}):undefined});
  app.q('new').click();const dialog=app.q('dialog-body');
  assert.equal(dialog.querySelector('.nb-writing-context'),null);
  assert.equal(dialog.querySelector('[name="claim"]'),null);assert.equal(dialog.querySelector('[name="conditions"]'),null);
  assert.equal(dialog.querySelector('[name="title"]').required,true);assert.equal(dialog.querySelector('[name="body"]').required,true);
  dialog.querySelector('[name="authorship"]').value='human-written';dialog.querySelector('[name="authorship"]').dispatchEvent({type:'change'});
  dialog.querySelector('[name="title"]').value='A short question';dialog.querySelector('[name="body"]').value='Could this family admit a different reduction?';
  dialog.querySelector('.nb-form').dispatchEvent({type:'submit'});await flush();
  assert.equal(saved.content.claim,'');assert.equal(saved.content.conditions,'');assert.equal(saved.content.sections,undefined);
  assert.equal(saved.content.body,'Could this family admit a different reduction?');
  assert.equal(app.q('notice').classList.contains('nb-sr-only'),true);
 });
 await test('cancelled publication is simply private in the ordinary reader',async()=>{
  const saved=note({...revision(1,'A private note','cancelled'),publication:{decision:'cancelled',scope:'Historical scope'}});
  const app=await boot({respond:url=>url.startsWith('/api/notebook/notes/note-one')?{note:saved}:undefined});await app.show('note-one');
  assert.equal(app.q('full').querySelector('.nb-publication-state').textContent,'Private');
  assert.doesNotMatch(app.q('full').textContent,/Publish request cancelled|Historical scope/);assert.ok(byText(app.q('full'),'Publish'));
  assert.equal(app.q('full').querySelector('.nb-tags').querySelectorAll('button').length,0);
 });
 await test('list rows retain quiet status while all publication controls and dates stay inside',async()=>{
  const rows=['private','submitted','approved'].map((state,index)=>note({id:'note-'+index,...revision(1,state,state)}));
  const app=await boot({respond:url=>url.startsWith('/api/notebook/notes?')?{notes:rows,next_after:null}:undefined});
  const entries=app.q('list').querySelectorAll('.nb-reading-entry');
  assert.equal(byText(app.q('list'),'Edit'),undefined);
  assert.equal(app.q('list').querySelector('.nb-row-publication'),null);assert.equal(app.q('list').querySelector('.nb-note-time'),null);
  assert.deepEqual(entries.map(row=>row.querySelector('.nb-row-state')?.textContent||null),['Private','In review',null]);
 });
 await test('published-note withdrawal preserves public history and retries its exact saved request',async()=>{
  const saved=note({...revision(1,'Published work','approved')});let writes=0,first;
  const app=await boot({respond:(url,body)=>{
    if(url.startsWith('/api/notebook/notes?'))return{notes:[saved]};
    if(url==='/api/notebook/notes/note-one')return{note:saved};
    if(url.endsWith('/author-withdrawals')){writes++;if(!first)first=JSON.parse(JSON.stringify(body));else assert.deepEqual(JSON.parse(JSON.stringify(body)),first);if(writes===1)throw Object.assign(Error('Lost response'),{status:503});return{note_id:saved.id,withdrawn:true};}
  }});
  await app.show('note-one');byText(app.q('full'),'Withdraw').click();await flush();assert.equal(writes,0);
  assert.match(app.q('dialog-body').textContent,/Published versions will remain readable/);
  byText(app.q('dialog-body'),'Withdraw').click();await flush();assert.equal(writes,1);
  byText(app.q('dialog-body'),'Retry withdrawal').click();await flush();assert.equal(writes,2);
  assert.equal(first.revision,1);assert.equal(first.content_sha256,'hash-1');
 });
 await test('pending request retraction confirms before changing visibility',async()=>{
  const saved=note({...revision(1,'Submitted work','submitted')});
  const app=await boot({respond:url=>url.startsWith('/api/notebook/notes?')?{notes:[saved]}:url==='/api/notebook/notes/note-one'?{note:saved}:undefined});
  await app.show('note-one');byText(app.q('full'),'Retract').click();await flush();
  assert.equal(app.q('dialog-title').textContent,'Cancel publish request?');
  assert.ok(byText(app.q('dialog-body'),'Cancel publish request'));assert.equal(app.requests.some(row=>row.body),false);
 });
 await test('warm votes use one write and undo remains immediate while the first receipt is held',async()=>{
  const hash='c'.repeat(64),first=deferred(),second=deferred();let value=0,version=0;const writes=[];
  const rating=()=>({raters:value,can_rate:true,your_rating:{value,version,revision:1,content_sha256:hash}});
  const saved=()=>note({...revision(1,'Published research','approved'),content_sha256:hash,owner:{id:2,handle:'bob'},can_edit:false,published_at:100,rating:{raters:value},my_vote:rating().your_rating});
  const app=await boot({respond:async(url,body)=>{
   if(url.includes('/rating')){
    assert.ok(body,'ordinary voting must not wait for a preliminary GET');writes.push({...body});
    await (writes.length===1?first:second).promise;value=body.value;version++;
    return{note_id:'note-one',rating:rating()};
   }
   if(url.startsWith('/api/notebook/notes?'))return{notes:[saved()],next_after:null};
   if(url==='/api/notebook/notes/note-one')return{note:saved()};
  }});
  const control=app.q('list').querySelector('.nb-vote-control');control.click();
  assert.equal(control.querySelector('.nb-vote-total').textContent,'1');assert.equal(control.disabled,false);
  assert.equal(writes.length,1);control.click();
  assert.equal(control.getAttribute('aria-pressed'),'false');assert.equal(control.querySelector('.nb-vote-total').textContent,'0');
  assert.equal(writes.length,1,'one write at a time');
  await app.show('note-one');const reader=app.q('full').querySelector('.nb-vote-control');
  assert.equal(reader.getAttribute('aria-pressed'),'false');assert.equal(reader.disabled,false);
  first.resolve();await flush();
  assert.deepEqual(writes.map(({value,expected_version})=>[value,expected_version]),[[1,0],[0,1]]);
  assert.equal(reader.querySelector('.nb-vote-total').textContent,'0','the first receipt must not flash the superseded selection');
  second.resolve();await flush();await app.show();
  assert.equal(value,0);assert.equal(app.q('list').querySelector('.nb-vote-total').textContent,'0');
  assert.equal(app.requests.filter(row=>row.url.includes('/rating')&&!row.body).length,0);
  assert.equal(app.q('notice').textContent,'');
 });
 await test('rapid vote undo vote coalesces to one write and keeps the exact clicked revision',async()=>{
  const hash='c'.repeat(64),gate=deferred();let writes=0;
  const saved=note({...revision(3,'Published research','approved'),content_sha256:hash,owner:{id:2,handle:'bob'},published_at:100,rating:{raters:7},my_vote:{value:0,version:4,revision:2,content_sha256:'d'.repeat(64)}});
  const app=await boot({respond:async(url,body)=>{
   if(url.includes('/rating')){assert.ok(body);writes++;assert.deepEqual(JSON.parse(JSON.stringify(body)),{value:1,expected_version:4,revision:3,content_sha256:hash});await gate.promise;
    return{note_id:saved.id,rating:{raters:8,can_rate:true,your_rating:{value:1,version:5,revision:3,content_sha256:hash}}};}
   if(url.startsWith('/api/notebook/notes?'))return{notes:[saved],next_after:null};
  }});
  const control=app.q('list').querySelector('.nb-vote-control');control.click();control.click();control.click();
  assert.equal(control.querySelector('.nb-vote-total').textContent,'8');gate.resolve();await flush();
  assert.equal(writes,1);assert.equal(control.getAttribute('aria-pressed'),'true');
 });
 await test('a legacy cold vote can be undone before its read returns without sending a write',async()=>{
  const hash='c'.repeat(64),gate=deferred();let writes=0;
  const saved=note({...revision(1,'Published research','approved'),content_sha256:hash,owner:{id:2,handle:'bob'},published_at:100});
  const app=await boot({respond:async(url,body)=>{
   if(url.includes('/rating')){if(body)writes++;await gate.promise;return{note_id:saved.id,revision:1,content_sha256:hash,rating:{raters:0,can_rate:true,your_rating:{value:0,version:0}}};}
   if(url.startsWith('/api/notebook/notes?'))return{notes:[saved],next_after:null};
  }});
  const control=app.q('list').querySelector('.nb-vote-control');control.click();control.click();
  assert.equal(control.getAttribute('aria-pressed'),'false');gate.resolve();await flush();
  assert.equal(writes,0);assert.equal(control.querySelector('.nb-vote-total').textContent,'0');
 });
 await test('a lost vote receipt is retried identically before applying an already requested undo',async()=>{
  const hash='c'.repeat(64),gate=deferred(),writes=[];
  const saved=note({...revision(1,'Published research','approved'),content_sha256:hash,owner:{id:2,handle:'bob'},published_at:100,rating:{raters:3},my_vote:{value:0,version:0}});
  const app=await boot({respond:async(url,body)=>{
   if(url.includes('/rating')){
    assert.ok(body);writes.push({...body});
    if(writes.length===1){await gate.promise;throw Object.assign(Error('Response lost'),{status:0});}
    return{note_id:saved.id,rating:{raters:3+body.value,can_rate:true,your_rating:{...body,version:body.expected_version+1}}};
   }
   if(url.startsWith('/api/notebook/notes?'))return{notes:[saved],next_after:null};
  }});
  const control=app.q('list').querySelector('.nb-vote-control');control.click();control.click();
  gate.resolve();await flush();assert.equal(writes.length,1);assert.equal(control.querySelector('.nb-vote-total').textContent,'3');
  assert.match(app.q('notice').textContent,/could not be confirmed/);
  control.click();await flush();assert.deepEqual(writes[1],writes[0]);
  assert.deepEqual(writes.map(({value,expected_version})=>[value,expected_version]),[[1,0],[1,0],[0,1]]);
  assert.equal(control.getAttribute('aria-pressed'),'false');assert.equal(control.querySelector('.nb-vote-total').textContent,'3');
  assert.equal(app.q('notice').textContent,'');
 });
 await test('a definite undo rejection restores the confirmed count and selection',async()=>{
  const hash='c'.repeat(64),gate=deferred();let writes=0;
  const saved=note({...revision(1,'Published research','approved'),content_sha256:hash,owner:{id:2,handle:'bob'},published_at:100,rating:{raters:9},my_vote:{value:1,version:3,revision:1,content_sha256:hash}});
  const app=await boot({respond:async(url,body)=>{
   if(url.includes('/rating')){assert.ok(body);writes++;await gate.promise;throw Object.assign(Error('Access changed.'),{status:403});}
   if(url.startsWith('/api/notebook/notes?'))return{notes:[saved],next_after:null};
  }});
  const control=app.q('list').querySelector('.nb-vote-control');control.click();
  assert.equal(control.querySelector('.nb-vote-total').textContent,'8');gate.resolve();await flush();
  assert.equal(writes,1);assert.equal(control.querySelector('.nb-vote-total').textContent,'9');
  assert.equal(control.getAttribute('aria-pressed'),'true');assert.equal(control.disabled,false);
  assert.match(app.q('notice').textContent,/not saved.*Access changed/);
 });
 for(const outcome of ['success','another conflict','undo during refresh']) await test('vote conflicts use one bounded refresh: '+outcome,async()=>{
  const hash='c'.repeat(64),gate=deferred(),writes=[];let reads=0;
  const saved=note({...revision(1,'Published research','approved'),content_sha256:hash,owner:{id:2,handle:'bob'},published_at:100,rating:{raters:2},my_vote:{value:0,version:0}});
  const app=await boot({respond:async(url,body)=>{
   if(url.includes('/rating')){
    if(!body){reads++;await gate.promise;return{note_id:saved.id,revision:1,content_sha256:hash,rating:{raters:2,can_rate:true,your_rating:{value:0,version:2,revision:1,content_sha256:hash}}};}
    writes.push({...body});if(writes.length===1||outcome==='another conflict')throw Object.assign(Error('Rating changed elsewhere.'),{status:409});
    return{note_id:saved.id,rating:{raters:3,can_rate:true,your_rating:{value:1,version:3,revision:1,content_sha256:hash}}};
   }
   if(url.startsWith('/api/notebook/notes?'))return{notes:[saved],next_after:null};
  }});
  const control=app.q('list').querySelector('.nb-vote-control');control.click();await flush();
  if(outcome==='undo during refresh')control.click();
  gate.resolve();await flush();assert.equal(reads,1);
  assert.equal(writes.length,outcome==='undo during refresh'?1:2);
  if(writes[1])assert.equal(writes[1].expected_version,2);
  assert.equal(control.getAttribute('aria-pressed'),String(outcome==='success'));
  if(outcome==='another conflict')assert.match(app.q('notice').textContent,/changed elsewhere/);
 });
 await test('a mismatched exact vote receipt cannot confirm a write or release queued undo',async()=>{
  const hash='c'.repeat(64),gate=deferred(),writes=[];
  const saved=note({...revision(1,'Published research','approved'),content_sha256:hash,owner:{id:2,handle:'bob'},published_at:100,rating:{raters:0},my_vote:{value:0,version:0}});
  const app=await boot({respond:async(url,body)=>{
   if(url.includes('/rating')){assert.ok(body);writes.push({...body});await gate.promise;
    return{note_id:saved.id,rating:{raters:1,can_rate:true,your_rating:{value:1,version:1,revision:2,content_sha256:'d'.repeat(64)}}};}
   if(url.startsWith('/api/notebook/notes?'))return{notes:[saved],next_after:null};
  }});
  const control=app.q('list').querySelector('.nb-vote-control');control.click();control.click();gate.resolve();await flush();
  assert.equal(writes.length,1);assert.equal(control.querySelector('.nb-vote-total').textContent,'0');
  assert.match(app.q('notice').textContent,/could not be confirmed/);
  control.click();await flush();assert.equal(writes.length,2);assert.deepEqual(writes[1],writes[0]);
 });
 await test('human votes read the exact pin, share the account version and retry the identical uncertain write',async()=>{
  const digest='a'.repeat(64),saved=note({...revision(1,'Published research','approved'),content_sha256:digest,
   owner:{id:2,handle:'bob'},can_edit:false,published_at:100});
  let writes=0,body;const rating={score:0,raters:0,can_rate:true,your_rating:{value:0,version:0}};
  const app=await boot({respond:(url,payload)=>{
   if(url.includes('/rating')){
    if(!payload)return{note_id:saved.id,revision:1,content_sha256:digest,rating};
    writes++;if(!body)body=JSON.parse(JSON.stringify(payload));else assert.deepEqual(JSON.parse(JSON.stringify(payload)),body);
    if(writes===1)throw Object.assign(Error('Response lost'),{status:0});
    return{note_id:saved.id,rating:{score:1,raters:1,can_rate:true,your_rating:{value:1,version:1,revision:1,content_sha256:digest}}};
   }
   if(url.startsWith('/api/notebook/notes?'))return{notes:[saved],next_after:null};
  }});
  app.q('list').querySelector('.nb-vote-control').click();await flush();
  assert.match(app.requests.find(row=>row.url.includes('/rating?')).url,/revision=1&content_sha256=a{64}/);
  assert.equal(writes,1);assert.equal(body.expected_version,0);assert.equal(body.value,1);assert.equal(body.content_sha256,digest);
  app.q('list').querySelector('.nb-vote-control').click();await flush();assert.equal(writes,2);assert.equal(app.q('dialog').open,false);
  assert.equal(app.q('list').querySelector('.nb-vote-total').textContent,'1');assert.ok(app.q('list').querySelector('.nb-voted'));
 });
 await test('an older-revision vote can be removed without silently moving its endorsement to the displayed revision',async()=>{
  const digest='a'.repeat(64),old='b'.repeat(64),saved=note({...revision(2,'New explanation','approved'),content_sha256:digest,
   owner:{id:2,handle:'bob'},can_edit:false,published_at:100,my_vote:{value:1,revision:1,content_sha256:old}});let written;
  const app=await boot({respond:(url,body)=>{
   if(url.includes('/rating')){
    const rating={score:body?0:1,raters:body?0:1,can_rate:true,your_rating:{value:body?0:1,version:body?4:3,revision:1,content_sha256:old}};
    if(body){written=body;return{note_id:saved.id,rating};}
    return{note_id:saved.id,revision:2,content_sha256:digest,rating};
   }
   if(url.startsWith('/api/notebook/notes?'))return{notes:[saved],next_after:null};
  }});
  app.q('list').querySelector('.nb-vote-control').click();await flush();
  assert.equal(written.value,0);assert.equal(written.revision,1);assert.equal(written.content_sha256,old);assert.equal(written.expected_version,3);
 });
 await test('vote reads cannot restore controls after account change and own notes never offer self-votes',async()=>{
  const digest='a'.repeat(64),saved=note({...revision(1,'Published research','approved'),content_sha256:digest,published_at:100});
  const gate=deferred();const app=await boot({respond:url=>url.includes('/rating')?gate.promise:url.startsWith('/api/notebook/notes?')?{notes:[saved],next_after:null}:undefined});
  assert.equal(app.q('list').querySelector('.nb-vote-control'),null);
  assert.equal(app.q('list').querySelector('.nb-author-link').textContent,'You');
  assert.match(app.q('list').querySelector('.nb-own-votes').title,/other people can upvote/);
  saved.owner={id:2,handle:'bob'};app.controller.invalidateReads();await app.show();
  app.q('list').querySelector('.nb-vote-control').click();await flush();app.setAccount({id:3,handle:'carol'});
  gate.resolve({note_id:saved.id,revision:1,content_sha256:digest,rating:{score:0,raters:0,can_rate:true,your_rating:{value:0,version:0}}});await flush();
  assert.equal(app.q('dialog').open,false);assert.equal(app.q('dialog-body').querySelector('.nb-vote-choice'),null);assert.equal(app.requests.some(row=>row.body),false);
 });
 await test('curated votes stay synchronized between a warmed reader and list in both directions',async()=>{
  const source=curatedFixture('voting','A shared premise'),id='curated:voting',hash=curatedHash(source.revisions[0]);
  let value=0,version=0;
  const rating=()=>({raters:value,can_rate:true,your_rating:{value,version,revision:1,content_sha256:hash}});
  const app=await boot({researchWorkspace:{...emptyResearch,notes:[source]},respond:(url,body)=>{
   if(url.includes('/rating')){if(body){value=body.value;version++;}return{note_id:id,revision:1,content_sha256:hash,rating:rating()};}
   if(url==='/api/notebook/curated-note-numbers')return{numbers:{[id]:7},metadata:{[id]:{rating:rating(),my_vote:rating().your_rating}}};
   if(url.startsWith('/api/notebook/notes?'))return{notes:[{...curatedSummary(source),created_at:1,rating:rating(),my_vote:rating().your_rating}],next_after:null};
  }});
  await app.show(id);await app.show();
  app.q('list').querySelector('.nb-vote-control').click();await flush();assert.equal(value,1);
  await app.show(id);
  const vote=app.q('full').querySelector('.nb-vote-control');assert.equal(vote.getAttribute('aria-pressed'),'true');assert.equal(vote.querySelector('.nb-vote-total').textContent,'1');
  vote.click();await flush();await app.show();assert.equal(value,0);
  assert.equal(app.q('list').querySelector('.nb-vote-control').getAttribute('aria-pressed'),'false');
  await app.show(id);assert.equal(app.q('full').querySelector('.nb-vote-total').textContent,'0');
  assert.equal(app.requests.filter(row=>row.url==='/map/notes.json').length,1,'voting must not reload immutable note content');
 });
 for(const phase of ['read','write']) await test('opening the reader during a vote '+phase+' preserves the pending action and settles its controls',async()=>{
  const hash='a'.repeat(64),gate=deferred();let value=0,writes=0;
  const rating=()=>({raters:value,can_rate:true,your_rating:{value,version:value,revision:1,content_sha256:hash}});
  const saved=()=>note({...revision(1,'Published research','approved'),content_sha256:hash,owner:{id:2,handle:'bob'},can_edit:false,published_at:100,rating:rating(),my_vote:rating().your_rating});
  const app=await boot({respond:async(url,body)=>{
   if(url.includes('/rating')){
    if((body?'write':'read')===phase)await gate.promise;
    if(body){writes++;value=body.value;}
    return{note_id:'note-one',revision:1,content_sha256:hash,rating:rating()};
   }
   if(url.startsWith('/api/notebook/notes?')){const record=saved();if(phase==='read'){delete record.my_vote.version;delete record.rating.your_rating.version;}return{notes:[record],next_after:null};}
   if(url==='/api/notebook/notes/note-one')return{note:saved()};
  }});
  app.q('list').querySelector('.nb-vote-control').click();await flush();await app.show('note-one');
  const pending=app.q('full').querySelector('.nb-vote-control');
  assert.equal(pending.getAttribute('aria-pressed'),'true');assert.equal(pending.disabled,false);
  gate.resolve();await flush();
  const settled=app.q('full').querySelector('.nb-vote-control');
  assert.equal(writes,1);assert.equal(settled.disabled,false);assert.equal(settled.getAttribute('aria-pressed'),'true');assert.equal(settled.querySelector('.nb-vote-total').textContent,'1');
 });
 await test('a note read begun before a confirmed vote cannot replace it with stale totals',async()=>{
  const hash='a'.repeat(64),gate=deferred();let value=0;
  const rating=()=>({raters:value,can_rate:true,your_rating:{value,version:value,revision:1,content_sha256:hash}});
  const saved=()=>note({...revision(1,'Published research','approved'),content_sha256:hash,owner:{id:2,handle:'bob'},can_edit:false,published_at:100,rating:rating(),my_vote:rating().your_rating});
  const stale=saved(),write=deferred();
  const app=await boot({respond:async(url,body)=>{
   if(url.includes('/rating')){if(body){await write.promise;value=body.value;}return{note_id:'note-one',revision:1,content_sha256:hash,rating:rating()};}
   if(url.startsWith('/api/notebook/notes?'))return{notes:[saved()],next_after:null};
   if(url==='/api/notebook/notes/note-one'){await gate.promise;return{note:structuredClone(stale)};}
  }});
  app.q('list').querySelector('.nb-vote-control').click();await flush();const opening=app.show('note-one');await flush();
  write.resolve();await flush();gate.resolve();await opening;
  assert.equal(app.q('full').querySelector('.nb-vote-total')?.textContent,'1');
  assert.equal(app.q('full').querySelector('.nb-vote-control')?.getAttribute('aria-pressed'),'true');
 });
 await test('a pending vote receipt cannot affect another account after navigation',async()=>{
  const hash='a'.repeat(64),gate=deferred();let value=0,writes=0;
  const rating=()=>({raters:value,can_rate:true,your_rating:{value,version:value,revision:1,content_sha256:hash}});
  const saved=()=>note({...revision(1,'Published research','approved'),content_sha256:hash,owner:{id:2,handle:'bob'},can_edit:false,published_at:100,rating:rating(),my_vote:rating().your_rating});
  const app=await boot({respond:async(url,body)=>{
   if(url.includes('/rating')){if(body){writes++;await gate.promise;value=1;}return{note_id:'note-one',revision:1,content_sha256:hash,rating:rating()};}
   if(url.startsWith('/api/notebook/notes?'))return{notes:[saved()],next_after:null};
   if(url==='/api/notebook/notes/note-one')return{note:saved()};
  }});
  const control=app.q('list').querySelector('.nb-vote-control');control.click();control.click();await flush();app.setAccount({id:3,handle:'carol'});await app.show('note-one');
  gate.resolve();await flush();
  assert.equal(writes,1,'an old account must not send its queued undo after switching');
  assert.equal(app.q('full').querySelector('.nb-vote-total').textContent,'0');
  assert.equal(app.q('full').querySelector('.nb-vote-control').getAttribute('aria-pressed'),'false');
 });
 const screeningPolicy = mode => ({mode,screening_required:true,policy_id:'a'.repeat(64),processor:'OpenAI',model:'gpt-6-luna',
  notice:'This note will be visible to participants after automatic screening by an OpenAI model. This exact revision is sent to OpenAI. Private drafts are not sent. Monitoring retention may be up to30days.',privacy_url:'https://developers.openai.com/api/docs/guides/your-data'});
 for(const mode of ['automatic','shadow']) await test(mode+' publication confirmation shows processing before pinned consent',async()=>{
  const policy=screeningPolicy(mode),stored=note({publication_policy:policy});let sent;
  const app=await boot({respond:(url,body)=>{if(url.endsWith('/publication-requests')&&body){sent=JSON.parse(JSON.stringify(body));return{note:stored};}if(url.startsWith('/api/notebook/notes/note-one'))return{note:stored};}});
  await app.show('note-one');byText(app.q('full'),'Publish').click();
  assert.equal(sent,undefined);assert.match(app.q('dialog-body').textContent,/sent to OpenAI.*Private drafts.*retention/);
  assert.match(app.q('dialog-body').textContent,mode==='automatic'?/after automatic screening by an OpenAI model/:/evaluation only.*will not publish/);
  app.root.querySelector('.nb-form').dispatchEvent({type:'submit'});await flush();
  assert.equal(sent.screening_consent,true);assert.equal(sent.screening_policy_id,policy.policy_id);
  assert.equal(sent.revision,1);assert.equal(sent.content_sha256,'hash-1');
 });
 await test('invalid processing notice cannot offer publication confirmation',async()=>{
  const stored=note({publication_policy:{...screeningPolicy('automatic'),policy_id:'invalid'}});
  const app=await boot({respond:url=>url.startsWith('/api/notebook/notes/note-one')?{note:stored}:undefined});
  await app.show('note-one');byText(app.q('full'),'Publish').click();
  assert.match(app.q('dialog-body').textContent,/notice could not be confirmed/);
  assert.equal(byText(app.q('dialog-body'),'Send publish request'),undefined);assert.equal(app.requests.some(row=>row.body),false);
 });
 await test('restoring a legacy shadow-review request does not promise another automatic check',async()=>{
  const stored=note({publication_policy:screeningPolicy('shadow')});let sent;
  stored.revisions[0].publication={id:'existing-review',decision:null,screening:{status:'human_review'}};
  const app=await boot({respond:(url,body)=>{
   if(url.endsWith('/publication-requests')&&body){sent=body;return{note:stored};}
   if(url==='/api/notebook/notes/note-one')return{note:stored};
  }});
  await app.show('note-one');byText(app.q('full'),'Publish').click();
  assert.match(app.q('dialog-body').textContent,/awaiting human review.*does not start another automated check/);
  assert.equal(byText(app.q('dialog-body'),'Send publish request'),undefined);
  assert.ok(byText(app.q('dialog-body'),'Restore review request'));
  app.root.querySelector('.nb-form').dispatchEvent({type:'submit'});await flush();
  assert.equal(sent.revision,1);assert.equal(sent.content_sha256,'hash-1');assert.equal(sent.screening_consent,undefined);
  assert.match(app.q('notice').textContent,/Existing request restored.*Awaiting human review/);
 });
 for(const mode of ['shadow','disabled']) await test('a stale '+mode+' processing policy requires renewed confirmation and never upgrades consent',async()=>{
  const stored=note(mode==='disabled'?{}:{publication_policy:screeningPolicy(mode)});let writes=0;
  const app=await boot({respond:(url,body)=>{if(body&&url.endsWith('/publication-requests')){writes++;throw Object.assign(Error('Policy changed'),{status:422});}if(url.startsWith('/api/notebook/notes/note-one'))return{note:stored};}});
  await app.show('note-one');byText(app.q('full'),'Publish').click();const form=app.root.querySelector('.nb-form');
  form.dispatchEvent({type:'submit'});await flush();assert.equal(writes,1);
  assert.match(app.q('dialog-body').textContent,/Close and reopen Publish to read the current notice/);assert.equal(byText(app.q('dialog-body'),'Send publish request').disabled,true);
  if(mode==='disabled')assert.equal(app.requests.find(row=>row.body).body.screening_consent,undefined);
  form.dispatchEvent({type:'submit'});await flush();assert.equal(writes,1);
 });
 await test('automatic publication provenance never impersonates a human scientific reviewer',async()=>{
  const stored=note({...revision(1,'Automatically shared','approved'),publication:{decision_source:'automated',reviewer:{handle:'must-not-appear'},scope:'Community visibility only.'}});
  const app=await bootWithReaderTools({respond:url=>url.startsWith('/api/notebook/notes/note-one')?{note:stored}:undefined});await app.show('note-one');
  assert.match(app.q('full').textContent,/Published after automated screening.*not a scientific review/);
  assert.doesNotMatch(app.q('full').textContent,/Reviewed by must-not-appear/);
 });
 const screeningDetail = () => ({revision:1,content_sha256:'hash-1',status:'human_review',message:'Awaiting human publication review.',
  reviewer:{reason:null,outcome:'human_review_needed',concerns:[{category:'privacy_or_credentials',field_label:'Body',field_id:'f00003',
   line_start:1,line_end:2,explanation:'<img src=x onerror=alert(1)> PRIVATE_MODEL_FINDING',next_step:'[Do this](https://example.invalid)'}],
   limitations:[{field_label:'Additional metadata',field_id:'f00007',reason:'The model could not interpret this field.'}]}});
 await test('reviewer findings stay collapsed, exactly pinned and inert without filling the decision',async()=>{
  const stored=note({...revision(1,'Screened request','submitted'),can_edit:false,can_review:true,can_moderate:true,
   owner:{id:2,handle:'bob'},publication:{requested_at:99,screening:screeningDetail()}});
  const app=await boot({reviewOnly:true,initialParams:new URLSearchParams('section=publication&note=note-one'),
   respond:url=>url.startsWith('/api/notebook/notes/note-one')?{note:stored}:undefined});
  const panel=app.q('full').querySelector('.nb-screening');assert.ok(panel);assert.ok(!panel.open);
  assert.equal(panel.querySelector('summary').textContent,'Publication screening');
  assert.match(panel.textContent,/may be mistaken.*not a scientific review.*Submitted revision 1.*hash-1/);
  assert.match(panel.textContent,/Possible private information.*Body.*f00003.*lines 1–2/);
  assert.match(panel.textContent,/<img src=x onerror=alert\(1\)> PRIVATE_MODEL_FINDING/);
  assert.match(panel.textContent,/Screening limitation.*Additional metadata/);
  assert.equal(panel.querySelectorAll('a,img,script,button').length,0);
  assert.match(app.q('full').textContent,/Review concrete abuse, unwanted disclosure of private information, harmful misuse, obvious spam and gratuitously hostile language/);
  assert.match(app.q('full').textContent,/Terse questions.*blunt technical criticism.*not a research-quality check/);
  assert.doesNotMatch(app.q('full').textContent,/suitability for research discussion/);
  assert.equal(app.root.querySelector('[name="reason"]').value,'');assert.equal(app.requests.some(row=>row.body),false);
 });
 await test('hostile-language findings remain scoped to private reviewer evidence',async()=>{
  const findings=screeningDetail();findings.reviewer.concerns[0].category='gratuitous_hostility';
  const stored=note({...revision(1,'Language review','submitted'),can_edit:false,can_review:true,can_moderate:true,
   owner:{id:2,handle:'bob'},publication:{requested_at:99,screening:findings}});
  const app=await boot({reviewOnly:true,initialParams:new URLSearchParams('section=publication&note=note-one'),
   respond:url=>url.startsWith('/api/notebook/notes/note-one')?{note:stored}:undefined});
  const panel=app.q('full').querySelector('.nb-screening');
  assert.match(panel.textContent,/Possible hostile language.*Body.*f00003.*lines 1–2/);
  assert.ok(!panel.open);assert.equal(panel.querySelectorAll('a,img,script,button').length,0);
  assert.equal(app.root.querySelector('[name="reason"]').value,'');assert.equal(app.requests.some(row=>row.body),false);
 });
 for(const audience of ['author','other member','reviewer normal reader']) await test(audience+' reader does not render private screening findings',async()=>{
  const stored=note({...revision(1,'Screened request','submitted'),owner:audience==='other member'?{id:2,handle:'bob'}:user,
   can_moderate:audience==='reviewer normal reader',publication:{requested_at:99,screening:screeningDetail()}});
  const app=await boot({respond:url=>url.startsWith('/api/notebook/notes/note-one')?{note:stored}:undefined});await app.show('note-one');
  assert.equal(app.q('full').querySelector('.nb-screening'),null);assert.doesNotMatch(app.q('full').textContent,/PRIVATE_MODEL_FINDING/);
  assert.equal(Boolean(app.q('full').querySelector('.nb-screening-status')),audience!=='other member');
 });
 await test('screening panel ignores a result pinned to another revision',async()=>{
  const stored=note({...revision(1,'Screened request','submitted'),can_review:true,can_moderate:true,
   publication:{requested_at:99,screening:{...screeningDetail(),revision:2}}});
  const app=await boot({reviewOnly:true,initialParams:new URLSearchParams('section=publication&note=note-one'),
   respond:url=>url.startsWith('/api/notebook/notes/note-one')?{note:stored}:undefined});
  assert.equal(app.q('full').querySelector('.nb-screening'),null);
 });
 await test('owner reader quietly refreshes human fallback status once then stops polling',async()=>{
  const id='30000000-0000-4000-8000-000000000005';let complete=false,statusReads=0,bodyReads=0;
  const stored=()=>note({...revision(1,'Pending screening','submitted'),publication_policy:screeningPolicy('automatic'),
   publication:{id,requested_at:99,screening:{revision:1,content_sha256:'hash-1',status:complete?'human_review':'queued',
    message:complete?'Awaiting human publication review.':'Awaiting automated screening.'}}});
  const app=await boot({respond:url=>{
   if(url.startsWith('/api/notebook/publication-status?')){statusReads++;complete=true;return{publications:[{id,note_id:'note-one',revision:1,content_sha256:'hash-1',status:'submitted',screening_status:'human_review'}]};}
   if(url.startsWith('/api/notebook/notes/note-one')){bodyReads++;return{note:stored()};}
  }});
  await app.show('note-one');assert.match(app.q('full').textContent,/Awaiting automated screening/);
  await app.advanceTimers(2000);assert.equal(statusReads,1);assert.equal(bodyReads,2);assert.match(app.q('full').textContent,/Awaiting human publication review/);
  await app.advanceTimers(30000);assert.equal(statusReads,1);assert.equal(bodyReads,2);
 });
 await test('visible own pending requests refresh compact status then quietly refresh the list once',async()=>{
  const id='30000000-0000-4000-8000-000000000001';let complete=false,statusReads=0;
  const stored=()=>note({...revision(1,'Pending screened note',complete?'approved':'submitted'),publication:{id,requested_at:99}});
  const app=await boot({respond:url=>{
   if(url.startsWith('/api/notebook/publication-status?')){statusReads++;assert.deepEqual(new URL(url,'http://testserver').searchParams.getAll('publication_id'),[id]);return{publications:[{id,note_id:'note-one',revision:1,content_sha256:'hash-1',status:complete?'approved':'submitted',screening_status:complete?'published':'running'}]};}
   if(url.startsWith('/api/notebook/notes?'))return{notes:[stored()],next_after:null,capabilities:{publication_policy:screeningPolicy('automatic')}};
  }});
  await app.advanceTimers(2000);assert.equal(statusReads,1);assert.match(app.q('list').textContent,/In review/);
  complete=true;await app.advanceTimers(4000);assert.equal(statusReads,2);assert.equal(app.q('list').querySelector('.nb-publication-state'),null);
  assert.equal(app.requests.some(row=>row.url.startsWith('/api/notebook/notes/')),false,'List refresh never loads bodies');
  await app.advanceTimers(30000);assert.equal(statusReads,2,'Completed work stops polling');
 });
 await test('returning to an unchanged pending list resumes its existing bounded watch without repainting',async()=>{
  const id='30000000-0000-4000-8000-000000000051';let complete=false,statusReads=0;
  const stored=()=>note({...revision(1,'Still processing',complete?'approved':'submitted'),publication:{id,requested_at:99}});
  const app=await boot({respond:url=>{
   if(url.startsWith('/api/notebook/publication-status?')){statusReads++;return{publications:[{id,note_id:'note-one',revision:1,content_sha256:'hash-1',status:complete?'approved':'submitted',screening_status:complete?'published':'running'}]};}
   if(url.startsWith('/api/notebook/notes?'))return{notes:[stored()],next_after:null,capabilities:{publication_policy:screeningPolicy('automatic')}};
  }});
  await app.advanceTimers(2000);assert.equal(statusReads,1);
  const row=app.q('list').firstChild;app.controller.hide();await app.show();
  assert.equal(app.q('list').firstChild,row,'An unchanged return keeps the existing DOM');
  await app.advanceTimers(2000);assert.equal(statusReads,1,'Returning does not reset the current backoff');
  complete=true;await app.advanceTimers(4000);assert.equal(statusReads,2);
  assert.equal(app.q('list').querySelector('.nb-publication-state'),null);
  await app.advanceTimers(30000);assert.equal(statusReads,2);
 });
 for(const reader of [false,true]) await test('a previously manual request starts polling after adoption on '+(reader?'reader':'list')+' return',async()=>{
  const id='30000000-0000-4000-8000-000000000052';let stage='manual',statusReads=0;
  const stored=()=>note({...revision(1,'Former manual request',stage==='published'?'approved':'submitted'),
   publication_policy:screeningPolicy('automatic'),publication:{id,requested_at:99,...(stage==='manual'?{}:{screening:{
    revision:1,content_sha256:'hash-1',status:stage,message:'Awaiting automated screening.'}})}});
  const app=await boot({initialParams:reader?new URLSearchParams('note=note-one'):new URLSearchParams(),respond:url=>{
   if(url.startsWith('/api/notebook/publication-status?')){statusReads++;return{publications:[{id,note_id:'note-one',revision:1,content_sha256:'hash-1',status:stage==='published'?'approved':'submitted',screening_status:stage==='manual'?null:stage}]};}
   if(url.startsWith('/api/notebook/notes?')){const value=stored();delete value.revisions[0].publication.screening;
    return{notes:[value],next_after:null,capabilities:{publication_policy:screeningPolicy('automatic')}};}
   if(url.startsWith('/api/notebook/notes/note-one'))return{note:stored()};
  }});
  await app.advanceTimers(2000);assert.equal(statusReads,1);
  await app.advanceTimers(30000);assert.equal(statusReads,1,'A manual request does not poll continuously');
  stage='queued';app.controller.hide();await app.show(reader?'note-one':undefined);
  await app.advanceTimers(2000);assert.equal(statusReads,2,'Only one bounded status check starts on return');
  stage='published';await app.advanceTimers(4000);assert.equal(statusReads,3);
  assert.equal(app.q(reader?'full':'list').querySelector('.nb-publication-state'),null);
  await app.advanceTimers(30000);assert.equal(statusReads,3);
 });
 await test('an unchanged human-review result does not restart polling on a fresh reader return',async()=>{
  const id='30000000-0000-4000-8000-000000000053';let statusReads=0;
  const stored=note({...revision(1,'Needs human review','submitted'),publication_policy:screeningPolicy('automatic'),
   publication:{id,requested_at:99,screening:{revision:1,content_sha256:'hash-1',status:'human_review',message:'Awaiting human publication review.'}}});
  const app=await boot({initialParams:new URLSearchParams('note=note-one'),respond:url=>{
   if(url.startsWith('/api/notebook/publication-status?')){statusReads++;return{publications:[{id,note_id:'note-one',revision:1,content_sha256:'hash-1',status:'submitted',screening_status:'human_review'}]};}
   if(url.startsWith('/api/notebook/notes/note-one'))return{note:stored};
  }});
  await app.advanceTimers(2000);assert.equal(statusReads,1);
  app.controller.hide();await app.show('note-one');await app.advanceTimers(30000);
  assert.equal(statusReads,1);assert.match(app.q('full').textContent,/Awaiting human publication review/);
 });
 for(const stop of ['hide','account','hidden','expired','human-review']) await test('screening status refresh stops for '+stop,async()=>{
  const id='30000000-0000-4000-8000-000000000002';let statusReads=0;
  const stored=note({...revision(1,'Pending screened note','submitted'),publication:{id,requested_at:99}});
  const app=await boot({respond:url=>{
   if(url.startsWith('/api/notebook/publication-status?')){statusReads++;return{publications:[{id,note_id:'note-one',revision:1,content_sha256:'hash-1',status:'submitted',screening_status:'human_review'}]};}
   if(url.startsWith('/api/notebook/notes?'))return{notes:[stored],next_after:null,capabilities:{publication_policy:screeningPolicy('automatic')}};
  }});
  if(stop==='hide')app.controller.hide();
  if(stop==='account')app.setAccount({id:2,handle:'bob'});
  if(stop==='hidden'){app.document.visibilityState='hidden';app.document.dispatchEvent({type:'visibilitychange'});}
  if(stop==='expired'){const Now=Date.now()+300001;app.sandbox.Date=class extends Date{static now(){return Now;}};}
  await app.advanceTimers(2000);assert.equal(statusReads,stop==='human-review'?1:0);
  await app.advanceTimers(30000);assert.equal(statusReads,stop==='human-review'?1:0);
 });
 await test('late publication status cannot render across an account change',async()=>{
  const id='30000000-0000-4000-8000-000000000003',held=deferred();
  const app=await boot({respond:url=>url.startsWith('/api/notebook/publication-status?')?held.promise:
   url.startsWith('/api/notebook/notes?')?{notes:[note({...revision(1,'Private pending title','submitted'),publication:{id,requested_at:99}})],next_after:null,capabilities:{publication_policy:screeningPolicy('automatic')}}:undefined});
  const polling=app.advanceTimers(2000);await flush();app.setAccount({id:2,handle:'bob'});
  held.resolve({publications:[{id,note_id:'note-one',revision:1,content_sha256:'hash-1',status:'approved',screening_status:'published'}]});await polling;
  assert.doesNotMatch(app.q('list').textContent,/Private pending title/);
 });
 await test('publication completion refreshes an indexed later page without jumping to the first page',async()=>{
  const id='30000000-0000-4000-8000-000000000004';let complete=false,indexReads=0;
  const records=()=>Array.from({length:30},(_,index)=>{
   const pending=index===29,record=note({id:'indexed-'+index,...revision(1,'Indexed note '+(index+1),pending?(complete?'approved':'submitted'):'private'),
    ...(pending?{publication:{id,requested_at:99}}:{})});record.revisions[0].summary=true;return record;
  });
  const app=await boot({respond:url=>{
   if(url.startsWith('/api/notebook/publication-status?')){complete=true;return{publications:[{id,note_id:'indexed-29',revision:1,content_sha256:'hash-1',status:'approved',screening_status:'published'}]};}
   if(url.includes('projection=index')){indexReads++;return{format:'crucible-notebook-summary-index-v1',projection:'index',complete:true,viewer_id:1,scope:'all',include_curated:true,notes:records(),next_after:null,overflow_reason:null,capabilities:{publication_policy:screeningPolicy('automatic')}};}
   if(url.startsWith('/api/notebook/notes?'))return{notes:records().slice(0,25),next_after:'next',capabilities:{publication_policy:screeningPolicy('automatic')}};
  }});
  await app.controller.warm('list');await app.show();app.q('more').click();await flush();
  assert.equal(app.q('page').textContent,'Page 2');assert.match(app.q('list').textContent,/Indexed note 30.*In review/);
  await app.advanceTimers(2000);
  assert.equal(indexReads,2);assert.equal(app.q('page').textContent,'Page 2');
  assert.match(app.q('list').textContent,/Indexed note 30/);assert.doesNotMatch(app.q('list').textContent,/Indexed note 1\b/);
 });
 await test('new notes choose a type, preserve entered text and save proposal intent without submitting for review',async()=>{
  let saved;
  const app=await boot({respond:(url,body)=>url==='/api/notebook/notes'&&body?(saved=JSON.parse(JSON.stringify(body)),{note:note()}):undefined});
  app.q('new').click();fill(app,'My new construction');
  const type=app.root.querySelector('[name="proposal"]'),attachment=app.root.querySelector('.nb-specification');
  assert.equal(type.checked,false);assert.equal(attachment.hidden,true);
  assert.equal(type.type,'checkbox');assert.equal(app.root.querySelector('select[name="note-type"]'),null);
  type.checked=true;type.dispatchEvent({type:'change'});
  const subtype=app.root.querySelector('[name="proposal-scheme"]');subtype.checked=true;subtype.dispatchEvent({type:'change'});
  assert.equal(attachment.hidden,false);assert.match(attachment.querySelector('summary').textContent,/Scheme specification \*/);
  assert.match(attachment.textContent,/Required for scheme review.*save a draft/);
  assert.equal(app.root.querySelector('[name="title"]').value,'My new construction');
  assert.ok(byText(app.q('dialog-body'),'Save proposal draft'));
  app.root.querySelector('.nb-form').dispatchEvent({type:'submit'});await flush();
  assert.equal(saved.content.extensions.note_type,'scheme-proposal');assert.equal(saved.content.title,'My new construction');
  assert.equal(saved.content.extensions.kem_specification,undefined);assert.equal(saved.content['scheme-proposal'],undefined);
  assert.equal(app.requests.some(request=>request.url.endsWith('/proposal-submissions')),false);
 });
 await test('proposal draft type reopens and switching to research preserves attachments and other metadata',async()=>{
  const specification={name:'Existing construction',format:'crucible-kem-spec-v1'},metadata={note_type:'scheme-proposal',kem_specification:specification,custom:{keep:'exact'}};
  let saved;
  let stored=note({content:{...content('Existing proposal'),extensions:metadata}});
  const app=await bootWithReaderTools({respond:(url,body)=>url.endsWith('/revisions')&&body?(saved=JSON.parse(JSON.stringify(body)),{note:stored}):url.startsWith('/api/notebook/notes/note-one')?{note:stored}:undefined});
  stored=vm.runInContext('('+JSON.stringify(stored)+')',app.sandbox);
  await app.show('note-one');byText(app.q('full'),'Edit').click();
  const type=app.root.querySelector('[name="proposal"]');assert.equal(type.checked,true);
  type.checked=false;type.dispatchEvent({type:'change'});assert.equal(app.root.querySelector('.nb-specification').hidden,true);
  app.root.querySelector('.nb-form').dispatchEvent({type:'submit'});await flush();
  assert.ok(saved,app.q('dialog-body').textContent);
  assert.equal(saved.content.extensions.note_type,'research-note');assert.deepEqual(saved.content.extensions.kem_specification,specification);
  assert.deepEqual(saved.content.extensions.custom,{keep:'exact'});assert.equal(saved.content.title,'Existing proposal');
  assert.equal(metadata.note_type,'scheme-proposal','editing does not mutate the saved source revision');
  const draft={...content('Unfinished proposal'),extensions:{note_type:'scheme-proposal'}};
  const reopened=await bootWithReaderTools({respond:url=>url.startsWith('/api/notebook/notes/note-one')?{note:note({content:draft})}:undefined});
  await reopened.show('note-one');assert.match(reopened.q('full').textContent,/Attach scheme specification/);
  assert.equal(byText(reopened.q('full'),'Submit for scheme review'),undefined);
  byText(reopened.q('full'),'Edit').click();assert.equal(reopened.root.querySelector('[name="proposal"]').checked,true);
 });
 await test('Proposal marks a general note and its subtype without creating a review request',async()=>{
  let saved;
  const app=await boot({respond:(url,body)=>url==='/api/notebook/notes'&&body?(saved=JSON.parse(JSON.stringify(body)),{note:note()}):undefined});
  app.q('new').click();fill(app,'A proposed process improvement');
  const flag=app.root.querySelector('[name="proposal"]'),kind=app.root.querySelector('[name="proposal-scheme"]');
  assert.equal(flag.checked,false);assert.equal(kind.closest('.nb-field').hidden,true);
  flag.checked=true;flag.dispatchEvent({type:'change'});
  assert.equal(kind.checked,false);
  assert.equal(kind.closest('.nb-field').hidden,false);assert.equal(app.root.querySelector('.nb-specification').hidden,true);
  app.root.querySelector('.nb-form').dispatchEvent({type:'submit'});await flush();
  assert.equal(saved.content.extensions.note_type,'proposal');assert.equal(saved.content.extensions.proposal_kind,'general_proposal');
  assert.equal(app.requests.filter(request=>request.body).length,1);
  const stored=note({content:saved.content});
  const reopened=await boot({respond:url=>url.startsWith('/api/notebook/notes/note-one')?{note:stored}:undefined});
  await reopened.show('note-one');assert.equal(byText(reopened.q('full'),'Submit proposal'),undefined);assert.ok(byText(reopened.q('full'),'Publish'));
  assert.equal(byText(reopened.q('full'),'Propose a change'),undefined);assert.match(reopened.q('full').textContent,/Proposal/);
  byText(reopened.q('full'),'Edit').click();assert.equal(reopened.root.querySelector('[name="proposal"]').checked,true);
  assert.equal(reopened.root.querySelector('[name="proposal-scheme"]').checked,false);
 });
 await test('ordinary participants never see the Reviews tab or legacy publication feedback',async()=>{
  const stored=note({...revision(1,'A published note','approved'),owner:{id:2,handle:'bob'},can_edit:false,can_read_reviews:false,
   publication:{reason:'PRIVATE REVIEW FEEDBACK',reviewer:{handle:'reviewer'},decision_source:'human'}});
  const app=await boot({respond:url=>url.startsWith('/api/notebook/notes/note-one')?{note:stored}:undefined});
  await app.show('note-one');assert.equal(byText(app.q('full'),'Reviews'),undefined);
  assert.equal(app.q('full').querySelector('.nb-note-reviews'),null);assert.doesNotMatch(app.q('full').textContent,/PRIVATE REVIEW FEEDBACK/);
 });
 await test('note type is part of the unsaved draft and freezes with an uncertain save',async()=>{
  const writes=[];const app=await boot({respond:(url,body)=>{
   if(url==='/api/notebook/notes'&&body){writes.push(JSON.parse(JSON.stringify(body)));if(writes.length===1)throw Object.assign(Error('Lost reply'),{status:0});return{note:note()};}
  }});
  app.q('new').click();const type=app.root.querySelector('[name="proposal"]');type.checked=true;type.dispatchEvent({type:'change'});
  let warned=false;app.window.confirm=()=>{warned=true;return false;};app.q('close').click();assert.equal(warned,true);assert.equal(app.q('dialog').open,true);
  fill(app);app.root.querySelector('.nb-form').dispatchEvent({type:'submit'});await flush();assert.equal(type.disabled,true);
  type.checked=false;type.dispatchEvent({type:'change'});assert.equal(type.checked,true);
  app.root.querySelector('.nb-form').dispatchEvent({type:'submit'});await flush();assert.deepEqual(writes[0],writes[1]);
 });
 await test('tag Enter selects the first current match, creates unmatched tags and supports keyboard selection',async()=>{
  const vocabulary=['lattice','lattice attacks'];
  const app=await boot({respond:url=>url.startsWith('/api/notebook/tags?')?{tags:vocabulary.filter(tag=>tag.includes(new URLSearchParams(url.split('?')[1]).get('q').toLowerCase()))}:undefined});
  app.q('new').click();const input=app.root.querySelector('[name="tag-search"]'),stored=app.root.querySelector('[name="tags"]');
  input.value='lat';input.dispatchEvent({type:'input'});input.dispatchEvent({type:'keydown',key:'Enter'});await flush();
  assert.deepEqual(JSON.parse(stored.value),['lattice']);assert.equal(input.value,'');
  input.value='new subject';input.dispatchEvent({type:'input'});input.dispatchEvent({type:'keydown',key:'Enter'});await flush();
  assert.deepEqual(JSON.parse(stored.value),['lattice','new subject']);
  input.value='LATTICE';input.dispatchEvent({type:'input'});await app.advanceTimers(180);
  input.dispatchEvent({type:'keydown',key:'Enter'});await flush();
  assert.deepEqual(JSON.parse(stored.value),['lattice','new subject','lattice attacks']);
  app.root.querySelector('.nb-tag-remove').click();assert.deepEqual(JSON.parse(stored.value),['new subject','lattice attacks']);
  assert.equal(app.requests.some(request=>request.body),false);
 });
 await test('failed or obsolete tag searches cannot create a tag or replace a newer choice',async()=>{
  const late=deferred();let fail=true;
  const app=await boot({respond:url=>{
   if(!url.startsWith('/api/notebook/tags?'))return;
   const query=new URLSearchParams(url.split('?')[1]).get('q');
   if(query==='old')return late.promise;
   if(query==='retry'&&fail)throw Object.assign(Error('Search unavailable.'),{status:503});
   return{tags:query==='new'?['newer tag']:[]};
  }});
  app.q('new').click();const input=app.root.querySelector('[name="tag-search"]'),stored=app.root.querySelector('[name="tags"]');
  input.value='old';input.dispatchEvent({type:'input'});await app.advanceTimers(180);
  input.value='new';input.dispatchEvent({type:'input'});input.dispatchEvent({type:'keydown',key:'Enter'});await flush();
  late.resolve({tags:['old secret']});await flush();assert.deepEqual(JSON.parse(stored.value),['newer tag']);
  input.value='retry';input.dispatchEvent({type:'input'});input.dispatchEvent({type:'keydown',key:'Enter'});await flush();
  assert.deepEqual(JSON.parse(stored.value),['newer tag']);assert.match(app.root.querySelector('.nb-tag-search-status').textContent,/unavailable/);
  fail=false;input.dispatchEvent({type:'keydown',key:'Enter'});await flush();assert.deepEqual(JSON.parse(stored.value),['newer tag','retry']);
 });
 await test('tag chips preserve comma-containing tags and pending search belongs to its account',async()=>{
  const late=deferred();let saved;
  const app=await boot({respond:(url,body)=>url.startsWith('/api/notebook/tags?')?{tags:['probability, statistics']}:url==='/api/notebook/notes'&&body?(saved=body,{note:note()}):undefined});
  app.q('new').click();fill(app);const input=app.root.querySelector('[name="tag-search"]');input.value='probability';input.dispatchEvent({type:'input'});input.dispatchEvent({type:'keydown',key:'Enter'});await flush();
  app.root.querySelector('.nb-form').dispatchEvent({type:'submit'});await flush();
  assert.deepEqual(Array.from(saved.content.tags),['algebra','ai-written','probability, statistics']);
  const other=await boot({respond:url=>url.startsWith('/api/notebook/tags?')?late.promise:undefined});other.q('new').click();
  const search=other.root.querySelector('[name="tag-search"]');search.value='secret';search.dispatchEvent({type:'input'});await other.advanceTimers(180);
  other.setAccount({id:2,handle:'bob'});late.resolve({tags:['private-secret']});await flush();
  assert.equal(other.q('dialog').open,false);assert.equal(other.root.textContent.includes('private-secret'),false);
 });
 await test('note rows show votes while dates appear only inside the reader',async()=>{
  const timestamp=Date.now()/1000-3660;
  const saved=note({published_at:timestamp,rating:{score:4,raters:3,upvotes:2,double_upvotes:1}});
  const app=await boot({respond:url=>url.startsWith('/api/notebook/notes?')?{notes:[saved]}:url==='/api/notebook/notes/note-one'?{note:saved}:undefined});
  await app.show();
  const aside=app.q('list').querySelector('.nb-entry-heading');assert.equal(aside.querySelector('time'),null);await app.show('note-one');const time=app.q('full').querySelector('time');
  assert.match(aside.querySelector('.nb-note-votes').textContent,/3/);
  assert.match(aside.querySelector('.nb-note-votes').title,/3 upvotes/);
  assert.equal(time.textContent,'1 hr ago');assert.match(time.title,/^Published /);
  assert.equal(time.getAttribute('datetime'),new Date(timestamp*1000).toISOString());
  await app.show('note-one');assert.match(app.q('full').querySelector('.nb-note-votes').textContent,/3/);
 });
 await test('unpublished notes display saved age without inventing public votes',async()=>{
  const app=await boot({respond:url=>url.startsWith('/api/notebook/notes?')?{notes:[note()]}:undefined});await app.show();
  assert.equal(app.q('list').querySelector('.nb-note-votes'),null);
  assert.equal(app.q('list').querySelector('time'),null);await app.show('note-one');assert.match(app.q('full').querySelector('time').title,/^Saved /);
 });
 await test('note numbers stay out of the list and remain noninteractive labels in the reader',async()=>{
  const saved=note({number:1042,content_sha256:'a'.repeat(64)});
  const app=await boot({respond:url=>url.startsWith('/api/notebook/notes?')?{notes:[saved],next_after:null}:url.startsWith('/api/notebook/notes/note-one')?{note:saved}:undefined});
  assert.equal(app.q('list').querySelector('.nb-note-number'),null);
  await app.show('note-one',1);
  const number=app.q('full').querySelector('.nb-number-label');assert.equal(number.textContent,'#1042');assert.equal(number.tagName,'SPAN');
  number.click();assert.equal(app.q('dialog').open,false);assert.equal(number.getAttribute('title'),null);assert.equal(app.q('full').querySelector('.nb-number-action'),null);
  assert.equal(app.requests.some(row=>row.body),false);
 });
 for(const [view,endpoint,result] of [['list','/api/notebook/notes?',{notes:[]}],['full','/api/notebook/notes/note-one',{note:note()}],['timeline','/api/notebook/timeline',timeline()]]) await test(view+' read reserves quiet space with an accessible status until fresh content arrives',async()=>{
  const late=deferred();let held=false;
  const app=await boot({respond:url=>held&&url.startsWith(endpoint)?late.promise:undefined});
  app.controller.invalidateReads();held=true;
  const pending=view==='timeline'?app.controller.show(new URLSearchParams('view=timeline')):app.show(view==='full'?'note-one':undefined);
  const region=app.q(view).querySelector('.nb-reading'),status=region?.querySelector('[role="status"]');
  assert.ok(region);assert.equal(region.getAttribute('aria-busy'),'true');
  assert.ok(status?.classList.contains('nb-sr-only'),'Read status is visually hidden, not an animated loading message');
  assert.match(status.textContent,/Loading/);assert.equal(region.querySelectorAll('button,a,input').length,0);
  late.resolve(result);await pending;
  assert.equal(app.q(view).querySelector('.nb-reading'),null,'Settled content removes the temporary busy region');
 });

 await test('reading intent prefetches the note body and the reader shares the in-flight GET',async()=>{
  const late=deferred();const app=await boot({respond:url=>url.startsWith('/api/notebook/notes?')?{notes:[note()]}:url==='/api/notebook/notes/note-one'?late.promise:undefined});
  const title=app.q('list').querySelector('.nb-title');
  title.dispatchEvent({type:'pointerenter'});await flush();
  assert.equal(app.requests.filter(row=>row.url==='/api/notebook/notes/note-one').length,0,'A title appearing under a stationary pointer does not load a note');
  title.dispatchEvent({type:'pointermove',pointerType:'mouse'});await flush();
  assert.equal(app.requests.filter(row=>row.url==='/api/notebook/notes/note-one').length,1);
  const loading=app.show('note-one');await flush();assert.equal(app.requests.filter(row=>row.url==='/api/notebook/notes/note-one').length,1);
  late.resolve({note:note()});await loading;assert.match(app.q('full').textContent,/Argument as text/);assert.equal(byText(app.q('full'),'Edit').disabled,false);
 });
 await test('note intent results cannot restore private caches after an account switch',async()=>{
  const late=deferred();const app=await boot({respond:url=>url.startsWith('/api/notebook/notes?')?{notes:[note()]}:url==='/api/notebook/notes/note-one'?late.promise:undefined});
  app.q('list').querySelector('.nb-title').dispatchEvent({type:'pointermove'});await flush();app.setAccount(null);
  late.resolve({note:note()});await flush();assert.equal(app.q('list').textContent,'');assert.equal(app.q('full').textContent,'');
 });
 await test('an older consumed note intent cannot replace a newer cached body',async()=>{
  const old=deferred(),refresh=deferred();let reads=0;
  const newer=note({content:content('Newer saved note')});
  const app=await boot({respond:url=>url.startsWith('/api/notebook/notes?')?{notes:[note()]}:url==='/api/notebook/notes/note-one'?(++reads===1?old.promise:reads===2?{note:newer}:refresh.promise):undefined});
  app.q('list').querySelector('.nb-title').dispatchEvent({type:'pointermove'});const first=app.show('note-one');
  await app.show();await app.show('note-one');assert.match(app.q('full').textContent,/Newer saved note/);
  old.resolve({note:note({content:content('Older saved note')})});await first;await flush();
  assert.match(app.q('full').textContent,/Newer saved note/,'Late intent cannot change the selected reader');
  await app.show();const returning=app.show('note-one');
  assert.match(app.q('full').textContent,/Newer saved note/,'Return must retain the newer cached body');
  assert.doesNotMatch(app.q('full').textContent,/Older saved note/);
  assert.equal(byText(app.q('full'),'Edit').disabled,true,'Cached permissions still require fresh validation');
  refresh.resolve({note:newer});await returning;assert.equal(reads,3);
  assert.equal(byText(app.q('full'),'Edit').disabled,false);
 });

 await test('returning to the same notebook list paints immediately and keeps unchanged rows',async()=>{
  const late=deferred();let delay=false;
  const app=await boot({respond:url=>url.startsWith('/api/notebook/notes?')?(delay?late.promise:{notes:[note()],next_after:null}):undefined});
  const first=app.q('list').firstChild;
  app.controller.hide();delay=true;const loading=app.show();
  assert.match(app.q('list').textContent,/Private claim/);assert.ok(app.q('list').firstChild===first, 'preserve the loaded list DOM');
  late.resolve({notes:[note()],next_after:null});await loading;
  assert.ok(app.q('list').firstChild===first, 'preserve the loaded list DOM');assert.equal(app.q('list').querySelector('.nb-preview'),null);
 });
 await test('loading and changed cached readers preserve an engaged Back control',async()=>{
  for(const cached of [false,true]){
   const late=deferred();let delay=false;
   const app=await boot({respond:url=>url==='/api/notebook/notes/note-one'?(delay?late.promise:{note:note()}):undefined});
   if(cached){await app.show('note-one');await app.show();}
   delay=true;const loading=app.show('note-one');await flush();
   const back=app.q('full').querySelector('.nb-back');back.focus();
   late.resolve({note:{...note(),rating:{score:1}}});await loading;
   assert.ok(app.q('full').querySelector('.nb-back')===back,'Loading must retain the actual Back control, including an in-flight keyboard or pointer action');
   assert.ok(app.document.activeElement===back,'Loading must not steal the engaged Back control focus');
   back.click();await app.whenNavigated();
   assert.equal(app.q('full').hidden,true);assert.ok(app.document.activeElement===app.q('notes-title'));
  }
 });
 await test('reader Back destinations update and their controls do not cross accounts',async()=>{
  let origin={href:'#scheme/first/v1?profile=p1',label:'First scheme'};
  const app=await boot({noteOrigin:()=>origin});await app.show('note-one');
  const first=app.q('full').querySelector('.nb-back');
  origin={href:'#scheme/second/v2/assumptions',label:'Second scheme'};
  await app.show('note-one');const second=app.q('full').querySelector('.nb-back');
  assert.notEqual(second,first);assert.equal(second.textContent,'← Second scheme');
  second.click();await app.whenNavigated();assert.equal(app.location.hash,origin.href);
  await app.controller.show(new URLSearchParams({note:'note-one',from:'propose'}));
  assert.equal(app.q('full').querySelector('.nb-back').textContent,'← Propose a scheme');
  byText(app.q('full'),'Back to Propose a scheme').click();await app.whenNavigated();assert.equal(app.location.hash,'#propose');
  app.setAccount({id:2,handle:'bob'});assert.equal(app.q('full').childElementCount,0);
  origin=null;await app.show('note-one');const nextAccount=app.q('full').querySelector('.nb-back');
  assert.notEqual(nextAccount,second);assert.equal(nextAccount.textContent,'← Notes');
  nextAccount.click();await app.whenNavigated();assert.equal(app.location.hash,'#notebook');
 });
 await test('cached note bodies render before the network while stale action buttons stay disabled',async()=>{
  const late=deferred();let delay=false;
  const app=await boot({respond:url=>url==='/api/notebook/notes/note-one'?(delay?late.promise:{note:note()}):undefined});
  await app.show('note-one');await app.show();delay=true;const loading=app.show('note-one');
  assert.match(app.q('full').textContent,/Argument as text/);assert.equal(byText(app.q('full'),'Edit').disabled,true);
  for(const label of ['Download agent research task','Propose a change'])assert.equal(byText(app.q('full'),label),undefined);
  assert.equal(app.document.activeElement,app.q('full').querySelector('.nb-full-title'),'cached entry hands focus to the reader');
  const back=app.q('full').querySelector('.nb-back');back.focus();
  const body=app.q('full').querySelector('.nb-body');
  late.resolve({note:note()});await loading;
  assert.equal(app.document.activeElement,back,'quiet revalidation preserves the reader choice of focus');
  assert.ok(app.q('full').querySelector('.nb-body')===body, 'preserve the body during unchanged refresh');assert.equal(byText(app.q('full'),'Edit').disabled,false);
  for(const label of ['Download agent research task','Propose a change'])assert.equal(byText(app.q('full'),label),undefined);
  assert.equal(app.q('full').querySelector('.nb-related'),null);
 });
 await test('denied and withdrawn cached notes remove their body and invalidate cached list summaries',async()=>{
  for(const status of [403,404,410]){
   const late=deferred();let delay=false;
   const app=await boot({respond:url=>url.startsWith('/api/notebook/notes?')?{notes:[note()]}:url==='/api/notebook/notes/note-one'?(delay?late.promise:{note:note()}):undefined});
   await app.show('note-one');await app.show();delay=true;const loading=app.show('note-one');
   assert.match(app.q('full').textContent,/Argument as text/);
   late.reject(Object.assign(Error('Access withdrawn'),{status}));await loading;
   assert.doesNotMatch(app.q('full').textContent,/Argument as text/);assert.doesNotMatch(app.q('list').textContent,/Private claim/);
  }
 });
 await test('returning from a reader leaves keyboard focus visible through a list refresh',async()=>{
  const late=deferred();let delay=false;
  const app=await boot({respond:url=>url.startsWith('/api/notebook/notes?')?(delay?late.promise:{notes:[note()]}):undefined});
  app.root.hidden=false;
  await app.show('note-one');const back=app.q('full').querySelector('.nb-back');back.focus();delay=true;back.click();await flush();
  assert.equal(app.q('full').hidden,true);assert.equal(app.document.activeElement,app.q('notes-title'));
  assert.equal(Boolean(app.document.activeElement.closest('[hidden]')),false);
  late.resolve({notes:[note()]});await app.whenNavigated();assert.equal(app.document.activeElement,app.q('notes-title'));
 });
 await test('changing a linked notebook filter updates its route and survives reentry',async()=>{
  const app=await boot({initialParams:new URLSearchParams('filter=proposals')});
  app.history.replaceState(null,'','#notebook?filter=proposals');
  await filterNotes(app,'all');assert.equal(app.location.hash,'#notebook');
  app.controller.hide();await app.controller.show(new URLSearchParams(app.location.hash.split('?')[1]||''));
  assert.equal(app.root.querySelector('[name="visibility"]').value,'all');
  assert.equal(listQuery(app.requests.at(-1).url).has('proposals_only'),false);
  await filterNotes(app,'human');assert.equal(app.location.hash,'#notebook?filter=human');
  await app.controller.show(new URLSearchParams('filter=mine'));
  assert.equal(app.root.querySelector('[name="visibility"]').value,'mine');
  assert.equal(listQuery(app.requests.at(-1).url).get('scope'),'mine');
 });
 await test('a pending filter retains the old page with disabled actions, then uses only its server result',async()=>{
  const late=deferred();let delay=false;
  const app=await boot({respond:url=>url.startsWith('/api/notebook/notes?')?(delay?late.promise:{notes:[note()]}):undefined});
  delay=true;const changing=filterNotes(app,'human');await flush();
  assert.match(app.q('list').textContent,/Private claim/);assert.doesNotMatch(app.q('list').textContent,/Loading notes/);
  assert.equal(app.q('list').getAttribute('aria-busy'),'true');
  assert.equal(cardActions(app).length,0);
  late.resolve({notes:[]});await changing;await flush();assert.match(app.q('list').textContent,/No matching notes/);
  assert.doesNotMatch(app.q('list').textContent,/Private claim/);assert.equal(app.q('list').getAttribute('aria-busy'),null);
 });
 await test('search wording and focus stay stable from construction through a held filter and its result',async()=>{
  let initial;const late=deferred();let delay=false;
  const app=await boot({onMount:({q})=>{initial=q('search').placeholder;},respond:url=>url.startsWith('/api/notebook/notes?')?(delay?late.promise:{notes:[note()]}):undefined});
  assert.equal(initial,'Search titles, tags or #number…');assert.equal(app.q('search').placeholder,initial);
  const search=app.q('search');search.focus();delay=true;await filterNotes(app,'human');
  assert.equal(app.q('search'),search);assert.equal(search.placeholder,initial);assert.equal(app.document.activeElement,search);
  late.resolve({notes:[]});await flush();assert.equal(search.placeholder,initial);assert.equal(app.document.activeElement,search);
 });
 await test('empty pages apply only to their exact query, never to a newly requested filter',async()=>{
  let pending=deferred(),hold=false;
  const app=await boot({initialParams:new URLSearchParams('filter=human'),respond:url=>url.startsWith('/api/notebook/notes?')?(hold?pending.promise:{notes:[]}):undefined});
  assert.match(app.q('list').textContent,/No matching notes/);hold=true;await filterNotes(app,'mine');
  assert.doesNotMatch(app.q('list').textContent,/No matching notes|No notes yet/);assert.ok(app.q('list').querySelector('.nb-reading'));
  pending.resolve({notes:[note()]});await flush();assert.match(app.q('list').textContent,/Private claim/);
  pending=deferred();await filterNotes(app,'human');assert.match(app.q('list').textContent,/No matching notes/);
  assert.equal(app.q('list').getAttribute('aria-busy'),'true');pending.resolve({notes:[]});await flush();
 });
 await test('reading intent on retained rows cannot reactivate paging or edits before the requested page arrives',async()=>{
  const late=deferred();const app=await boot({respond:url=>url.startsWith('/api/notebook/notes?')?(listQuery(url).has('after')?late.promise:{notes:[note()],next_after:'page:25'}):undefined});
  app.q('more').click();await flush();assert.equal(listQuery(app.requests.at(-1).url).get('after'),'page:25');
  app.q('list').querySelector('.nb-title').dispatchEvent({type:'pointermove'});await flush();
  assert.equal(app.q('prev').disabled,true);assert.equal(app.q('more').disabled,true);
  assert.equal(cardActions(app).length,0);
  late.resolve({notes:[note({id:'next-page',content:content('Next page result')})],next_after:null});await flush();
  assert.match(app.q('list').textContent,/Next page result/);assert.equal(app.q('prev').disabled,false);assert.equal(app.q('more').disabled,true);
 });
 await test('replaced or failed filter rows hand focus to the stable list only when those rows own it',async()=>{
  for(const failure of [false,true]){
   const late=deferred();let delay=false;
   const app=await boot({respond:url=>url.startsWith('/api/notebook/notes?')?(delay?late.promise:{notes:[note()]}):undefined});
   delay=true;await filterNotes(app,'human');app.q('list').querySelector('.nb-title').focus();
   if(failure)late.reject(Object.assign(Error('Filter unavailable'),{status:503}));else late.resolve({notes:[]});
   await flush();assert.equal(app.document.activeElement,app.q('list'));assert.equal(app.document.activeElement.isConnected,true);
  }
  const late=deferred();let delay=false;
  const app=await boot({respond:url=>url.startsWith('/api/notebook/notes?')?(delay?late.promise:{notes:[note()]}):undefined});
  delay=true;await filterNotes(app,'human');app.q('notes-title').focus();late.resolve({notes:[]});await flush();assert.equal(app.document.activeElement,app.q('notes-title'));
 });
 await test('rapid filter and route changes cannot substitute a late page or clear the newer pending state',async()=>{
  const human=deferred(),mine=deferred();let delay=false;
  const app=await boot({respond:url=>{if(!url.startsWith('/api/notebook/notes?'))return;const scope=listQuery(url).get('scope');return delay&&scope==='human'?human.promise:delay&&scope==='mine'?mine.promise:{notes:[note()]};}});
  delay=true;await filterNotes(app,'human');const current=app.controller.show(new URLSearchParams('filter=mine'));await flush();
  human.resolve({notes:[note({id:'late',content:content('Late human result')})]});await flush();
  assert.doesNotMatch(app.q('list').textContent,/Late human result/);assert.equal(app.q('list').getAttribute('aria-busy'),'true');
  mine.resolve({notes:[note({content:content('Mine response')})]});await current;
  assert.match(app.q('list').textContent,/Mine response/);assert.doesNotMatch(app.q('list').textContent,/Late human result/);assert.equal(app.q('list').getAttribute('aria-busy'),null);
  app.controller.hide();delay=false;await app.controller.show(new URLSearchParams('filter=human'));assert.equal(listQuery(app.requests.at(-1).url).get('scope'),'human');
 });
 await test('failed or forbidden new filters never present retained rows as completed matches',async()=>{
  for(const status of [503,403]){
   const late=deferred();let delay=false;
   const app=await boot({respond:url=>url.startsWith('/api/notebook/notes?')?(delay?late.promise:{notes:[note()]}):undefined});
   delay=true;await filterNotes(app,'human');assert.match(app.q('list').textContent,/Private claim/);
   late.reject(Object.assign(Error('Filter unavailable'),{status}));await flush();
   assert.doesNotMatch(app.q('list').textContent,/Private claim/);assert.match(app.q('list').textContent,/Filter unavailable/);assert.equal(app.q('list').getAttribute('aria-busy'),null);
  }
 });
 await test('a filter read cannot retain or restore another account or rotated session page',async()=>{
  const late=deferred();let delay=false,session='one';
  const app=await boot({session:()=>session,respond:url=>url.startsWith('/api/notebook/notes?')?(delay?late.promise:{notes:[note()]}):undefined});
  delay=true;await filterNotes(app,'human');session='two';app.setAccount(user);
  assert.equal(app.q('list').textContent,'');assert.equal(app.q('list').getAttribute('aria-busy'),null);
  late.resolve({notes:[note({content:content('OLD SESSION DATA')})]});await flush();assert.equal(app.q('list').textContent,'');
 });
 await test('same-account session rotation clears notebook readers and rejects a pending cached refresh',async()=>{
  const late=deferred();let delay=false,session='one';
  const app=await boot({session:()=>session,respond:url=>url==='/api/notebook/notes/note-one'?(delay?late.promise:{note:note()}):undefined});
  await app.show('note-one');delay=true;const loading=app.show('note-one');
  session='two';app.setAccount(user);assert.equal(app.q('full').textContent,'');
  late.resolve({note:note()});await loading;assert.equal(app.q('full').textContent,'');
 });
 await test('latest and pinned notebook revisions use distinct caches and retain citation checks',async()=>{
  const late=deferred();let delay=false;
  const first=revision(1,'Exact older'),second=revision(2,'Exact latest');
  const app=await boot({respond:url=>url.startsWith('/api/notebook/notes/note-one')?(delay?late.promise:{note:note({revision:2,revisions:[first,second]})}):undefined});
  await app.show('note-one');delay=true;const loading=app.show('note-one',1);
  assert.doesNotMatch(app.q('full').textContent,/Exact latest/);assert.match(app.q('full').textContent,/Loading note/);
  late.resolve({note:note({revision:2,revisions:[first,second]})});await loading;assert.match(app.q('full').textContent,/Exact older/);
 });
 await test('external notebook mutations invalidate reader caches before the next navigation',async()=>{
  const late=deferred();let delay=false;
  const app=await boot({respond:url=>url==='/api/notebook/notes/note-one'?(delay?late.promise:{note:note()}):undefined});
  await app.show('note-one');await app.show();app.controller.invalidateReads();delay=true;
  const loading=app.show('note-one');assert.match(app.q('full').textContent,/Loading note/);assert.doesNotMatch(app.q('full').textContent,/Argument as text/);
  late.resolve({note:note()});await loading;
 });
 for(const reviewOnly of [true]) await test('pending cancellation belongs to the owner after opening a '+(reviewOnly?'review':'normal')+' reader',async()=>{
  const stored=note({...revision(1,'Pending claim','submitted')});
  const app=await boot({reviewOnly,respond:url=>url.startsWith('/api/notebook/notes/note-one')?{note:stored}:
   url.startsWith('/api/notebook/review-queue?')?{notes:[stored],next_after:null,screening:'attention'}:url.startsWith('/api/notebook/notes?')?{notes:[stored]}:undefined});
  assert.equal(byText(app.q('list'),'Cancel publish request'),undefined);
  if (reviewOnly) { app.q('list').querySelector('.nb-title').click(); await app.whenNavigated(); }
  else await app.show('note-one');
  const cancellationHost=app.q('full');
  assert.ok(byText(cancellationHost,'Cancel publish request'));
  byText(cancellationHost,'Cancel publish request').click();
  assert.equal(app.requests.filter(row=>row.body).length,0,'Opening confirmation never cancels');
  assert.match(app.q('dialog-body').textContent,/Pending claim.*stay private.*submit it again without editing/);
  byText(app.q('dialog-body'),'Keep request').click();
  await app.show('note-one');assert.ok(byText(app.q('full'),'Cancel publish request'));
 });
 await test('cancellation is never offered for another author or a nonpending revision',async()=>{
  for(const stored of [note({...revision(1,'Other pending','submitted'),owner:{id:2,handle:'bob'}}),
   ...['private','approved','cancelled','changes_requested','withdrawn'].map(status=>note({...revision(1,'Settled request',status)}))]){
   const app=await boot({reviewOnly:true,respond:url=>url.startsWith('/api/notebook/notes/note-one')?{note:stored}:undefined});
   await app.show('note-one');assert.equal(byText(app.q('full'),'Cancel publish request'),undefined);
   if(stored.publication_status==='cancelled'){assert.equal(app.q('full').querySelector('[data-publication-status="cancelled"]').textContent,'Private');assert.equal(byText(app.q('full'),'Publish'),undefined);}
  }
 });
 await test('cancellation pins the displayed older revision, retries a lost reply and invalidates reader and list caches',async()=>{
  let cancelled=false,writes=0,reads=0;
  const stored=()=>note({revision:2,revisions:[revision(1,'Submitted earlier',cancelled?'cancelled':'submitted'),revision(2,'New private revision')],revision_count:2});
  const app=await boot({reviewOnly:true,respond:(url,body)=>{
   if(url.endsWith('/publication-cancellations')){writes++;cancelled=true;if(writes===1)throw Error('Connection lost');return{publication:{id:'publication-one',note_id:'note-one',revision:1,content_sha256:'hash-1',status:'cancelled'}};}
   if(url.startsWith('/api/notebook/notes/note-one')){reads++;return{note:stored()};}
   if(url.startsWith('/api/notebook/notes?'))return{notes:[stored()]};
  }});
  await app.show('note-one',1);byText(app.q('full'),'Cancel publish request').click();
  byText(app.q('dialog-body'),'Cancel publish request').click();await flush();
  const first=app.requests.find(row=>row.url.endsWith('/publication-cancellations'));
  assert.equal(first.body.revision,1);assert.equal(first.body.content_sha256,'hash-1');assert.ok(first.body.idempotency_key);
  byText(app.q('dialog-body'),'Retry the same cancellation').click();await flush();
  const sends=app.requests.filter(row=>row.url.endsWith('/publication-cancellations'));assert.equal(sends.length,2);assert.deepEqual(sends[1].body,first.body);
  assert.equal(app.q('dialog').open,false);assert.ok(reads>=2);assert.match(app.q('full').textContent,/Submitted earlier/);assert.equal(app.q('full').querySelector('[data-publication-status="cancelled"]').textContent,'Private');
  assert.equal(byText(app.q('full'),'Cancel publish request'),undefined);
  await app.show();await app.show('note-one',1);assert.equal(app.q('full').querySelector('[data-publication-status="cancelled"]').textContent,'Private');
 });
 for(const reply of ['approval won','wrong receipt']) await test('cancellation does not claim success when '+reply,async()=>{
  const app=await boot({reviewOnly:true,respond:(url,body)=>{
   if(url.endsWith('/publication-cancellations')){if(reply==='approval won')throw Object.assign(Error('This request has already been reviewed'),{status:409});return{publication:{note_id:'different-note',revision:1,content_sha256:'hash-1',status:'cancelled'}};}
   if(url.startsWith('/api/notebook/notes/note-one'))return{note:note({...revision(1,'Pending claim','submitted')})};
  }});
  await app.show('note-one');byText(app.q('full'),'Cancel publish request').click();byText(app.q('dialog-body'),'Cancel publish request').click();await flush();
  assert.equal(app.q('dialog').open,true);assert.match(app.q('dialog-body').textContent,reply==='approval won'?/already been reviewed/:/Cancellation could not be confirmed/);
  assert.doesNotMatch(app.q('notice').textContent,/Publish request cancelled/);
 });
 await test('late cancellation replies cannot render after an account change',async()=>{
  const pending=deferred();const app=await boot({reviewOnly:true,respond:url=>url.endsWith('/publication-cancellations')?pending.promise:url.startsWith('/api/notebook/notes/note-one')?{note:note({...revision(1,'Pending private claim','submitted')})}:undefined});
  await app.show('note-one');byText(app.q('full'),'Cancel publish request').click();byText(app.q('dialog-body'),'Cancel publish request').click();
  app.setAccount({id:2,handle:'bob'});const reads=app.requests.length,before=app.location.hash;
  pending.resolve({publication:{note_id:'note-one',revision:1,content_sha256:'hash-1',status:'cancelled'}});await flush();
  assert.equal(app.requests.length,reads);assert.equal(app.location.hash,before);assert.doesNotMatch(app.root.textContent,/Publish request cancelled|Pending private claim/);
 });
 await test('publication polling accepts cancellation from another tab and stops',async()=>{
  const id='30000000-0000-4000-8000-000000000010';let cancelled=false,reads=0;
  const stored=()=>note({...revision(1,'Pending screened note',cancelled?'cancelled':'submitted'),publication:{id,requested_at:99}});
  const app=await boot({respond:url=>{
   if(url.startsWith('/api/notebook/publication-status?')){reads++;cancelled=true;return{publications:[{id,note_id:'note-one',revision:1,content_sha256:'hash-1',status:'cancelled',screening_status:'cancelled'}]};}
   if(url.startsWith('/api/notebook/notes?'))return{notes:[stored()],next_after:null,capabilities:{publication_policy:screeningPolicy('automatic')}};
  }});
  await app.advanceTimers(2000);assert.match(app.q('list').textContent,/Private/);
  await app.advanceTimers(30000);assert.equal(reads,1);
 });
 await test('permanent private draft deletion freezes its exact revision and retries after a lost reply',async()=>{
  let writes=0,deleted=false;
  const app=await boot({respond:(url,body)=>{
   if(url.endsWith('/delete')){writes++;deleted=true;if(writes===1)throw Error('Connection lost');return{deletion:{note_id:'note-one',id:'deletion-one'},deleted,permanent:true};}
   if(url==='/api/notebook/notes/note-one')return{note:note({can_delete:true})};
   if(url.startsWith('/api/notebook/notes?'))return{notes:deleted?[]:[note({can_delete:true})]};
  }});
  await app.show('note-one');byText(app.q('full'),'Delete').click();
  assert.match(app.q('dialog-body').textContent,/Permanently delete this private note and all its saved revisions.*cannot be undone/);
  assert.match(app.q('dialog-body').textContent,/Pending publish requests are cancelled and note content is erased.*Minimal audit and usage records remain/);
  assert.equal(writes,0);byText(app.q('dialog-body'),'Delete').click();await flush();
  const first=app.requests.find(row=>row.body);
  assert.equal(first.body.revision,1);assert.equal(first.body.content_sha256,'hash-1');assert.equal(first.body.permanent,true);
  byText(app.q('dialog-body'),'Retry the same delete').click();await flush();
  assert.deepEqual(app.requests.filter(row=>row.body)[1].body,first.body);
  assert.equal(app.q('dialog').open,false);assert.match(app.q('list').textContent,/No notes yet/);
 });
 await test('previously removed drafts remain in My notes and require a new permanent-delete confirmation',async()=>{
  let deleted=false;
  const removed=note({can_edit:false,can_restore:true,deletion:{id:'deletion-one'},can_delete:true});
  const app=await boot({respond:(url,body)=>{
   if(url.endsWith('/delete')){assert.equal(body.permanent,true);assert.equal(body.revision,1);deleted=true;return{deletion:{note_id:'note-one',id:'permanent-deletion'},deleted:true,permanent:true};}
   if(url.startsWith('/api/notebook/notes?'))return{notes:listQuery(url).get('scope')==='mine'&&!deleted?[removed]:[]};
  }});
  await app.controller.show(new URLSearchParams('filter=trash'));assert.equal(listQuery(app.requests.at(-1).url).get('scope'),'mine');
  assert.equal(app.root.querySelector('[name="visibility"]').value,'mine');
  assert.match(app.q('list').textContent,/Previously removed/);assert.equal(byText(app.q('list'),'Edit'),undefined);assert.equal(byText(app.q('list'),'Restore'),undefined);
  byText(app.q('list'),'Delete').click();assert.equal(deleted,false);
  byText(app.q('dialog-body'),'Delete').click();await flush();
  assert.equal(app.q('dialog').open,false);assert.match(app.q('list').textContent,/No matching notes/);
 });
 await test('a recoverable-delete response cannot be shown as permanent deletion',async()=>{
  const app=await boot({respond:(url,body)=>{
   if(url.endsWith('/delete'))return{deletion:{note_id:'note-one'},deleted:true};
   if(url==='/api/notebook/notes/note-one')return{note:note({can_delete:true})};
  }});
  await app.show('note-one');byText(app.q('full'),'Edit').click();byText(app.q('dialog-body'),'Delete').click();byText(app.q('dialog-body'),'Delete').click();await flush();
  assert.equal(app.q('dialog').open,true);assert.match(app.q('dialog-body').textContent,/Permanent deletion could not be confirmed/);
  assert.doesNotMatch(app.q('notice').textContent,/Note deleted/);
 });
 await test('deletion in the reader and Edit requires owner and private-note permissions',async()=>{
  for(const record of [note({can_delete:false}),note({can_delete:true,owner:{id:2,handle:'alice'}})]){
   const app=await boot({respond:url=>url==='/api/notebook/notes/note-one'?{note:record}:undefined});
   await app.show('note-one');assert.equal(byText(app.q('full'),'Delete'),undefined);
   byText(app.q('full'),'Edit')?.click();assert.equal(byText(app.q('dialog-body'),'Delete'),undefined);
  }
  const app=await boot();app.q('new').click();assert.equal(byText(app.q('dialog-body'),'Delete'),undefined);
 });
 await test('deletion from Edit respects unsaved changes and confirmation cancellation',async()=>{
  const app=await boot({respond:url=>url==='/api/notebook/notes/note-one'?{note:note({can_delete:true})}:undefined});
  await app.show('note-one');assert.ok(byText(app.q('full'),'Delete'));
  byText(app.q('full'),'Edit').click();const title=app.root.querySelector('[name="title"]');title.value='Keep this unsaved draft';
  let confirmations=0;app.sandbox.window.confirm=()=>{confirmations++;return false;};
  byText(app.q('dialog-body'),'Delete').click();assert.equal(confirmations,1);assert.equal(title.value,'Keep this unsaved draft');
  assert.doesNotMatch(app.q('dialog-body').textContent,/Permanently delete/);
  title.value='Private claim';byText(app.q('dialog-body'),'Delete').click();
  byText(app.q('dialog-body'),'Cancel').click();assert.equal(app.q('dialog').open,false);
  assert.equal(app.requests.filter(row=>row.body).length,0);
 });
 await test('deletion is blocked during a pending or uncertain revision save',async()=>{
  const pending=deferred();
  const app=await boot({respond:url=>url.endsWith('/revisions')?pending.promise:url==='/api/notebook/notes/note-one'?{note:note({can_delete:true})}:undefined});
  await app.show('note-one');byText(app.q('full'),'Edit').click();fill(app,'Updated draft');
  const remove=byText(app.q('dialog-body'),'Delete');app.root.querySelector('.nb-form').dispatchEvent({type:'submit'});await flush();
  assert.equal(remove.disabled,true);remove.click();assert.doesNotMatch(app.q('dialog-body').textContent,/Permanently delete/);
  pending.reject(Error('Connection lost'));await flush();assert.equal(remove.disabled,true);
  assert.equal(app.requests.some(row=>row.url.endsWith('/delete')),false);
 });
 await test('late delete replies do not navigate or show data after an account switch',async()=>{
  const pending=deferred();
  const app=await boot({respond:url=>url.endsWith('/delete')?pending.promise:url==='/api/notebook/notes/note-one'?{note:note({can_delete:true})}:undefined});
  await app.show('note-one');byText(app.q('full'),'Edit').click();byText(app.q('dialog-body'),'Delete').click();byText(app.q('dialog-body'),'Delete').click();
  app.setAccount({id:2,handle:'bob'});const before=app.location.hash;
  pending.resolve({deletion:{note_id:'note-one'},deleted:true,permanent:true});await flush();
  assert.equal(app.location.hash,before);assert.doesNotMatch(app.root.textContent,/Note deleted/);
 });
 await test('signing in on an exact notebook link restores that view and signing out clears it',async()=>{
  let current=null;
  const app=await createApp({schemes:[],hash:'#about',responder:(url,options,envelope)=>{
   if(url.pathname==='/api/auth/login'){current=user;return envelope({user:current,csrf_token:'test-csrf'});}
   if(url.pathname==='/api/auth/logout'){current=null;return envelope({user:null,csrf_token:''});}
   if(url.pathname==='/api/session')return envelope({user:current,csrf_token:'test-csrf'});
   if(url.pathname==='/api/notebook/notes/note-one')return{note:note()};
  }});
  for(const file of ['store.js','seed.js','notebook.js'])vm.runInContext(fs.readFileSync(path.join(rootPath,'web/notebook',file),'utf8'),app.sandbox,{filename:file});
  await app.navigate('#notebook?note=note-one&revision=1');
  assert.match(app.$('#notebook-workspace').textContent,/Sign in to read your notebook/);
  app.$('#auth-button').click();app.$('#auth-handle').value='alice';app.$('#auth-password').value='Synthetic test account only';
  app.$('#auth-form').dispatchEvent({type:'submit'});await flush();
  assert.match(app.$('#notebook-workspace').textContent,/Private claim/);
  assert.equal(app.location.hash,'#notebook?note=note-one&revision=1');
  app.$('#logout-button').click();await flush();
  assert.doesNotMatch(app.$('#notebook-workspace').textContent,/Private claim/);
  assert.match(app.$('#notebook-workspace').textContent,/Sign in to read your notebook/);
 });
 await test('empty notebook fetches one bounded summary page without seeding or loading full curated notes',async()=>{
  const app=await boot();assert.match(app.root.textContent,/No notes yet/);assert.equal(app.storage.length,0);
  assert.deepEqual(app.requests.map(r=>r.url),['/api/notebook/notes?limit=25&include_curated=true&scope=all']);
  assert.ok(app.requests.every(r=>r.body===undefined));assert.equal(app.q('page').textContent,'Page 1');
 });
 await test('private and shared notes are marked and My notes requests an owner-filtered server page',async()=>{
  const shared=note({id:'shared',can_edit:false,owner:{id:2,handle:'bob'},...revision(1,'Approved claim','approved')});
  const app=await boot({respond:url=>url.startsWith('/api/notebook/notes?')?summaryPage(url,[note(),shared]):undefined});
  assert.match(app.root.textContent,/Private claim.*Private.*You.*Approved claim.*bob/);
  await filterNotes(app,'mine');assert.doesNotMatch(app.q('list').textContent,/Approved claim/);
  assert.equal(listQuery(app.requests.at(-1).url).get('scope'),'mine');
 });
 await test('Human-written filter uses a whole-notebook server scope, combines search and resets paging',async()=>{
  const records=Array.from({length:61},(_,i)=>note({id:'human-'+i,content:{...content('Collaborator observation '+i),tags:['human-written','topic']}}));
  records.push(note({id:'agent-one',content:{...content('Agent observation'),tags:['topic']}}));
  const app=await boot({respond:url=>url.startsWith('/api/notebook/notes?')?summaryPage(url,records):undefined});
  app.q('more').click();await flush();assert.equal(listQuery(app.requests.at(-1).url).get('after'),'page:25');
  await filterNotes(app,'human');assert.equal(listQuery(app.requests.at(-1).url).get('scope'),'human');assert.equal(listQuery(app.requests.at(-1).url).has('after'),false);
  assert.equal(app.q('list').querySelectorAll('.nb-entry').length,25);assert.match(app.root.textContent,/authorship label supplied by the author, not independently verified/);
  app.q('more').click();await flush();assert.equal(listQuery(app.requests.at(-1).url).get('scope'),'human');
  await searchNotes(app,'observation 60');assert.equal(listQuery(app.requests.at(-1).url).get('scope'),'human');assert.equal(app.q('list').querySelectorAll('.nb-entry').length,1);assert.match(app.q('list').textContent,/Collaborator observation 60/);
  app.setAccount({id:2,handle:'bob'});await app.show();assert.equal(app.root.querySelector('[name="visibility"]').value,'all');assert.equal(listQuery(app.requests.at(-1).url).get('scope'),'all');
 });
 await test('exact shared revision never exposes edit actions or guesses a later private revision',async()=>{const shared=note({can_edit:false,owner:{id:2,handle:'bob'},...revision(1,'Approved claim','approved'),revisions:[revision(1,'Approved claim','approved')]});const app=await boot({respond:url=>url.startsWith('/api/notebook/notes/note-one')?{note:shared}:undefined});await app.show('note-one',1);assert.match(app.q('full').textContent,/Approved claim.*bob/);assert.equal(byText(app.q('full'),'Edit'),undefined);assert.equal(app.requests.at(-1).url,'/api/notebook/notes/note-one?revision=1');});
 await test('save creates a private account note and retains the submitted draft on validation failure',async()=>{let accepted=false;const app=await boot({respond:(url,body)=>{if(body&&url==='/api/notebook/notes'){if(!accepted)throw Object.assign(Error('Review the conditions'),{status:422});return{note:note({id:'created'})};}if(url.endsWith('/created'))return{note:note({id:'created'})};}});app.q('new').click();fill(app);const form=app.root.querySelector('.nb-form');form.dispatchEvent({type:'submit'});await flush();assert.equal(app.q('dialog').open,true);assert.equal(app.root.querySelector('[name="title"]').value,'New mathematical claim');assert.match(app.q('dialog-body').textContent,/draft is still here/);assert.equal(app.root.querySelector('[name="title"]').disabled,false);accepted=true;form.dispatchEvent({type:'submit'});await flush();assert.equal(app.q('dialog').open,false);assert.equal(app.requests.filter(r=>r.body).length,2);assert.equal(app.requests.filter(r=>r.body)[0].body.content.title,'New mathematical claim');});
 await test('lost save responses retain a frozen idempotent payload and do not create another note on retry',async()=>{let writes=0;const app=await boot({respond:(url,body)=>{if(body&&url==='/api/notebook/notes'){if(++writes===1)throw Object.assign(Error('Lost response'),{status:0});return{note:note()};}}});app.q('new').click();fill(app);const form=app.root.querySelector('.nb-form');form.dispatchEvent({type:'submit'});await flush();assert.equal(app.root.querySelector('[name="title"]').disabled,true);app.root.querySelector('[name="title"]').value='Tampered pending draft';form.dispatchEvent({type:'submit'});await flush();const writesList=app.requests.filter(r=>r.body);assert.equal(writesList.length,2);assert.deepEqual(writesList[0].body,writesList[1].body);assert.equal(writesList[1].body.content.title,'New mathematical claim');});
 await test('revision conflicts preserve the draft and bind the request to its original revision and content hash',async()=>{const app=await boot({respond:(url,body)=>{if(body)throw Object.assign(Error('A newer revision exists'),{status:409});}});await app.show('note-one');byText(app.q('full'),'Edit').click();fill(app,'Improved claim');app.root.querySelector('.nb-form').dispatchEvent({type:'submit'});await flush();const write=app.requests.find(r=>r.body);assert.equal(write.body.expected_revision,1);assert.equal(write.body.content_sha256,'hash-1');assert.equal(app.root.querySelector('[name="title"]').value,'Improved claim');assert.match(app.q('dialog-body').textContent,/latest saved revision in another tab/);});
 await test('account switches immediately clear private records and discard a late list response',async()=>{const late=deferred();let delay=false;const app=await boot({respond:url=>url.startsWith('/api/notebook/notes?')?(delay?late.promise:{notes:[note()],next_after:null}):undefined});assert.match(app.root.textContent,/Private claim/);delay=true;const loading=app.controller.show();app.setAccount({id:2,handle:'bob'});assert.doesNotMatch(app.root.textContent,/Private claim/);late.resolve({notes:[note()],next_after:null});await loading;assert.doesNotMatch(app.root.textContent,/Private claim/);});
 await test('account switches clear the editor and late saves cannot reopen or navigate private notes',async()=>{const late=deferred();const app=await boot({respond:(url,body)=>body?late.promise:undefined});app.q('new').click();fill(app);app.root.querySelector('.nb-form').dispatchEvent({type:'submit'});await flush();app.setAccount(null);assert.equal(app.q('dialog').open,false);assert.equal(app.q('dialog-body').textContent,'');late.resolve({note:note()});await flush();assert.equal(app.q('dialog').open,false);assert.doesNotMatch(app.root.textContent,/New mathematical claim/);});
 await test('browser drafts require review and explicit import, omit unchanged toy notes and never alter local storage',async()=>{const seed=JSON.parse(JSON.stringify(require('../web/notebook/seed.js')));seed.notes.push({id:'my-draft',revisions:[{revision:1,createdAt:1000,...content('My local draft')}]});const app=await boot({stored:JSON.stringify(seed),respond:(url,body)=>url==='/api/notebook/import'?{notes:[],id_map:{}}:undefined});app.q('files').click();assert.equal(app.storage.length,0);byText(app.q('dialog-body'),'Review browser drafts for import').click();assert.equal(app.storage.length,1);assert.match(app.q('dialog-body').textContent,/1 note ready.*6 unchanged examples excluded.*Nothing has been uploaded/);assert.equal(app.requests.filter(r=>r.body).length,0);byText(app.q('dialog-body'),'Import notes').click();await flush();const write=app.requests.find(r=>r.body);assert.equal(write.url,'/api/notebook/import');assert.equal(write.body.workspace.notes.length,1);assert.equal(write.body.workspace.notes[0].id,'my-draft');assert.equal(app.storage.length,1);});
 await test('three pages keep exactly25 summaries rendered and Previous returns to a stable cursor',async()=>{
  const records=Array.from({length:75},(_,i)=>note({id:'page-note-'+i,content:content('Summary '+String(i+1).padStart(2,'0'))}));
  for(const record of records){delete record.revisions[0].content.body;delete record.revisions[0].content.conditions;record.revisions[0].summary=true;}
  const app=await boot({respond:url=>url.startsWith('/api/notebook/notes?')?summaryPage(url,records):undefined});
  function check(first,last,page){const entries=app.q('list').querySelectorAll('.nb-entry');assert.equal(entries.length,25);assert.ok(entries.every(e=>!e.hidden&&e.querySelector('.nb-expand')===null));assert.match(entries[0].textContent,new RegExp('Summary '+first));assert.match(entries.at(-1).textContent,new RegExp('Summary '+last));assert.equal(app.q('page').textContent,'Page '+page);}
  check('01','25',1);assert.equal(app.q('prev').disabled,true);
  app.q('more').click();await flush();check('26','50',2);assert.doesNotMatch(app.q('list').textContent,/Summary 01/);
  app.q('more').click();await flush();check('51','75',3);assert.equal(app.q('more').disabled,true);
  app.q('prev').click();await flush();check('26','50',2);assert.equal(listQuery(app.requests.at(-1).url).get('after'),'page:25');
  app.q('prev').click();await flush();check('01','25',1);assert.equal(listQuery(app.requests.at(-1).url).has('after'),false);
  assert.equal(app.requests.some(r=>r.url==='/map/notes.json'||r.url.includes('curated_proposals=')),false);
 });
 await test('navigation hides and resumes an unsaved editor without losing its draft or warning',async()=>{const app=await boot();app.q('new').click();fill(app,'Keep this draft');app.controller.hide();assert.equal(app.q('dialog').open,false);let warned=false;app.sandbox.window.dispatchEvent({type:'beforeunload',preventDefault:()=>{warned=true;}});assert.equal(warned,true);await app.show();assert.equal(app.q('dialog').open,true);assert.equal(app.root.querySelector('[name="title"]').value,'Keep this draft');});
 await test('a save failing while another page is open remains retryable when returning',async()=>{const late=deferred();const app=await boot({respond:(url,body)=>body?late.promise:undefined});app.q('new').click();fill(app);app.root.querySelector('.nb-form').dispatchEvent({type:'submit'});await flush();app.controller.hide();late.reject(Object.assign(Error('Lost response'),{status:0}));await flush();assert.equal(app.q('dialog').open,false);await app.show();assert.equal(app.q('dialog').open,true);assert.match(app.q('dialog-body').textContent,/Retry the same save/);assert.equal(app.root.querySelector('[name="title"]').disabled,true);});
 await test('Publish requires an explicit saved-revision request and never exposes private-sharing controls',async()=>{
  const app=await boot({respond:(url,body)=>body?{note:note()}:undefined});await app.show('note-one');byText(app.q('full'),'Publish').click();
  assert.equal(app.requests.some(r=>r.body),false);assert.match(app.q('dialog-body').textContent,/This revision.*after publication review.*Later edits stay private/);assert.equal(app.root.querySelector('[name="private-share-handles"]'),null);
  app.root.querySelector('.nb-form').dispatchEvent({type:'submit'});await flush();const write=app.requests.find(r=>r.body);assert.equal(write.url,'/api/notebook/notes/note-one/publication-requests');assert.equal(write.body.revision,1);assert.equal(write.body.content_sha256,'hash-1');assert.equal(app.requests.some(r=>r.url.includes('private-shares')),false);
 });
 await test('New note and author actions are visible without notebook review tools',async()=>{
  const app=await boot({respond:url=>url.startsWith('/api/notebook/notes?')?{notes:[note()],capabilities:{review_publication:true}}:undefined});
  assert.equal(app.q('new').closest('details'),null);assert.equal(app.q('files').closest('details'),null);assert.equal(app.q('review-links'),null);assert.doesNotMatch(app.root.textContent,/Notebook tools|Review:/);
  const card=app.q('list').querySelector('.nb-entry');assert.equal(byText(card,'Publish'),undefined);assert.equal(card.querySelector('.nb-preview'),null);
  await app.show('note-one');for(const label of ['Edit','Publish'])assert.equal(byText(app.q('full'),label).closest('details'),null);assert.equal(byText(app.root,'Share'),undefined);
 });
 await test('only owned editable cards show author actions; handle names and stale share metadata grant nothing',async()=>{
  const records=[note(),note({id:'other',owner:{id:2,handle:'alice'},can_edit:true,private_shared:true}),note({id:'read-only',can_edit:false}),curatedSummary(curatedFixture('curated','Reference'))];
  const app=await boot({respond:url=>url.startsWith('/api/notebook/notes?')?{notes:records}:undefined});const cards=app.q('list').querySelectorAll('.nb-entry');assert.equal(byText(cards[0],'Edit'),undefined);assert.equal(byText(cards[0],'Publish'),undefined);for(const card of cards.slice(1)){assert.equal(byText(card,'Edit'),undefined);assert.equal(byText(card,'Publish'),undefined);}
 });
 await test('opening a note before publication loads the latest full revision rather than trusting a summary',async()=>{
  const summary=note();summary.revisions[0]={...summary.revisions[0],summary:true,content:{title:'Earlier title',claim:'Earlier summary',tags:[]}};
  const latest=note({revision:2,revisions:[revision(),revision(2,'Latest complete note')]});
  const app=await boot({respond:url=>url.startsWith('/api/notebook/notes?')?{notes:[summary]}:url==='/api/notebook/notes/note-one'?{note:latest}:undefined});
  await app.show('note-one');byText(app.q('full'),'Publish').click();await flush();assert.equal(app.requests.at(-1).url,'/api/notebook/notes/note-one');
  assert.equal(app.q('dialog-body').querySelector('.nb-publication-note').textContent,'Latest complete note');
  assert.equal(app.q('dialog-body').querySelector('.nb-publication-note').dataset.revision,'2');assert.equal(app.requests.some(row=>row.body),false);
 });
 await test('reader publication requests exactly the current loaded revision',async()=>{
  const latest=note({revision:2,revisions:[revision(),revision(2,'Current saved note')]});const app=await boot({respond:(url,body)=>url.startsWith('/api/notebook/notes?')?{notes:[note()]}:url==='/api/notebook/notes/note-one'?{note:latest}:url.endsWith('/publication-requests')?{}:undefined});await app.show('note-one');byText(app.q('full'),'Publish').click();await flush();assert.match(app.q('dialog-body').textContent,/Current saved note/);assert.equal(app.requests.some(r=>r.body),false);app.root.querySelector('.nb-form').dispatchEvent({type:'submit'});await flush();const write=app.requests.find(r=>r.body);assert.equal(write.body.revision,2);assert.equal(write.body.content_sha256,'hash-2');
 });
 await test('legacy shared links return the ordinary notebook without private-sharing requests',async()=>{
  for(const query of ['shared=1&state=pending','filter=shared']){const app=await boot({initialParams:new URLSearchParams(query)});assert.equal(app.root.querySelector('[name="visibility"]').value,'all');assert.equal(app.requests[0].url,'/api/notebook/notes?limit=25&include_curated=true&scope=all');assert.equal(app.requests.some(r=>r.url.includes('private-shares')),false);assert.equal(byText(app.root,'Share'),undefined);}
 });
 await test('Publish is absent for pending, published, rejected and historical revisions while Edit remains',async()=>{
  for(const state of ['submitted','approved','changes_requested','withdrawn']){
   const record=note({...revision(1,'Saved note',state)});
   const app=await boot({respond:url=>url.startsWith('/api/notebook/notes?')?{notes:[record]}:url.startsWith('/api/notebook/notes/note-one')?{note:record}:undefined});
   assert.equal(byText(app.q('list'),'Edit'),undefined);assert.equal(byText(app.q('list'),'Retract'),undefined);assert.equal(byText(app.q('list'),'Publish'),undefined);
   await app.show('note-one');assert.equal(byText(app.q('full'),'Publish'),undefined);assert.ok(byText(app.q('full'),'Edit'));assert.equal(app.requests.some(row=>row.body),false);
  }
  const record=note({revision:2,revisions:[revision(1,'Earlier draft'),revision(2,'Latest draft')]});
  const app=await boot({respond:url=>url.startsWith('/api/notebook/notes/note-one')?{note:record}:undefined});
  await app.show('note-one',1);assert.equal(byText(app.q('full'),'Publish'),undefined);await app.show('note-one',2);assert.ok(byText(app.q('full'),'Publish'));
 });
 await test('publication confirmation cancels without a write and a confirmed pending request removes Publish',async()=>{
  let record=note();let writes=0;
  const app=await boot({respond:(url,body)=>{
   if(url.endsWith('/publication-requests')){writes++;record=note({...revision(1,'Private claim','submitted')});return{};}
   if(url.startsWith('/api/notebook/notes?'))return{notes:[record]};
   if(url.startsWith('/api/notebook/notes/note-one'))return{note:record};
  }});
  await app.show('note-one');byText(app.q('full'),'Publish').click();await flush();assert.equal(app.q('dialog-title').textContent,'Request publication');assert.ok(byText(app.q('dialog-body'),'Send publish request'));assert.equal(writes,0);
  byText(app.q('dialog-body'),'Cancel').click();assert.equal(app.q('dialog').open,false);assert.equal(writes,0);assert.ok(byText(app.q('full'),'Publish'));
  const route=app.location.hash;byText(app.q('full'),'Publish').click();await flush();byText(app.q('dialog-body'),'Send publish request').closest('form').dispatchEvent({type:'submit'});await flush();assert.equal(writes,1);assert.equal(app.location.hash,route);assert.equal(app.q('library').hidden,true);assert.equal(byText(app.q('full'),'Publish'),undefined);assert.match(app.q('full').textContent,/In review/);
  await app.show();assert.equal(byText(app.q('list'),'Edit'),undefined);assert.equal(byText(app.q('list'),'Retract'),undefined);assert.equal(byText(app.q('list'),'Publish'),undefined);
 });
 await test('lost publication request responses retry the same exact revision commitment',async()=>{
  const writes=[];const app=await boot({respond:(url,body)=>{if(url.endsWith('/publication-requests')){writes.push(JSON.parse(JSON.stringify(body)));if(writes.length===1)throw Object.assign(Error('Lost response'),{status:0});return{};}}});await app.show('note-one');byText(app.q('full'),'Publish').click();const form=app.root.querySelector('.nb-form');form.dispatchEvent({type:'submit'});await flush();assert.ok(byText(app.q('dialog-body'),'Retry the same request'));form.dispatchEvent({type:'submit'});await flush();assert.deepEqual(writes[0],writes[1]);assert.equal(writes[1].content_sha256,'hash-1');assert.equal(writes[1].revision,1);
 });
 await test('editing a historical privately-shared note now describes a private new revision',async()=>{
  const owned=note({private_share_count:2,can_manage_private_sharing:true});const app=await boot({respond:url=>url.startsWith('/api/notebook/notes/note-one')?{note:owned}:undefined});await app.show('note-one');byText(app.q('full'),'Edit').click();assert.match(app.q('dialog-body').textContent,/private revision/);assert.doesNotMatch(app.q('dialog-body').textContent,/recipients/);fill(app,'Improved note');app.root.querySelector('.nb-form').dispatchEvent({type:'submit'});await flush();assert.equal(app.q('notice').textContent,'Private revision saved.');
 });
 await test('normal note reviewer actions navigate to the separate review page without opening a popup',async()=>{
  const queued=note({can_edit:false,can_review:true,owner:{id:2,handle:'bob'},...revision(2,'Candidate','submitted')});const app=await boot({respond:url=>url.startsWith('/api/notebook/notes/note-one')?{note:queued}:undefined});await app.show('note-one',2);byText(app.q('full'),'Review note').click();assert.equal(app.location.hash,'#reviews?section=flagged&note=note-one&revision=2');assert.equal(app.q('dialog').open,false);assert.equal(app.requests.some(row=>row.body),false);
 });
 await test('review-only notebook has no ordinary author tools and records a publication decision inline',async()=>{
  const queued=note({can_edit:false,can_review:true,owner:{id:2,handle:'bob'},...revision(2,'Candidate','submitted')});const app=await boot({reviewOnly:true,initialParams:new URLSearchParams('section=publication&note=note-one&revision=2'),respond:(url,body)=>body?{note:queued}:url.startsWith('/api/notebook/notes/note-one')?{note:queued}:undefined});assert.equal(app.q('new'),null);assert.equal(app.q('files'),null);assert.equal(app.q('notes-view'),null);assert.equal(app.q('dialog').open,false);assert.equal(byText(app.q('full'),'Edit'),undefined);
  for(const selector of ['.nb-related','.nb-record'])assert.equal(app.q('full').querySelector(selector),null);
  for(const label of ['Cite this note','Download agent research task'])assert.equal(byText(app.q('full'),label),undefined);
  assert.equal(app.requests.some(row=>row.url.startsWith('/api/notebook/graph')),false);
  assert.match(app.q('full').textContent,/Publication decision.*certify its mathematics/);app.root.querySelector('[name="decision"]').value='approved';app.root.querySelector('[name="reason"]').value='Unproved claim clearly marked.';app.root.querySelector('.nb-form').dispatchEvent({type:'submit'});await flush();const write=app.requests.find(r=>r.body);assert.equal(write.url,'/api/notebook/notes/note-one/publication-reviews');assert.equal(write.body.decision,'approved');assert.equal(write.body.revision,2);
 });
 await test('own pending publish requests explain missing review permission without exposing decision controls',async()=>{
  for(const [reviewOnly,owner,canReview,status,shown] of [
   [true,user,false,'submitted',true], [true,user,true,'submitted',false],
   [true,{id:2,handle:'bob'},false,'submitted',false], [true,user,false,'private',false],
   [false,user,false,'submitted',false]
  ]) {
   const queued=note({owner,can_edit:false,can_review:canReview,...revision(2,'Pending request',status)});
   const app=await boot({reviewOnly,initialParams:new URLSearchParams('section=publication&note=note-one&revision=2'),respond:url=>url.startsWith('/api/notebook/notes/note-one')?{note:queued}:undefined});
   assert.equal(app.q('full').textContent.includes('Another reviewer must approve this request.'),shown);
   if(!canReview)assert.equal(app.root.querySelector('.nb-form'),null);
   assert.equal(app.requests.some(row=>row.body),false);
  }
 });
 await test('detached inline review forms cannot submit after leaving the page',async()=>{
  const queued=note({can_edit:false,can_review:true,owner:{id:2,handle:'bob'},...revision(2,'Candidate','submitted')});const app=await boot({reviewOnly:true,initialParams:new URLSearchParams('section=publication&note=note-one&revision=2'),respond:url=>url.startsWith('/api/notebook/notes/note-one')?{note:queued}:undefined});const form=app.root.querySelector('.nb-form');app.root.querySelector('[name="reason"]').value='Reason';app.controller.hide();form.dispatchEvent({type:'submit'});await flush();assert.equal(app.requests.some(row=>row.body),false);
 });
 await test('inline publication retries preserve the exact decision and ignore an account switch',async()=>{
  const queued=note({can_edit:false,can_review:true,owner:{id:2,handle:'bob'},...revision(2,'Candidate','submitted')}),late=deferred(),writes=[];
  const app=await boot({reviewOnly:true,initialParams:new URLSearchParams('section=publication&note=note-one&revision=2'),respond:(url,body)=>{if(url.endsWith('/publication-reviews')){writes.push(JSON.parse(JSON.stringify(body)));if(writes.length===1)throw Object.assign(Error('Lost response'),{status:0});return late.promise;}if(url.startsWith('/api/notebook/notes/note-one'))return{note:queued};}});
  const form=app.root.querySelector('.nb-form'),reason=app.root.querySelector('[name="reason"]');app.root.querySelector('[name="decision"]').value='approved';reason.value='Exact saved reason';form.dispatchEvent({type:'submit'});await flush();assert.equal(reason.disabled,true);reason.value='Mutated after send';form.dispatchEvent({type:'submit'});await flush();assert.deepEqual(writes[0],writes[1]);const route=app.location.hash;app.setAccount({id:3,handle:'carol'});late.resolve({});await flush();assert.equal(app.location.hash,route);assert.equal(app.q('full').textContent,'');assert.equal(app.q('notice').textContent,'');
 });
 await test('inline research assessment retries preserve the frozen packet and ignore late account responses',async()=>{
  const record={id:'r',title:'A source check',purpose:'source_check',question:'Check the theorem',sources:[],packet_sha256:'a'.repeat(64),assessment:null,scope:'Recommendation only',can_review:true},late=deferred(),writes=[];
  const app=await boot({reviewOnly:true,initialParams:new URLSearchParams('section=research&research_request=r'),respond:(url,body)=>{if(url.endsWith('/assessments')){writes.push(JSON.parse(JSON.stringify(body)));if(writes.length===1)throw Object.assign(Error('Lost response'),{status:0});return late.promise;}if(url==='/api/notebook/research-requests/r')return{request:record};}});
  const form=app.root.querySelector('.nb-form'),findings=app.root.querySelector('[name="assessment-findings"]');findings.value='Checked source';app.root.querySelector('[name="assessment-limitations"]').value='Proof not independently checked';form.dispatchEvent({type:'submit'});await flush();assert.equal(findings.disabled,true);findings.value='Changed after send';form.dispatchEvent({type:'submit'});await flush();assert.deepEqual(writes[0],writes[1]);assert.equal(writes[1].packet_sha256,record.packet_sha256);app.setAccount(null);late.resolve({request:record});await flush();assert.equal(app.q('full').textContent,'');assert.equal(app.q('dialog').open,false);
 });
 await test('editing while reading an old revision starts from the latest private content and hash',async()=>{const history=note({revision:1,revisions:[revision(1,'Old shared','approved'),revision(2,'Latest private','private')]});const app=await boot({respond:(url,body)=>body?Promise.reject(Object.assign(Error('Invalid fixture'),{status:422})):url.startsWith('/api/notebook/notes/note-one')?{note:history}:undefined});await app.show('note-one',1);byText(app.q('full'),'Edit latest revision').click();assert.equal(app.root.querySelector('[name="title"]').value,'Latest private');app.root.querySelector('.nb-form').dispatchEvent({type:'submit'});await flush();const write=app.requests.find(r=>r.body);assert.equal(write.body.expected_revision,2);assert.equal(write.body.content_sha256,'hash-2');});
 await test('explicit import preserves views and clearly identifies example notes needed by their bindings',async()=>{const seed=JSON.parse(JSON.stringify(require('../web/notebook/seed.js')));seed.views=[{id:'view-one',title:'My argument',question:'Which claim?',scope:'Toy fixture',kind:'argument',bindings:[{id:'bind-one',noteId:'alias-lemma',noteRevision:1,excerpt:'Conditional lemma',scope:'Toy fixture',assessment:'unreviewed',assessmentReason:'',from:'a',to:'b',relation:'supports'}]}];const app=await boot({stored:JSON.stringify(seed),respond:(url,body)=>url==='/api/notebook/import'?{added_notes:1}:undefined});app.q('files').click();byText(app.q('dialog-body'),'Review browser drafts for import').click();assert.match(app.q('dialog-body').textContent,/1 example notes are included because saved views reference them/);byText(app.q('dialog-body'),'Import notes').click();await flush();const write=app.requests.find(r=>r.body);assert.equal(write.body.workspace.views.length,1);assert.equal(write.body.workspace.notes[0].id,'alias-lemma');});
 await test('My notes shows the latest private revision and keeps the approved revision accessible separately',async()=>{
  const own=note({...revision(2,'PRIVATE FUTURE'),shared_revision:revision(1,'Approved original','approved'),revisions:[revision(1,'Approved original','approved'),revision(2,'PRIVATE FUTURE')]});
  const app=await boot({respond:url=>url.startsWith('/api/notebook/notes?')?{notes:[own],next_after:null}:url.startsWith('/api/notebook/notes/note-one')?{note:own}:undefined});
  await filterNotes(app,'mine');
  assert.match(app.q('list').textContent,/PRIVATE FUTURE.*Private/);assert.doesNotMatch(app.q('list').textContent,/Approved original/);
  const title=app.q('list').querySelector('.nb-title');
  assert.equal(title.tagName,'A');assert.equal(title.getAttribute('aria-expanded'),null);
  assert.equal(title.getAttribute('href'),'#notebook?note=note-one');
  assert.equal(app.q('list').querySelector('.nb-preview'),null);
  const modified={type:'click',ctrlKey:true};title.dispatchEvent(modified);
  assert.equal(modified.defaultPrevented,undefined);assert.equal(app.q('full').hidden,true);
  title.click();await app.whenNavigated();
  assert.equal(app.requests.at(-1).url,'/api/notebook/notes/note-one');
  byText(app.q('full'),'Read community revision 1').click();await app.whenNavigated();
  assert.equal(app.requests.at(-1).url,'/api/notebook/notes/note-one?revision=1');
  assert.match(app.q('full').textContent,/Approved original/);assert.doesNotMatch(app.q('full').textContent,/PRIVATE FUTURE/);
 });

 await test('Notes no longer prepares the scheme map in the background',async()=>{
  let mounts=0;const app=await boot({mapFactory:async()=>{mounts++;return{show(){},hide(){},destroy(){}};}});
  await app.advanceTimers(300);assert.equal(mounts,0);
  assert.equal(app.q('map-view'),null);assert.equal(app.root.querySelector('.nb-views'),null);
  await app.controller.show(new URLSearchParams('view=map'));
  assert.equal(mounts,1);assert.equal(app.q('notes-title').textContent,'All schemes (map)');
  assert.equal(app.q('visualization-back').textContent,'← Schemes');
  await app.show();await app.controller.show(new URLSearchParams('view=map'));assert.equal(mounts,1);
 });
 await test('a map selection cannot outlive its account',async()=>{
  let destroyed=0;const late=deferred();
  const app=await boot({mapFactory:()=>late.promise});
  const pending=app.controller.show(new URLSearchParams('view=map'));
  app.setAccount(null);late.resolve({show:()=>{throw Error('Revoked map shown');},hide(){},destroy:()=>destroyed++});await pending;
  assert.equal(destroyed,1);assert.equal(app.q('map').textContent,'');
 });
 await test('review workspace never schedules or accepts map preparation',async()=>{
  let mounts=0;const app=await boot({reviewOnly:true,mapFactory:async()=>{mounts++;return null;},respond:url=>url.startsWith('/api/notebook/review-queue?')?{notes:[],next_after:null,screening:'attention'}:undefined});
  await app.advanceTimers(300);assert.equal(mounts,0);
 });
 await test('map receives a current catalogue callback rather than a frozen release snapshot',async()=>{
  let releases=[{id:'frodokem',version:'first'}],context;
  const app=await boot({currentReleases:()=>releases,mapFactory:async(_,current,options)=>{
    assert.equal(current(),true);context=options;return{show(){},hide(){},destroy(){}};
  }});
  await app.controller.show(new URLSearchParams('view=map'));assert.equal(context.currentReleases(),releases);
  releases=[{id:'frodokem',version:'next'}];assert.equal(context.currentReleases(),releases);
  assert.equal(app.requests.some(request=>request.url==='/api/schemes'),false);
 });
 await test('returning to Notes after a map visit restores its filters and quietly revalidates visibility',async()=>{
  let mounts=0;const app=await boot({respond:url=>url.startsWith('/api/notebook/notes?')?{notes:[note()],next_after:null}:undefined,mapFactory:async()=>{mounts++;return{show(){},hide(){},destroy(){}};}});
  await searchNotes(app,'Private');const before=app.requests.length;
  await app.controller.show(new URLSearchParams('view=map'));
  assert.equal(app.q('library').hidden,true);assert.equal(app.q('map').hidden,false);
  assert.equal(app.q('timeline-view').hidden,true);assert.equal(app.root.querySelector('.nb-views'),null);
  await app.show();assert.equal(app.q('library').hidden,false);assert.equal(app.q('map').hidden,true);
  assert.equal(app.q('search').value,'Private');assert.match(app.q('list').textContent,/Private claim/);
  assert.equal(app.requests.length,before+1);assert.equal(mounts,1);
 });
 await test('leaving the map during loading cannot replace the restored notebook',async()=>{
  const late=deferred();let disposed=0;
  const app=await boot({mapFactory:()=>late.promise});
  const loading=app.controller.show(new URLSearchParams('view=map'));
  await app.controller.show();
  late.resolve({show:()=>{throw Error('Stale map shown');},hide:()=>{},destroy:()=>disposed++});await loading;
  assert.equal(disposed,0,'Completed preparation stays hidden for the next map visit');assert.equal(app.q('map').hidden,true);assert.equal(app.q('library').hidden,false);
 });
 await test('account changes dispose a map and ignore its delayed initialization',async()=>{
  const late=deferred();let disposed=0;
  const app=await boot({mapFactory:()=>late.promise});
  const loading=app.controller.show(new URLSearchParams('view=map'));app.setAccount(null);
  late.resolve({show:()=>{throw Error('Map reopened after sign out');},hide:()=>{},destroy:()=>disposed++});await loading;
  assert.equal(disposed,1);assert.equal(app.q('map').textContent,'');
 });

 await test('My notes and literature tag search request globally filtered summaries without fetching bodies',async()=>{
  const shared=note({id:'shared',can_edit:false,owner:{id:2,handle:'bob'},...revision(1,'Approved claim','approved')});
  const published=note({id:'my-shared',...revision(1,'My published note','approved')});
  const all=[note(),published,shared,...research.notes.map(curatedSummary)];
  const app=await boot({researchWorkspace:research,respond:url=>url.startsWith('/api/notebook/notes?')?summaryPage(url,all):undefined});
  assert.equal(app.q('list').querySelectorAll('.nb-entry').length,25);
  await searchNotes(app,'literature');assert.equal(listQuery(app.requests.at(-1).url).get('q'),'literature');
  assert.equal(listQuery(app.requests.at(-1).url).get('scope'),'all');
  assert.ok(app.q('list').querySelectorAll('.nb-entry').every(e=>e.querySelector('.nb-literature')));
  await searchNotes(app,'');await filterNotes(app,'mine');assert.equal(listQuery(app.requests.at(-1).url).get('scope'),'mine');
  assert.equal(app.q('list').querySelectorAll('.nb-entry').length,2);assert.match(app.q('list').textContent,/Private claim.*Private.*My published note/);assert.doesNotMatch(app.q('list').textContent,/Approved claim/);
  assert.deepEqual(Array.from(app.root.querySelector('[name="visibility"]').querySelectorAll('option'),option=>option.textContent),['All notes','My notes','Human-written','Proposals']);
  assert.equal(app.requests.some(r=>r.url==='/map/notes.json'||r.body),false);assert.equal(app.storage.length,0);
 });
 await test('curated source links preserve every revision hash and expose sources without author or review tools',async()=>{
  const app=await bootWithReaderTools({researchWorkspace:research});
  vm.runInContext(fs.readFileSync(path.join(rootPath,'web/notebook/statement-workflow.js'),'utf8'),app.sandbox);
  vm.runInContext(fs.readFileSync(path.join(rootPath,'web/map/notes-data.js'),'utf8'),app.sandbox);
  for(const source of research.notes){
   await app.show('curated:'+source.id,1);
   assert.ok(app.q('full').textContent.includes(source.revisions[0].title));
   byText(app.q('full'),'Cite this note').click();
   assert.ok(app.q('dialog-body').querySelector('[name="citation-link"]').value.includes(app.sandbox.window.CRUCIBLE_NOTES.revision_hashes[source.id]['1']));
   app.q('close').click();
   assert.equal(app.q('full').querySelectorAll('.nb-owner').length,0);
   assert.equal(byText(app.q('full'),'Edit'),undefined);
   assert.equal(byText(app.q('full'),'Submit for community sharing'),undefined);
  }
  await app.show('curated:research-ml-kem',1);
  assert.ok(app.q('full').querySelector('.nb-research-sources').querySelector('a').href.startsWith('https://'));
  assert.equal(app.requests.filter(r=>r.url.startsWith('/api/notebook/notes/')).length,0);
  await app.show('curated:research-ml-kem',99);assert.match(app.q('full').textContent,/Revision not available/);
 });
 await test('curated list summaries stay bounded and full content loads only on explicit opening',async()=>{
  const workspace={...emptyResearch,notes:Array.from({length:31},(_,index)=>curatedFixture('paging-'+index,'Synthetic paged note '+index))};
  const app=await boot({researchWorkspace:workspace});
  assert.equal(app.q('list').querySelectorAll('.nb-entry').length,25);assert.equal(app.requests.some(r=>r.url==='/map/notes.json'),false);
  let remaining=workspace.notes.length-25;
  while(remaining){app.q('more').click();await flush();const count=Math.min(remaining,25);assert.equal(app.q('list').querySelectorAll('.nb-entry').length,count);remaining-=count;}
  assert.equal(app.requests.some(r=>r.url==='/map/notes.json'),false);
  await app.show('curated:paging-0',1);assert.equal(app.requests.filter(r=>r.url==='/map/notes.json').length,1);
  assert.match(app.q('full').textContent,/Synthetic paged note 0/);
 });
 await test('retired seed links cannot reopen removed text or leave a previous note visible',async()=>{
  const app=await boot({researchWorkspace:research});
  for(const id of ['launch-start-here','landscape-hqc']){
   assert.equal(research.notes.some(source=>source.id===id),false);
   await app.show('note-one');assert.match(app.q('full').textContent,/Private claim/);
   await app.show('curated:'+id,1);
   assert.match(app.q('full').textContent,/The note could not be loaded/);
   assert.equal(app.q('full').querySelector('.nb-full-title'),null);
   assert.doesNotMatch(app.q('full').textContent,/Private claim|Archived from the featured collection/);
  }
 });
 await test('human-attention queue uses neutral manual review language and excludes curated research',async()=>{
  const app=await boot({reviewOnly:true,researchWorkspace:research,initialParams:new URLSearchParams('section=publication'),respond:url=>url.startsWith('/api/notebook/review-queue')?{notes:[note({...revision(1,'Review candidate','submitted')})],next_after:null,screening:'attention'}:undefined});
  assert.match(app.q('list').textContent,/Review candidate.*@alice.*Review note/);assert.doesNotMatch(app.q('list').textContent,/Sharing review|Awaiting sharing approval/);assert.equal(app.q('list').querySelectorAll('.nb-literature').length,0);
  assert.equal(listQuery(app.requests.find(row=>row.url.startsWith('/api/notebook/review-queue')).url).get('screening'),'attention');
  assert.equal(app.requests.some(r=>r.url==='/map/notes.json'),false);
  const title=app.q('list').querySelector('.nb-title');
  assert.equal(title.tagName,'A');assert.equal(title.href,'#reviews?section=flagged&note=note-one&revision=1');
  assert.equal(app.q('list').querySelector('.nb-preview'),null);
  assert.equal(app.q('full').hidden,true,'Only explicit opening fetches the review body');
  title.click();await app.whenNavigated();assert.equal(app.q('full').hidden,false);
 });
 await test('an obsolete notebook cursor restarts at the first bounded page after an explicit retry',async()=>{
  const app=await boot({respond:url=>{if(url.startsWith('/api/notebook/notes?')){if(listQuery(url).has('after'))throw Object.assign(Error('Invalid notebook page cursor. Restart the notebook list.'),{status:422});return{notes:[note()],next_after:'old-cursor'};}}});
  app.q('more').click();await flush();assert.match(app.q('list').textContent,/Invalid notebook page cursor/);byText(app.q('list'),'Restart notebook list').click();await flush();assert.equal(listQuery(app.requests.at(-1).url).has('after'),false);assert.equal(listQuery(app.requests.at(-1).url).get('limit'),'25');assert.equal(app.q('page').textContent,'Page 1');assert.match(app.q('list').textContent,/Private claim/);
 });
 await test('summary-page failures expose a retry without loading an unbounded fallback collection',async()=>{
  let failing=true;const app=await boot({respond:url=>{if(url.startsWith('/api/notebook/notes?')){if(failing)throw Error('Notebook temporarily unavailable');return{notes:[note()],next_after:null};}}});
  assert.match(app.q('list').textContent,/Notebook temporarily unavailable/);assert.equal(app.requests.some(r=>r.url==='/map/notes.json'),false);
  failing=false;byText(app.q('list'),'Try again').click();await flush();assert.match(app.q('list').textContent,/Private claim/);assert.doesNotMatch(app.q('list').textContent,/Notebook temporarily unavailable/);
 });
 await test('account change discards delayed full curated content and reloads the next account summary page',async()=>{
  const workspace={...emptyResearch,notes:Array.from({length:31},(_,index)=>curatedFixture('delayed-'+index,'Synthetic delayed note '+index))};
  const late=deferred();let delaying=true;const app=await boot({researchWorkspace:workspace,respond:url=>url==='/map/notes.json'&&delaying?late.promise:undefined});
  const pending=app.show('curated:delayed-0',1);await flush();app.setAccount({id:3,handle:'carol'});late.resolve(workspace);await pending;
  assert.equal(app.q('list').textContent,'');assert.equal(app.q('full').textContent,'');delaying=false;await app.show();assert.equal(app.q('list').querySelectorAll('.nb-entry').length,25);
 });
 await test('new proposal composer attaches a checked specification but only saves a private note',async()=>{
  const spec={name:'Candidate KEM',format:'crucible-kem-spec-v1',references:[]};let saved;
  const app=await bootWithReaderTools({initialParams:new URLSearchParams('compose=proposal'),respond:(url,body)=>{
    if(url==='/api/protocol/proposals/validate')return{specification:spec,note_content:content('Candidate KEM')};
    if(url==='/api/notebook/notes'&&body){saved=body;return{note:note()};}
  }});
  assert.equal(app.q('dialog').open,true);
  assert.equal(app.root.querySelector('[name="proposal"]').checked,true);
  assert.equal(app.root.querySelector('[name="proposal-scheme"]').checked,true);
  assert.equal(app.root.querySelector('select[name="note-type"]'),null);
  assert.equal(JSON.parse(app.root.querySelector('[name="tags"]').value).includes('KEM'),false);
  const file=app.root.querySelector('[name="kem-specification"]');file.files=[{size:30,text:async()=>JSON.stringify(spec)}];file.dispatchEvent({type:'change'});await flush();
  assert.equal(app.root.querySelector('[name="title"]').value,'Candidate KEM');
  const declaration=app.root.querySelector('[name="authorship"]');declaration.value='human-ai-hybrid';declaration.dispatchEvent({type:'change'});
  app.root.querySelector('.nb-form').dispatchEvent({type:'submit'});await flush();
  assert.equal(saved.content.extensions.kem_specification.name,'Candidate KEM');
  assert.ok(saved.content.tags.includes('scheme-description'));
  assert.equal(app.requests.some(r=>r.url.includes('proposal-submissions')),false);
 });
 await test('Publish in a new proposal saves its exact draft before opening the publication confirmation',async()=>{
  const saved=note({content:{...content('New proposal'),extensions:{note_type:'proposal'}}});
  const app=await boot({initialParams:new URLSearchParams('compose=proposal'),respond:(url,body)=>{
   if(url==='/api/notebook/notes'&&body)return{note:saved};
   if(url==='/api/notebook/notes/note-one')return{note:saved};
   if(url.endsWith('/publish-and-submit'))return{note:saved};
  }});
  app.root.querySelector('[name="proposal-scheme"]').checked=false;app.root.querySelector('[name="proposal-scheme"]').dispatchEvent({type:'change'});fill(app,'New proposal');const publish=app.root.querySelector('.nb-editor-publish');
  assert.equal(publish.hidden,false);assert.equal(publish.textContent,'Publish and submit proposal');
  app.root.querySelector('.nb-form').dispatchEvent({type:'submit',submitter:publish});await flush();
  assert.equal(app.q('dialog-title').textContent,'Publish and submit proposal');
  assert.equal(app.requests.filter(r=>r.body).length,1);assert.equal(app.requests.find(r=>r.body).url,'/api/notebook/notes');
  assert.equal(app.requests.some(r=>r.url.includes('proposal-submissions')),false);
  app.root.querySelector('.nb-form').dispatchEvent({type:'submit'});await flush();
  const publication=app.requests.find(r=>r.url.endsWith('/publish-and-submit'));
  assert.equal(publication.body.revision,1);assert.equal(publication.body.content_sha256,'hash-1');
 });
 await test('the proposal page composer saves and publishes without navigating away',async()=>{
  const saved=note(),receipts=[];
  const app=await boot({composerOnly:true,onSaved:record=>receipts.push(record.id),respond:(url,body)=>{
   if(url==='/api/notebook/notes'&&body)return{note:saved};
   if(url.endsWith('/publish-and-submit'))return{note:saved};
  }});
  app.root.querySelector('[name="proposal-scheme"]').checked=false;app.root.querySelector('[name="proposal-scheme"]').dispatchEvent({type:'change'});const route=app.location.hash;fill(app,'Proposal on its page');
  app.root.querySelector('.nb-form').dispatchEvent({type:'submit',submitter:app.root.querySelector('.nb-editor-publish')});await flush();
  assert.equal(app.location.hash,route);assert.deepEqual(receipts,['note-one']);
  assert.equal(app.q('dialog-title').textContent,'Publish and submit proposal');
  app.root.querySelector('.nb-form').dispatchEvent({type:'submit'});await flush();
  assert.equal(app.location.hash,route);assert.deepEqual(receipts,['note-one','note-one']);
  assert.equal(app.q('dialog').open,false);assert.equal(app.requests.filter(r=>r.body).length,2);
 });
 await test('a late proposal page save cannot refresh or expose another account work',async()=>{
  const pending=deferred(),receipts=[];
  const app=await boot({composerOnly:true,onSaved:record=>receipts.push(record.id),respond:(url,body)=>url==='/api/notebook/notes'&&body?pending.promise:undefined});
  fill(app);app.root.querySelector('.nb-form').dispatchEvent({type:'submit'});await flush();
  app.setAccount({id:3,handle:'carol'});pending.resolve({note:note()});await flush();
  assert.deepEqual(receipts,[]);assert.equal(app.q('dialog').open,false);assert.equal(app.q('dialog-body').textContent,'');
 });
 await test('an uncertain publish draft save retries the same payload before requesting publication',async()=>{
  const writes=[];const app=await boot({initialParams:new URLSearchParams('compose=proposal'),respond:(url,body)=>{
   if(url==='/api/notebook/notes'&&body){writes.push(JSON.parse(JSON.stringify(body)));if(writes.length===1)throw Object.assign(Error('Lost response'),{status:0});return{note:note()};}
  }});
  app.root.querySelector('[name="proposal-scheme"]').checked=false;app.root.querySelector('[name="proposal-scheme"]').dispatchEvent({type:'change'});fill(app);const form=app.root.querySelector('.nb-form'),publish=app.root.querySelector('.nb-editor-publish');
  form.dispatchEvent({type:'submit',submitter:publish});await flush();assert.equal(publish.textContent,'Retry publish and submit proposal');
  form.dispatchEvent({type:'submit',submitter:publish});await flush();assert.deepEqual(writes[0],writes[1]);
  assert.equal(app.q('dialog-title').textContent,'Publish and submit proposal');assert.equal(app.requests.some(r=>r.url.endsWith('/publication-requests')),false);
 });
 await test('scheme publication retries exactly without automatically submitting for review',async()=>{
  const rev={...revision(),content:{...content(),extensions:{kem_specification:{name:'Candidate'}}}};
  const draft=note({revisions:[rev]});let writes=0;
  const app=await boot({respond:(url,body)=>{
    if(url.endsWith('/publication-requests')){writes++;if(writes===1)throw Object.assign(Error('Lost response'),{status:0});return{note:draft};}
    if(url.startsWith('/api/notebook/notes/note-one'))return{note:draft};
  }});
  await app.show('note-one');byText(app.q('full'),'Publish').click();await flush();
  assert.doesNotMatch(app.q('dialog-body').textContent,/also sends.*scheme review/);
  assert.equal(writes,0);
  const form=app.q('dialog-body').querySelector('form');
  form.dispatchEvent({type:'submit'});await flush();
  assert.equal(writes,1,app.q('dialog-body').textContent);
  assert.ok(byText(app.q('dialog-body'),'Retry the same request'));
  form.dispatchEvent({type:'submit'});await flush();
  const submissions=app.requests.filter(r=>r.url.endsWith('/publication-requests'));
  assert.equal(submissions[0].body,submissions[1].body);
  assert.equal(submissions[0].body.revision,1);assert.equal(submissions[0].body.content_sha256,'hash-1');
  assert.equal(app.requests.some(r=>r.url.endsWith('/proposal-submissions')),false);
 });
 await test('submitted proposal notes expose review history while participant readers cannot edit or open private review',async()=>{
  const rev={...revision(),content:{...content(),extensions:{kem_specification:{name:'Candidate'}}},scheme_review:{id:'proposal-one',status:'submitted',revision:1}};
  let shown=note({revisions:[rev]});
  const app=await bootWithReaderTools({respond:url=>url.startsWith('/api/notebook/notes/note-one')?{note:shown}:undefined});
  await app.show('note-one');assert.match(app.q('full').textContent,/Awaiting review/);
  assert.ok(byText(app.q('full'),'Review & history'));assert.equal(byText(app.q('full'),'Submit for scheme review'),undefined);
  shown={...shown,can_edit:false,can_review:false,owner:{id:2,handle:'other'}};await app.show('note-one');
  assert.equal(byText(app.q('full'),'Review & history'),undefined);assert.equal(byText(app.q('full'),'Edit note'),undefined);
 });
 await test('moderator withdrawal pins the revision and retries an uncertain decision',async()=>{
  let shown=note({can_edit:false,can_review:true,can_moderate:true,owner:{id:2,handle:'bob'},revisions:[{...revision(1,'Shared claim','approved'),publication:{scope:'Approval permits community access.'}}]}),attempts=0;
  const app=await boot({reviewOnly:true,initialParams:new URLSearchParams('section=publication&note=note-one'),respond:(url,body)=>{
   if(url.endsWith('/publication-withdrawals')){if(++attempts===1)throw Error('Connection lost');shown.revisions[0]={...shown.revisions[0],publication_status:'withdrawn',moderation:{reason:'Remove private information.'}};return{withdrawal:{reason:'Remove private information.'}};}
   if(url.startsWith('/api/notebook/notes/note-one'))return{note:shown};
  }});
  await app.show('note-one');byText(app.q('full'),'Withdraw community access').click();
  app.root.querySelector('[name="withdrawal-reason"]').value='Remove private information.';
  app.root.querySelector('.nb-form').dispatchEvent({type:'submit'});await flush();
  app.root.querySelector('.nb-form').dispatchEvent({type:'submit'});await flush();
  const writes=app.requests.filter(row=>row.url.endsWith('/publication-withdrawals'));
  assert.equal(writes.length,2);assert.equal(writes[0].body,writes[1].body);
  assert.equal(writes[0].body.revision,1);assert.equal(writes[0].body.content_sha256,'hash-1');
  assert.match(app.q('full').textContent,/Withdrawn by moderator/);
  assert.match(app.q('full').textContent,/Historical publication decision/);
  assert.doesNotMatch(app.q('full').textContent,/Approval permits community access/);
  assert.equal(byText(app.q('full'),'Withdraw community access'),undefined);
 });
 await test('withdrawn citation replaces old content with a neutral notice',async()=>{
  let withdrawn=false;
  const app=await boot({respond:url=>{if(url.startsWith('/api/notebook/notes/note-one')){if(withdrawn)throw Object.assign(Error('This revision was withdrawn from community visibility by a moderator.'),{status:410});return{note:note()};}}});
  await app.show('note-one');assert.match(app.q('full').textContent,/Private claim/);
  withdrawn=true;await app.show('note-one',1);
  assert.match(app.q('full').textContent,/Revision withdrawn/);assert.doesNotMatch(app.q('full').textContent,/Private claim|Loading note/);
  assert.equal(byText(app.q('full'),'Download agent research task'),undefined);
 });
 await test('withheld review packet cannot be downloaded as complete evidence',async()=>{
  const app=await boot({respond:url=>url==='/api/notebook/research-requests/request-one'?{request:{id:'request-one',withdrawn_source:true,scope:'A source revision was withdrawn by a moderator.'}}:undefined});
  await app.controller.show(new URLSearchParams({research_request:'request-one'}));
  assert.match(app.q('full').textContent,/Review packet withheld/);assert.equal(byText(app.q('full'),'Download review packet'),undefined);
 });
 await test('scheme panel qualifies development self-review and retains retraction precedence',async()=>{
  const review={id:'proposal-one',status:'approved',revision:1,test_only_self_review:true,effective:false};
  let shown=note({revisions:[{...revision(),content:{...content(),extensions:{kem_specification:{name:'Candidate'}}},scheme_review:review}]});
  const app=await bootWithReaderTools({respond:url=>url.startsWith('/api/notebook/notes/note-one')?{note:shown}:undefined});
  await app.show('note-one');
  assert.match(app.q('full').querySelector('.nb-scheme-state').textContent,/test review.*inactive/);
  shown.revisions[0].scheme_review={...review,effective:true};await app.show('note-one');
  assert.match(app.q('full').querySelector('.nb-scheme-state').textContent,/test review/);
  assert.doesNotMatch(app.q('full').querySelector('.nb-scheme-state').textContent,/inactive/);
  shown.revisions[0].scheme_review={...review,retracted:true};await app.show('note-one');
  assert.equal(app.q('full').querySelector('.nb-scheme-state').textContent,'Retracted by proposer');
 });
 await test('passages count source lines and cite headings, prose and fenced code without changing content',async()=>{
  const hash='a'.repeat(64),body='# A statement\n\nA formula $x^2$.\n\n```python\nprint("<script>literal</script>")\n```\n\nA second statement.';
  const saved=note({publication_status:'approved',content_sha256:hash,content:{...content(),body}});
  const app=await boot({respond:url=>url.startsWith('/api/notebook/notes/note-one')?{note:saved}:undefined});
  await app.show('note-one',1);
  const blocks=app.q('full').querySelectorAll('.nb-passage');
  assert.deepEqual(blocks.map(block=>block.getAttribute('data-nb-location')),['L1','L3','L5','L9']);
  assert.equal(blocks[2].querySelector('pre').textContent,'print("<script>literal</script>")');
  assert.equal(app.q('full').querySelector('script'),null);
  const before=app.requests.length;let copied;app.sandbox.navigator.clipboard={writeText:async value=>{copied=value;}};
  blocks[1].querySelector('button').click();
  assert.match(app.q('dialog-body').querySelector('[name="citation-link"]').value,/revision=1&sha256=a{64}&location=L3$/);
  byText(app.q('dialog-body'),'Copy citation JSON').click();await flush();
  const citation=JSON.parse(copied);
  assert.equal(citation.url,'/#notebook?note=note-one&revision=1&sha256='+hash+'&location=L3');
  assert.match(citation.scope,/Body, line 3/);assert.match(citation.title,/body line 3/);
  byText(app.q('full'),'Research details').click();
  const raw=app.q('full').querySelector('.nb-source-text');
  assert.deepEqual(raw.querySelectorAll('.nb-source-cite').map(b=>b.getAttribute('data-line')),['1','3','5','9']);
  assert.equal(raw.querySelectorAll('[data-nb-location]').length,0);
  assert.equal(app.requests.length,before);
 });
 await test('passage navigation pins the old revision and focuses its source block even after later edits',async()=>{
  const hash='a'.repeat(64),old={...revision(1,'Original statement'),content_sha256:hash,content:{...content('Original statement'),body:'# Claim\n\nOriginal body.'}};
  const latest={...revision(2,'Edited statement'),content_sha256:'b'.repeat(64),content:{...content('Edited statement'),body:'Inserted line\n# Claim\n\nChanged body.'}};
  const saved=note({...latest,revisions:[old,latest]});
  const app=await boot({respond:url=>url.startsWith('/api/notebook/notes/note-one')?{note:saved}:undefined});
  const pin=new URLSearchParams({note:'note-one',revision:'1',sha256:hash,location:'L3'});
  await app.controller.show(pin);
  const target=app.q('full').querySelector('.nb-passage-selected');
  assert.equal(target.getAttribute('data-nb-location'),'L3');assert.match(target.textContent,/Original body/);
  assert.equal(app.document.activeElement,target);assert.doesNotMatch(app.q('full').textContent,/Changed body/);
  await app.controller.show(pin);assert.equal(app.document.activeElement,app.q('full').querySelector('.nb-passage-selected'));
 });
 await test('missing passage locations show an explicit error and offer only the exact pinned revision',async()=>{
  const hash='a'.repeat(64),saved=note({content_sha256:hash,content:{...content(),body:'# Claim\n\n```\ncode\n```'}});
  const app=await boot({respond:url=>url.startsWith('/api/notebook/notes/note-one')?{note:saved}:undefined});
  for(const location of ['L2','L4','L999','L1000000']) {
   await app.controller.show(new URLSearchParams({note:'note-one',revision:'1',sha256:hash,location}));
   assert.match(app.q('full').textContent,/not present in this saved revision/);assert.equal(app.q('full').querySelector('.nb-body'),null);
  }
  byText(app.q('full'),'Read this exact revision').click();await app.whenNavigated();
  assert.equal(app.location.hash,'#notebook?note=note-one&revision=1&sha256='+hash);
  assert.ok(app.q('full').querySelector('.nb-body'));
 });
 await test('unbound, duplicate and malformed passage pins fail before fetching or displaying a note',async()=>{
  const hash='a'.repeat(64),app=await boot();
  for(const query of [
   'location=L1',
   'note=note-one&location=L1',
   'note=note-one&revision=1&location=L1',
   'note=note-one&revision=1&sha256='+hash+'&location=L0',
   'note=note-one&revision=1&sha256='+hash+'&location=L01',
   'note=note-one&revision=1&sha256='+hash+'&location=L1000001',
   'note=note-one&revision=1&sha256='+hash+'&location=L1&location=L3',
   'note=note-one&revision=1&revision=2&sha256='+hash+'&location=L1',
   ...['view=map','view=timeline','view=bounties','research=1','connections=1'].map(extra=>'note=note-one&revision=1&sha256='+hash+'&location=L1&'+extra),
   'note=note-one&revision=1&sha256='+hash+'&location='+encodeURIComponent('L1"] img')
  ]) {
   const before=app.requests.length;await app.controller.show(new URLSearchParams(query));
   assert.match(app.q('full').textContent,/passage (location|citation)/);assert.equal(app.q('full').querySelector('.nb-body'),null);
   assert.equal(app.requests.length,before);
  }
 });
 await test('authored passage links stay pinned and invalid location links are inert',async()=>{
  const prefix='/#notebook?note=prior&revision=1', hash='b'.repeat(64);
  const refs=[{title:'Exact passage',url:prefix+'&sha256='+hash+'&location=L3',scope:'Its statement.'},
   {title:'Unpinned passage',url:prefix+'&location=L3'},
   {title:'Ambiguous passage',url:prefix+'&sha256='+hash+'&location=L3&location=L4'},
   {title:'Malformed passage',url:prefix+'&sha256='+hash+'&location=L0'}];
  const app=await boot({respond:url=>url.startsWith('/api/notebook/notes/note-one')?{note:note({content:{...content(),references:refs}})}:undefined});
  await app.show('note-one');const links=app.q('full').querySelector('.nb-research-sources').querySelectorAll('a');
  assert.equal(links.length,1);assert.equal(links[0].href,prefix.slice(1)+'&sha256='+hash+'&location=L3');
  assert.ok(app.requests.every(row=>!row.url.includes('prior')));
 });
 await test('review tools retain exact-revision citations independently of the number label',async()=>{
  const hash='a'.repeat(64), saved=note({number:1,content_sha256:hash,publication_status:'approved'});
  const app=await bootWithReaderTools({respond:url=>url.startsWith('/api/notebook/notes/note-one')?{note:saved}:undefined});
  await app.show('note-one',1);assert.ok(byText(app.q('full'),'Cite this note'));
  const before=app.requests.length;let copied;app.sandbox.navigator.clipboard={writeText:async value=>{copied=value;}};
  byText(app.q('full'),'Cite this note').click();byText(app.q('dialog-body'),'Copy citation JSON').click();await flush();
  const reference=JSON.parse(copied);assert.equal(reference.title,'#0001 · Private claim · revision 1');
  assert.equal(reference.url,'/#notebook?note=note-one&revision=1&sha256='+hash);
  assert.equal(app.requests.length,before);assert.match(app.q('dialog-body').textContent,/points to this published version/);
 });
 await test('citations render inert external sources and exact note links without prefetching',async()=>{
  const refs=[{title:'Primary paper',url:'https://example.org/paper#theorem-2',scope:'Theorem 2, correctness only.'},
   {title:'Prior note',url:'/#notebook?note=other&revision=2&sha256='+'b'.repeat(64),scope:'Lemma 1; unreviewed.'},
   {title:'Unsafe link',url:'javascript:alert(1)'},'An older textual reference'];
  const app=await boot({respond:url=>url.startsWith('/api/notebook/notes/note-one')?{note:note({content:{...content(),references:refs}})}:undefined});
  await app.show('note-one');const sources=app.q('full').querySelector('.nb-research-sources');
  const links=sources.querySelectorAll('a');assert.equal(links.length,2);assert.equal(links[0].target,'_blank');
  assert.match(links[1].href,/^#notebook\?note=other&revision=2&sha256=/);assert.notEqual(links[1].target,'_blank');
  assert.match(sources.textContent,/correctness only/);assert.match(sources.textContent,/older textual reference/);
  assert.ok(app.requests.every(r=>!r.url.includes('other')&&!r.url.includes('example.org')));
 });
 await test('guide citations expose only fixed read resources without fetching them',async()=>{
  const paths=['/api/agent/pipeline','/api/agent/guidance/note-format.txt',
   '/api/account/delete','/api/agent/guidance/../pipeline','/api/agent/guidance/%2e%2e/pipeline',
   '//other.example/api/agent/pipeline','/api/agent/pipeline?action=delete','/api/agent/guidance/.'];
  const refs=paths.map((url,i)=>({title:'Source '+i,url,scope:'Reading guidance.'}));
  const app=await boot({respond:url=>url.startsWith('/api/notebook/notes/note-one')?{note:note({content:{...content(),references:refs}})}:undefined});
  await app.show('note-one');const links=app.q('full').querySelector('.nb-research-sources').querySelectorAll('a');
  assert.deepEqual(links.map(link=>link.href),paths.slice(0,2));
  assert.ok(links.every(link=>link.target==='_blank'&&link.rel==='noopener noreferrer'));
  assert.ok(app.requests.every(row=>!paths.includes(row.url)));
 });
 await test('a mismatched citation hash never displays the claimed note content or silently selects latest',async()=>{
  const saved=note({content_sha256:'a'.repeat(64)});const app=await boot({respond:url=>url.startsWith('/api/notebook/notes/note-one')?{note:saved}:undefined});
  await app.controller.show(new URLSearchParams({note:'note-one',revision:'1',sha256:'b'.repeat(64)}));
  assert.match(app.q('full').textContent,/citation does not match/);assert.doesNotMatch(app.q('full').textContent,/Private claim/);
  await app.controller.show(new URLSearchParams({note:'note-one',revision:'1',sha256:'a'.repeat(64)}));
  assert.match(app.q('full').textContent,/Private claim/);
 });
 await test('citation editing validates links and preserves extra source metadata and pending retries',async()=>{
  const refs=[{title:'Paper',url:'https://example.org/paper',scope:'Original statement.',id:'keep-provenance'}];
  const saved=note({content:{...content(),references:refs}});let writes=0;
  const app=await boot({respond:(url,body)=>{if(body){writes++;throw Object.assign(Error('Lost response'),{status:0});}if(url.startsWith('/api/notebook/notes/note-one'))return{note:saved};}});
  saved.revisions[0].content.references=vm.runInContext('('+JSON.stringify(refs)+')',app.sandbox);
  await app.show('note-one');byText(app.q('full'),'Edit').click();
  const link=app.root.querySelector('[name="citation-0-url"]');link.value='javascript:alert(1)';link.dispatchEvent({type:'input'});
  const form=app.root.querySelector('.nb-form');form.dispatchEvent({type:'submit'});await flush();assert.equal(writes,0);assert.match(app.q('dialog-body').textContent,/valid source link/);
  link.value='https://example.org/paper#section-3';link.dispatchEvent({type:'input'});form.dispatchEvent({type:'submit'});await flush();
  assert.equal(link.disabled,true);assert.equal(byText(app.q('dialog-body'),'Add citation').disabled,true);
  link.value='https://example.org/changed';form.dispatchEvent({type:'submit'});await flush();
  const sent=app.requests.filter(r=>r.body);assert.equal(sent.length,2);assert.deepEqual(sent[0].body,sent[1].body);
  assert.equal(sent[0].body.content.references[0].id,'keep-provenance');assert.equal(sent[0].body.content.references[0].url,'https://example.org/paper#section-3');
 });
 await test('new source rows and agent guidance require deliberate claim-specific citations',async()=>{
  let saved;const app=await boot({respond:(url,body)=>{if(body){saved=body;return{note:note()};}}});
  app.q('new').click();fill(app);byText(app.q('dialog-body'),'Add citation').click();
  for(const [key,value] of Object.entries({title:'A source',url:'https://example.org/source',scope:'Section 4 supports this particular claim.'})){
   const field=app.root.querySelector('[name="citation-0-'+key+'"]');field.value=value;field.dispatchEvent({type:'input'});
  }
  app.root.querySelector('.nb-form').dispatchEvent({type:'submit'});await flush();assert.equal(saved.content.references[0].scope,'Section 4 supports this particular claim.');
  app.q('files').click();assert.match(app.q('dialog-body').textContent,/separate, deliberate pass/);assert.match(app.q('dialog-body').textContent,/exact revision and content hash/);assert.match(app.q('dialog-body').textContent,/Do not invent citations/);
 });
 await test('note connections are lazy, directional, exact and navigable without trusting authored titles',async()=>{
  const hash='a'.repeat(64), saved=note({content_sha256:hash}), root={note_id:'note-one',revision:1,content_sha256:hash,title:'Private claim'};
  const app=await bootWithReaderTools({respond:url=>{
   if(url.startsWith('/api/notebook/notes/note-one'))return{note:saved};
   if(url.startsWith('/api/notebook/graph?')){const direction=new URL(url,'http://test').searchParams.get('direction');const other={note_id:direction==='incoming'?'response':'prior',revision:2,content_sha256:'b'.repeat(64),title:direction==='incoming'?'Counterexample':'Original lemma'};
    return{format:'crucible-note-graph-v1',root,direction,links:[{source:direction==='incoming'?other:root,target:direction==='incoming'?root:other,relation:direction==='incoming'?'challenges':'builds_on',scope:'<script>inert authored explanation</script>'}],next_after:null};}
  }});
  await app.show('note-one',1);assert.equal(app.requests.some(row=>row.url.startsWith('/api/notebook/graph')),false);
  byText(app.q('full'),'Explore connections').click();await flush();
  const graph=app.root.querySelector('.nb-note-graph');assert.match(graph.textContent,/Challenges this revision/);assert.match(graph.textContent,/Builds on/);
  assert.match(graph.textContent,/Counterexample/);assert.match(graph.textContent,/Original lemma/);assert.equal(graph.querySelectorAll('script').length,0);
  const links=graph.querySelectorAll('a');assert.equal(links.length,2);assert.ok(links.every(link=>link.href.includes('revision=2&sha256='+'b'.repeat(64)+'&connections=1')));
  assert.equal(app.requests.filter(row=>row.url.startsWith('/api/notebook/graph')).length,2);assert.equal(app.requests.some(row=>row.body),false);
 });
 await test('connection failures retry, paginate and do not claim an unavailable graph is empty',async()=>{
  const root={note_id:'note-one',revision:1,content_sha256:'a'.repeat(64),title:'Private claim'};let fail=true;
  const app=await bootWithReaderTools({respond:url=>{
   if(url.startsWith('/api/notebook/notes/note-one'))return{note:note({content_sha256:root.content_sha256})};
   if(url.startsWith('/api/notebook/graph?')){const q=new URL(url,'http://test').searchParams,direction=q.get('direction');if(direction==='incoming'&&fail)throw Error('Connections temporarily unavailable');
    const target={note_id:q.has('after')?'second':'first',revision:1,content_sha256:'b'.repeat(64),title:q.has('after')?'Second source':'First source'};
    return{format:'crucible-note-graph-v1',root,direction,links:direction==='incoming'?[]:[{source:root,target,relation:'cites'}],next_after:direction==='outgoing'&&!q.has('after')?'next':null};}
  }});
  await app.show('note-one',1);byText(app.q('full'),'Explore connections').click();await flush();
  const graph=app.root.querySelector('.nb-note-graph');assert.match(graph.textContent,/temporarily unavailable/);assert.doesNotMatch(graph.textContent,/No readable connections/);
  fail=false;byText(graph,'Retry connections').click();byText(graph,'More connections').click();await flush();
  assert.match(graph.textContent,/No readable connections/);assert.match(graph.textContent,/First source.*Second source/);assert.equal(byText(graph,'More connections'),undefined);
 });
 await test('late connections cannot restore private graph content after an account or route change',async()=>{
  for(const change of ['account','route']){const late=deferred(),hash='a'.repeat(64),root={note_id:'note-one',revision:1,content_sha256:hash,title:'PRIVATE graph'};
   const app=await bootWithReaderTools({respond:url=>url.startsWith('/api/notebook/graph?')?late.promise:url.startsWith('/api/notebook/notes/note-one')?{note:note({content_sha256:hash})}:undefined});
   await app.show('note-one',1);byText(app.q('full'),'Explore connections').click();await flush();
   if(change==='account')app.setAccount({id:2,handle:'bob'});else await app.controller.show(new URLSearchParams());
   late.resolve({format:'crucible-note-graph-v1',root,direction:'incoming',links:[{source:{...root,note_id:'private-response',title:'PRIVATE late response'},target:root,relation:'challenges'}],next_after:null});await flush();
   assert.doesNotMatch(app.root.textContent,/PRIVATE late response/);
  }
 });
 await test('legacy research-tool connection links reject a mismatched graph root',async()=>{
  const hash='a'.repeat(64),saved=note({content_sha256:hash});
  const app=await bootWithReaderTools({respond:url=>url.startsWith('/api/notebook/notes/note-one')?{note:saved}:url.startsWith('/api/notebook/graph?')?{format:'crucible-note-graph-v1',root:{note_id:'note-one',revision:2,content_sha256:hash},direction:new URL(url,'http://test').searchParams.get('direction'),links:[],next_after:null}:undefined});
  await app.controller.show(new URLSearchParams({note:'note-one',revision:'1',sha256:hash,connections:'1'}));await flush();
  assert.match(app.root.textContent,/connections could not be verified/);assert.doesNotMatch(app.root.querySelector('.nb-note-graph').textContent,/No readable connections/);
 });
 await test('typed note relationships canonicalize local links and require exact revision hashes',async()=>{
  let saved;const app=await boot({respond:(url,body)=>{if(body){saved=body;return{note:note()};}}});
  app.q('new').click();fill(app);byText(app.q('dialog-body'),'Add citation').click();
  for(const [key,value]of Object.entries({title:'Prior note',url:'/#notebook?note=prior&revision=1',scope:'A counterexample to its main claim.',relation:'challenges'})){
   const field=app.root.querySelector('[name="citation-0-'+key+'"]');field.value=value;field.dispatchEvent({type:key==='relation'?'change':'input'});
  }
  app.root.querySelector('.nb-form').dispatchEvent({type:'submit'});await flush();assert.equal(saved,undefined);assert.match(app.q('dialog-body').textContent,/exact revision and content hash/);
  const source=app.root.querySelector('[name="citation-0-url"]');source.value=new URL(app.location.href).origin+'/#notebook?note=prior&revision=1&sha256='+'b'.repeat(64);source.dispatchEvent({type:'input'});
  app.root.querySelector('.nb-form').dispatchEvent({type:'submit'});await flush();assert.equal(saved.content.references[0].relation,'challenges');assert.equal(saved.content.references[0].url,'/#notebook?note=prior&revision=1&sha256='+'b'.repeat(64));
 });
 await test('editing preserves unrecognized relationship metadata until deliberately changed',async()=>{
  const refs=[{title:'Paper',url:'https://example.org/paper',scope:'A prior result.',relation:{legacy:'retain exactly'},other:'also retained'}], source=note();let saved;
  const app=await boot({respond:(url,body)=>body?(saved=body,{note:note()}):url.startsWith('/api/notebook/notes/note-one')?{note:source}:undefined});
  source.revisions[0].content.references=vm.runInContext('('+JSON.stringify(refs)+')',app.sandbox);
  await app.show('note-one');byText(app.q('full'),'Edit').click();const title=app.root.querySelector('[name="citation-0-title"]');title.value='Corrected title';title.dispatchEvent({type:'input'});
  app.root.querySelector('.nb-form').dispatchEvent({type:'submit'});await flush();assert.ok(saved,app.q('dialog-body').textContent);assert.equal(JSON.stringify(saved.content.references[0].relation),JSON.stringify(refs[0].relation));assert.equal(saved.content.references[0].other,'also retained');
 });
 await test('default reader keeps research content and owner actions without auxiliary tool panels',async()=>{
  const app=await boot();await app.show('note-one');const full=app.q('full');
  for(const selector of ['.nb-continuation','.nb-requests','.nb-related','.nb-record','.nb-citations'])assert.equal(full.querySelector(selector),null);
  for(const label of ['Continue this research','Write a related note','Propose a change','Cite this note','Download agent research task'])assert.equal(byText(full,label),undefined);
  assert.ok(byText(full,'Edit'));assert.ok(byText(full,'Publish'));assert.equal(full.querySelector('.nb-scope-details'),null);assert.equal(full.querySelector('.nb-reader-intro'),null);
  assert.equal(app.requests.some(row=>row.body),false);
 });
 await test('a pinned curated reader explicitly offers its newer published revision without replacing the citation',async()=>{
  const source=curatedFixture('revision-trail','Published explanation',2),app=await boot({researchWorkspace:{...emptyResearch,notes:[source]}});
  await app.show('curated:revision-trail',1);const title=app.q('full').querySelector('.nb-full-title');assert.equal(title.textContent,'Published explanation 1');
  const newer=byText(app.q('full'),'Newer published revision 2');assert.ok(newer);assert.equal(app.requests.some(row=>row.body),false);
  app.q('full').querySelector('.nb-number-label').click();assert.equal(app.q('dialog').open,false);
  newer.click();await app.whenNavigated();assert.equal(app.q('full').querySelector('.nb-full-title').textContent,'Published explanation 2');assert.match(app.location.hash,/revision=2&sha256=[a-f0-9]{64}$/);
 });
 await test('private newer revisions and exact reviewer readers get no published-revision shortcut',async()=>{
  const older={...revision(1,'Published old','approved'),content_sha256:'a'.repeat(64)},newer={...revision(2,'Unpublished future','private'),content_sha256:'b'.repeat(64)};
  const record=note({revision:2,revisions:[older,newer]});
  const app=await boot({respond:url=>url.startsWith('/api/notebook/notes/note-one')?{note:record}:undefined});await app.show('note-one',1);
  assert.equal(app.q('full').querySelector('.nb-newer-revision'),null);
  const queued=note({can_edit:false,can_review:true,owner:{id:2,handle:'bob'},revision:2,revisions:[older,{...newer,publication_status:'approved'}]});
  const reviewer=await boot({reviewOnly:true,initialParams:new URLSearchParams('section=publication&note=note-one&revision=1'),respond:url=>url.startsWith('/api/notebook/notes/note-one')?{note:queued}:undefined});
  assert.equal(reviewer.q('full').querySelector('.nb-newer-revision'),null);
 });
 await test('optional reader tools respect permissions and cannot act after an account switch',async()=>{
  const privateOther=note({can_edit:false,owner:{id:2,handle:'bob'}});
  const app=await bootWithReaderTools({respond:url=>url.startsWith('/api/notebook/notes/note-one')?{note:privateOther}:undefined});await app.show('note-one');
  assert.equal(byText(app.q('full'),'Propose a change'),undefined);
  const download=byText(app.q('full'),'Download agent research task');let downloads=0;
  app.sandbox.URL=class extends URL{static createObjectURL(){downloads++;return'blob:fixture';}};
  app.setAccount({id:3,handle:'charlie'});download.click();assert.equal(downloads,0);assert.equal(app.q('dialog').open,false);assert.equal(app.requests.some(row=>row.body),false);
  const reviewer=await bootWithReaderTools({reviewOnly:true,initialParams:new URLSearchParams('section=publication&note=note-one'),respond:url=>url.startsWith('/api/notebook/notes/note-one')?{note:note({can_edit:false,can_review:true,owner:{id:2,handle:'bob'}})}:undefined});
  assert.equal(byText(reviewer.q('full'),'Continue this research'),undefined);assert.ok(byText(reviewer.q('full'),'Download agent research task'));assert.equal(byText(reviewer.q('full'),'Write a related note'),undefined);
 });
 await test('source checks freeze the selected revision and retry a lost response with the same payload',async()=>{
  let attempts=0;const writes=[];
  const record={id:'request-one',title:'A source check',purpose:'source_check',question:'Check section 2',sources:[],packet_sha256:'a'.repeat(64),assessment:null,scope:'No activation',can_review:false};
  const app=await bootWithReaderTools({respond:(url,body)=>{if(url==='/api/notebook/research-requests'&&body){writes.push(JSON.parse(JSON.stringify(body)));if(++attempts===1)throw Object.assign(Error('Response lost'),{status:0});return{request:record};}if(url==='/api/notebook/research-requests/request-one')return{request:record};}});
  await app.show('note-one',1);assert.equal(byText(app.q('full'),'Request research review'),undefined);byText(app.q('full'),'Request source check').click();await flush();
  const purpose=app.root.querySelector('[name="research-purpose"]');assert.equal(purpose.value,'source_check');assert.equal(purpose.options.some(option=>option.value==='technical_review'),false);app.root.querySelector('[name="research-question"]').value='Check section 2';
  app.root.querySelector('.nb-form').dispatchEvent({type:'submit'});await flush();
  assert.equal(app.root.querySelector('[name="research-question"]').disabled,true);
  app.root.querySelector('[name="research-question"]').value='Changed pending input';
  app.root.querySelector('.nb-form').dispatchEvent({type:'submit'});await flush();
  assert.deepEqual(writes[0],writes[1]);assert.equal(writes[0].purpose,'source_check');assert.equal(writes[0].sources[0].note_id,'note-one');assert.equal(writes[0].sources[0].content_sha256,'hash-1');
  assert.equal(app.location.hash,'#notebook?research_request=request-one');assert.match(app.q('full').textContent,/Check section 2/);
 });
 await test('all remaining request purposes load guidance without the retired technical review definition',async()=>{
  const activeTypes={...requestTypes,actions:requestTypes.actions.filter(action=>action.id!=='technical_review')};
  const app=await bootWithReaderTools({respond:url=>url==='/notebook/request-types.json'?activeTypes:undefined});
  await app.show('note-one');byText(app.q('full'),'Request source check').click();await flush();
  const purpose=app.root.querySelector('[name="research-purpose"]');
  assert.deepEqual(purpose.options.map(option=>option.value).sort(),['general_proposal','highlight_nomination','map_nomination','procedure','scoring_nomination','source_check','visualization_nomination']);
  for(const option of purpose.options){purpose.value=option.value;purpose.dispatchEvent({type:'change'});await flush();assert.equal(byText(app.q('dialog-body'),'Send for review').disabled,false);assert.ok(app.q('dialog-body').textContent.includes(activeTypes.actions.find(action=>action.id===option.value).description));}
 });
 await test('retired technical requests remain readable without pending labels or assessment actions',async()=>{
  const source={note_id:'note-one',revision:1,content_sha256:'hash-1',content:content('Frozen historical claim')};
  // A stale server may still say can_review: purpose alone must retire this action.
  const record={id:'retired',title:'Historic technical review',purpose:'technical_review',question:'Old mathematical question',sources:[source],assessment:null,scope:'Historical request',can_review:true};
  const stored={...revision(),requests:[{id:record.id,kind:'technical_review',status:'submitted'}]};
  const app=await boot({respond:url=>url==='/api/notebook/research-requests/retired'?{request:record}:url.startsWith('/api/notebook/research-requests?')?{requests:[record],can_review:false,next_after:null}:url.startsWith('/api/notebook/notes/note-one')?{note:note({revisions:[stored]})}:undefined});
  await app.show('note-one');assert.equal(app.q('full').querySelector('.nb-requests'),null);assert.doesNotMatch(app.q('full').textContent,/Awaiting assessment|Review requested/);
  await app.controller.show(new URLSearchParams('research=1'));assert.match(app.q('full').textContent,/Technical review \(retired\)/);assert.match(app.q('full').textContent,/Retired request type/);assert.doesNotMatch(app.q('full').textContent,/Awaiting assessment/);
  const link=app.q('full').querySelector('.nb-request-title');assert.equal(link.href,'#notebook?research_request=retired');await app.controller.show(new URLSearchParams(link.href.split('?')[1]));assert.match(app.q('full').textContent,/Old mathematical question.*Retired request type.*Frozen historical claim/);assert.equal(byText(app.q('full'),'Record assessment'),undefined);assert.ok(byText(app.q('full'),'Download review packet'));
 });
 await test('library distinguishes sharing approval from source checks and retired technical history',async()=>{
  for(const [publication,kind,status,expected] of [
   ['private','technical_review','submitted','Private'],
   ['submitted','technical_review','submitted','In review'],
   ['private','source_check','submitted','Source check requested'],
   ['private','source_check','recommend','Private']
  ]){
   const stored={...revision(1,'A research note',publication),requests:[{id:'request-one',kind,status}]};
   const app=await boot({respond:url=>url.startsWith('/api/notebook/notes?')?{notes:[note({...stored,revisions:[stored]})],next_after:null}:undefined});
   const badges=(app.q('list').querySelector('.nb-note-status')?.textContent || '') + app.q('list').querySelector('.nb-card-actions').textContent;
   assert.ok(badges.includes(expected));assert.doesNotMatch(badges,/Review requested/);
   if(kind!=='source_check'||status!=='submitted')assert.doesNotMatch(badges,/Source check requested/);
   if(publication==='private')assert.doesNotMatch(badges,/Publish request pending/);
  }
 });
 await test('a retracted source check cannot show a current source-check request badge',async()=>{
  const r={...revision(),requests:[{id:'withdrawn-check',kind:'source_check',status:'submitted',retracted:true}]};
  const app=await boot({respond:url=>url.startsWith('/api/notebook/notes?')?{notes:[note({revisions:[r]})],next_after:null}:undefined});
  assert.equal(app.q('list').querySelectorAll('.nb-request-label').length,0);assert.doesNotMatch(app.q('list').textContent,/Source check requested/);
 });
 await test('a nomination cannot block the author or supply the outcome of their own proposal',async()=>{
  const primary=note({publication_status:'approved',content:{...content(),extensions:{note_type:'proposal'}}});
  const nominations=[{id:'other',kind:'general_proposal',is_third_party:true,can_read_review:false,status:'decline'}];
  primary.revisions[0].requests=nominations;
  const show=async()=>{
   const app=await boot({respond:url=>url.startsWith('/api/notebook/notes/note-one')?{note:primary}:undefined});
   await app.show('note-one');return app.q('full');
  };
  const first=await show();
  assert.ok(byText(first,'Submit proposal'));
  assert.doesNotMatch(first.textContent,/Proposal — Declined/);
  nominations.push({id:'own',kind:'general_proposal',status:'submitted'});
  const second=await show();
  assert.equal(byText(second,'Submit proposal'),undefined);
  assert.match(second.textContent,/Proposal — Awaiting review/);
  assert.doesNotMatch(second.textContent,/Proposal — Declined|Awaiting review · Declined/);
 });
 await test('a general review keeps the question and pins all supporting note links',async()=>{
  const record={id:'multi',title:'Consider another approach',purpose:'general_proposal',
   question:'What happens at the endpoint?',sources:['primary','supporting','second'].map((note_id,i)=>({
    note_id,revision:i+1,content_sha256:String(i+1).repeat(64),content:{title:note_id+' title'}}))};
  const app=await boot({respond:url=>url==='/api/notebook/research-requests/multi'?{request:record}:undefined});
  await app.controller.show(new URLSearchParams('research_request=multi'));
  const view=app.q('full');
  assert.match(view.textContent,/What happens at the endpoint/);
  const links=view.querySelector('.nb-supporting-notes').querySelectorAll('.nb-link');
  assert.equal(links.length,2);
  for(let i=0;i<2;i++){
   const ref=record.sources[i+1];
   assert.equal(links[i].href,'#notebook?note='+ref.note_id+'&revision='+ref.revision+'&sha256='+ref.content_sha256);
   assert.ok(links[i].textContent.includes(ref.content.title));
  }
 });
 await test('retired technical reviews preserve recorded assessments and their evidence',async()=>{
  const record={id:'retired',title:'Assessed historical request',purpose:'technical_review',retired:true,question:'Prior question',sources:[],scope:'Historical request',can_review:true,assessment:{outcome:'changes_requested',reviewer:{handle:'alice'},findings:'The cited theorem has an extra hypothesis.',limitations:'Only the cited theorem was checked.',checks:{sources:'checked',mathematics:'gaps'}}};
  const app=await boot({respond:url=>url==='/api/notebook/research-requests/retired'?{request:record}:undefined});
  await app.controller.show(new URLSearchParams('research_request=retired'));assert.match(app.q('full').textContent,/Technical review \(retired\).*Further work requested.*extra hypothesis.*Only the cited theorem/);assert.doesNotMatch(app.q('full').textContent,/Awaiting assessment|Retired request type/);assert.equal(byText(app.q('full'),'Record assessment'),undefined);
 });
 await test('research request pages show compact pending requests and hide the normal library',async()=>{
  const app=await boot({respond:url=>url.startsWith('/api/notebook/research-requests?')?{requests:[{id:'r',title:'Review a lead',purpose:'map_nomination',assessment:null}],can_review:true,next_after:null}:undefined});
  await app.controller.show(new URLSearchParams('research=1'));assert.equal(app.q('library').hidden,true);assert.equal(app.q('full').hidden,false);assert.match(app.q('full').textContent,/Review a lead.*Awaiting review/);
  assert.equal(byText(app.q('full'),'Review pending requests'),undefined);assert.equal(app.requests.at(-1).url,'/api/notebook/research-requests?review=false');
 });
 await test('author request list distinguishes accepted work from ongoing and completed implementation',async()=>{
  const records=['awaiting_implementation','in_progress','completed'].map((status,i)=>({id:'r'+i,purpose:'procedure',title:'Change '+i,assessment:{outcome:'recommend'},implementation:{status}}));
  const app=await boot({respond:url=>url.startsWith('/api/notebook/research-requests?')?{requests:records,next_after:null}:undefined});
  await app.controller.show(new URLSearchParams('research=1'));
  assert.deepEqual(app.q('full').querySelectorAll('.proposal-list-state').map(n=>n.textContent),['Accepted','Implementation in progress','Implemented']);
  assert.equal(app.q('full').querySelector('.nb-request-title').href,'#notebook?research_request=r0');
 });
 await test('returned proposals put findings and next action above the frozen packet',async()=>{
  const record={id:'returned',title:'Correct the units',purpose:'procedure',question:'Use explicit units.',scope:'Recommendation only.',can_retract:true,sources:[{note_id:'note-one',revision:1,content_sha256:'a'.repeat(64),content:content()}],assessment:{outcome:'changes_requested',findings:'Identify which operation is counted.',limitations:'Cite the exact source.',reviewer:{handle:'reviewer'},checks:{sources:'gaps'}}};
  const app=await boot({respond:url=>url.endsWith('/returned')?{request:record}:undefined});
  await app.controller.show(new URLSearchParams('research_request=returned'));
  const panel=app.q('full').querySelector('.proposal-progress');assert.match(panel.textContent,/Proposal — Needs revision.*Identify which operation.*To address.*Cite the exact source/);
  assert.equal(app.q('full').querySelector('.nb-proposal-actions').querySelector('a').href,'#notebook?note=note-one');assert.equal(panel.querySelector('form'),null);
  assert.equal(app.requests.some(r=>r.body),false);
 });
 await test('a revised source offers deliberate resubmission with its new exact revision',async()=>{
  const old={...revision(1),content_sha256:'a'.repeat(64),requests:[{id:'returned',kind:'procedure',status:'changes_requested'}]},latest={...revision(2),publication_status:'approved',content_sha256:'b'.repeat(64)};
  const saved=note({revision:2,content_sha256:latest.content_sha256,revisions:[old,latest]});
  const previous={id:'returned',title:'Improve units',purpose:'procedure',question:'State the measured operation.',assessment:{outcome:'changes_requested'},sources:[{note_id:saved.id,revision:1,content_sha256:old.content_sha256}]};let sent;
  const app=await boot({respond:(url,body)=>url==='/api/notebook/research-requests/returned'?{request:previous}:url==='/api/notebook/research-requests'&&body?(sent=body,{request:{id:'followup'}}):url==='/api/notebook/research-requests/followup'?{request:{id:'followup',purpose:'procedure',title:'Improve units',question:'State the measured operation.',sources:[],assessment:null}}:url.startsWith('/api/notebook/notes/note-one')?{note:saved}:undefined});
  await app.show('note-one');assert.match(app.q('full').querySelector('.nb-proposal-link').textContent,/Earlier proposal.*Needs revision/);
  byText(app.q('full'),'Submit revised note').click();await flush();
  assert.equal(sent,undefined);assert.match(app.q('dialog-body').textContent,/earlier decision stays recorded/);
  assert.equal(app.root.querySelector('[name="research-question"]').value,previous.question);
  app.q('dialog-body').querySelector('form').dispatchEvent({type:'submit'});await flush();
  assert.equal(sent.sources[0].revision,2);assert.equal(sent.sources[0].content_sha256,latest.content_sha256);assert.equal(sent.purpose,'procedure');
  assert.equal(app.requests.some(r=>r.body&&(r.url.includes('assessments')||r.url.includes('publication'))),false);
 });
 await test('research assessment records separate checks and the exact packet commitment',async()=>{
  let payload;const record={id:'r',title:'A literature review',purpose:'source_check',question:'Check the claim',sources:[],packet_sha256:'a'.repeat(64),assessment:null,scope:'Recommendation only',can_review:true};
  const app=await boot({reviewOnly:true,initialParams:new URLSearchParams('section=research&research_request=r'),respond:(url,body)=>{if(url==='/api/notebook/research-requests/r/assessments'){payload=body;return{request:record};}if(url==='/api/notebook/research-requests/r')return{request:record};}});
  assert.equal(app.q('dialog').open,false);assert.match(app.q('full').textContent,/Record research assessment/);
  app.root.querySelector('[name="assessment-findings"]').value='Section 3 states the claimed theorem.';app.root.querySelector('[name="assessment-limitations"]').value='Proof not checked';app.root.querySelector('[name="assessment-sources"]').value='checked';
  app.root.querySelector('.nb-form').dispatchEvent({type:'submit'});await flush();assert.equal(payload.packet_sha256,record.packet_sha256);assert.deepEqual(JSON.parse(JSON.stringify(payload.checks)),{sources:'checked',mathematics:'not_checked',reproduction:'not_checked'});
 });
 await test('a late review-packet response cannot reveal its sources after an account change',async()=>{
  const late=deferred();const app=await boot({respond:url=>url==='/api/notebook/research-requests/r'?late.promise:undefined});
  const reading=app.controller.show(new URLSearchParams('research_request=r'));app.setAccount({id:2,handle:'bob'});
  late.resolve({request:{id:'r',title:'PRIVATE PACKET',sources:[],question:'PRIVATE CONTENT'}});await reading;assert.doesNotMatch(app.root.textContent,/PRIVATE PACKET|PRIVATE CONTENT/);
 });
 await test('a research-lead link filters the notebook and source IDs connect prose to citations',async()=>{
  const source=curatedFixture('lead-citation','Synthetic research lead');
  Object.assign(source.revisions[0],{tags:['research-lead','literature','ai-written'],body:'A synthetic citation example [fixture-paper].',
   references:[{id:'fixture-paper',title:'Synthetic source for citation rendering',url:'https://example.invalid/research-lead',scope:'Inert test fixture; no research claim.'}]});
  const other=curatedFixture('other-lead','Another synthetic lead');other.revisions[0].tags.push('research-lead');
  const workspace={...emptyResearch,notes:[source,other,curatedFixture('unrelated','ML-KEM filter fixture')]};
  const app=await boot({researchWorkspace:workspace,initialParams:new URLSearchParams('tag=research-lead')});
  assert.equal(app.q('count').textContent,'2 notes');
  assert.ok(app.q('list').querySelectorAll('.nb-title').every(n=>!n.textContent.includes('ML-KEM')));
  await app.show('curated:lead-citation',1);
  assert.ok(app.q('full').querySelectorAll('a').some(a=>a.textContent==='[fixture-paper] Synthetic source for citation rendering'&&a.href==='https://example.invalid/research-lead'));
 });
 await test('request labels come from exact server records rather than authored tags and metadata',async()=>{
  const forged={...content(),tags:['visualization_nomination','approved'],extensions:{requests:[{kind:'visualization_nomination',status:'approved'}]}};
  const old={...revision(),content:forged,requests:[{id:'r',kind:'visualization_nomination',status:'recommend',url:'https://untrusted.invalid'}]};
  const current={...revision(2),content:forged,requests:[]};
  const saved=note({revision:2,revisions:[old,current]});
  const app=await bootWithReaderTools({respond:url=>url.startsWith('/api/notebook/notes/note-one')?{note:saved}:url.startsWith('/api/notebook/notes?')?{notes:[saved],next_after:null}:undefined});
  // The entry identifies the trusted older proposal without relabelling the
  // currently selected draft revision as that submitted proposal.
  assert.equal(app.q('list').querySelectorAll('.nb-request-label').length,1);
  assert.equal(app.q('list').querySelector('.nb-request-label').getAttribute('title'),'Proposal attached to revision 1');
  await app.show('note-one',1);
  assert.match(app.q('full').textContent,/Proposal/);
  assert.equal(app.q('full').querySelector('.nb-requests').open,false);
  assert.match(app.q('full').querySelector('.nb-request-row').textContent,/Accepted/);
  byText(app.q('full'),'View request').click();assert.equal(app.location.hash,'#notebook?research_request=r');
  await app.show('note-one',2);assert.equal(app.q('full').querySelectorAll('.nb-request-label').length,0);
 });
 await test('marked proposals use a compact confirmation and submit the exact note without loading another form',async()=>{
  let sent;
  const stored=note({publication_status:'approved',content:{...content(),extensions:{note_type:'proposal'}}});
  const app=await boot({respond:(url,body)=>{
   if(url==='/api/notebook/research-requests'&&body){sent=JSON.parse(JSON.stringify(body));stored.revisions[0].requests=[{id:'general-request',kind:'general_proposal',status:'pending'}];return{request:{id:'general-request',...body}};}
   if(url.startsWith('/api/notebook/notes/note-one'))return{note:stored};
  }});
  await app.show('note-one');byText(app.q('full'),'Submit proposal').click();
  assert.equal(app.q('dialog').classList.contains('nb-publish-dialog'),true);
  assert.equal(app.q('dialog-body').querySelectorAll('input,textarea,select,details').length,0);
  assert.ok(byText(app.q('dialog-body'),'Cancel'));
  assert.equal(byText(app.q('dialog-body'),'Submit proposal').disabled,false);
  assert.equal(app.requests.some(request=>request.url==='/notebook/request-types.json'),false);
  app.q('dialog-body').querySelector('.nb-form').dispatchEvent({type:'submit'});await flush();
  assert.equal(sent.purpose,'general_proposal');assert.equal(sent.title,stored.revisions[0].content.title);
  assert.deepEqual(JSON.parse(JSON.stringify(sent.sources)),[{note_id:'note-one',revision:1,content_sha256:'hash-1'}]);
  assert.equal(app.q('dialog').open,false);assert.equal(byText(app.q('full'),'Submit proposal'),undefined);
  assert.ok(byText(app.q('full'),'Reviews'));
 });
 await test('an uncertain proposal retries the same exact request and cannot double-submit while pending',async()=>{
  const writes=[],wait=deferred();
  const app=await boot({respond:(url,body)=>{
   if(url==='/api/notebook/research-requests'&&body){writes.push(JSON.parse(JSON.stringify(body)));return writes.length===1?wait.promise:{request:{id:'confirmed',...body}};}
   if(url.startsWith('/api/notebook/notes/note-one'))return{note:note({publication_status:'approved',content:{...content(),extensions:{note_type:'proposal'}}})};
  }});
  await app.show('note-one');byText(app.q('full'),'Submit proposal').click();
  const form=app.q('dialog-body').querySelector('.nb-form');form.dispatchEvent({type:'submit'});form.dispatchEvent({type:'submit'});await flush();
  assert.equal(writes.length,1);assert.equal(byText(app.q('dialog-body'),'Cancel').disabled,true);
  wait.reject(Object.assign(Error('Lost reply'),{status:0}));await flush();
  assert.ok(byText(app.q('dialog-body'),'Retry submission'));form.dispatchEvent({type:'submit'});await flush();
  assert.equal(writes.length,2);assert.deepEqual(writes[0],writes[1]);assert.equal(app.q('dialog').open,false);
 });
 await test('a late proposal response cannot reopen the previous account or navigate away',async()=>{
  const late=deferred();let sent;
  const app=await boot({respond:(url,body)=>{
   if(url==='/api/notebook/research-requests'&&body){sent=body;return late.promise;}
   if(url.startsWith('/api/notebook/notes/note-one'))return{note:note({publication_status:'approved',content:{...content(),extensions:{note_type:'proposal'}}})};
  }});
  await app.show('note-one');byText(app.q('full'),'Submit proposal').click();
  app.q('dialog-body').querySelector('.nb-form').dispatchEvent({type:'submit'});await flush();
  app.setAccount(null);const route=app.location.hash;late.resolve({request:{id:'late',...sent}});await flush();
  assert.equal(app.q('dialog').open,false);assert.equal(app.q('dialog-body').textContent,'');assert.equal(app.location.hash,route);
 });
 await test('curated note request labels use authenticated exact-source metadata and do not mutate static notes',async()=>{
  const source=research.notes[0],raw=source.revisions.at(-1),id='curated:'+source.id;
  const app=await boot({researchWorkspace:research,respond:url=>{
   if(url.startsWith('/api/notebook/research-requests?source_note_id=')){
    const query=new URLSearchParams(url.split('?')[1]);return{requests:[{id:'curated-request',purpose:'visualization_nomination',primary_source:{note_id:query.get('source_note_id'),revision:Number(query.get('source_revision')),content_sha256:query.get('source_sha256')},assessment:{outcome:'recommend',effective:false,test_only_self_review:true}}],next_after:null};
   }
  }});
  await app.show(id,raw.revision);assert.match(app.q('full').textContent,/Proposal/);
  assert.equal(app.q('full').querySelector('.nb-request-row'),null);assert.match(app.q('full').querySelector('.nb-reader-status').textContent,/Proposal/);
  assert.equal(raw.requests,undefined);
  const call=app.requests.find(request=>request.url.startsWith('/api/notebook/research-requests?source_note_id='));assert.equal(new URLSearchParams(call.url.split('?')[1]).get('source_note_id'),id);
 });
 await test('agent handoffs identify the same-origin contract without uploading or fetching it on note load',async()=>{
  const app=await bootWithReaderTools();const copied=[];app.sandbox.navigator.clipboard={writeText:async value=>copied.push(value)};
  app.q('files').click();byText(app.q('dialog-body'),'Copy prompt').click();await flush();
  assert.match(copied[0],/^Before working, read the Crucible agent contract at http:\/\/127\.0\.0\.1:8000\/api\/agent\/pipeline/);
  assert.match(copied[0],/Client: http:\/\/127\.0\.0\.1:8000\/api\/agent\/client/);
  assert.match(copied[0],/login --notebook --no-browser/);
  assert.match(copied[0],/Do not request passwords or tokens/);
  assert.match(copied[0],/New notes and revisions start private.*Publication requires a request for an exact saved revision under the current publication policy/);
  assert.match(copied[0],/Automatic screening can publish a passing revision; scientific proposals still need separate review/);
  assert.doesNotMatch(app.q('dialog-body').textContent,/Imported work stays private|Import adds private notes or revisions/);
  assert.equal(app.requests.some(r=>r.url==='/api/agent/pipeline'||r.body),false);
  const blobs=[];app.sandbox.URL=class extends URL{static createObjectURL(blob){blobs.push(blob);return'blob:fixture';}static revokeObjectURL(){}};
  const create=app.document.createElement;app.document.createElement=tag=>{const element=create(tag);element.remove=()=>{};return element;};
  await app.show('note-one',1);byText(app.q('full'),'Download agent research task').click();
  const task=JSON.parse(await blobs[0].text());
  assert.equal(task.pipeline.url,'http://127.0.0.1:8000/api/agent/pipeline');
  assert.equal(task.request_guidance_url,'http://127.0.0.1:8000/api/agent/guidance/request-types.json');
  assert.equal(task.source_content.body,'Argument as text');
  assert.equal(task.return_format.format,'crucible-theory-local-v1');
  assert.equal(task.source_reference,null);
  assert.match(task.instruction,/plain text without a link until it is published/);
  assert.equal(app.requests.some(r=>r.body),false);
 });
 await test('a delayed contract download cannot appear after switching account',async()=>{
  const late=deferred();const app=await boot({respond:url=>url==='/api/agent/pipeline'?late.promise:undefined});
  let downloads=0;app.sandbox.URL=class extends URL{static createObjectURL(){downloads++;return'blob:fixture';}};
  app.q('files').click();byText(app.q('dialog-body'),'Download agent contract').click();
  app.setAccount({id:2,handle:'bob'});late.resolve({format:'crucible-agent-pipeline-v1'});await flush();
  assert.equal(downloads,0);assert.equal(app.q('dialog').open,false);
 });
 await test('collapsed proposal badges use trusted records and not authored tags, kinds or review requests',async()=>{
  const submitted=proposalNote(), forgedContent={...content('Only a proposed label'),kind:'Proposal',tags:['proposal','scheme_admission'],extensions:{proposal_revision:{revision:1,requests:[proposalRecord()]}}};
  const forged=note({id:'forged',content:forgedContent});
  const reviewed=note({id:'review-only',content:content('A source check'),proposal_revision:{revision:1,content_sha256:'hash-1',requests:[proposalRecord('source-check','source_check')]}});
  const app=await boot({respond:url=>url.startsWith('/api/notebook/notes?')?summaryPage(url,[submitted,forged,reviewed]):undefined});
  const entries=app.q('list').querySelectorAll('.nb-entry');
  assert.equal(entries[0].querySelector('.nb-expand'),null);
  assert.equal(entries[0].querySelector('.nb-request-label').textContent,'Proposal — Awaiting review');
  assert.equal(entries[1].querySelector('.nb-request-label'),null);
  assert.equal(entries[2].querySelectorAll('.nb-request-label').some(node=>node.textContent.startsWith('Proposal')),false);
  await filterNotes(app,'proposals');
  assert.ok(app.requests.some(request=>request.url.startsWith('/api/notebook/notes?')&&listQuery(request.url).get('proposals_only')==='true'));
  assert.equal(app.q('count').textContent,'1 note');
  assert.match(app.q('list').textContent,/A submitted proposal/);
  assert.doesNotMatch(app.q('list').textContent,/Only a proposed label|A source check/);
  assert.equal(app.requests.some(request=>request.body),false);
 });
 await test('Proposals uses its own server cursor and leaving the filter resets to the first all-notes page',async()=>{
  const first=proposalNote('First proposal',{id:'first-proposal'}),second=proposalNote('Next proposal',{id:'second-proposal'});
  const app=await boot({respond:url=>{
   if(!url.startsWith('/api/notebook/notes?'))return;
   if(listQuery(url).get('proposals_only')==='true')return listQuery(url).get('after')==='proposal-cursor'?{notes:[second],next_after:null}:{notes:[first],next_after:'proposal-cursor'};
   return{notes:[note()],next_after:'ordinary-cursor'};
  }});
  assert.doesNotMatch(app.q('list').textContent,/First proposal/);await filterNotes(app,'proposals');
  assert.match(app.q('list').textContent,/First proposal/);assert.doesNotMatch(app.q('list').textContent,/Private claim/);
  app.q('more').click();await flush();
  const query=listQuery(app.requests.at(-1).url);assert.equal(query.get('proposals_only'),'true');assert.equal(query.get('after'),'proposal-cursor');
  assert.match(app.q('list').textContent,/Next proposal/);assert.doesNotMatch(app.q('list').textContent,/First proposal/);assert.equal(app.q('more').disabled,true);
  await filterNotes(app,'all');const all=listQuery(app.requests.at(-1).url);assert.equal(all.get('scope'),'all');assert.equal(all.has('proposals_only'),false);assert.equal(all.has('after'),false);
  assert.equal(app.q('page').textContent,'Page 1');assert.match(app.q('list').textContent,/Private claim/);
 });
 await test('proposal title opens the exact submitted revision directly and retains the proposal filter on return',async()=>{
  const old={...revision(1,'Submitted mathematical claim'),content_sha256:'b'.repeat(64),requests:[proposalRecord()]};
  const latest={...revision(2,'New private draft'),content_sha256:'c'.repeat(64),requests:[]};
  const saved=note({...latest,revisions:[old,latest],proposal_revision:{revision:1,content_sha256:old.content_sha256,requests:old.requests}});
  const app=await boot({respond:url=>url.startsWith('/api/notebook/notes?')?{notes:[saved],next_after:null}:url.startsWith('/api/notebook/notes/note-one')?{note:saved}:undefined});
  assert.match(app.q('list').textContent,/New private draft/);assert.equal(app.q('list').querySelector('.nb-request-label').textContent,'Proposal — Awaiting review');
  await filterNotes(app,'proposals');
  const directRoute=app.q('list').querySelector('.nb-title').getAttribute('href');
  assert.equal(app.q('list').querySelector('.nb-preview'),null);
  app.q('list').querySelector('.nb-title').click();await app.whenNavigated();
  assert.equal(app.location.hash,directRoute);
  byText(app.q('full'),'← Notes').click();await app.whenNavigated();
  assert.equal(app.root.querySelector('[name="visibility"]').value,'proposals');
  assert.equal(app.q('list').querySelector('.nb-title').getAttribute('href'),directRoute);
  app.q('list').querySelector('.nb-title').click();await app.whenNavigated();
  const query=new URLSearchParams(app.location.hash.split('?')[1]);
  assert.equal(query.get('note'),'note-one');assert.equal(query.get('revision'),'1');assert.equal(query.get('sha256'),old.content_sha256);
  assert.match(app.q('full').textContent,/Submitted mathematical claim/);assert.doesNotMatch(app.q('full').textContent,/New private draft/);
  assert.ok(app.requests.some(request=>request.url==='/api/notebook/notes/note-one?revision=1'));
 });
 await test('server-indexed curated proposals open historical revisions without preloading the curated catalogue',async()=>{
  const digestStarted=deferred(),releaseDigest=deferred();
  const source=curatedFixture('curated-first','Curated older proposal',2),summary=curatedSummary(source);
  summary.proposal_revision={revision:1,content_sha256:curatedHash(source.revisions[0]),requests:[proposalRecord('curated-proposal')]};
  const app=await boot({digest:async(...args)=>{digestStarted.resolve();await releaseDigest.promise;return require('node:crypto').webcrypto.subtle.digest(...args);},researchWorkspace:{...emptyResearch,notes:[source]},respond:url=>{
   if(url.startsWith('/api/notebook/notes?'))return summaryPage(url,[summary]);
   if(url.startsWith('/api/notebook/research-requests?source_note_id='))return{requests:[curatedRequest(source,1)],next_after:null};
  }});
  assert.equal(app.q('list').querySelector('.nb-request-label').textContent,'Proposal — Awaiting review');assert.equal(app.requests.some(r=>r.url==='/map/notes.json'||r.url.includes('curated_proposals=')),false);
  await filterNotes(app,'proposals');app.q('list').querySelector('.nb-title').click();
  // WebCrypto completes on a worker, not after a fixed number of event-loop turns.
  // Hold it explicitly to verify the reader waits for the exact-revision digest.
  await digestStarted.promise;
  assert.equal(app.q('full').querySelector('.nb-note-status'),null);
  assert.match(app.q('full').textContent,/Loading note/);
  releaseDigest.resolve();await app.whenNavigated();
  const query=new URLSearchParams(app.location.hash.split('?')[1]);assert.equal(query.get('note'),'curated:curated-first');assert.equal(query.get('revision'),'1');assert.equal(query.get('sha256'),curatedHash(source.revisions[0]));
  assert.match(app.q('full').querySelector('.nb-note-status').textContent,/Proposal/);assert.match(app.q('full').textContent,/Curated older proposal 1/);
  assert.equal(app.requests.filter(r=>r.url==='/map/notes.json').length,1);assert.equal(source.revisions[0].requests,undefined);
 });
 await test('a late unified page cannot reveal another accounts curated proposal status',async()=>{
  const source=curatedFixture('shared-source','Shared research source'),late=deferred();let delaying=false;
  const summary=curatedSummary(source),privateSummary={...summary,proposal_revision:{revision:1,content_sha256:summary.content_sha256,requests:[proposalRecord('BOB-PRIVATE')]}};
  const app=await boot({researchWorkspace:{...emptyResearch,notes:[source]},respond:url=>url.startsWith('/api/notebook/notes?')&&delaying?late.promise:undefined});
  app.setAccount({id:2,handle:'bob'});delaying=true;const pending=app.show();await flush();app.setAccount({id:3,handle:'carol'});
  late.resolve({notes:[privateSummary],next_after:null});await pending;assert.equal(app.q('list').textContent,'');
  delaying=false;await app.show();assert.match(app.q('list').textContent,/Shared research source/);assert.equal(app.q('list').querySelectorAll('.nb-request-label').length,0);
  await filterNotes(app,'proposals');assert.equal(app.q('list').querySelectorAll('.nb-entry').length,0);
 });
 await test('switching back from Proposals ignores its late list response',async()=>{
  const late=deferred();const app=await boot({respond:url=>url.startsWith('/api/notebook/notes?')?url.includes('proposals_only=true')?late.promise:{notes:[note()],next_after:null}:undefined});
  const select=app.root.querySelector('[name="visibility"]');select.value='proposals';select.dispatchEvent({type:'change'});await flush();
  await filterNotes(app,'all');late.resolve({notes:[proposalNote('Late proposal')],next_after:null});await flush();
  assert.equal(select.value,'all');assert.match(app.q('list').textContent,/Private claim/);assert.doesNotMatch(app.q('list').textContent,/Late proposal/);
 });
 await test('global search finds an unloaded note and debounces rapid input into one bounded request',async()=>{
  const records=Array.from({length:75},(_,i)=>note({id:'global-'+i,content:content(i===62?'Rare theorem outside the first page':'Ordinary summary '+i)}));
  records[0].revisions[0].content.body='Secret full-body text must not be searched by this summary endpoint';
  const app=await boot({respond:url=>url.startsWith('/api/notebook/notes?')?summaryPage(url,records):undefined});
  assert.doesNotMatch(app.q('list').textContent,/Rare theorem/);const before=app.requests.length;
  for(const term of ['Ra','Rare','Rare theorem']){app.q('search').value=term;app.q('search').dispatchEvent({type:'input'});}
  assert.equal(app.requests.length,before);await app.advanceTimers(250);assert.equal(app.requests.length,before+1);
  const query=listQuery(app.requests.at(-1).url);assert.equal(query.get('q'),'Rare theorem');assert.equal(query.get('limit'),'25');assert.equal(query.has('after'),false);
  assert.equal(app.q('list').querySelectorAll('.nb-entry').length,1);assert.match(app.q('list').textContent,/Rare theorem/);assert.equal(app.q('page').textContent,'Page 1');
  assert.equal(app.q('search').placeholder,'Search titles, tags or #number…');
  await searchNotes(app,'Secret full-body');assert.equal(app.q('list').querySelectorAll('.nb-entry').length,0);
  assert.equal(app.requests.some(r=>r.url==='/map/notes.json'),false);
 });
 await test('proposal filters preserve tags and text search in the global server query',async()=>{
  const algebra=proposalNote('Algebra proposal',{id:'algebra-proposal'});
  const geometryRevision={...revision(1,'Geometry proposal'),content:{...content('Geometry proposal'),tags:['geometry']},content_sha256:'d'.repeat(64)};
  const geometry=note({id:'geometry-proposal',...geometryRevision,revisions:[geometryRevision],proposal_revision:{revision:1,content_sha256:geometryRevision.content_sha256,requests:[proposalRecord('geometry')]}});
  const app=await boot({initialParams:new URLSearchParams('tag=algebra'),respond:url=>url.startsWith('/api/notebook/notes?')?summaryPage(url,[algebra,geometry]):undefined});
  await filterNotes(app,'proposals');assert.equal(app.q('list').querySelectorAll('.nb-entry').length,1);assert.match(app.q('list').textContent,/Algebra proposal/);
  await searchNotes(app,'unmatched text');assert.equal(app.q('list').querySelectorAll('.nb-entry').length,0);
  await searchNotes(app,'Algebra');assert.equal(app.q('list').querySelectorAll('.nb-entry').length,1);
  const query=listQuery(app.requests.at(-1).url);assert.equal(query.get('proposals_only'),'true');assert.equal(query.get('tag'),'algebra');assert.equal(query.get('q'),'Algebra');
 });
 await test('late global search results cannot replace a newer search',async()=>{
  const late=deferred();const app=await boot({respond:url=>{
   if(!url.startsWith('/api/notebook/notes?'))return;
   const term=listQuery(url).get('q');return term==='old'?late.promise:{notes:[note({content:content(term==='new'?'New matching result':'Initial result')})],next_after:null};
  }});
  app.q('search').value='old';app.q('search').dispatchEvent({type:'input'});const pending=app.advanceTimers(250);await flush();
  await searchNotes(app,'new');late.resolve({notes:[note({content:content('Old late result')})],next_after:null});await pending;
  assert.match(app.q('list').textContent,/New matching result/);assert.doesNotMatch(app.q('list').textContent,/Old late result/);
 });
 await test('navigation and account changes cancel pending debounce reads and ignore in-flight search results',async()=>{
  const late=deferred();const app=await boot({respond:url=>url.startsWith('/api/notebook/notes?')&&listQuery(url).get('q')==='pending'?late.promise:undefined});
  const before=app.requests.length;app.q('search').value='cancelled';app.q('search').dispatchEvent({type:'input'});app.controller.hide();await app.advanceTimers(250);assert.equal(app.requests.length,before);
  await app.show();app.q('search').value='pending';app.q('search').dispatchEvent({type:'input'});const pending=app.advanceTimers(250);await flush();app.setAccount({id:2,handle:'bob'});
  late.resolve({notes:[note({content:content('PRIVATE SEARCH RESULT')})],next_after:null});await pending;assert.doesNotMatch(app.root.textContent,/PRIVATE SEARCH RESULT/);
  await app.show();app.q('search').value='cancelled again';app.q('search').dispatchEvent({type:'input'});const count=app.requests.length;app.setAccount(null);await app.advanceTimers(250);assert.equal(app.requests.length,count);
 });
 await test('account switches clear private search text and tag chips before another page can load',async()=>{
  const late=deferred();let delay=false;
  const app=await boot({initialParams:new URLSearchParams('tag=alice-private-topic'),respond:url=>url.startsWith('/api/notebook/notes?')?(delay?late.promise:{notes:[],next_after:null}):undefined});
  await searchNotes(app,'Alice private research question');
  assert.equal(app.q('search').value,'Alice private research question');assert.match(app.q('filter').textContent,/alice-private-topic/);
  delay=true;app.setAccount({id:2,handle:'bob'});
  // Clear synchronously, before either the new account's request or its response.
  assert.equal(app.q('search').value,'');assert.equal(app.q('filter').textContent,'');
  const loading=app.show();await flush();
  assert.equal(app.q('search').value,'');assert.equal(app.q('filter').textContent,'');
  delay=false;late.resolve({notes:[],next_after:null});await loading;
  await app.controller.show(new URLSearchParams('tag=bob-private-topic'));await searchNotes(app,'Bob private research question');
  assert.match(app.q('filter').textContent,/bob-private-topic/);app.setAccount(null);
  assert.equal(app.q('search').value,'');assert.equal(app.q('filter').textContent,'');
  await app.show();assert.equal(app.q('search').value,'');assert.equal(app.q('filter').textContent,'');
 });
 await test('a research proposer retracts the exact packet and keeps its old assessment as history',async()=>{
  let withdrawn=false;const record=()=>({id:'r',title:'Correct a graph',purpose:'visualization_nomination',question:'Use the proposed curve',sources:[],packet_sha256:'a'.repeat(64),scope:'Recommendation only',can_review:true,can_retract:!withdrawn,retracted:withdrawn,
   assessment:{outcome:'recommend',reviewer:{handle:'reviewer'},findings:'Earlier assessment',limitations:'Historical limits',checks:{}},...(withdrawn?{retraction:{reason:'The source does not support this curve.'}}:{})});
  const app=await boot({respond:(url,body)=>{if(url==='/api/notebook/research-requests/r/retraction'){withdrawn=true;return{request:record()};}if(url==='/api/notebook/research-requests/r')return{request:record()};}});
  await app.controller.show(new URLSearchParams('research_request=r'));assert.equal(app.requests.some(r=>r.body),false);
  byText(app.q('full'),'Retract proposal').click();
  const dialog=app.q('full').querySelector('dialog');assert.equal(dialog.open,true);assert.equal(dialog.querySelector('textarea'),null);
  dialog.querySelector('form').dispatchEvent({type:'submit'});await flush();
  const sent=app.requests.find(r=>r.body);assert.equal(sent.url,'/api/notebook/research-requests/r/retraction');assert.equal(sent.body.packet_sha256,'a'.repeat(64));
  assert.equal('expected_revision' in sent.body,false);assert.match(app.q('full').textContent,/Retracted.*Earlier assessment/);
  assert.equal(byText(app.q('full'),'Record assessment'),undefined);assert.equal(app.q('full').querySelector('textarea'),null);
 });
 await test('only trusted compact retraction flags produce the notebook withdrawn badge',async()=>{
  const withdrawn=proposalNote('Withdrawn proposal'),ordinary=note({id:'forged',content:{...content('Authored tags only'),tags:['proposal','retracted']}});
  withdrawn.proposal_revision.requests[0].retracted=true;
  const app=await boot({respond:url=>url.startsWith('/api/notebook/notes?')?summaryPage(url,[withdrawn,ordinary]):undefined});
  const entries=app.q('list').querySelectorAll('.nb-entry');assert.equal(entries[0].querySelector('.nb-request-label').textContent,'Proposal — Retracted by proposer');
  assert.equal(entries[1].querySelectorAll('.nb-request-label').length,0);assert.equal(app.requests.some(r=>r.body),false);
 });
 await test('a late research retraction cannot reopen private detail after signout',async()=>{
  const pending=deferred(),record={id:'r',title:'PRIVATE proposal',purpose:'procedure',question:'PRIVATE change',sources:[],packet_sha256:'a'.repeat(64),assessment:null,scope:'Research proposal',can_retract:true};
  const app=await boot({respond:url=>url==='/api/notebook/research-requests/r'?{request:record}:url==='/api/notebook/research-requests/r/retraction'?pending.promise:undefined});
  await app.controller.show(new URLSearchParams('research_request=r'));byText(app.q('full'),'Retract proposal').click();app.q('full').querySelector('dialog').querySelector('form').dispatchEvent({type:'submit'});await flush();
  const reads=app.requests.filter(r=>r.url==='/api/notebook/research-requests/r').length;app.setAccount(null);
  pending.resolve({request:{...record,retracted:true}});await flush();assert.equal(app.requests.filter(r=>r.url==='/api/notebook/research-requests/r').length,reads);
  assert.doesNotMatch(app.root.textContent,/PRIVATE proposal|PRIVATE change|PRIVATE reason/);
 });
 await test('cold Timeline preserves one truthful card frame through count, curve, empty and error states',async()=>{
  for(const outcome of ['curve','empty','error']){
   const late=deferred();const app=await boot({respond:url=>url==='/api/notebook/timeline'?late.promise:undefined});
   const pending=app.controller.show(new URLSearchParams('view=timeline'));
   const card=app.q('timeline').querySelector('.nb-timeline-card'),plot=card.querySelector('.nb-timeline-plot'),heading=card.querySelector('.nb-timeline-heading'),footer=card.querySelector('.nb-timeline-footnote');
   assert.ok(plot.querySelector('.nb-timeline-frame'));assert.equal(card.querySelector('.nb-timeline-total').textContent,'');
   assert.equal(plot.querySelector('svg'),null);assert.equal(plot.querySelector('.nb-timeline-line'),null);assert.equal(plot.querySelectorAll('text').length,0);
   assert.equal(card.getAttribute('aria-busy'),'true');assert.match(plot.querySelector('[role="status"]').textContent,/Loading/);
   app.q('visualization-back').focus();
   if(outcome==='error')late.reject(Object.assign(Error('Unavailable'),{status:503}));
   else late.resolve(outcome==='empty'?timeline({total:0,points:[]}):timeline());
   await pending;
   assert.equal(app.q('timeline').querySelector('.nb-timeline-card')===card,true);
   assert.equal(card.querySelector('.nb-timeline-plot')===plot,true);assert.equal(card.querySelector('.nb-timeline-heading')===heading,true);assert.equal(card.querySelector('.nb-timeline-footnote')===footer,true);
   assert.equal(app.document.activeElement,app.q('visualization-back'));assert.equal(card.getAttribute('aria-busy'),null);
   assert.equal(Boolean(plot.querySelector('.nb-timeline-line')),outcome==='curve');
   assert.equal(card.querySelector('.nb-timeline-total').textContent,outcome==='curve'?'3 notes':outcome==='empty'?'0 notes':'');
  }
 });
 await test('an expired same-route Timeline cache cannot leave the placeholder after unchanged data returns',async()=>{
  const late=deferred();let delay=false;
  const app=await boot({initialParams:new URLSearchParams('view=timeline'),respond:url=>url==='/api/notebook/timeline'?(delay?late.promise:timeline()):undefined});
  const card=app.q('timeline').querySelector('.nb-timeline-card');
  vm.runInContext('Date.now = () => '+(Date.now()+300001),app.sandbox);delay=true;
  const pending=app.controller.show(new URLSearchParams('view=timeline'));
  assert.ok(app.q('timeline').querySelector('.nb-timeline-frame'));assert.equal(app.q('timeline').querySelector('.nb-timeline-line'),null);
  late.resolve(timeline());await pending;
  assert.equal(app.q('timeline').querySelector('.nb-timeline-card')===card,true);assert.ok(card.querySelector('.nb-timeline-line'));assert.equal(card.getAttribute('aria-busy'),null);
 });
 await test('notebook navigation clears old reserved space before opening its destination',async()=>{
  let session='one';const app=await boot({session:()=>session,respond:url=>url==='/api/notebook/timeline'?timeline():undefined});
  app.root.hidden=false;app.window.scrollY=180;app.window.innerHeight=900;
  app.root.getBoundingClientRect=()=>({top:-40,height:9000});
  app.q('timeline-view').click();await flush();
  assert.equal(app.root.style.minHeight,'');
  assert.equal(app.root.classList.contains('nb-view-scroll-held'),false);
  assert.doesNotMatch(app.root.textContent,/Cumulative notes currently visible|Each note counts once|Your notes and the research behind the map/);
  session='two';app.setAccount(user);assert.equal(app.root.style.minHeight,'');assert.equal(app.root.classList.contains('nb-view-scroll-held'),false);
  await app.show();app.q('timeline-view').click();await flush();assert.equal(app.root.style.minHeight,'');
  app.controller.hide();assert.equal(app.root.style.minHeight,'');
  await app.show();app.window.scrollY=0;app.q('timeline-view').click();await flush();assert.equal(app.root.style.minHeight,'');
 });
 await test('Timeline intent is lazy and a hover-focus-click shares one pending aggregate read',async()=>{
  const late=deferred();const app=await boot({respond:url=>url==='/api/notebook/timeline'?late.promise:undefined});
  assert.equal(app.requests.filter(row=>row.url==='/api/notebook/timeline').length,0);
  app.q('timeline-view').dispatchEvent({type:'pointerenter'});app.q('timeline-view').dispatchEvent({type:'focus'});
  const pending=app.controller.show(new URLSearchParams('view=timeline'));
  assert.equal(app.requests.filter(row=>row.url==='/api/notebook/timeline').length,1);assert.equal(app.q('timeline').querySelector('svg'),null);
  late.resolve(timeline());await pending;assert.ok(app.q('timeline').querySelector('.nb-timeline-line'));
  await app.show();const refreshed=app.controller.show(new URLSearchParams('view=timeline'));await refreshed;
  assert.equal(app.requests.filter(row=>row.url==='/api/notebook/timeline').length,2,'A consumed intent does not replace later fresh validation');
 });
 await test('a completed recent Timeline intent paints immediately without a duplicate read',async()=>{
  const app=await boot({respond:url=>url==='/api/notebook/timeline'?timeline():undefined});
  app.q('timeline-view').dispatchEvent({type:'pointerenter'});await flush();
  assert.equal(app.q('timeline').querySelector('svg'),null,'Intent cannot paint a hidden chart');
  const pending=app.controller.show(new URLSearchParams('view=timeline'));assert.ok(app.q('timeline').querySelector('.nb-timeline-line'));await pending;
  assert.equal(app.requests.filter(row=>row.url==='/api/notebook/timeline').length,1);
 });
 await test('an older consumed or abandoned Timeline intent cannot replace a newer cached aggregate',async()=>{
  for(const mode of ['consumed','hidden']){
   const old=deferred(),refresh=deferred();let reads=0;
   const newer=timeline({total:9,points:[{date:'2026-10-18',created:9,total:9}]});
   const app=await boot({respond:url=>url==='/api/notebook/timeline'?(++reads===1?old.promise:reads===2?newer:refresh.promise):undefined});
   app.q('timeline-view').dispatchEvent({type:'pointerenter'});
   const first=mode==='consumed'?app.controller.show(new URLSearchParams('view=timeline')):Promise.resolve();
   if(mode==='hidden')app.controller.hide();
   await app.show();await app.controller.show(new URLSearchParams('view=timeline'));
   assert.equal(app.q('timeline').querySelector('.nb-timeline-total').textContent,'9 notes');
   old.resolve(timeline());await first;await flush();
   assert.equal(app.q('timeline').querySelector('.nb-timeline-total').textContent,'9 notes','Late intent cannot change the selected view');
   await app.show();const returning=app.controller.show(new URLSearchParams('view=timeline'));
   assert.equal(app.q('timeline').querySelector('.nb-timeline-total').textContent,'9 notes','Return must retain the newer cached aggregate');
   refresh.resolve(newer);await returning;assert.equal(reads,3);
  }
 });
 await test('Timeline intent expires after ten seconds and cannot be reused after session rotation or mutation',async()=>{
  for(const invalidate of ['age','session','mutation']){
   const old=deferred(),fresh=deferred();let count=0,session='one';
   const app=await boot({session:()=>session,respond:url=>url==='/api/notebook/timeline'?(++count===1?old.promise:fresh.promise):undefined});
   vm.runInContext('Date.now = () => 1000',app.sandbox);
   app.q('timeline-view').dispatchEvent({type:'pointerenter'});
   if(invalidate==='age')vm.runInContext('Date.now = () => 11000',app.sandbox);
   if(invalidate==='session'){session='two';app.setAccount(user);}
   if(invalidate==='mutation')app.controller.invalidateReads();
   const pending=app.controller.show(new URLSearchParams('view=timeline'));assert.equal(count,2);
   old.resolve(timeline({total:987,points:[{date:'2026-10-18',created:987,total:987}]}));await flush();assert.doesNotMatch(app.q('timeline').textContent,/987/);
   fresh.resolve(timeline());await pending;assert.equal(app.q('timeline').querySelector('.nb-timeline-total').textContent,'3 notes');
  }
 });
 await test('Timeline intent obeys save-data, hidden-page, inactive and review-only boundaries',async()=>{
  for(const blocked of ['save-data','hidden','inactive','review']){
   const app=await boot({reviewOnly:blocked==='review',respond:url=>url==='/api/notebook/timeline'?timeline():undefined});
   if(blocked==='save-data')app.sandbox.navigator.connection={saveData:true};
   if(blocked==='hidden')app.document.visibilityState='hidden';
   if(blocked==='inactive')app.controller.hide();
   const before=app.requests.length;
   if(blocked==='review')assert.equal(app.q('timeline-view'),null);
   else {app.q('timeline-view').dispatchEvent({type:'pointerenter'});app.q('timeline-view').dispatchEvent({type:'focus'});}
   await flush();assert.equal(app.requests.length,before);
  }
 });
 await test('forbidden consumed Timeline intent clears its frame and can be retried truthfully',async()=>{
  const late=deferred();let count=0;const app=await boot({respond:url=>url==='/api/notebook/timeline'?(++count===1?late.promise:timeline()):undefined});
  app.q('timeline-view').dispatchEvent({type:'pointerenter'});const pending=app.controller.show(new URLSearchParams('view=timeline'));
  late.reject(Object.assign(Error('Denied'),{status:403}));await pending;
  assert.equal(app.q('timeline').getAttribute('aria-busy'),null);assert.equal(app.q('timeline').querySelector('.nb-timeline-total').textContent,'');assert.equal(app.q('timeline').querySelector('svg'),null);
  byText(app.q('timeline'),'Try again').click();await flush();assert.equal(count,2);assert.equal(app.q('timeline').querySelector('.nb-timeline-total').textContent,'3 notes');
 });
 await test('Timeline is lazy, stays inside the notebook and requests only aggregate counts',async()=>{
  const app=await boot({respond:url=>url==='/api/notebook/timeline'?timeline():undefined});
  assert.equal(app.requests.some(row=>row.url==='/api/notebook/timeline'),false);assert.equal(app.q('timeline').hidden,true);
  const before=app.requests.length;app.q('timeline-view').click();await flush();
  assert.equal(app.location.hash,'#notebook?view=timeline');assert.equal(app.q('timeline').hidden,false);
  assert.equal(app.q('library').hidden,true);assert.equal(app.q('map').hidden,true);
  assert.equal(app.q('timeline-view').hidden,true);assert.equal(app.q('notes-title').textContent,'Timeline');assert.equal(app.q('visualization-back').hidden,false);
  assert.deepEqual(app.requests.slice(before).map(row=>row.url),['/api/notebook/timeline']);assert.ok(app.requests.every(row=>row.body===undefined));
  assert.ok(app.q('timeline').querySelector('svg'));assert.match(app.q('timeline').textContent,/3/);
  assert.equal(app.requests.some(row=>row.url==='/map/notes.json'),false);
 });
 await test('Timeline deep links fetch no list or bodies and re-entry refreshes the visible corpus',async()=>{
  let visits=0;const app=await boot({initialParams:new URLSearchParams('view=timeline'),respond:url=>url==='/api/notebook/timeline'?(visits++,timeline()):undefined});
  assert.deepEqual(app.requests.map(row=>row.url),['/api/notebook/timeline']);assert.equal(visits,1);
  app.q('visualization-back').click();await flush();assert.equal(app.q('timeline').hidden,true);assert.equal(app.q('timeline').querySelector('svg'),null);
  await filterNotes(app,'mine');await searchNotes(app,'my research');app.q('timeline-view').click();await flush();
  assert.equal(visits,2);assert.equal(app.requests.at(-1).url,'/api/notebook/timeline');
  app.q('visualization-back').click();await flush();assert.equal(app.q('search').value,'my research');
 });
 await test('a warm Timeline paints before its fresh read and unchanged aggregates preserve DOM and focus',async()=>{
  const late=deferred();let delay=false;
  const app=await boot({initialParams:new URLSearchParams('view=timeline'),respond:url=>url==='/api/notebook/timeline'?(delay?late.promise:timeline()):undefined});
  await app.show();delay=true;const pending=app.controller.show(new URLSearchParams('view=timeline'));
  const svg=app.q('timeline').querySelector('svg');assert.ok(svg);assert.equal(app.q('timeline').querySelector('.nb-reading'),null);assert.equal(app.q('timeline').getAttribute('aria-busy'),'true');
  app.q('visualization-back').focus();late.resolve(timeline({server_time:99999999}));await pending;
  assert.equal(app.q('timeline').querySelector('svg'),svg);assert.equal(app.document.activeElement,app.q('visualization-back'));assert.equal(app.q('timeline').getAttribute('aria-busy'),null);
  assert.equal(app.requests.filter(row=>row.url==='/api/notebook/timeline').length,2);assert.equal(app.requests.some(row=>row.url==='/map/notes.json'),false);
 });
 await test('fresh Timeline changes replace cached counts only after the authoritative response',async()=>{
  const late=deferred();let delay=false;
  const app=await boot({initialParams:new URLSearchParams('view=timeline'),respond:url=>url==='/api/notebook/timeline'?(delay?late.promise:timeline()):undefined});
  await app.show();delay=true;const pending=app.controller.show(new URLSearchParams('view=timeline'));
  assert.equal(app.q('timeline').querySelector('.nb-timeline-total').textContent,'3 notes');
  late.resolve(timeline({total:4,points:[{date:'2026-10-18',created:4,total:4}]}));await pending;
  assert.equal(app.q('timeline').querySelector('.nb-timeline-total').textContent,'4 notes');
 });
 await test('cached Timeline survives a temporary read failure with an explicit refresh error',async()=>{
  const late=deferred();let delay=false;
  const app=await boot({initialParams:new URLSearchParams('view=timeline'),respond:url=>url==='/api/notebook/timeline'?(delay?late.promise:timeline()):undefined});
  await app.show();delay=true;const pending=app.controller.show(new URLSearchParams('view=timeline'));const svg=app.q('timeline').querySelector('svg');
  late.reject(Object.assign(Error('Temporary failure'),{status:503}));await pending;
  assert.equal(app.q('timeline').querySelector('svg'),svg);assert.match(app.q('notice').textContent,/could not be refreshed/);assert.equal(app.q('timeline').getAttribute('aria-busy'),null);
 });
 await test('forbidden Timeline refreshes remove cached counts and cannot restore them on re-entry',async()=>{
  const first=deferred(),second=deferred();let calls=0;
  const app=await boot({initialParams:new URLSearchParams('view=timeline'),respond:url=>url==='/api/notebook/timeline'?(++calls===1?timeline():calls===2?first.promise:second.promise):undefined});
  await app.show();const denied=app.controller.show(new URLSearchParams('view=timeline'));assert.ok(app.q('timeline').querySelector('svg'));
  first.reject(Object.assign(Error('Permission revoked'),{status:403}));await denied;
  assert.equal(app.q('timeline').querySelector('svg'),null);assert.equal(app.q('timeline').getAttribute('aria-busy'),null);
  await app.show();const fresh=app.controller.show(new URLSearchParams('view=timeline'));assert.equal(app.q('timeline').querySelector('svg'),null);assert.ok(app.q('timeline').querySelector('.nb-reading'));
  second.resolve(timeline());await fresh;
 });
 await test('Timeline shares mutation and session invalidation and rejects stale in-flight aggregates',async()=>{
  const old=deferred(),fresh=deferred();let calls=0,session='one';
  const app=await boot({session:()=>session,initialParams:new URLSearchParams('view=timeline'),respond:url=>url==='/api/notebook/timeline'?(++calls===1?timeline():calls===2?old.promise:fresh.promise):undefined});
  await app.show();const pending=app.controller.show(new URLSearchParams('view=timeline'));assert.ok(app.q('timeline').querySelector('svg'));
  app.controller.invalidateReads();await app.show();const next=app.controller.show(new URLSearchParams('view=timeline'));assert.equal(app.q('timeline').querySelector('svg'),null);
  old.resolve(timeline({total:999,points:[{date:'2026-10-18',created:999,total:999}]}));await pending;assert.doesNotMatch(app.q('timeline').textContent,/999/);
  session='two';app.setAccount(user);fresh.resolve(timeline());await next;
  assert.equal(app.q('timeline').textContent,'');assert.equal(app.q('timeline').getAttribute('aria-busy'),null);
 });
 await test('an empty timeline has an explicit empty state without a fabricated curve',async()=>{
  const app=await boot({initialParams:new URLSearchParams('view=timeline'),respond:url=>url==='/api/notebook/timeline'?timeline({total:0,points:[]}):undefined});
  assert.match(app.q('timeline').textContent,/No notes|No dated notes|No visible notes/i);assert.equal(app.q('timeline').querySelector('svg'),null);
  assert.equal(app.requests.length,1);
 });
 await test('timeline failure has a retry and cannot be mistaken for an empty collection',async()=>{
  let attempts=0;const app=await boot({initialParams:new URLSearchParams('view=timeline'),respond:url=>{if(url==='/api/notebook/timeline'){if(++attempts===1)throw Error('Timeline temporarily unavailable');return timeline();}}});
  assert.match(app.q('timeline').textContent,/timeline could not be loaded/);assert.equal(app.q('timeline').querySelector('svg'),null);
  assert.doesNotMatch(app.q('timeline').textContent,/No notes|No visible notes/i);
  const retry=app.q('timeline').querySelectorAll('button').find(button=>/try again|retry/i.test(button.textContent));assert.ok(retry);retry.click();await flush();
  assert.equal(attempts,2);assert.ok(app.q('timeline').querySelector('svg'));assert.doesNotMatch(app.q('timeline').textContent,/temporarily unavailable/);
 });
 await test('late timeline results cannot replace a newer route or repopulate a hidden panel',async()=>{
  for(const fails of [false,true]){
   const late=deferred();const app=await boot({respond:url=>url==='/api/notebook/timeline'?late.promise:undefined});
   const loading=app.controller.show(new URLSearchParams('view=timeline'));await flush();await app.show();
   if(fails)late.reject(Error('PRIVATE old timeline error'));else late.resolve(timeline({total:987,points:[{date:'2026-10-18',created:987,total:987}]}));
   await loading;assert.equal(app.q('library').hidden,false);assert.equal(app.q('timeline').hidden,true);assert.equal(app.q('timeline').querySelector('svg'),null);
   assert.doesNotMatch(app.q('timeline').textContent,/987|PRIVATE old/);
  }
 });
 await test('account changes synchronously clear timeline counts and ignore late old-account responses',async()=>{
  const late=deferred();let delay=false;const app=await boot({initialParams:new URLSearchParams('view=timeline'),respond:url=>url==='/api/notebook/timeline'?(delay?late.promise:timeline()):undefined});
  assert.ok(app.q('timeline').querySelector('svg'));app.setAccount({id:2,handle:'bob'});assert.equal(app.q('timeline').textContent,'');
  delay=true;const loading=app.controller.show(new URLSearchParams('view=timeline'));await flush();app.setAccount(null);
  late.resolve(timeline({total:987,points:[{date:'2026-10-18',created:987,total:987}]}));await loading;
  assert.equal(app.q('timeline').textContent,'');assert.equal(app.q('timeline').querySelector('svg'),null);
 });
 await test('timeline is an accessible integer step plot with exact cumulative event labels',async()=>{
  const app=await boot({initialParams:new URLSearchParams('view=timeline'),respond:url=>url==='/api/notebook/timeline'?timeline():undefined});
  const svg=app.q('timeline').querySelector('svg'),line=svg.querySelector('.nb-timeline-line').getAttribute('d');
  assert.equal(svg.getAttribute('role'),'img');assert.match(svg.getAttribute('aria-label'),/3 dated notes.*revisions do not add notes/);
  assert.match(line,/^M /);assert.deepEqual(line.match(/[A-Za-z]/g),['M','H','V','H','V','H']);assert.doesNotMatch(line,/NaN|Infinity/);
  const ticks=svg.querySelectorAll('text').filter(text=>text.getAttribute('text-anchor')==='end'&&Number(text.getAttribute('y'))<300);
  assert.deepEqual(ticks.map(text=>text.textContent),['0','1','2','3']);
  assert.deepEqual(svg.querySelectorAll('.nb-timeline-point').map(point=>point.textContent),['2026-10-16: 2 notes (2 added)','2026-10-18: 3 notes (1 added)']);
 });
 await test('undated notes remain in the total without being assigned an invented plotting date',async()=>{
  const app=await boot({initialParams:new URLSearchParams('view=timeline'),respond:url=>url==='/api/notebook/timeline'?timeline({total:5,undated_count:2}):undefined});
  assert.equal(app.q('timeline').querySelector('.nb-timeline-total').textContent,'5 notes');assert.match(app.q('timeline').textContent,/2 notes have no usable creation date.*included in the total only/);
  assert.match(app.q('timeline').querySelector('svg').getAttribute('aria-label'),/^3 dated notes/);
  assert.equal(app.q('timeline').querySelectorAll('.nb-timeline-point').length,2);
 });
 await test('inconsistent aggregate totals or privacy scope cannot produce a believable timeline',async()=>{
  for(const value of [timeline({total:4}),timeline({audience:'all_accounts'}),timeline({points:[{date:'2026-10-18',created:3,total:2}]})]){
   const app=await boot({initialParams:new URLSearchParams('view=timeline'),respond:url=>url==='/api/notebook/timeline'?value:undefined});
   assert.equal(app.q('timeline').querySelector('svg'),null);assert.match(app.q('timeline').textContent,/could not be loaded/);
  }
 });
 await test('Authorship is unselected by default and only explicit choices add the canonical tag',async()=>{
  for(const checked of [false,true]){
   let sent;const app=await boot({respond:(url,body)=>url==='/api/notebook/notes'&&body?(sent=body,{note:note()}):undefined});app.q('new').click();fill(app);
   const human=app.root.querySelector('[name="authorship"]');assert.equal(human.value,'');assert.equal(Boolean(human.required),false);app.root.querySelector('[name="tags"]').value=JSON.stringify(['algebra']);assert.equal(app.q('dialog-body').textContent.includes('Optional, self-reported label; not verified'),false);
   if(checked){human.value='human-written';human.dispatchEvent({type:'change'});}app.root.querySelector('.nb-form').dispatchEvent({type:'submit'});await flush();assert.equal(sent.content.tags.includes('human-written'),checked);assert.equal(Object.hasOwn(sent.content,'human-written'),false);
  }
 });
 await test('all three authorship choices replace each other and remain plain persisted tags',async()=>{
  for(const choice of ['human-written','human-ai-hybrid','ai-written']){
   let sent;const app=await boot({respond:(url,body)=>url==='/api/notebook/notes'&&body?(sent=body,{note:note()}):undefined});
   app.q('new').click();fill(app);const select=app.root.querySelector('[name="authorship"]'),tags=app.root.querySelector('[name="tags"]');
   tags.value=JSON.stringify(['algebra','human-written']);tags.dispatchEvent({type:'input'});
   select.value=choice;select.dispatchEvent({type:'change'});
   assert.equal(app.root.querySelectorAll('.nb-selected-tag').length,1);assert.equal(app.root.querySelector('.nb-selected-tag').textContent,'algebra×');
   app.root.querySelector('.nb-form').dispatchEvent({type:'submit'});await flush();
   assert.deepEqual(Array.from(sent.content.tags),['algebra',choice]);assert.equal(Object.hasOwn(sent.content,'authorship'),false);
  }
 });
 await test('Human-written and freeform tags stay synchronized and changes count as an unsaved draft',async()=>{
  const app=await boot();app.q('new').click();const human=app.root.querySelector('[name="authorship"]'),tags=app.root.querySelector('[name="tags"]');
  tags.value=JSON.stringify(['algebra','human-written']);tags.dispatchEvent({type:'input'});assert.equal(human.value,'human-written');
  human.value='';human.dispatchEvent({type:'change'});assert.equal(tags.value,JSON.stringify(['algebra']));
  human.value='human-written';human.dispatchEvent({type:'change'});assert.equal(tags.value,JSON.stringify(['algebra','human-written']));human.dispatchEvent({type:'change'});assert.equal(tags.value,JSON.stringify(['algebra','human-written']));
  tags.value=JSON.stringify(['algebra']);tags.dispatchEvent({type:'input'});assert.equal(human.value,'');
  let warned=false;app.sandbox.window.confirm=()=>{warned=true;return false;};app.q('close').click();assert.equal(warned,true);assert.equal(app.q('dialog').open,true);
 });
 await test('editing can clear authorship without relabelling historical revisions',async()=>{
  for(const remove of [false,true]){
   const authored={...content(),tags:['algebra','human-written']};let sent;const app=await boot({respond:(url,body)=>url.endsWith('/revisions')&&body?(sent=body,{note:note()}):url.startsWith('/api/notebook/notes/note-one')?{note:note({content:authored})}:undefined});await app.show('note-one');byText(app.q('full'),'Edit').click();
   const human=app.root.querySelector('[name="authorship"]');assert.equal(human.value,'human-written');if(remove){human.value='';human.dispatchEvent({type:'change'});}app.root.querySelector('.nb-form').dispatchEvent({type:'submit'});await flush();assert.equal(sent.content.tags.includes('human-written'),!remove);assert.deepEqual(authored.tags,['algebra','human-written']);
  }
 });
 await test('an uncertain save freezes Human-written and retries the original tag choice',async()=>{
  const writes=[];const app=await boot({respond:(url,body)=>{if(url==='/api/notebook/notes'&&body){writes.push(JSON.parse(JSON.stringify(body)));if(writes.length===1)throw Object.assign(Error('Lost response'),{status:0});return{note:note()};}}});app.q('new').click();fill(app);const human=app.root.querySelector('[name="authorship"]');human.value='human-written';human.dispatchEvent({type:'change'});const form=app.root.querySelector('.nb-form');form.dispatchEvent({type:'submit'});await flush();assert.equal(human.disabled,true);assert.equal(app.root.querySelector('[name="tags"]').disabled,true);
  human.value='';human.dispatchEvent({type:'change'});app.root.querySelector('[name="tags"]').value=JSON.stringify(['tampered']);form.dispatchEvent({type:'submit'});await flush();assert.deepEqual(writes[0],writes[1]);assert.ok(writes[1].content.tags.includes('human-written'));
 });
 await test('Human-written labels follow the displayed revision and stay display-only',async()=>{
  const tagged=note({owner:{id:2,handle:'bob'},can_edit:false,...revision(1,'Human note','approved'),content:{...content('Human note'),tags:['algebra','human-written']}}),untagged=note({id:'other',owner:{id:2,handle:'bob'},can_edit:false,...revision(1,'Other note','approved')});
  const app=await boot({respond:url=>url.startsWith('/api/notebook/notes?')?summaryPage(url,[tagged,untagged]):url.startsWith('/api/notebook/notes/note-one')?{note:tagged}:undefined});assert.equal(app.q('list').querySelectorAll('.nb-human-written').length,1);assert.match(app.q('list').querySelector('.nb-human-written').getAttribute('title'),/Self-reported.*not verified/);
  assert.equal(byText(app.q('list'),'Human-written'),undefined);assert.equal(app.q('list').querySelectorAll('.nb-entry').length,2);assert.equal(app.requests.some(row=>row.url.includes('tag=human-written')),false);
  await app.show('note-one');assert.equal(app.q('full').querySelectorAll('.nb-human-written').length,1);assert.equal(byText(app.q('full'),'Edit'),undefined);
  app.setAccount({id:3,handle:'carol'});assert.equal(app.q('full').textContent,'');await app.show('note-one');assert.equal(app.q('full').querySelectorAll('.nb-human-written').length,1);
 });
 await test('AI-written authorship is visible on the note list without tagging unspecified notes',async()=>{
  const tagged=note(),untagged=note({id:'unspecified',content:{...content('Unspecified'),tags:['algebra']},revisions:[{...revision(1,'Unspecified'),content:{...content('Unspecified'),tags:['algebra']}}]});
  const app=await boot({respond:url=>url.startsWith('/api/notebook/notes?')?summaryPage(url,[tagged,untagged]):undefined});
  assert.equal(app.q('list').querySelectorAll('.nb-ai-written').length,1);
  assert.match(app.q('list').querySelector('.nb-ai-written').textContent,/AI-written/);
  assert.equal(app.requests.filter(r=>r.body).length,0);
 });
 await test('historical Human-written labels never infer authorship of a later untagged revision',async()=>{
  const older=revision(1,'Earlier human draft','approved');older.content.tags=['algebra','human-written'];const latest=revision(2,'Later agent draft');latest.content.tags=['algebra'];const stored=note({revision:2,revisions:[older,latest]});const app=await boot({respond:url=>url.startsWith('/api/notebook/notes/note-one')?{note:stored}:undefined});await app.show('note-one',1);assert.equal(app.q('full').querySelectorAll('.nb-human-written').length,1);byText(app.q('full'),'Edit latest revision').click();assert.equal(app.root.querySelector('[name="authorship"]').value,'');app.q('close').click();await app.show('note-one',2);assert.equal(app.q('full').querySelectorAll('.nb-human-written').length,0);
 });
 await test('imports preserve only explicit Human-written tags and do not infer authorship from the importing account',async()=>{
  const workspace={format:'crucible-theory-local-v1',notes:[{id:'human',revisions:[{revision:1,createdAt:1000,...content('Human source'),tags:['human-written']}]},{id:'agent',revisions:[{revision:1,createdAt:1000,...content('Agent source')}]}],views:[]};let sent;const app=await boot({stored:JSON.stringify(workspace),respond:(url,body)=>url==='/api/notebook/import'?(sent=body,{added_notes:2}):undefined});app.q('files').click();assert.match(app.q('dialog-body').textContent,/human-written.*never add it automatically or infer it from an account.*omit it from agent-written revisions/);byText(app.q('dialog-body'),'Review browser drafts for import').click();byText(app.q('dialog-body'),'Import notes').click();await flush();assert.deepEqual(Array.from(sent.workspace.notes[0].revisions[0].tags),['human-written']);assert.equal(sent.workspace.notes[1].revisions[0].tags.includes('human-written'),false);
 });
 // Reader-view redesign regressions: independent of list presentation.
 const readingNote = (extra={}) => note({number:7,content_sha256:'a'.repeat(64),content:{...content('One research note'),body:'# Technical record\nExact original text.',sections:[{id:'idea',title:'The idea',body:'An authored explanation.'}]},...extra});
 await test('normal readers group identity and owner controls around one full-width title',async()=>{
  const stored=readingNote();const app=await boot({respond:url=>url.startsWith('/api/notebook/notes/note-one')?{note:stored}:undefined});await app.show('note-one');
  const full=app.q('full'),header=full.querySelector('.nb-reader-header');
  assert.equal(header.querySelector('.nb-full-title').textContent,'One research note');
  assert.equal(header.querySelector('.nb-reader-revision'),null);
  assert.ok(header.querySelector('.nb-reader-status'));assert.ok(byText(header,'Edit'));assert.ok(byText(header,'Publish'));
  assert.equal(full.querySelector('.nb-readable-view').hidden,false);assert.equal(full.querySelector('.nb-full-text').hidden,true);
  assert.equal(full.querySelector('.nb-reader-contents'),null);
  assert.equal(header.querySelector('.nb-number-label').textContent,'#0007');header.querySelector('.nb-number-label').click();
  assert.equal(app.q('dialog').open,false);assert.equal(app.requests.some(row=>row.body),false);
 });
 await test('switching note views preserves exact content without duplicating metadata or fetching or writing',async()=>{
  const stored=readingNote();const app=await boot({respond:url=>url.startsWith('/api/notebook/notes/note-one')?{note:stored}:undefined});await app.show('note-one');
  const full=app.q('full'),requests=app.requests.length;
  byText(full,'Research details').click();assert.equal(full.querySelector('.nb-readable-view').hidden,true);assert.equal(full.querySelector('.nb-full-text').hidden,false);
  assert.equal(byText(full,'Research details').getAttribute('aria-pressed'),'true');assert.equal(full.querySelector('.nb-research-context'),null);
  assert.match(full.querySelector('.nb-body').textContent,/Technical record.*Exact original text/);
  byText(full,'Human Explanation').click();assert.equal(full.querySelector('.nb-readable-view').hidden,false);assert.equal(full.querySelector('.nb-full-text').hidden,true);
  assert.equal(app.requests.length,requests);assert.equal(stored.revisions[0].content.body,'# Technical record\nExact original text.');assert.equal(stored.revisions[0].content.conditions,'Scope');
 });
 await test('a single-body note keeps rendered prose and the exact source in separate views',async()=>{
  const stored=readingNote({content:{...content('Technical-only note'),conditions:''}});const app=await boot({respond:url=>url.startsWith('/api/notebook/notes/note-one')?{note:stored}:undefined});await app.show('note-one');
  const full=app.q('full');assert.ok(full.querySelector('.nb-reader-views'));
  assert.equal(full.querySelector('.nb-readable-view').hidden,false);assert.equal(full.querySelector('.nb-full-text').hidden,true);assert.match(full.querySelector('.nb-body').textContent,/Argument as text/);
  byText(full,'Research details').click();assert.equal(full.querySelector('.nb-full-text').hidden,false);assert.equal(full.querySelector('.nb-full-text').querySelectorAll('.nb-source-line').map(n=>n.textContent).join('\n'),stored.revisions[0].content.body);
  assert.equal(full.querySelector('.nb-reader-intro'),null);assert.equal(full.querySelector('.nb-research-context'),null);
 });
 await test('cached reader mode survives fresh authorization but resets on departure and account change',async()=>{
  const stored=readingNote(),gate=deferred();let reads=0;
  const app=await boot({respond:url=>url.split('?')[0]==='/api/notebook/notes/note-one'?(++reads===2?gate.promise:{note:stored}):undefined});await app.show('note-one');
  byText(app.q('full'),'Research details').click();const refreshing=app.show('note-one');await flush();
  assert.equal(app.q('full').querySelector('.nb-full-text').hidden,false);assert.equal(byText(app.q('full'),'Human Explanation').disabled,true);
  gate.resolve({note:{...stored,rating:{score:1}}});await refreshing;
  assert.equal(app.q('full').querySelector('.nb-full-text').hidden,false);assert.equal(byText(app.q('full'),'Human Explanation').disabled,false);
  await app.show();await app.show('note-one');assert.equal(app.q('full').querySelector('.nb-readable-view').hidden,false);
  byText(app.q('full'),'Research details').click();app.setAccount({id:2,handle:'bob'});await app.show('note-one');assert.equal(app.q('full').querySelector('.nb-readable-view').hidden,false);
 });
 await test('exact passage and section links reveal their corresponding reader view',async()=>{
  const stored=readingNote(),source={note:'note-one',revision:'1',sha256:'a'.repeat(64)};
  const app=await boot({respond:url=>url.startsWith('/api/notebook/notes/note-one')?{note:stored}:undefined,initialParams:new URLSearchParams({...source,location:'L1'})});
  assert.equal(app.q('full').querySelector('.nb-full-text').hidden,false);assert.equal(app.q('full').querySelector('.nb-full-text').open,true);
  assert.equal(app.document.activeElement.getAttribute('data-nb-location'),'L1');
  await app.controller.show(new URLSearchParams({...source,note_section:'idea'}));
  assert.equal(app.q('full').querySelector('.nb-readable-view').hidden,false);assert.equal(app.q('full').querySelector('.nb-full-text').hidden,true);
  assert.equal(app.document.activeElement.getAttribute('data-note-section'),'idea');
 });
 await test('reviewer readers share the normal article layout while retaining scope and exact source',async()=>{
  const stored=readingNote({can_review:true,publication_status:'submitted'});const app=await boot({reviewOnly:true,respond:url=>url.startsWith('/api/notebook/notes/note-one')?{note:stored}:undefined});await app.show('note-one',1);
  const full=app.q('full');assert.ok(full.querySelector('.nb-reader-header'));assert.equal(full.querySelector('.nb-reader-heading'),null);
  assert.equal(full.querySelector('.nb-readable-view').hidden,false);assert.equal(full.querySelector('.nb-full-text').hidden,true);
  assert.match(full.textContent,/Summary.*Conditions.*Scope/);assert.match(full.querySelector('.nb-readable-view').textContent,/An authored explanation/);
  byText(full,'Research details').click();assert.equal(full.querySelector('.nb-full-text').hidden,false);
  assert.match(full.querySelector('.nb-body').textContent,/Technical record.*Exact original text/);
  assert.equal(byText(full,'Edit'),undefined);assert.equal(byText(full,'Cite this note'),undefined);
  assert.equal(stored.content_sha256,'a'.repeat(64));assert.equal(stored.revisions[0].content.body,'# Technical record\nExact original text.');
 });
 await test('large note histories page metadata and open an exact older revision',async()=>{
  const newest={...revision(105,'Long-running research'),content_sha256:'a'.repeat(64)};
  const old={...revision(1,'First research draft'),content_sha256:'b'.repeat(64)};
  const saved=note({...newest,revisions:[newest],revision_count:105,
    history:{revisions:[newest],next_before:105}});
  const app=await bootWithReaderTools({respond:url=>{
   if(url==='/api/notebook/notes/note-one/history?before=105')return{note_id:'note-one',revisions:[
    {revision:101,content_sha256:'c'.repeat(64),publication_status:'private'},
    {revision:1,content_sha256:old.content_sha256,publication_status:'private'}],next_before:null};
   if(url==='/api/notebook/notes/note-one?revision=1')return{note:{...saved,revision:1,content_sha256:old.content_sha256,revisions:[old,newest]}};
   if(url==='/api/notebook/notes/note-one')return{note:saved};
  }});
  await app.show('note-one');
  const more=byText(app.q('full'),'Load older revisions');assert.ok(more);more.click();await flush();
  const chooser=app.q('full').querySelector('[name="revision"]');
  assert.deepEqual(chooser.querySelectorAll('option').map(option=>Number(option.value)),[105,101,1]);
  assert.equal(more.hidden,true);assert.equal(chooser.value,'105');
  chooser.value='1';chooser.dispatchEvent({type:'change'});await app.whenNavigated();
  assert.match(app.q('full').textContent,/First research draft/);
  assert.ok(app.requests.some(request=>request.url==='/api/notebook/notes/note-one?revision=1'));
  assert.equal(app.requests.filter(request=>request.body).length,0);
 });
 await test('file tools show the account allowance and download directly without loading the archive into the page',async()=>{
  const app=await boot({initialParams:new URLSearchParams('files=1'),respond:url=>url==='/api/notebook/storage'?{used_bytes:3145728,limit_bytes:268435456}:undefined});
  await flush();
  assert.match(app.q('dialog-body').textContent,/3\.0 MiB of 256 MiB used, including revision history/);
  const download=app.q('dialog-body').querySelectorAll('a').find(link=>link.textContent==='Download my notebook');
  assert.equal(download.href,'/api/notebook/export?download=true');
  assert.equal(app.requests.filter(request=>request.url.startsWith('/api/notebook/export')).length,0);
 });
 await test('most-upvoted sorts the complete warm index before paging and restores newest order',async()=>{
  const records=Array.from({length:30},(_,i)=>{
   const r=note({id:'voted-'+String(i).padStart(2,'0'),...revision(1,'Voted note '+i,'approved'),published_at:100+i,rating:{raters:i===29?8:0,score:0}});
   r.revisions[0].summary=true;return r;
  });
  const app=await boot({respond:url=>url.includes('projection=index')?{format:'crucible-notebook-summary-index-v1',projection:'index',complete:true,viewer_id:1,scope:'all',include_curated:true,notes:records,next_after:null,overflow_reason:null}:url.startsWith('/api/notebook/notes?')?{notes:records.slice(0,25),next_after:'next'}:undefined});
  await app.controller.warm('list');await app.show();
  const select=app.root.querySelector('[name="note-order"]');select.value='upvotes';select.dispatchEvent({type:'change'});await flush();
  assert.match(app.q('list').querySelector('.nb-title').textContent,/Voted note 29/);
  assert.equal(app.q('page').textContent,'Page 1');
  app.q('more').click();await flush();assert.equal(app.q('page').textContent,'Page 2');
  select.value='newest';select.dispatchEvent({type:'change'});await flush();
  assert.match(app.q('list').querySelector('.nb-title').textContent,/Voted note 0/);
  assert.equal(app.q('page').textContent,'Page 1');
 });
 // End reader-view redesign regressions.
 console.log(`\n${passed} durable notebook frontend checks passed.`);
})().catch(error=>{console.error(error);process.exitCode=1;});
