// Synthetic values: exercise the mapping from exact attack evidence to costs.
const assert = require('node:assert/strict');
const fs = require('node:fs'), path = require('node:path'), vm = require('node:vm');
const {createApp, flush} = require('./frontend-dom.cjs');
const profiles = [1, 2, 3, 4, 5].map(n => ({id:'p'+n, profile_id:'p'+n, instance_size:n,
  parameters:{n}, initial_security_estimate:{model_id:'old', bits:200+n}}));
const scheme = {id:'cost-axis', version:'1', name:'Synthetic cost axis', protocol:{}, profiles,
  next_profile_id:'p1', largest_recovered_profile_id:'p4',
  initial_security_model:{id:'old', label:'Old heuristic', unit:'bits'},
  security_references:{format:'crucible-security-references-v1', scheme_id:'cost-axis', version:'1', metrics:{
    quantum:{models:[{id:'q', label:'Synthetic quantum model', unit:'log2 logical gates'}],
      estimates:profiles.map((p,i)=>({profile_id:p.id, model_id:'q', bits:i+2}))}}}};
const pin = {id:'curated:axis', revision:1, content_sha256:'a'.repeat(64), note_section:'attack'};
const model = {id:'ram', label:'Synthetic bit model', computation_model_id:'crucible-bit-ram-v1', unit:'log2 bit operations'};
const evidence = {format:'crucible-note-justifications-v1', scheme_id:scheme.id, version:'1',
  scheme_arguments:{}, graph_models:{ram:{metric:'ram', source:pin}},
  attack_comparison:{format:'crucible-ram-attack-comparison-v1', scheme_id:scheme.id, version:'1',
    computation_model_id:'crucible-bit-ram-v1', analysis_sha256:'b'.repeat(64), models:[model],
    estimates:[['p1',0],['p2',20],['p4',20],['p5',100]].map(([id,bits])=>({profile_id:id,
      model_id:'ram', bits, computation_model_id:'crucible-bit-ram-v1', success_lower_bound:'1/2'}))}};
const implementation = {id:'local-fixture', sha256:'c'.repeat(64)}, method='d'.repeat(64), publication='e'.repeat(64);
const report = {scheme_id:scheme.id, version:'1', state:'current', historical:[],
  publication:{id:publication, completeness:'complete', source:{kind:'local-reference'}, binding:{implementation,
    profiles:profiles.map(p=>({profile_id:p.id, configuration:p.id}))}},
  resources:{measurement_profiles:{[method]:{profile:{method:{transitions:[{operation:'keygen',
    profile_id:'p2',label:'Fixture backend',description:'A different fixture implementation starts here.'}]}}}},
    configurations:profiles.map((p,i)=>({configuration:p.id,
    sizes_bytes:{public_key:(i+1)*10, ciphertext:(i+1)*20}, native_evidence:[{implementation,
      comparison_profile:method, platform_identified:true, computation:Object.fromEntries(
        ['keygen','encapsulate','decapsulate'].map(op=>[op,{complete:true, duration_ns:{median:(i+1)*2000,n:20}}]))}]}))}};
