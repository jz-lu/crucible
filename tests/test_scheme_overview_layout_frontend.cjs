const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const {createApp, flush} = require('./frontend-dom.cjs');
const helper = fs.readFileSync(require('node:path').join(__dirname, '../web/graph-points.js'), 'utf8');
const source = statement => ({id:'curated:overview-fixture', revision:3, content_sha256:'a'.repeat(64), statement});
const readingSource = {id:'curated:overview-fixture',revision:3,content_sha256:'a'.repeat(64),note_section:'security'};
const profiles = [1,2,3].map(n => ({id:'p'+n, profile_id:'p'+n, instance_size:n, stage_number:n,
  stage_position:n, stage_label:'Stage '+n, native_parameter_label:'n='+n*8, parameters:{n:n*8,q:32768},
  correctness:{argument:'Agreement at dimension '+n*8},
  initial_security_estimate:n===3?null:{model_id:'reference',bits:n*12}}));
const scheme = {id:'overview-fixture',version:'1',name:'Overview fixture',summary:'Short catalogue description',
  profiles,next_profile_id:'p1',protocol:{construction:'The registered construction.'},
  initial_security_model:{id:'reference',label:'Reference',unit:'log2 work',kind:'attack-reference'}};
const other = {id:'named-fixture',version:'2',name:'Named fixture',selection_kind:'parameter-set',protocol:{},
  profiles:[{id:'named-a',profile_label:'Set A',profile_order:1,parameters:{n:32}},
    {id:'named-b',profile_label:'Set B',profile_order:2,parameters:{n:64}}]};
const evidence = {format:'crucible-note-justifications-v1',scheme_id:scheme.id,version:'1',
  scheme_arguments:{security:{title:'A scoped recovery argument',status:'conditional',source:source('conclusion'),reasoning_source:readingSource,
    dependencies:[{statement:{id:'first',label:'A-1',title:'First setting premise',source:source('first')},stages:[1]},
      {statement:{id:'larger',label:'A-2',title:'Larger setting premise',definition:'The larger premise itself.',source:source('larger')},use:'Its part in the proof.',stages:[2,3]}]},
    correctness:{source:source('agreement'),status:'conditional',dependencies:[]}},graph_models:{}};
