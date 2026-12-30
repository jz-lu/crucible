const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {createRequire} = require('node:module');
const harnessPath = path.join(__dirname, 'frontend-dom.cjs');
const helper = {module:{exports:{}}, require:createRequire(harnessPath), __dirname, console};
vm.runInNewContext(fs.readFileSync(harnessPath, 'utf8') + '\nmodule.exports.parseHTML = parseHTML;', helper);
const document = helper.module.exports.parseHTML(fs.readFileSync(path.join(__dirname, '../web/map/index.html'), 'utf8'));
const listeners = new Map();
const scrolls=[];let reducedMotion=false,mapHeight=400;
document.querySelector('#landscape').getBoundingClientRect=()=>({top:500,height:mapHeight});
const sandbox = {innerHeight:800,scrollY:0,scrollTo:options=>scrolls.push(options),matchMedia:()=>({matches:reducedMotion}),document, URL, URLSearchParams, console, setTimeout, clearTimeout,
  location:{replace:() => {throw Error('Embedded map must not navigate the page');}},
  addEventListener:(name, fn) => listeners.set(name, fn),
  removeEventListener:(name, fn) => {if(listeners.get(name) === fn)listeners.delete(name);}};
sandbox.window = sandbox; document.defaultView = sandbox;
document.getElementById = () => null; // The document shell has no map; this root stands in for its shadow tree.
document.removeEventListener = (name, fn) => document.listeners.set(name, (document.listeners.get(name)||[]).filter(item => item !== fn));
vm.createContext(sandbox);
for (const file of ['catalogue.js', 'note-ui.js', 'map-views.js', 'app.js'])
  vm.runInContext(fs.readFileSync(path.join(__dirname, '../web/map', file), 'utf8'), sandbox, {filename:file});
