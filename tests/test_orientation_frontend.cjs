// Isolated tour controller: navigation is a callback; no application/network runs.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {parseHTML} = require('./frontend-dom.cjs');
const source = fs.readFileSync(path.join(__dirname, '../web/orientation.js'), 'utf8');
const stages = [
  {route:'#challenge', target:'.catalogue-heading', title:'Find a scheme', body:'Browse the schemes.'},
  {route:'#notebook', target:'.nb-heading', title:'Read the evidence', body:'Inspect an existing note.'},
  {route:'#bounties', target:'.bty-heading', title:'Find a task', body:'Read an open research task.'},
  {route:'#activity?kind=notes', target:'.activity-tabs', title:'Follow your work', body:'Find your notes and their status.'},
];

function harness({identity='researcher:one', steps=stages, targets=true, navigate,features=null,initialHash='#home',animationFrames=false,journey=false}={}) {
  const document = parseHTML('<body><button id="launcher">Take a tour</button><main><h1>Current page</h1><button id="site-action">Publish</button></main></body>');
  const prototype = Object.getPrototypeOf(document);
  prototype.removeEventListener = function(type, callback) { this.listeners.set(type, (this.listeners.get(type) || []).filter(item => item !== callback)); };
  prototype.hasAttribute = function(name) { return this.getAttribute(name) !== null; };
  prototype.getClientRects = function() { return this.isConnected && !this.closest('[hidden]') ? [this.getBoundingClientRect()] : []; };
  prototype.getBoundingClientRect = function() { return this.rect || {left:20, top:120, right:400, bottom:180, width:380, height:60}; };
  const listeners = new Map(), timers = new Map(), observers = new Set(), frames = [];
  let currentIdentity = identity, hash = initialHash, timerId = 0, siteActions = 0;
  const window = {
    innerWidth:1200, innerHeight:800,
    addEventListener(type, callback) { if (!listeners.has(type)) listeners.set(type, new Set()); listeners.get(type).add(callback); },
    removeEventListener(type, callback) { listeners.get(type)?.delete(callback); },
    dispatch(type) { for (const callback of [...(listeners.get(type) || [])]) callback({type}); },
    getComputedStyle() { return {visibility:'visible'}; },
    setTimeout(callback, delay) { timers.set(++timerId, {callback, delay}); return timerId; },
    clearTimeout(id) { timers.delete(id); },
  };
  if(animationFrames) window.requestAnimationFrame=callback=>frames.push(callback);
  window.location = {get hash() { return hash; }, set hash(value) { hash=value; window.dispatch('hashchange'); }};
  document.defaultView = window;
  const calls = [], layouts = [], stops = [], launcher = document.querySelector('#launcher');
  document.querySelector('#site-action').addEventListener('click', () => siteActions++);
  const addTarget = (selector, rect) => { const element=document.createElement('h2'); element.className=selector.slice(1); element.textContent='Existing page content'; element.rect=rect; document.querySelector('main').append(element); return element; };
  if (targets) for (const stage of stages) addTarget(stage.target);
  const sandbox = {window, document, MutationObserver:class {
    constructor(callback) { this.callback=callback; }
    observe() { observers.add(this); }
    disconnect() { observers.delete(this); }
  }, fetch() { throw Error('The tour must never request data'); }};
  vm.runInNewContext(source, sandbox, {filename:'orientation.js'});
  const presentation={create:()=>{const svg=document.createElement('svg');svg.className='guide-overlay';return svg;},place:value=>{layouts.push(value);if(value.minimized)value.overlay.setAttribute('hidden','');else value.overlay.removeAttribute('hidden');}};
  const controller = window.CrucibleOrientation.create({launcher,presentation,onStop:reason=>stops.push(reason),context:()=>currentIdentity, steps:route=>features?steps.filter(step=>step.route===(route||hash)):steps,journey:journey?()=>({steps,total:steps.length}):undefined,overview:features?()=>features:undefined,isHome:()=>hash==='#home',allowedRoute:features?route=>stages.some(step=>step.route===route)||route===hash:undefined,navigate:route=>{calls.push(route); if (navigate) navigate(route, window); else window.location.hash=route;}});
  return {controller, window, document, calls, layouts, stops, timers, observers, launcher, listeners, addTarget,
    setIdentity(value) { currentIdentity=value; },
    mutate() { for (const observer of [...observers]) observer.callback(); },
    expire() { for (const [id, timer] of [...timers]) { timers.delete(id); timer.callback(); } },
    frame() { for(const callback of frames.splice(0)) callback(); },
    siteActions:()=>siteActions,
    dialog:()=>document.querySelector('.orientation-tour'),
    button(label) { return document.querySelector('.orientation-card').querySelectorAll('button').find(button=>button.textContent===label||button.getAttribute('aria-label')===label); },
  };
}
let passed=0;
function test(name,run){run();console.log('PASS '+name);passed++;}
const closed=app=>{assert.equal(app.dialog(),null);assert.equal(app.document.querySelector('.orientation-card'),null);assert.equal(app.observers.size,0);assert.equal(app.timers.size,0);for(const callbacks of app.listeners.values())assert.equal(callbacks.size,0);};