(async () => {
  const app = await createApp({schemes:[scheme,other],hash:'#about',responder:(url,options,envelope)=>{
    if(url.pathname==='/api/session')return envelope({user:{id:'layout-reader',handle:'reader'},csrf_token:'fixture',
      access:{mode:'beta',allowed:true,status:'active'},capabilities:{note_justifications:true}});
    if(url.pathname==='/api/protocol/note-justifications')return url.searchParams.get('scheme_id')===scheme.id?evidence:
      {format:evidence.format,scheme_id:other.id,version:'2',scheme_arguments:{},graph_models:{}};
  }});
  vm.runInContext(helper,app.sandbox,{filename:'graph-points.js'});
  const observers=[];
  app.window.ResizeObserver=class {
    constructor(callback){this.callback=callback;this.targets=[];observers.push(this);}
    observe(target){this.targets.push(target);}
    disconnect(){this.disconnected=true;}
  };
  await app.navigate('#scheme/overview-fixture/1'); await flush();
  const range=app.$('#overview-stage-slider'), graph=app.$('#overview-chart-security').querySelector('svg');
  const selected=()=>app.window.CrucibleGraphPoints.selected(JSON.stringify(['overview-fixture','1']));
  assert.equal(app.$('#overview-summary').hidden,true);
  assert.equal(app.$('#overview-resources').open,true);
  assert.equal(app.$('#overview-construction').open,false);
  assert.equal(app.$('#overview-correctness-button').closest('.overview-disclosure'),app.$('#overview-construction'));
  assert.equal(app.$('#correctness-facts').closest('#overview-construction'),app.$('#overview-construction'));
  assert.equal(app.document.querySelector('#panel-protocol'),null);
  assert.equal(app.document.querySelector('#tab-protocol'),null);
  assert.equal(app.$('#challenge-rules').tagName,'DIALOG');
  app.sandbox.renderChallengeRules({...scheme,educational:true,protocol:{example_url:'/api/protocol/example.py'}},profiles[0]);
  assert.doesNotMatch(app.$('#challenge-rules').textContent,/example solver/i);
  assert.equal(app.$('#challenge-rules').querySelector('a'),null);
  assert.equal(app.document.querySelector('#overview-implementation'),null);
  assert.equal(app.document.querySelector('#parameter-json'),null);
  assert.equal(app.$('#overview-graphs').querySelectorAll('.overview-card').length,3);
  assert.equal(app.$('#overview-resource-charts').querySelectorAll('.overview-card').length,2);
  assert.equal(selected(),'p1');
  assert.match(app.$('#overview-security-assumptions').textContent,/First setting premise/);
  assert.doesNotMatch(app.$('#overview-security-assumptions').textContent,/Larger setting premise/);
  app.$('#overview-resources').open=true;
  const reads=app.requests.length, atDragStart=app.location.hash;
  for(const index of [1,2,1,0,2]) {
    range.value=String(index);range.dispatchEvent({type:'input'});
    assert.equal(app.$('#overview-stage-slider'),range,'drag must retain the native control');
    assert.equal(app.$('#overview-chart-security').querySelector('svg'),graph,'selection must not rebuild the figure');
    assert.equal(selected(),'p'+(index+1));
    assert.equal(app.$('#overview-stage-native').textContent,'n='+(index+1)*8);
    assert.equal(app.$('#overview-stage-parameters').querySelector('dd').textContent,String((index+1)*8));
    assert.match(app.$('#overview-challenges').href,new RegExp('profile=p'+(index+1)));
    assert.equal(app.$('#overview-resources').open,true);
  }
  assert.equal(app.location.hash,atDragStart,'dragging changes the panel without repeated address bar writes');
  assert.match(app.$('#overview-security-assumptions').textContent,/Larger setting premise/);
  range.dispatchEvent({type:'change'});
  assert.equal(app.requests.length,reads,'stage selection only reads already-loaded data');
  assert.match(app.location.hash,/profile=p3/);
  assert.match(app.$('#overview-agreement-description').textContent,/dimension 24/);
  assert.match(app.$('#overview-chart-security').textContent,/No estimate for this configuration/);
  const publicTab=app.$('#overview-size-tab-public'),cipherTab=app.$('#overview-size-tab-cipher');
  const publicPanel=app.$('#overview-chart-public'),cipherPanel=app.$('#overview-chart-cipher');
  assert.equal(publicPanel.closest('.overview-card'),cipherPanel.closest('.overview-card'));
  assert.equal(publicPanel.hidden,false);assert.equal(cipherPanel.hidden,true);
  cipherTab.click();
  assert.equal(publicPanel.hidden,true);assert.equal(cipherPanel.hidden,false);
  assert.equal(cipherTab.getAttribute('aria-selected'),'true');assert.equal(cipherTab.tabIndex,0);assert.equal(publicTab.tabIndex,-1);
  assert.equal(cipherPanel.getAttribute('aria-labelledby'),cipherTab.id);
  assert.match(cipherPanel.querySelector('.chart-point-stage').textContent,/Level 3/);
  const hiddenGraph=publicPanel.querySelector('svg');
  hiddenGraph.dispatchEvent({type:'keydown',key:'Home'});hiddenGraph.dispatchEvent({type:'keydown',key:'Enter'});
  assert.equal(selected(),'p3','the hidden size plot cannot change the selected stage');
  for(const [from,key,to] of [[cipherTab,'ArrowLeft',publicTab],[publicTab,'End',cipherTab],[cipherTab,'Home',publicTab]]) {
    from.dispatchEvent({type:'keydown',key});
    assert.equal(to.getAttribute('aria-selected'),'true');assert.equal(app.document.activeElement,to);
  }
  assert.equal(app.requests.length,reads,'size tabs reuse the loaded report');assert.equal(range.value,'2');
  const premise=app.$('#overview-security-assumptions').querySelector('a');
  const overviewHash=app.location.hash;
  premise.click();
  assert.equal(app.location.hash,overviewHash,'an assumption opens its readable explanation without leaving the scheme');
  assert.equal(app.$('#scheme-assumptions-dialog').open,true);
  assert.match(app.$('#scheme-assumptions-title').textContent,/Larger setting premise/);
  assert.equal(app.$('#scheme-assumptions-dialog').dataset.statementId,'larger');
  assert.match(app.$('#scheme-assumptions-content').textContent,/The larger premise itself/);
  assert.doesNotMatch(app.$('#scheme-assumptions-content').textContent,/Its part in the proof/);
  assert.equal(app.$('#scheme-assumptions-content').querySelectorAll('.scheme-assumption-uses li').length,1);
  assert.equal(app.$('#scheme-assumptions-content').querySelector('.scheme-assumption-technical-link'),null);
  assert.doesNotMatch(app.$('#scheme-assumptions-content').textContent,/Technical details/);
  const reading=app.$('#scheme-assumptions-content').querySelector('[aria-label="Read security argument"]');
  const query=new URLSearchParams(reading.href.split('?')[1]);
  assert.equal(query.get('note_section'),'security');assert.equal(query.get('statement'),null);
  assert.equal(query.get('revision'),'3');assert.equal(query.get('sha256'),'a'.repeat(64));
  app.$('#scheme-assumptions-dialog').close();
  graph.focus();graph.dispatchEvent({type:'keydown',key:'Home'});
  assert.equal(range.value,'2','preview does not change the selected stage');
  graph.dispatchEvent({type:'keydown',key:'Enter'});
  assert.equal(range.value,'0');assert.equal(selected(),'p1');assert.match(app.$('#overview-challenges').href,/profile=p1/);
  const observer=observers.at(-1),resizeReads=app.requests.length;
  const charts=['security','public','cipher','computation'].map(id=>app.$('#overview-chart-'+id));
  assert.equal(observer.targets.length,3,'one width observation per card');
  assert.equal(new Set(observer.targets).size,3);
  for(const heading of observer.targets)assert(heading.classList.contains('overview-card-heading'));
  for(const width of [340,620]) {
    for(const target of charts)target.clientWidth=width;
    observer.callback(observer.targets.map(target=>({target})));
    for(const target of charts)assert.equal(target.querySelector('svg').getAttribute('viewBox'),`0 0 ${width} 240`);
    assert.equal(selected(),'p1');assert.equal(range.value,'0');assert.equal(app.$('#overview-resources').open,true);
    const retained=charts.map(target=>target.querySelector('svg'));
    observer.callback(observer.targets.map(target=>({target})));
    assert(charts.every((target,i)=>target.querySelector('svg')===retained[i]),'height-only notifications do not rebuild charts');
  }
  assert.equal(app.requests.length,resizeReads,'resizing uses the loaded measurements');
  await app.navigate('#scheme/named-fixture/2');
  assert.equal(observer.disconnected,true);
  const fresh=app.$('#overview-chart-security'),freshGraph=fresh.querySelector('svg');
  fresh.clientWidth=777;
  observer.callback(observer.targets.map(target=>({target})));
  assert.equal(fresh.querySelector('svg'),freshGraph,'a stale observation cannot redraw a different release');
  assert.equal(app.$('#overview-resources').open,true);
  assert.match(app.$('#overview-stage-help').textContent,/named parameter set/);
  range.value='1';range.dispatchEvent({type:'input'});
  assert.equal(app.$('#overview-stage-label').textContent,'Set B');assert.match(app.$('#overview-challenges').href,/profile=named-b/);
  assert.equal(selected(),'p1','the other release retains its own selection');
  await app.navigate('#scheme/overview-fixture/1?profile=p3');
  assert.equal(range.value,'2');assert.equal(selected(),'p3');
  // A burst of keyboard changes must update the chart immediately, retain only
  // the last URL and never push a delayed write through a navigation.
  let timer, scheduledAt, now=100000;
  const clock=app.sandbox.Date;
  app.sandbox.Date=class extends Date { static now(){return now;} };
  vm.runInContext('overviewLastWrite=Date.now()',app.sandbox);
  const schedule=app.window.setTimeout, cancel=app.window.clearTimeout;
  app.window.setTimeout=(cb,delay)=>{timer=cb;scheduledAt=now+delay;return 99;};
  app.window.clearTimeout=()=>{timer=null;};
  const quickChange=i=>{
    now+=125;
    assert.ok(!timer || scheduledAt>now,'the timer must wait until a sustained repeat stops');
    range.value=String(i);
    range.dispatchEvent({type:'input'});
    range.dispatchEvent({type:'change'});
    assert.equal(selected(),'p'+(i+1));
    assert.match(app.$('#overview-security-assumptions').textContent,i?/Larger setting premise/:/First setting premise/);
  };
  for(let i=0;i<240;i++)quickChange(i%2);
  assert.match(app.location.hash,/profile=p3/);
  now=scheduledAt; timer(); timer=null;
  assert.match(app.location.hash,/profile=p2/);
  quickChange(0);
  app.location.hash='#about';
  timer();
  assert.equal(app.location.hash,'#about');
  app.sandbox.Date=clock;
  app.window.setTimeout=schedule;
  app.window.clearTimeout=cancel;
  assert(app.requests.every(r=>!r.options.method||r.options.method==='GET'));
  console.log('PASS scheme layout, communication tabs, continuous slider drag, graph selection, exact statement links, missing estimates, named sets, release isolation and deep links');
})().catch(error=>{console.error(error);process.exitCode=1;});