const controller = sandbox.CrucibleResearchMap.mount(document, {currentReleases:() => [{id:'ml-kem', version:'registered-current'}]});
const $ = selector => document.querySelector(selector);
for (const width of [280,360,800]) {
  let previous = 0;
  for (const count of [1,3,6,16,17,24,40]) {
    const members = Array.from({length:count},(_,i)=>({id:'growth-'+i}));
    const layout = sandbox.LandscapeViews.regionGeometry(members,width,[],new Set(members.slice(0,3).map(s=>s.id)));
    assert.ok(layout.height >= previous,'Growing a category must not shrink its field');
    if(count<=6)assert.ok(layout.height<300,'Small categories remain compact');
    assert.equal(layout.positions.length,count);
    for(const point of layout.positions)assert.ok(Number.isFinite(point.x)&&point.x>=0&&point.x<=width&&point.y>=0&&point.y<=layout.height);
    previous = layout.height;
  }
}
controller.show();
const codeSchemes = sandbox.CRUCIBLE_LANDSCAPE.schemes.filter(s => ['mr39','hqc','classic-mceliece'].includes(s.id));
const comparisonEdges = sandbox.CRUCIBLE_LANDSCAPE.relationships.filter(edge => codeSchemes.some(s => s.id === edge.from));
const originalPair = codeSchemes.filter(s => s.id !== 'mr39');
for (const available of [[],['hqc'],['classic-mceliece'],['hqc','classic-mceliece']]) {
  const challenges = new Set(available);
  const original = sandbox.LandscapeViews.regionGeometry(originalPair,320,comparisonEdges,challenges);
  const layout = sandbox.LandscapeViews.regionGeometry(codeSchemes,320,comparisonEdges,challenges);
  assert.equal(layout.height,original.height);
  for (const [i, scheme] of originalPair.entries()) {
    assert.deepEqual(layout.positions[codeSchemes.indexOf(scheme)],original.positions[i]);
  }
  const candidate = layout.positions[codeSchemes.findIndex(s => s.id === 'mr39')];
  const hqc = layout.positions[codeSchemes.findIndex(s => s.id === 'hqc')];
  assert.equal(candidate.x,hqc.x);
  assert.ok(candidate.y >= Math.max(...original.positions.map(p => p.y)) + 40);
  assert.ok(candidate.y <= layout.height - 13);
}
assert.equal($('#map-count').textContent, '13 KEMs');
assert.equal($('.region-board').dataset.regions, '3');
for (const [id, profile] of [['ekem','0x38'],['shannonkem','b7']]) {
  $('[data-scheme="'+id+'"]').click();
  const card = $('#mobile-inspector');
  assert.equal(card.querySelector('tbody').querySelector('th').textContent, profile);
  assert.equal(card.querySelector('.parameter-toggle').textContent.replace(/\s/g, ' '),
    'Public key and ciphertext sizes (' + (id === 'shannonkem' ? '3 profiles' : '1 profile') + ')');
  assert.equal(card.querySelectorAll('.detail-summary').length, 1);
  const entry = sandbox.CRUCIBLE_LANDSCAPE.schemes.find(s => s.id === id);
  assert.equal(card.querySelector('.detail-summary').textContent, entry.introduction || entry.summary);
  const credits = card.querySelector('.map-credits');
  assert.match(credits.textContent, /KEM proposed by Claude \(Anthropic\).*Map nomination by countableclouds/);
  const [design, nomination] = credits.querySelectorAll('a');
  assert.ok(design.href.includes(id === 'ekem' ? '/000028-ekem-' : '/000021-shannonkem-'));
  assert.equal(nomination.href, card.querySelector('.detail-actions').querySelector('a').href);
  // The benchmark is a reading link. It gives neither design nor release credit.
  const benchmarks = [...card.querySelector('.map-sources').querySelectorAll('a')]
    .filter(link => link.textContent.includes('Apple M3 Max'));
  assert.equal(benchmarks.length, id === 'shannonkem' ? 1 : 0);
  if (benchmarks.length) {
    assert.equal(benchmarks[0].textContent, 'Apple M3 Max timings for a fresh exchange · jzlu');
    assert.equal(benchmarks[0].href, 'https://crucible.fail/#notebook?note=a96841bb-e90a-462f-931b-012278ee3a58&revision=1&sha256=0291a78f4fd9ba9dcf4226c30e2b52ca8f35f02b7f494eed20420288a52fc13d');
    assert.doesNotMatch(credits.textContent, /jzlu|Reference code by/);
  }
  assert.ok(card.querySelector('.map-sources').textContent.includes(id === 'ekem' ? 'Zhang and Zhang' : 'Alekhnovich'));
  assert.equal(card.querySelector('.map-explanation'), null);
  assert.ok(!card.querySelector('.map-parameters').open);
  assert.equal(card.querySelector('.scheme-action'), null);
  assert.match(card.querySelector('.detail-actions').querySelector('a').href,/&revision=1&sha256=[a-f0-9]{64}$/);
  $('#close-details').click();
}
function searchMap(query) {
  $('#search').value = query;
  $('#search').dispatchEvent({type:'input'});
}
for (const [query,id] of [['b7','shannonkem'],['0x38','ekem'],['single-instance passive','mr39']]) {
  searchMap(query);
  assert.equal($('#map-count').textContent,'1 KEM');
  assert.ok($('[data-scheme="'+id+'"]').classList.contains('is-result'));
}
searchMap('');
assert.equal($('[data-scheme="shannonkem"]').querySelector('.map-label').textContent,'ShannonKEM');
$('[data-scheme="csidh-kem"]').click();
const csidhCard = $('#mobile-inspector');
assert.match(csidhCard.querySelector('.map-credits').textContent,/Proposed by christine.*Reference code by jzlu/);
assert.equal(csidhCard.querySelector('.scheme-action'),null);
assert.equal(csidhCard.querySelector('.parameter-toggle').textContent,'View candidate parameters');
const csidhPin = sandbox.CRUCIBLE_LANDSCAPE.schemes.find(s=>s.id==='csidh-kem').note_ref;
assert.equal(csidhCard.querySelector('.detail-actions').querySelector('a').href,'#notebook?'+new URLSearchParams({note:'curated:research-csidh-kem',revision:5,sha256:csidhPin.content_sha256}));
assert.equal(csidhCard.querySelector('.map-credits').querySelector('a').href,'https://crucible.fail/#notebook?note=1bf126fd-f268-4511-a551-12a71e9ef087&revision=2&sha256=2dd2a4f68608575a3891ac79d19faf115aa0b26111e21070168d9285cbd97434');
assert.equal(csidhCard.querySelector('.map-review').querySelectorAll('.contributed-note').length,2);
assert.equal(csidhCard.querySelector('.map-review').querySelectorAll('.spec-passage').length,3);
assert.equal(csidhCard.querySelector('tbody').querySelectorAll('tr').length,10);
assert.match(csidhCard.querySelector('.related-button').textContent,/Acting on curves or on points/);
$('#close-details').click();
$('[data-scheme="mr39"]').click();
const mr39Card = $('#mobile-inspector');
const mr39Links = mr39Card.querySelector('.detail-actions').querySelectorAll('a');
assert.deepEqual(Array.from(mr39Links, a => a.textContent), ['Read research note']);
assert.equal(mr39Links[0].href, 'https://crucible.fail/#notebook?note=ef21a064-86f9-4105-873b-38e2dc921c2b&revision=4&sha256=53453926a25edf75c1c28678487ff5a7b4d04c6f759ba789805c8dbc3df2e367');
const mr39Rows = mr39Card.querySelector('tbody').querySelectorAll('tr');
assert.equal(mr39Rows.length, 10);
assert.deepEqual(Array.from(mr39Rows[0].querySelectorAll('td'), cell => cell.textContent), ['9','39','42','26','245','389']);
assert.deepEqual(Array.from(mr39Rows[9].querySelectorAll('td'), cell => cell.textContent), ['81','3201','3360','2','16420','15803']);
$('#close-details').click();
for (const id of ['saber','ntru','ntrulpr','bike','rqc'])
  assert.equal($('[data-scheme="'+id+'"]'),null,'An archived description cannot leave an active map point');