test('creation is inert and an explicit tour follows only its four read routes',()=>{
 const app=harness();assert.equal(app.dialog(),null);assert.deepEqual(app.calls,[]);
 assert.equal(app.controller.start(),true);assert.equal(app.controller.start(),false);assert.equal(app.button('Back').disabled,true);
 app.button('Next').click();app.button('Back').click();app.button('Next').click();app.button('Next').click();app.button('Next').click();
 assert.equal(app.document.querySelector('.orientation-progress').textContent,'4 / 4');app.button('Finish').click();closed(app);
 assert.deepEqual(app.calls,['#challenge','#notebook','#challenge','#notebook','#bounties','#activity?kind=notes']);
 assert.equal(app.window.location.hash,'#activity?kind=notes');assert.equal(app.siteActions(),0);assert.deepEqual(app.stops,['complete']);
});

test('no account, an existing editor or an action route prevents start',()=>{
 const anonymous=harness({identity:null});assert.equal(anonymous.controller.start(),false);assert.deepEqual(anonymous.calls,[]);
 const busy=harness(),other=busy.document.createElement('dialog');busy.document.body.append(other);other.showModal();
 assert.equal(busy.controller.start(),false);other.close();assert.equal(busy.controller.start(),true);busy.controller.cancel();
 for(const route of ['#notebook?compose=proposal','#bounties?compose=bounty','https://outside.invalid/']){
  const invalid=harness({steps:[{...stages[0],route}]});assert.equal(invalid.controller.start(),false);assert.deepEqual(invalid.calls,[]);
 }
});

test('the guide labels its title and body and keeps copied text inert',()=>{
 const app=harness({steps:[{...stages[0],title:'<img src=x>',body:'<script>publish()</script>'}]});app.controller.start();
 const title=app.document.querySelector('.orientation-title'),body=app.document.querySelector('.orientation-body');
 assert.equal(title.textContent,'<img src=x>');assert.equal(body.textContent,'<script>publish()</script>');assert.equal(app.document.querySelector('img'),null);
 assert.equal(app.dialog().getAttribute('aria-labelledby'),title.id);assert.equal(app.dialog().getAttribute('aria-describedby'),body.id);
 assert.equal(app.document.activeElement,title);assert.equal(app.button('Exit guide').textContent,'×');app.controller.cancel();closed(app);
});

test('the cross, native close and explicit cancellation exit and clean up once',()=>{
 for(const action of ['cross','native','cancel']){
  const app=harness();app.controller.start();
  if(action==='cross')app.button('Exit guide').click();if(action==='native')app.dialog().close();if(action==='cancel')app.controller.cancel();
  app.controller.cancel();closed(app);assert.deepEqual(app.calls,['#challenge']);assert.equal(app.document.activeElement,app.launcher);assert.deepEqual(app.stops,['close']);
 }
});

