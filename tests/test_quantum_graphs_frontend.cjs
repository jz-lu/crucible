// The plot is an exact-note-bound resource account, never generic security bits.
const assert = require('node:assert/strict');
const fs = require('node:fs'), path = require('node:path'), vm = require('node:vm');
const {createApp, flush} = require('./frontend-dom.cjs');
const modelId = 'kitaev-prime-order-dlp-v1', computation = 'logical-clifford-toffoli-v1';
const source = {id:'00000000-0000-4000-8000-000000000001',revision:3,content_sha256:'a'.repeat(64),argument:'quantum-recovery'};
const scheme = {id:'quantum-fixture',version:'7',name:'Quantum fixture',protocol:{},
  profiles:[1,2,3].map(n=>({id:'p'+n,profile_id:'p'+n,instance_size:n,parameters:{n}}))};
const packet = () => ({format:'crucible-note-justifications-v1',scheme_id:scheme.id,version:'7',
  graph_models:{[modelId]:{metric:'quantum',source,assumptions:[]}},
  quantum_attack_comparison:{format:'crucible-quantum-attack-comparison-v1',scheme_id:scheme.id,version:'7',
    computation_model_id:computation,analysis_sha256:'b'.repeat(64),status:'candidate-for-review',
    models:[{id:modelId,label:'Finite bound',unit:'log2 Toffoli gates',computation_model_id:computation,success_target:'1/2'}],
    estimates:[1,2,3].map(n=>({profile_id:'p'+n,model_id:modelId,bits:39+n,
      logical_qubits_log2:14+n,computation_model_id:computation}))}});
async function boot(data=packet()) {
  const app = await createApp({schemes:[scheme],hash:'#about',responder:(url,options,envelope)=>{
    if(url.pathname==='/api/session')return envelope({user:null,csrf_token:'fixture',capabilities:{note_justifications:true,ram_attack_comparison:true}});
    if(url.pathname==='/api/protocol/note-justifications')return data;
  }});
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../web/graph-points.js'),'utf8'),app.sandbox);
  await app.navigate('#scheme/quantum-fixture/7');await flush();
  return app;
}
const chart = app => app.$('#overview-chart-security');
(async()=>{
  const app=await boot(), svg=chart(app).querySelector('svg');
  assert.equal(app.$('[data-overview-metric="quantum"]').hidden,false);
  assert.equal(chart(app).querySelectorAll('.chart-point').length,3);
  assert.equal(app.$('#overview-title-security').textContent,'Quantum attack work');
  assert.equal(app.$('#overview-badge-security').textContent,'Draft bound');
  assert.match(svg.textContent,/Toffoli gates \(log₂\)/);
  assert.doesNotMatch(chart(app).textContent,/Published reference|Estimated security/);
  assert.match(chart(app).textContent,/Faster attacks are known/);
  assert.match(chart(app).querySelector('.chart-point-readout').textContent,/Quantum work.*Toffoli gates.*Quantum memory.*logical qubits/);
  const link=chart(app).querySelector('.chart-specification-link');
  assert.match(link.href,/revision=3/);assert.match(link.href,/sha256=a{64}/);
  const reads=app.requests.filter(r=>r.url.pathname==='/api/protocol/note-justifications').length;
  svg.focus();svg.dispatchEvent({type:'keydown',key:'ArrowRight',preventDefault(){}});
  assert.equal(app.requests.filter(r=>r.url.pathname==='/api/protocol/note-justifications').length,reads);
  for(const mutate of [
    p=>p.quantum_attack_comparison.version='6',
    p=>p.quantum_attack_comparison.computation_model_id='custom-score',
    p=>p.quantum_attack_comparison.analysis_sha256='wrong',
    p=>p.quantum_attack_comparison.models[0].unit='seconds',
    p=>p.quantum_attack_comparison.models[0].success_target='unknown',
    p=>delete p.graph_models[modelId].source,
    p=>p.graph_models[modelId].source={...source,content_sha256:'wrong'},
    p=>p.quantum_attack_comparison.estimates=[],
  ]) {
    const data=packet();mutate(data);const invalid=await boot(data);
    assert.equal(chart(invalid).querySelectorAll('.chart-point').length,0);
    assert.notEqual(vm.runInContext('state.overviewMetrics.security',invalid.sandbox),'quantum');
    invalid.$('[data-overview-metric="quantum"]').click();await flush();
    assert.equal(chart(invalid).querySelectorAll('.chart-point').length,0);
    assert.match(chart(invalid).textContent,/No quantum attack estimate available/);
  }
  const legacy={...scheme,id:'legacy-quantum',security_references:{format:'crucible-security-references-v1',scheme_id:'legacy-quantum',version:'7',metrics:{
    quantum:{models:[{id:'core-svp',label:'Legacy lattice estimate',unit:'log2 modeled lattice work'}],estimates:[{profile_id:'p1',model_id:'core-svp',bits:128}]}}}};
  app.sandbox.installNavigation({schemes:[scheme,legacy]});
  await app.navigate('#scheme/legacy-quantum/7');await flush();
  assert.equal(app.$('[data-overview-metric="quantum"]').hidden,false);
  assert.equal(vm.runInContext('state.overviewMetrics.security',app.sandbox),'ram','A quantum selection must not carry over to a scheme without Toffoli estimates');
  console.log('PASS quantum units, qubits, exact source links, cached interaction and fail-closed evidence');
})().catch(error=>{console.error(error);process.exitCode=1;});