assert.equal(document.querySelectorAll('button[data-view]').length, 0);
assert.ok($('.region-board'));
$('#challenges-only').click();
assert.equal($('#map-count').textContent, '1 KEM');
assert.equal($('.region-board').dataset.regions, '1');
assert.equal($('[data-scheme="shannonkem"]'),null);
assert.equal(scrolls.at(-1).top,300);assert.equal(scrolls.at(-1).behavior,'smooth');
mapHeight=1000;reducedMotion=true;$('#challenges-only').click();$('#challenges-only').click();
assert.equal(scrolls.at(-1).top,476);assert.equal(scrolls.at(-1).behavior,'instant');
$('[data-scheme="ml-kem"]').click();
assert.equal($('#mobile-details').open, true);
assert.deepEqual(Array.from($('#mobile-inspector').querySelector('.detail-actions').querySelectorAll('a'), n => n.textContent),
  ['Open scheme', 'Read research note']);
assert.equal($('#mobile-inspector').querySelector('.scheme-action').href, '#scheme/ml-kem/registered-current');
assert.equal($('#mobile-inspector').querySelector('.parameter-toggle'),null);
assert.equal($('#mobile-inspector').querySelectorAll('.map-parameters').length, 0);
assert.equal($('#mobile-inspector').querySelector('.map-review').querySelector('summary').textContent, 'Implementation notes');
assert.equal($('#mobile-inspector').querySelector('.map-sources').querySelector('summary').textContent, 'Research sources');
assert.equal($('#mobile-inspector').querySelectorAll('.detail-section').length, 0);
const noteLink=Array.from($('#mobile-inspector').querySelectorAll('a')).find(link => link.textContent === 'Read research note');
const pin=sandbox.CRUCIBLE_LANDSCAPE.schemes.find(s=>s.id==='ml-kem').note_ref;
assert.equal(noteLink.href,'#notebook?'+new URLSearchParams({note:'curated:'+pin.note_id,revision:pin.revision,sha256:pin.content_sha256}));
const follow={type:'click',target:noteLink,bubbles:true};noteLink.dispatchEvent(follow);
assert.equal(follow.defaultPrevented,undefined,'The shell owns normal note navigation');
assert.equal($('#mobile-detail-title').textContent, 'Scheme');
assert.equal(sandbox.CRUCIBLE_NOTES,undefined,'A note link requires no legacy body bundle');
assert.equal($('#mobile-details').open, true);
controller.hide(); controller.show();
assert.equal($('#map-count').textContent, '1 KEM', 'Collection survives hiding the map');
$('#challenges-only').click();
$('#search').value = 'FrodoKEM'; $('#search').dispatchEvent({type:'input'});
assert.equal($('#map-count').textContent, '1 KEM');
$('[data-scheme="frodokem"]').click();
assert.deepEqual(Array.from($('#mobile-inspector').querySelector('.detail-actions').querySelectorAll('a'), n => n.textContent), ['Read research note']);
controller.hide(); controller.show();
assert.equal($('#search').value, 'FrodoKEM');
assert.equal($('#map-count').textContent, '1 KEM');
controller.destroy();
assert.equal(listeners.size, 0);
console.log('PASS Regions map using current challenge identities, exact ordinary note link, retained filters, viewport centering/reduced motion and lifecycle cleanup');