test('Hide guide and Escape minimize without ending progress',()=>{
 for(const action of ['button','escape']){
  const app=harness();app.controller.start();app.button('Next').click();
  if(action==='button')app.button('Hide guide').click();
  if(action==='escape'){const event={type:'cancel'};app.dialog().dispatchEvent(event);assert.equal(event.defaultPrevented,true);}
  assert.equal(app.dialog().open,false);assert.ok(app.document.querySelector('.orientation-card').classList.contains('is-minimized'));assert.deepEqual(app.stops,[]);
  assert.equal(app.observers.size,0);assert.equal(app.timers.size,0);assert.equal(app.layouts.at(-1).minimized,true);
  app.window.location.hash='#challenge';assert.ok(app.dialog());app.button('Continue guide').click();
  assert.equal(app.dialog().open,true);assert.equal(app.window.location.hash,'#notebook');assert.equal(app.document.querySelector('.orientation-progress').textContent,'2 / 4');
  app.button('Hide guide').click();app.button('Exit guide').click();closed(app);assert.equal(app.siteActions(),0);
 }
});

test('ordinary page and backdrop clicks leave the nonmodal guide open',()=>{
 const app=harness();app.controller.start();app.button('Next').click();
 app.dialog().dispatchEvent({type:'click'});
 app.document.dispatchEvent({type:'click',target:app.document.body});
 app.document.querySelector('#site-action').click();
 assert.equal(app.siteActions(),1);assert.equal(app.dialog().open,true);
 assert.equal(app.document.querySelector('.orientation-card').classList.contains('is-minimized'),false);
 assert.equal(app.document.querySelector('.orientation-progress').textContent,'2 / 4');
 app.controller.cancel();closed(app);
});

test('a forwarded guide action does not immediately dismiss the prompt it opens',()=>{
 const app=harness({steps:[{...stages[0],body:'**Open prompt**',links:{'Open prompt':'#site-action'}}]});
 let promptOpen=false,outsideClicks=0;
 const action=app.document.querySelector('#site-action');
 action.addEventListener('click',()=>{promptOpen=true;});
 app.document.addEventListener('click',event=>{
  if(event.target!==action){promptOpen=false;outsideClicks++;}
 });
 app.controller.start();
 app.document.querySelector('.orientation-inline-link').click();
 assert.equal(app.siteActions(),1);assert.equal(promptOpen,true);assert.equal(outsideClicks,0);
 assert.ok(app.document.querySelector('.orientation-card').classList.contains('is-minimized'));
 app.controller.cancel();closed(app);
});

test('a minimized guide cannot open above a new editing dialog',()=>{
 const app=harness();app.controller.start();app.controller.minimize();const calls=app.calls.length;
 const editor=app.document.createElement('dialog');app.document.body.append(editor);editor.showModal();
 assert.equal(app.controller.start(),false);assert.equal(app.calls.length,calls);assert.equal(app.dialog().open,false);
 editor.close();assert.equal(app.controller.start(),true);assert.equal(app.dialog().open,true);app.controller.cancel();closed(app);
});

test('the guide does not trap keyboard navigation inside its controls',()=>{
 const app=harness();app.controller.start();
 const press=(control,shiftKey=false)=>{control.focus();const event={type:'keydown',key:'Tab',shiftKey};app.dialog().dispatchEvent(event);return event;};
 const hide=app.button('Hide guide'),next=app.button('Next'),close=app.button('Exit guide'),title=app.document.querySelector('.orientation-title');
 assert.equal(press(next).defaultPrevented,undefined);
 assert.equal(press(hide,true).defaultPrevented,undefined);
 assert.equal(press(title,true).defaultPrevented,undefined);
 assert.equal(press(close).defaultPrevented,undefined);app.controller.cancel();closed(app);
});