(async()=>{
  let resolveEvidence;
  const pending = new Promise(resolve=>{resolveEvidence=resolve;});
  const app = await createApp({schemes:[scheme], hash:'#about', responder:(url,options,envelope)=>{
    if(url.pathname==='/api/session')return envelope({user:{id:'axis-reader',handle:'reader'},csrf_token:'fixture',
      capabilities:{note_justifications:true,ram_attack_comparison:true}});
    if(url.pathname==='/api/protocol/resources')return structuredClone(report);
    if(url.pathname==='/api/protocol/note-justifications')return pending;
  }});
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../web/graph-points.js'),'utf8'), app.sandbox);
  await app.navigate('#scheme/cost-axis/1'); await flush();
  const card = () => app.$('#overview-chart-public'), dots = () => card().querySelectorAll('.chart-point');
  assert.equal(app.$('#overview-resources').open,true);
  assert.equal(app.$('#overview-resource-charts').querySelectorAll('[data-overview-metric]').length,0, 'the resource axis itself switches models');
  assert.equal(dots().length,0,'cost data must not acquire stage coordinates while security evidence loads');
  resolveEvidence(evidence); await flush(); await flush();
  assert.deepEqual(dots().map(p=>[p.dataset.profileId,p.dataset.securityBits]),[['p1','0'],['p2','20'],['p4','20'],['p5','100']]);
  assert.equal(Number(dots()[1].getAttribute('cx')),48+(480-15-48)*.2,'horizontal spacing uses bits, not stage ordinals');
  assert.equal(dots()[1].getAttribute('cx'),dots()[2].getAttribute('cx'),'equal estimates are not jittered');
  assert.match(card().querySelector('.resource-axis-caption').textContent,/Classical attack work \(log₂ bit operations\)/);
  assert.match(dots()[1].querySelector('title').textContent,/Attack work bound: 20 log₂ bit operations/);
  assert.match(card().querySelector('desc').textContent,/Equal work bounds do not establish equal security/);
  assert.doesNotMatch(card().querySelector('svg').textContent,/Estimated security|Security estimate:/);
  assert.equal(card().querySelector('.chart-recovery-line').getAttribute('x1'),dots()[2].getAttribute('cx'));
  assert.equal(card().querySelector('.chart-recovery-area'),null);
  assert.equal((card().querySelector('.chart-series').getAttribute('d').match(/M/g)||[]).length,2,'missing estimates break the curve');
  assert.equal(app.$('#overview-badge-computation').textContent,'Local measurement');
  const computation=app.$('#overview-chart-computation');
  assert.equal(computation.querySelector('.chart-method-transition'),null,'implementation notes stay in the report');
  assert.doesNotMatch(computation.textContent,/Fixture backend|different fixture implementation/);
  assert.equal((computation.querySelector('.chart-series').getAttribute('d').match(/M/g)||[]).length,2,'the curve keeps its gap for missing security evidence');
  app.$('[data-resource-operation="encapsulate"]').click();
  assert.equal(computation.querySelector('.chart-method-transition'),null,'a keygen transition does not annotate other operations');
  app.$('[data-resource-operation="keygen"]').click();
  assert.equal(app.$('#overview-chart-computation').querySelector('.resource-measurement-summary').querySelector('a').href,
    '/api/resource-publications/'+publication+'/download');
  app.$('#overview-resources').open=true;
  const range=app.$('#overview-stage-slider'), svg=card().querySelector('svg');
  range.value='2';range.dispatchEvent({type:'input'});
  assert.match(card().querySelector('.chart-point-values').textContent,/Level 3.*Attack work bound unavailable.*30/);
  assert.equal(card().querySelector('.chart-selected-dot').getAttribute('visibility'),'hidden');
  assert.equal(svg,card().querySelector('svg'),'slider preserves graph and focus');
  assert.doesNotMatch(svg.textContent,/203 bits/,'missing RAM values never borrow the old heuristic');
  svg.getBoundingClientRect=()=>({left:0,top:0,width:480,height:240});
  const fourth=dots().find(p=>p.dataset.profileId==='p4');
  svg.dispatchEvent({type:'click',clientX:Number(fourth.getAttribute('cx')),clientY:Number(fourth.getAttribute('cy'))});
  assert.equal(range.value,'3','equal x coordinates are selectable by their resource height');
  const reads=app.requests.filter(r=>r.url.pathname==='/api/protocol/resources').length;
  const switchButton=card().querySelector('[data-resource-model-switch]');
  switchButton.focus(); switchButton.click(); await flush();
  assert.equal(dots().length,0,'an absent quantum estimate must never borrow the legacy heuristic');
  assert.match(card().textContent,/No quantum attack estimate available/);
  assert.match(app.$('#overview-chart-security').textContent,/No quantum attack estimate available/);
  assert.equal(app.document.activeElement,card().querySelector('[data-resource-model-switch]'),'axis switch retains keyboard focus');
  assert.equal(app.document.activeElement.textContent,'Quantum');
  assert.equal(range.value,'3','changing model retains the exact selected configuration');
  assert.equal(app.requests.filter(r=>r.url.pathname==='/api/protocol/resources').length,reads);
  const quantumModel={id:'q-bound',label:'Synthetic Toffoli bound',unit:'log2 Toffoli gates',
    computation_model_id:'logical-clifford-toffoli-v1',success_target:'1/2'};
  const quantumEvidence={format:'crucible-quantum-attack-comparison-v1',scheme_id:scheme.id,version:'1',
    computation_model_id:quantumModel.computation_model_id,analysis_sha256:'f'.repeat(64),models:[quantumModel],
    estimates:profiles.map((p,i)=>({profile_id:p.id,model_id:quantumModel.id,bits:i+10,
      logical_qubits_log2:8,computation_model_id:quantumModel.computation_model_id}))};
  vm.runInContext(`{
    const source=graphNoteSource(selectedScheme());
    source.quantum_attack_comparison=${JSON.stringify(quantumEvidence)};
    source.graph_models['q-bound']=${JSON.stringify({metric:'quantum',source:pin})};
    redrawResourceCharts(selectedScheme());
  }`,app.sandbox);
  assert.equal(app.$('[data-overview-metric="quantum"]').hidden,false);
  assert.equal(vm.runInContext('state.overviewMetrics.security',app.sandbox),'quantum','an explicit selection survives delayed evidence');
  assert.deepEqual(dots().map(p=>p.dataset.securityBits),['10','11','12','13','14']);
  assert.ok(app.document.querySelectorAll('[data-overview-metric="quantum"]').every(button=>!button.hidden&&button.getAttribute('aria-pressed')==='true'));
  assert.equal(range.value,'3');
  assert.match(card().querySelector('.resource-axis-caption').textContent,/Quantum attack work \(log₂ Toffoli gates\)/);
  assert.match(dots()[0].querySelector('title').textContent,/Attack work bound: 10 log₂ Toffoli gates/);
  assert.doesNotMatch(card().querySelector('svg').textContent,/Security estimate:/);
  app.$('#overview-resources').open=false;
  app.$('#overview-chart-computation').querySelector('[data-resource-model-switch]').click();await flush();
  assert.ok(app.document.querySelectorAll('[data-overview-metric="ram"]').every(button=>button.getAttribute('aria-pressed')==='true'));
  assert.equal(app.$('#overview-resources').open,false,'Changing the model preserves a deliberate collapse');
  assert.equal(range.value,'3');
  assert.equal(app.requests.filter(r=>r.url.pathname==='/api/protocol/resources').length,reads);
  vm.runInContext("state.ramAttackComparisons=false; state.overviewMetrics.security='ram'; redrawResourceCharts(selectedScheme())",app.sandbox);
  assert.equal(dots().length,0);
  assert.match(card().textContent,/No classical attack estimate available/);
  assert.match(card().querySelector('.chart-point-values').textContent,/Level 4.*40/,'resource values remain available without an x coordinate');
  for(const circle of card().querySelectorAll('circle'))assert.notEqual(circle.getAttribute('cx'),'NaN');
  // Quantum-only releases default to their available model; a wholly unpriced
  // release uses levels without converting a heuristic into a rigorous bound.
  for (const only of ['quantum','neither']) {
    const data=structuredClone(evidence); delete data.attack_comparison; delete data.quantum_attack_comparison;
    if (only==='quantum') {
      data.quantum_attack_comparison=quantumEvidence;
      data.graph_models['q-bound']={metric:'quantum',source:pin};
    }
    const other=await createApp({schemes:[scheme],hash:'#about',responder:(url,options,envelope)=>{
      if(url.pathname==='/api/session')return envelope({user:{id:'axis-reader',handle:'reader'},csrf_token:'fixture',capabilities:{note_justifications:true,ram_attack_comparison:true}});
      if(url.pathname==='/api/protocol/resources')return structuredClone(report);
      if(url.pathname==='/api/protocol/note-justifications')return data;
    }});
    await other.navigate('#scheme/cost-axis/1');await flush();await flush();
    const costs=other.$('#overview-chart-public');
    assert.equal(costs.querySelectorAll('.chart-point').length,5);
    if (only==='quantum') {
      assert.equal(vm.runInContext('state.overviewMetrics.security',other.sandbox),'quantum');
      assert.deepEqual(costs.querySelectorAll('.chart-point').map(p=>p.dataset.securityBits),['10','11','12','13','14']);
      costs.querySelector('[data-resource-model-switch]').click();await flush();
      assert.match(costs.textContent,/No classical attack estimate available/);
      assert.equal(costs.querySelectorAll('.chart-point').length,0,'explicit unavailable classical selection stays missing');
    } else {
      assert.match(costs.querySelector('svg').textContent,/Challenge level/);
      assert.equal(costs.querySelector('[data-resource-model-switch]'),null);
      assert.ok(costs.querySelectorAll('.chart-point').every(p=>p.dataset.securityBits===undefined));
      other.$('[data-overview-metric="quantum"]').click();await flush();
      assert.match(other.$('#overview-chart-security').textContent,/No quantum attack estimate available/);
      assert.equal(costs.querySelectorAll('.chart-point').length,5,'no-estimate fallback remains levels for either missing model');
    }
  }
  console.log('PASS security coordinates, delayed evidence, gaps, zero/equal estimates, selection, recoveries, model changes and local report provenance');
})().catch(error=>{console.error(error);process.exitCode=1;});