const redirectSource = fs.readFileSync(path.join(__dirname, '../web/map/notes.js'), 'utf8');
for (const [hash, target] of [
  ['#note/landscape-ml-kem/1', '/#notebook?note=curated%3Alandscape-ml-kem&revision=1'],
  ['#note/display-evidence-frodokem-anchor-research-v3/3', '/#notebook?note=curated%3Adisplay-evidence-frodokem-anchor-research-v3&revision=3'],
  ['#tag/plain-lwe', '/#notebook?tag=plain-lwe'],
  ['', '/#notebook'], ['#note/research-frodokem/0', '/#notebook'],
  ['#note/%ZZ/1', '/#notebook'], ['#note/research-frodokem/1/extra', '/#notebook']
]) {
  let destination;
  vm.runInNewContext(redirectSource, {URLSearchParams, location:{hash, replace:value=>{destination=value;}}});
  assert.equal(destination,target,'An old bookmark preserves its revision without selecting a replacement');
}
const redirectPage = fs.readFileSync(path.join(__dirname, '../web/map/notes.html'),'utf8');
assert.doesNotMatch(redirectPage,/notes-data\.js|catalogue\.js|id="note-reader"/);
console.log('PASS historical note bookmarks use the ordinary reader without downloading a second corpus');

(async () => {
  let releases=[], linkRead, linkCalls=0;
  const linked = sandbox.CrucibleResearchMap.mount(document, {currentReleases:()=>releases,
    loadReleases:()=>{linkCalls++;return new Promise((resolve,reject)=>{linkRead={resolve,reject};});}});
  linked.show();$('[data-scheme="ml-kem"]').click();await new Promise(setImmediate);
  const readLink=$('#mobile-inspector').querySelector('a');readLink.focus();
  releases=[{id:'ml-kem',version:'current-live'}];linkRead.resolve();await new Promise(setImmediate);
  assert.equal($('#mobile-inspector').querySelector('.scheme-action').href,'#scheme/ml-kem/current-live');
  assert.equal(document.activeElement,readLink,'Updating links keeps the focused research-note link');
  releases=[];$('[data-scheme="ml-kem"]').click();await new Promise(setImmediate);
  linkRead.reject(new Error('Unavailable'));await new Promise(setImmediate);
  const retry=$('.map-links-retry'),before=linkCalls;retry.click();retry.click();await new Promise(setImmediate);
  assert.equal(linkCalls,before+1,'Repeated retry clicks share one read');
  linked.hide();
  releases=[{id:'ml-kem',version:'late-live'}];linkRead.resolve();await new Promise(setImmediate);
  assert.equal($('#mobile-details').open,false,'Late metadata cannot reopen a map left for the note reader');
  assert.equal($('#mobile-inspector').querySelector('.scheme-action'),null);
  linked.show();
  for (const admitted of [true, false]) {
    releases = [{id:'mr39', version:'mr39-ladder-v1', generation_admission:{
      admitted, reason:admitted ? null : 'release_not_admitted'}}];
    $('[data-scheme="mr39"]').click(); await new Promise(setImmediate);
    linkRead.resolve(); await new Promise(setImmediate);
    const action = $('#mobile-inspector').querySelector('.scheme-action');
    assert.equal(action.href,'#scheme/mr39/mr39-ladder-v1');
    assert.equal($('#mobile-inspector').querySelector('.map-parameters'),null);
    assert.equal(Boolean($('#mobile-inspector').querySelector('.challenge-policy')), !admitted);
    assert.equal($('[data-scheme="mr39"]').classList.contains('has-challenge'), admitted);
    $('#close-details').click();
  }
  // A release can arrive while the user is reading a map-only card.
  releases=[]; $('[data-scheme="csidh-kem"]').click(); await new Promise(setImmediate);
  assert.ok($('#mobile-inspector').querySelector('.parameter-toggle'));
  releases=[{id:'csidh-kem', version:'future'}]; linkRead.resolve(); await new Promise(setImmediate);
  assert.equal($('#mobile-inspector').querySelector('.scheme-action').href,'#scheme/csidh-kem/future');
  assert.equal($('#mobile-inspector').querySelector('.map-parameters'),null);
  assert.equal($('#mobile-inspector').querySelector('.parameter-toggle'),null);
  assert.ok($('#mobile-inspector').querySelector('.map-review'));
  linked.destroy();
  console.log('PASS small map-link reads preserve focus, retry once, and cannot replace a later popup');
  const map = $('#landscape');
  let notifyResize, observed, disconnected = 0;
  sandbox.ResizeObserver = class {
    constructor(callback) { notifyResize = callback; }
    observe(node) { observed = node; }
    disconnect() { disconnected++; }
  };
  map.clientWidth = 350;
  const responsive = sandbox.CrucibleResearchMap.mount(document);
  responsive.show();
  assert.equal(observed, map);
  assert.equal(listeners.has('resize'), false, 'One container observer owns modern resize updates');
  const viewWidth = () => Number($('.region-board').dataset.width);
  assert.equal(viewWidth(), 350);
  const mobileSVG = $('.region-board');
  map.clientWidth = 1048;
  notifyResize();
  assert.equal(viewWidth(), 1048, 'Desktop geometry is ready before the observer returns, without a trailing timer');
  assert.notEqual($('.region-board'), mobileSVG);
  const desktopSVG = $('.region-board');
  notifyResize();
  assert.equal($('.region-board'), desktopSVG, 'Height-only observations cannot create a render loop');
  responsive.hide(); map.clientWidth = 680; notifyResize();
  assert.equal($('.region-board'), desktopSVG, 'A hidden map does not rebuild on resize');
  responsive.show();
  assert.equal(viewWidth(), 680, 'Returning uses the actual new container width');
  const resumedSVG = $('.region-board');
  responsive.destroy(); map.clientWidth = 390; notifyResize();
  assert.equal(disconnected, 1);
  assert.equal($('.region-board'), resumedSVG, 'A late observation cannot render after destroy');
  assert.equal(listeners.size, 0);
  delete sandbox.ResizeObserver;

  const fallback = sandbox.CrucibleResearchMap.mount(document);
  fallback.show();
  const resize = listeners.get('resize');
  assert.equal(typeof resize, 'function');
  map.clientWidth = 1100; resize();
  assert.equal(viewWidth(), 1100, 'The no-observer fallback also updates geometry');
  const fallbackSVG = $('.region-board');
  fallback.hide(); map.clientWidth = 390; resize();
  assert.equal($('.region-board'), fallbackSVG);
  fallback.destroy(); resize();
  assert.equal($('.region-board'), fallbackSVG);
  assert.equal(listeners.size, 0, 'Fallback listener is removed with its controller');
  console.log('PASS before-paint map reflow, stable width, hidden/destroyed ownership and fallback cleanup');
})().catch(error=>{console.error(error);process.exitCode=1;});