test('session changes and expanded manual navigation retire the tour before another callback',()=>{
 for(const trigger of ['check','next','hash','minimized-session']){
  const app=harness();app.controller.start();
  if(trigger==='hash')app.window.location.hash='#notebook?note=example';
  else {if(trigger==='minimized-session')app.controller.minimize();app.setIdentity('researcher:two');if(trigger==='next')app.button('Next').click();else app.controller.checkContext();}
  closed(app);assert.deepEqual(app.calls,['#challenge']);assert.equal(app.siteActions(),0);
 }
 const failure=harness({navigate:()=>{throw Error('Unavailable');}});assert.equal(failure.controller.start(),false);closed(failure);
});

test('pagehide cancels without moving focus and a hidden launcher falls back to a heading',()=>{
 const app=harness();app.controller.start();const focused=app.document.activeElement;app.window.dispatch('pagehide');closed(app);assert.equal(app.document.activeElement,focused);
 const fallback=harness();fallback.controller.start();fallback.launcher.hidden=true;fallback.controller.cancel();closed(fallback);assert.equal(fallback.document.activeElement,fallback.document.querySelector('h1'));
});

test('late targets use the shared presentation and the target watch is bounded',()=>{
 const app=harness({targets:false});app.controller.start();assert.equal(app.layouts.at(-1).target,null);assert.equal(app.observers.size,1);
 assert.equal([...app.timers.values()][0].delay,8000);const target=app.addTarget('.catalogue-heading');app.mutate();
 assert.equal(app.layouts.at(-1).target,target);assert.ok(target.classList.contains('orientation-target'));
 app.window.dispatch('scroll');assert.equal(app.layouts.at(-1).target,target);app.expire();assert.equal(app.observers.size,1);assert.equal(app.timers.size,0);
 const before=app.layouts.length;app.mutate();assert.equal(app.layouts.length,before+1);
 app.button('Next').click();assert.equal(target.classList.contains('orientation-target'),false);app.controller.cancel();closed(app);
});

test('discovery waits for a slow primary target and retires after it arrives',()=>{
 for(const fallback of [undefined,'#site-action']){
  const app=harness({targets:false,steps:[{...stages[0],fallback},stages[1]]});app.controller.start();
  app.expire();assert.ok(app.observers.size>0);assert.equal(app.timers.size,0);
  const target=app.addTarget('.catalogue-heading');app.mutate();
  assert.equal(app.layouts.at(-1).target,target);assert.ok(target.classList.contains('orientation-target'));
  assert.equal(app.observers.size,1,'Only the target observer remains after discovery');
  app.controller.cancel();closed(app);
 }
 for(const retire of ['minimize','navigation','owner','close']){
  const app=harness({targets:false});app.controller.start();app.expire();
  if(retire==='minimize')app.controller.minimize();
  else if(retire==='navigation')app.window.location.hash='#notebook?note=other';
  else if(retire==='owner'){app.setIdentity('another-reader');app.controller.checkContext();}
  else app.controller.cancel();
  assert.equal(app.observers.size,0);assert.equal(app.timers.size,0);
  const target=app.addTarget('.catalogue-heading');app.mutate();assert.equal(target.classList.contains('orientation-target'),false);
  app.controller.cancel();closed(app);
 }
});

test('a layout callback after scrolling keeps the card still before the scroll event arrives',()=>{
 const app=harness();app.window.scrollX=app.window.scrollY=0;app.controller.start();
 const memory=app.layouts.at(-1).placementMemory;memory.position={x:16,y:400};
 app.window.scrollY=40;app.mutate();
 assert.equal(app.layouts.at(-1).placementMemory,memory);
 assert.equal(memory.stationary,true);
 app.window.dispatch('scroll');assert.equal(memory.stationary,true);
 app.window.innerWidth-=100;app.window.dispatch('resize');assert.equal(memory.stationary,false);
 app.button('Next').click();assert.notEqual(app.layouts.at(-1).placementMemory,memory);
 assert.equal(Boolean(app.layouts.at(-1).placementMemory.stationary),false);
 app.controller.cancel();closed(app);
});

