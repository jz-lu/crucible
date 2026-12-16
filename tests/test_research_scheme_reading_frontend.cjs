'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {createApp} = require('./frontend-dom.cjs');
const read = name => JSON.parse(fs.readFileSync(path.join(__dirname, '..', name), 'utf8'));

(async () => {
  const app = await createApp({schemes:[], hash:'#about'});
  const api = vm.runInContext('({overviewParameterLabel, overviewParameterFacts, overviewExchange, overviewAssumptionGuide, overviewAssumptionDefinition, overviewAssumptionUse})', app.sandbox);
  const cs = read('crucible/data/csidh_profiles.json');
  const mr = read('web/map/catalogue.json').schemes.find(row=>row.id==='mr39').parameter_table.rows;
  const qf = read('scripts/qfesta/settings.json');
  const fieldBits = p => BigInt(p).toString(2).length;
  const families = [
    ['mr39','mr39-ladder-v1', mr.map(([m,k,h,basis_attempts])=>({m,k,h,radius:16,basis_attempts})), '9 × 9 binary matrices', '81 × 81 binary matrices'],
    ['csidh-kem','csidh-action-v1',cs.profiles.map(row=>({
      n:row.n, field_bits:fieldBits(row.p), coefficient_bytes:Math.ceil(fieldBits(row.p)/8),
      primes:[...cs.prefix.slice(0,row.n-1),row.last_prime], exponent_bound:5
    })), '11 primes · 44-bit field', '74 primes · 511-bit field'],
    ['qfesta-kem','qfesta-split-v1', qf.map(row=>({
      scale:row.scale, field_bits:fieldBits(row.p), message_bits:row.a-2,
      binary_steps:row.a, ternary_steps:row.b1+row.b2
    })), 't = 10 · 44-bit prime','t = 128 · 398-bit prime']
  ];
  const workspace = read('web/map/notes.json');
  const bindings = read('crucible/data/scheme_note_bindings.json');
  for (const [id,version,values,first,last] of families) {
    const scheme = {id,version}, release = bindings.releases.find(s=>s.scheme_id===id && s.version===version);
    const editions = workspace.notes.find(n=>'curated:'+n.id===release.note.id).revisions;
    const note = editions.at(-1);
    // Follow the latest edition in the published corpus. Its numbering and
    // the observed argument links must agree with the release binding.
    assert.equal(note.revision,editions.length);
    assert.equal(release.note.revision,note.revision);
    const guide = api.overviewExchange(scheme);
    assert.equal(guide.steps.length,3);
    assert.equal(api.overviewExchange({id,version:'future'}),null);
    const labels = values.map(parameters=>{
      const profile = {parameters};
      const facts = api.overviewParameterFacts(scheme,profile);
      assert.equal(facts.length,5);
      for (const [name,value] of facts) {
        assert.ok(name && value);
        assert.doesNotMatch(value,/undefined|null|\[object|[a-f0-9]{48}/);
      }
      return api.overviewParameterLabel(scheme,profile);
    });
    assert.equal(labels[0],first);
    assert.equal(labels.at(-1),last);
    assert.equal(new Set(labels).size,values.length);
    for (const category of ['correctness','security']) {
      const current = note.arguments.find(row=>row.id==='scheme-'+category);
      assert.ok(current?.dependencies.length);
      const source = {...release.note, argument:current.id};
      for (const dep of current.dependencies) {
        const statementId = dep.statement.statement_id;
        const linked = {...release.note, statement:statementId};
        const use = {statement:{id:statementId, source:linked, definition:'Current definition'}, use:'Current application'};
        const key = api.overviewAssumptionGuide(scheme,category,{source},use);
        assert.ok(key?.titles[statementId], id+'/'+category+'/'+statementId);
        if (statementId==='bounded-sampling') {
          for(const [i,parameters] of values.entries()){
            const profile={profile_id:'qfesta-t'+parameters.scale,parameters};
            const text=api.overviewAssumptionUse(scheme,category,{source},use,profile);
            assert.match(text,/2,097,152 tries.*one in 16,384/);
            assert.match(text,i<11?/Integer counts prove this lower bound.*both/:i<20?/proved for key generation and still assumed for encryption/:/assumption for both/);
            assert.equal(api.overviewAssumptionUse(scheme,category,{source},use,{...profile,profile_id:'different'}),text.split('\n\n')[0]);
            assert.equal(api.overviewAssumptionUse(scheme,category,{source:{...source,revision:99}},use,profile),'Current application');
          }
        }
        if (category==='security') {
          const explanation=api.overviewAssumptionDefinition(key,use);
          const application=api.overviewAssumptionUse(scheme,category,{source},use);
          assert.notEqual(explanation,application);
          if (statementId === 'hash-model' || statementId === 'transcript-hash')
            assert.match(application,/random-function model/);
          if (statementId === 'hidden-number') {
            assert.match(application,/unmasked image/);
            assert.match(explanation,/public points[\s\S]*private isogeny/);
            assert.ok(explanation.includes('X=\\phi(P)') && explanation.includes('Y=\\phi(Q)'));
            assert.ok(explanation.includes('uX,u^{-1}Y') && explanation.includes('e(X,Y)'));
            assert.match(explanation,/unmasked images private/);
            assert.match(application,/derives both maps from his message/);
            assert.match(application,/power-of-two order/);
          }
          assert.match(application,{
            'shared-support': /Transposing/, 'seed-expansion': /reconstruct the checks/,
            'joint-curve': /only missing input/, 'hash-model': /shared curve/,
            'hidden-number': /private key to combine/, 'transcript-hash': /ciphertext/
          }[statementId]);
          const other={source:{...source,content_sha256:'0'.repeat(64)}};
          assert.equal(api.overviewAssumptionDefinition(api.overviewAssumptionGuide(scheme,category,other,use),use),'Current definition');
          assert.equal(api.overviewAssumptionUse(scheme,category,other,use),'Current application');
          assert.doesNotMatch(application,/\b(you|your|imagine|suppose|level\s+\d+)\b/i);
          assert.ok(application.split(/\s+/).length<=80);
          const property={
            'shared-support': /modulo two[\s\S]*mapsto 0[\s\S]*mapsto 1[\s\S]*row of 39 bits[\s\S]*coin flips/, 'seed-expansion': /SHAKE256/,
            'joint-curve': /A\(B\(E\)\)=B\(A\(E\)\)/, 'hash-model': /SHA3-256/,
            'hidden-number': /Weil pairing/, 'transcript-hash': /SHAKE256/
          }[statementId];
          assert.doesNotMatch(explanation,/\b(you|your|imagine|suppose|level\s+\d+)\b/i);
          assert.match(explanation,property,'Give the reader a concrete example of '+statementId);
          assert.ok(explanation.split(/\s+/).length<=80,'The assumption should fit in a short paragraph');
        }
        assert.equal(api.overviewAssumptionGuide(scheme,category,{source:{...source,content_sha256:'0'.repeat(64)}},use),null);
        linked.revision -= 1;
        assert.equal(api.overviewAssumptionGuide(scheme,category,{source},use),null);
      }
    }
  }
  const fallback = api.overviewParameterFacts({id:'mr39',version:'future'},{parameters:{label:'Other',count:3}});
  assert.equal(JSON.stringify(fallback),JSON.stringify([['label','Other'],['count',3]]));
  console.log('PASS Distinct level labels, readable parameter rows and exact assumption links for all three research schemes');
})().catch(error=>{console.error(error);process.exitCode=1;});