test('a shorter capability-based itinerary omits excluded pages',()=>{
 const app=harness({steps:stages.filter(step=>step.route!=='#bounties')});app.controller.start();app.button('Next').click();app.button('Next').click();
 assert.equal(app.document.querySelector('.orientation-progress').textContent,'3 / 3');app.button('Finish').click();
 assert.deepEqual(app.calls,['#challenge','#notebook','#activity?kind=notes']);closed(app);
});

const features=[{route:'#challenge',title:'Schemes',body:'Explore constructions.',icon:'schemes'},{route:'#notebook',title:'Notes',body:'Read and share evidence.',icon:'notes'}];
test('Home overview is inert until a feature is chosen; page help has no All features control',()=>{
 const app=harness({features});assert.equal(app.controller.start(),true);assert.deepEqual(app.calls,[]);
 assert.equal(app.document.querySelector('.orientation-title').textContent,'Explore Crucible');
 app.document.querySelectorAll('.orientation-feature')[1].click();assert.deepEqual(app.calls,['#notebook']);
 assert.equal(app.document.querySelector('.orientation-title').textContent,'Read the evidence');
 assert.equal(app.button('All features'),undefined);app.controller.cancel();closed(app);
});
test('an explicit generation click delegates once to the page, then becomes Next when ready',()=>{
 let ready=false;
 const app=harness({journey:true,steps:[{...stages[0],ready:()=>ready,waitLabel:'Generate a challenge',waitAction:'#site-action',interaction:'#site-action'},stages[1]]});
 const action=app.document.querySelector('#site-action');
 action.addEventListener('click',()=>{action.disabled=true;action.setAttribute('aria-busy','true');});
 app.controller.startJourney();assert.equal(app.siteActions(),0);assert.equal(app.button('Generate a challenge').disabled,false);
 app.button('Generate a challenge').click();assert.equal(app.siteActions(),1);assert.equal(app.window.location.hash,'#challenge');
 assert.equal(app.button('Preparing…').disabled,true);app.button('Preparing…').click();assert.equal(app.siteActions(),1);
 ready=true;action.disabled=false;action.removeAttribute('aria-busy');app.mutate();
 assert.equal(app.button('Next').disabled,false);app.button('Next').click();assert.equal(app.window.location.hash,'#notebook');assert.equal(app.siteActions(),1);
 app.controller.cancel();closed(app);
});
test('a conceptual explanation can leave the page unhighlighted',()=>{
 const app=harness({steps:[{...stages[1],target:null}]});assert.equal(app.controller.start(),true);
 assert.equal(app.layouts.at(-1).target,null);assert.equal(app.document.querySelector('.orientation-target'),null);
 app.button('Finish').click();closed(app);
});
test('the step menu skips explanations in either direction without activating page controls',()=>{
 const app=harness();app.controller.start();
 const select=app.document.querySelector('.orientation-sections');select.value='3';select.dispatchEvent({type:'change'});
 assert.equal(app.window.location.hash,'#activity?kind=notes');assert.equal(app.document.querySelector('.orientation-progress').textContent,'4 / 4');
 select.value='1';select.dispatchEvent({type:'change'});assert.equal(app.window.location.hash,'#notebook');assert.equal(app.siteActions(),0);
 app.setIdentity('another-reader');select.value='2';select.dispatchEvent({type:'change'});closed(app);assert.equal(app.window.location.hash,'#notebook');
});
test('page help highlights only the current page without navigating or reloading it',()=>{
 const app=harness({features,initialHash:'#notebook'});app.controller.start();
 assert.equal(app.document.querySelector('.orientation-title').textContent,'Read the evidence');assert.deepEqual(app.calls,[]);
 app.button('Finish').click();closed(app);assert.equal(app.window.location.hash,'#notebook');assert.equal(app.siteActions(),0);
});
test('a minimized overview returns to its original page and owner changes retire its choices',()=>{
 const app=harness({features});app.controller.start();app.controller.minimize();app.window.location.hash='#notebook';
 app.button('Continue guide').click();assert.equal(app.document.querySelector('.orientation-title').textContent,'Explore Crucible');assert.deepEqual(app.calls,['#home']);assert.equal(app.window.location.hash,'#home');
 app.setIdentity('another-owner');app.controller.checkContext();closed(app);
});
test('Continue guide returns to the same page and step after browsing elsewhere',()=>{
 const app=harness({features,initialHash:'#notebook',steps:[stages[1],{...stages[1],title:'The second note step'}]});
 app.controller.start();app.button('Next').click();app.controller.minimize();app.window.location.hash='#challenge';
 app.button('Continue guide').click();assert.equal(app.window.location.hash,'#notebook');
 assert.equal(app.document.querySelector('.orientation-title').textContent,'The second note step');assert.equal(app.document.querySelector('.orientation-progress').textContent,'2 / 2');
 app.controller.cancel();closed(app);
});
test('a new page resets and reveals its target instantly without a delayed transition',()=>{
 const app=harness({features,animationFrames:true});app.controller.start();const shifts=[];
 app.window.scrollTo=value=>shifts.push(['top',value]);app.window.scrollBy=value=>shifts.push(['reveal',value]);
 app.document.querySelector('.catalogue-heading').rect={top:920,bottom:1000,height:80,width:300};
 app.document.querySelector('.orientation-feature').click();
 assert.equal(shifts[0][0],'top');assert.equal(shifts[0][1].top,0);
 assert.equal(shifts[1][0],'reveal');assert.equal(shifts[1][1].behavior,'instant');
 app.frame();app.frame();app.expire();assert.equal(shifts.length,2);
 app.controller.cancel();closed(app);
});
test('late target reveals retire with their step, minimized guide or account',()=>{
 for(const retire of ['step','minimize','owner','close']){
  const app=harness({animationFrames:true});app.controller.start();
  const target=app.document.querySelector('.catalogue-heading');let reveals=0;
  app.window.scrollBy=()=>reveals++;target.hidden=true;app.mutate();
  if(retire==='step')app.button('Next').click();
  if(retire==='minimize')app.controller.minimize();
  if(retire==='owner')app.setIdentity('another-owner');
  if(retire==='close')app.controller.cancel();
  reveals=0;
  target.hidden=false;target.rect={top:920,bottom:1000};app.mutate();
  app.frame();app.frame();assert.equal(reveals,0);app.controller.cancel();closed(app);
 }
});
test('a phone reveal moves only enough to bring an offscreen target into view',()=>{
 const app=harness({features});app.window.innerWidth=320;app.window.innerHeight=850;app.controller.start();
 const target=app.document.querySelector('.catalogue-heading'),shifts=[];
 target.rect={top:572,bottom:904,width:263,height:332};
 app.window.scrollBy=options=>{shifts.push(options);target.rect={...target.rect,top:target.rect.top-options.top,bottom:target.rect.bottom-options.top};};
 app.document.querySelector('.orientation-feature').click();assert.equal(target.rect.bottom,834);assert.equal(shifts[0].top,70);assert.equal(shifts[0].behavior,'instant');
 app.controller.cancel();closed(app);
});
test('a visible overview keeps the phone viewport in place',()=>{
 const step={...stages[0],scroll:'overview',wideWidth:300};
 const app=harness({steps:[step]});app.window.innerWidth=390;app.window.innerHeight=900;app.window.scrollY=0;
 const target=app.document.querySelector('.catalogue-heading'),shifts=[];
 target.rect={left:40,right:350,top:486,bottom:641,width:310,height:155};
 target.hidden=true;
 assert.equal(app.controller.start(),true);
 app.document.querySelector('.orientation-card').rect={left:16,top:16,right:374,bottom:289,width:358,height:273};
 app.window.scrollBy=({top})=>{shifts.push(top);app.window.scrollY+=top;target.rect={...target.rect,top:target.rect.top-top,bottom:target.rect.bottom-top};};
 target.hidden=false;app.mutate();
 assert.deepEqual(shifts,[]);assert.equal(target.rect.top,486);
 assert.equal(app.document.querySelector('.orientation-card').dataset.guideWideWidth,'300');
 app.controller.cancel();closed(app);
});
test('an on-screen section does not move merely because its card is tall',()=>{
 const app=harness({features});app.controller.start();
 app.document.querySelector('.orientation-card').rect={left:16,top:16,right:456,bottom:416,width:440,height:400};
 const target=app.document.querySelector('.catalogue-heading');target.rect={top:430,bottom:600,width:600,height:170};
 const shifts=[];app.window.scrollBy=options=>{shifts.push(options);target.rect={...target.rect,top:target.rect.top-options.top,bottom:target.rect.bottom-options.top};};
 app.document.querySelector('.orientation-feature').click();
 assert.equal(target.rect.top,430);assert.equal(shifts.length,0);
 app.controller.cancel();closed(app);
});
test('a section taller than the viewport starts below the header and stays freely scrollable',()=>{
 const app=harness({steps:[{...stages[0],interactive:true}]});app.window.innerWidth=390;app.window.innerHeight=844;
 const header=app.document.createElement('header');header.className='site-header';header.rect={bottom:74};app.document.body.append(header);
 const target=app.document.querySelector('.catalogue-heading');target.rect={top:1400,bottom:2500,width:348,height:1100};
 const shifts=[];app.window.scrollBy=({top})=>{shifts.push(top);target.rect={...target.rect,top:target.rect.top-top,bottom:target.rect.bottom-top};};
 app.controller.start();assert.equal(target.rect.top,90);assert.equal(shifts.length,1);
 target.rect={...target.rect,top:-80,bottom:1020};app.window.dispatch('scroll');assert.equal(shifts.length,1);
 app.controller.cancel();closed(app);
});
test('the help launcher restarts on the current page instead of resuming a hidden earlier page',()=>{
 const app=harness({features,initialHash:'#challenge'});app.controller.start();app.controller.minimize();
 app.window.location.hash='#notebook';assert.equal(app.controller.restart(),true);
 assert.equal(app.document.querySelector('.orientation-title').textContent,'Read the evidence');assert.equal(app.window.location.hash,'#notebook');app.controller.cancel();closed(app);
});
test('arrow keys navigate guide steps while editing and sliders keep their own keys',()=>{
 const app=harness();app.controller.start();
 app.document.dispatchEvent({type:'keydown',key:'ArrowRight',target:app.document.body});assert.equal(app.window.location.hash,'#notebook');
 const input=app.document.createElement('input');app.document.body.append(input);
 app.document.dispatchEvent({type:'keydown',key:'ArrowRight',target:input});assert.equal(app.window.location.hash,'#notebook');
 app.document.dispatchEvent({type:'keydown',key:'ArrowLeft',target:app.document.body});assert.equal(app.window.location.hash,'#challenge');app.controller.cancel();closed(app);
});
test('finishing Getting started returns Home but finishing page help stays on its page',()=>{
 const app=harness({journey:true,steps:[stages[0]]});app.controller.startJourney();app.button('Finish').click();assert.equal(app.window.location.hash,'#home');closed(app);
 const page=harness({steps:[stages[0]]});page.controller.start();page.button('Finish').click();assert.equal(page.window.location.hash,'#challenge');closed(page);
});
test('the whole card drags while buttons and links keep their native actions',()=>{
 const app=harness();app.controller.start();const card=app.document.querySelector('.orientation-card'),title=card.querySelector('.orientation-title');
 assert.equal(card.querySelector('.guide-move'),null);
 card.dispatchEvent({type:'pointerdown',target:title,button:0,pointerId:1,clientX:50,clientY:150});
 card.dispatchEvent({type:'pointermove',target:title,pointerId:1,clientX:100,clientY:190});
 assert.equal(app.layouts.at(-1).placementMemory.position.x,70);assert.equal(app.layouts.at(-1).placementMemory.position.y,160);
 assert.equal(card.classList.contains('is-dragging'),true);card.dispatchEvent({type:'pointerup',pointerId:1});assert.equal(card.classList.contains('is-dragging'),false);
 const before=app.layouts.at(-1).placementMemory.position;
 for(const tag of ['button','a','select']){const control=app.document.createElement(tag);card.append(control);card.dispatchEvent({type:'pointerdown',target:control,button:0,pointerId:2,clientX:50,clientY:150});card.dispatchEvent({type:'pointermove',target:control,pointerId:2,clientX:300,clientY:300});assert.equal(app.layouts.at(-1).placementMemory.position,before);}
 app.button('Next').click();assert.equal(app.window.location.hash,'#notebook');app.controller.cancel();closed(app);
});
test('a late replacement target cannot reset a new page to the top a second time',()=>{
 const app=harness({features,animationFrames:true});app.controller.start();const top=[];
 app.window.scrollTo=value=>top.push(value);app.window.scrollBy=()=>{};
 app.document.querySelector('.orientation-feature').click();app.frame();app.frame();app.expire();assert.equal(top.length,1);
 app.document.querySelector('.catalogue-heading').hidden=true;app.addTarget('.catalogue-heading',{left:20,top:900,right:400,bottom:980,width:380,height:80});
 app.mutate();app.frame();app.frame();app.expire();assert.equal(top.length,1);app.controller.cancel();closed(app);
});
test('a late target does not move the page or guide once a reader aims at Next',()=>{
 for(const type of ['pointerenter','pointerdown','pointermove','focusin']){
  const app=harness({targets:false});app.controller.start();
  const card=app.document.querySelector('.orientation-card'),control=app.button('Next'),scrolls=[];
  app.window.scrollTo=value=>scrolls.push(value);app.window.scrollBy=value=>scrolls.push(value);
  card.dispatchEvent({type,target:control,button:0,pointerId:7,clientX:30,clientY:140});
  app.addTarget('.catalogue-heading',{left:20,top:900,right:400,bottom:980,width:380,height:80});
  app.mutate();
  assert.deepEqual(scrolls,[],type+' must not start a late automatic reveal');
  assert.equal(app.layouts.at(-1).target,app.document.querySelector('.catalogue-heading'),'The highlight still follows the loaded target');
  control.click();assert.equal(app.document.querySelector('.orientation-progress').textContent,'2 / 4');
  app.controller.cancel();closed(app);
 }
});
test('context navigation is retained only for the active expanded step',()=>{
 const app=harness({steps:[{...stages[0],contextTarget:'.view-tabs'},stages[1]]});
 const tabs=app.addTarget('.view-tabs');app.controller.start();
 assert.equal(app.layouts.at(-1).contextTarget,tabs);assert.ok(tabs.classList.contains('orientation-context'));
 app.button('Hide guide').click();assert.equal(tabs.classList.contains('orientation-context'),false);
 assert.equal(tabs.style['--guide-context-top'],undefined);
 app.button('Continue guide').click();assert.ok(tabs.classList.contains('orientation-context'));
 app.button('Next').click();assert.equal(tabs.classList.contains('orientation-context'),false);
 app.button('Back').click();assert.ok(tabs.classList.contains('orientation-context'));
 app.controller.cancel();assert.equal(tabs.classList.contains('orientation-context'),false);closed(app);
});
console.log(`${passed} orientation frontend tests passed`);
