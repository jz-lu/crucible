// Anonymous listing projection only. No member controllers, account caches or
// write adapter are loaded, even when the visitor already has an account.
(() => {
  'use strict';
  const content = document.querySelector('#preview-content');
  const routes = new Map(['home','challenge','bounties','notebook','about'].map(name =>
    [name, document.querySelector('#preview-' + name)]));
  const menu = document.querySelector('#primary-nav-panel'), toggle = document.querySelector('#primary-nav-toggle');
  const notice = document.querySelector('#preview-notice');
  let current = 'home', data = null, failed = false, noticeTimer;
  let clearHeadingGlow = () => {};
  const el = (tag, cls, text) => {
    const item = document.createElement(tag); if (cls) item.className = cls;
    if (text !== undefined) item.textContent = String(text); return item;
  };
  const svg = (tag, attrs) => {
    const item = document.createElementNS('http://www.w3.org/2000/svg', tag);
    for (const [key,value] of Object.entries(attrs)) item.setAttribute(key,String(value)); return item;
  };
  function action(tag, text, cls) {
    const item=el(tag,cls,text); if(tag==='a') item.href='#preview-only';
    else item.type='button'; return item;
  }
  function points(value, cls) {
    const item=el('span','points-badge '+cls);
    item.append(el('strong','',value.toLocaleString('en-US')),el('span','','points')); return item;
  }
  function closeMenu() {
    toggle.setAttribute('aria-expanded','false');
    document.querySelector('.primary-nav').classList.remove('is-open');
  }
  function explain() {
    clearTimeout(noticeTimer); notice.hidden=false;
    noticeTimer=setTimeout(()=>{notice.hidden=true;},5000);
  }
  function weeklyCard(compact=false) {
    const w=data.weekly;
    if(!w) return el('p','home-highlight-status','No challenges available.');
    const card=action('a',undefined,'weekly-challenge-card '+(compact?'catalogue-weekly-card':'home-weekly-card'));
    const art=svg('svg',{viewBox:'0 0 180 180',class:'home-weekly-art','aria-hidden':'true'});
    for(const r of [34,59,82]) art.append(svg('circle',{cx:90,cy:90,r}));
    for(const [cx,cy,r] of [[90,90,7],[90,8,5],[141,120,5],[62,71,4]]) art.append(svg('circle',{cx,cy,r,class:'home-orbit-dot'}));
    card.append(art);
    const heading=el('div','home-weekly-top'),copy=el('div','weekly-target-copy'),reward=el('div','weekly-reward');
    copy.append(el('span',compact?'catalogue-weekly-label':'weekly-scheme-label',compact?'Challenge of the week':'Scheme'),el('h3','',w.name));
    if(w.points!==null) reward.append(points(w.points,'weekly-points '+(compact?'catalogue-weekly-points':'home-weekly-points')));
    heading.append(copy,reward);card.append(heading);
    const progress=el('div','home-stage-progress'),labels=el('div','home-stage-labels');
    labels.append(el('span','weekly-personal-progress','Your progress: —'),el('span','home-community-progress','Record: '+(w.record||'none yet')));
    const track=el('div','home-stage-track');track.setAttribute('role','progressbar');track.setAttribute('aria-label','Your verified progress');
    track.setAttribute('aria-valuemin','0');track.setAttribute('aria-valuemax',String(w.levels));track.setAttribute('aria-valuetext','Join to track your progress');
    const fill=el('span','home-stage-fill'),marker=el('span','home-stage-marker weekly-frontier-marker');
    fill.style.width='0%';marker.hidden=w.frontier<0;marker.style.left=(100*(w.frontier+1)/w.levels)+'%';marker.setAttribute('aria-hidden','true');
    track.append(fill,marker);progress.append(labels,track);card.append(progress);
    const cta=el('span','weekly-challenge-action');cta.append(el('span','','Try challenge'));card.append(cta);return card;
  }
  function headingGlow() {
    const heading = content.querySelector('#home-title .home-tagline-link');
    if (!heading) return () => {};
    const lifetime = new AbortController(), options = {signal:lifetime.signal};
    const motion = matchMedia('(prefers-reduced-motion: reduce)');
    let pointer = null, keyboard = false, frame = null, previous = 0, x = null, y = null, strength = 0;
    const request = () => { if (frame === null && !lifetime.signal.aborted && !document.hidden) frame = requestAnimationFrame(draw); };
    function draw(time) {
      frame = null;
      const active = Boolean(pointer || keyboard), box = heading.getBoundingClientRect();
      const clamp = value => Math.max(0,Math.min(1,value));
      const targetX = (pointer && !motion.matches ? clamp((pointer.x-box.left)/box.width) : .5)*box.width;
      const targetY = (pointer && !motion.matches ? clamp((pointer.y-box.top)/box.height) : .5)*box.height;
      const elapsed = previous ? Math.min(time-previous,32) : 16;
      // Match the member heading's following/fade constants and shared CSS.
      const follow = motion.matches ? 1 : 1-Math.exp(-elapsed/145), fade = motion.matches ? 1 : 1-Math.exp(-elapsed/95);
      previous = time;
      if (x === null || strength < .002) { x = targetX; y = targetY; }
      x += (targetX-x)*follow; y += (targetY-y)*follow;
      strength += ((active ? 1 : 0)-strength)*fade;
      if (!active && strength < .002) strength = 0;
      heading.style.setProperty('--phrase-x',x.toFixed(2)+'px');
      heading.style.setProperty('--phrase-y',y.toFixed(2)+'px');
      heading.style.setProperty('--phrase-strength',strength.toFixed(4));
      if (Math.abs((active ? 1 : 0)-strength)>.001 || active && Math.hypot(targetX-x,targetY-y)>.1) request();
      else previous = 0;
    }
    function reset() {
      if (frame !== null) cancelAnimationFrame(frame);
      pointer = null; keyboard = false; frame = null; previous = 0; strength = 0;
      heading.style.setProperty('--phrase-strength','0');
    }
    const point = event => { if (event.pointerType !== 'touch') { pointer = {x:event.clientX,y:event.clientY}; keyboard = false; request(); } };
    heading.addEventListener('pointerenter',point,options);
    heading.addEventListener('pointermove',point,options);
    heading.addEventListener('pointerleave',() => { pointer = null; request(); },options);
    heading.addEventListener('focus',() => { keyboard = !pointer; request(); },options);
    heading.addEventListener('blur',() => { keyboard = false; request(); },options);
    window.addEventListener('blur',reset,options);
    window.addEventListener('resize',request,options);
    document.addEventListener('scroll',request,{...options,capture:true});
    document.addEventListener('visibilitychange',() => { if (document.hidden) reset(); },options);
    motion.addEventListener('change',request,options);
    return () => { lifetime.abort(); reset(); };
  }
  function home() {
    const challenge=content.querySelector('#home-featured-challenge'),list=content.querySelector('#home-bounty-list');
    challenge.replaceChildren(weeklyCard());list.replaceChildren();
    challenge.setAttribute('aria-busy','false');list.setAttribute('aria-busy','false');
    for(const [index,bounty] of data.top_bounties.entries()) {
      const row=action('a',undefined,'home-bounty'),rank=el('span','home-bounty-rank',String(index+1).padStart(2,'0')),copy=el('div','home-bounty-copy');
      rank.setAttribute('aria-hidden','true');copy.append(el('h3','',bounty.title));
      if(bounty.status==='frozen')copy.append(el('span','home-feature-label','Under review'));
      row.append(rank,copy,points(bounty.reward_points,'home-bounty-points'));list.append(row);
    }
    if(!data.top_bounties.length)list.append(el('p','home-highlight-status','No open bounties.'));
  }
  function schemes() {
    const featured=content.querySelector('#catalogue-weekly');featured.hidden=!data.weekly;
    if(data.weekly)featured.append(weeklyCard(true));
    const target=content.querySelector('#kem-catalogue'),wrap=el('div','kem-table-wrap'),table=el('table','kem-table'),head=el('thead'),heading=el('tr');
    for(const label of ['KEM','Proposed by','Largest recovery','Recovered by','Participants']){const th=el('th','',label);th.scope='col';heading.append(th);}
    head.append(heading);table.append(head);
    const groups=['lattices','codes','number-theory',null],names={lattices:'Lattice-based',codes:'Code-based','number-theory':'Number-theoretic'};
    for(const group of groups) {
      const rows=data.schemes.filter(s=>(s.group||null)===group).sort((a,b)=>Number(b.id==='frodokem')-Number(a.id==='frodokem')||(b.participants??-1)-(a.participants??-1)||a.name.localeCompare(b.name,'en',{sensitivity:'base'})||a.id.localeCompare(b.id));
      if(!rows.length)continue;
      const body=el('tbody'),groupRow=el('tr','kem-group-row'),title=el('th','',names[group]||'Miscellaneous');title.colSpan=5;title.scope='rowgroup';
      title.append(el('span','kem-group-count',rows.length));groupRow.append(title);body.append(groupRow);
      for(const scheme of rows) {
        const row=el('tr'),name=el('td'),nameRow=el('div','kem-name-row');
        if(scheme.locked){
          const lock=el('details','participation-notice kem-lock'),summary=el('summary','button button-quiet');summary.setAttribute('aria-label','Crucible does not host attack challenges for this scheme.');
          const icon=svg('svg',{viewBox:'0 0 16 16',class:'participation-lock','aria-hidden':'true'});
          icon.append(svg('path',{d:'M5 7V4a3 3 0 0 1 6 0v3M3.5 7h9v7h-9z',fill:'none',stroke:'currentColor','stroke-width':1.4,'stroke-linejoin':'round'}));summary.append(icon);lock.append(summary);nameRow.append(lock);
        }
        nameRow.append(action('a',scheme.name,'kem-name'));name.append(nameRow);row.append(name);
        for(const [label,value,cls,handle] of [
          ['Proposed by',scheme.proposed_by,'kem-user-handle kem-proposer-handle',true],
          ['Largest recovery',scheme.largest_recovery,'kem-progress',false],
          ['Recovered by',scheme.recovered_by,'kem-user-handle kem-first-handle',true],
          ['Participants',scheme.participants===null?null:scheme.participants.toLocaleString('en-US'),'kem-participants',false]]){
          const cell=el('td');cell.dataset.label=label;
          const text=value===null?'—':(handle&&/^[A-Za-z0-9_]{3,32}$/.test(value)?'@':'')+value;
          cell.append(value!==null&&label!=='Participants'?action('a',text,cls):el('span',value===null?'kem-meta':cls,text));row.append(cell);
        }
        body.append(row);
      }
      table.append(body);
    }
    wrap.append(table);target.replaceChildren(wrap);target.setAttribute('aria-busy','false');
  }
  function bounties() {
    const target=content.querySelector('#preview-bounty-list');target.replaceChildren();target.setAttribute('aria-busy','false');
    for(const item of data.bounties.items){
      const card=el('article','nb-card bty-question'),open=action('button',undefined,'bty-card-open');
      const heading=el('span','nb-title-copy bty-card-heading');heading.append(el('span','bty-question-title',item.title));
      const tags=el('div','bty-work-tags');for(const tag of item.background_tags.filter(t=>['construction','implementation','stress-test','theory'].includes(t.toLowerCase())))tags.append(el('span','',tag));tags.hidden=!tags.childElementCount;
      const footer=el('div','bty-card-top'),actions=el('div','bty-card-actions');
      if(item.status==='open')actions.append(action('button','Boost','nb-button bty-card-boost'));
      footer.append(el('span','bty-points',item.reward_points.toLocaleString('en-US')+' points'),actions);
      open.append(heading,tags,el('span','bty-question-summary',item.summary));card.append(footer,open);target.append(card);
    }
    if(!data.bounties.items.length)target.append(el('p','bty-no-results','No active bounties yet.'));
    if(data.bounties.has_more){const pages=el('nav','nb-pagination');pages.setAttribute('aria-label','Bounty pages');pages.append(el('span','','Page 1'),action('button','Next','nb-button'));target.after(pages);}
  }
  function notes() {
    const target=content.querySelector('#preview-note-list');target.replaceChildren();target.setAttribute('aria-busy','false');
    content.querySelector('#preview-note-count').textContent=data.notes.items.length+(data.notes.has_more?'+':'')+' notes';
    for(const note of data.notes.items){
      const item=el('section','nb-entry nb-reading-entry'),row=el('div','nb-entry-heading'),main=el('div','nb-reading-main'),heading=el('h2','nb-entry-title');
      const title=action('a',undefined,'nb-title'),line=el('span','nb-title-line');line.append(el('span','nb-title-text',note.title));title.append(line);heading.append(title);main.append(heading);
      const labels=el('div','nb-reading-labels');
      for(const value of [...new Set((note.tags||[]).map(tag=>tag.toLowerCase()))]){
        const title={'ai-written':'AI-written','human-written':'Human-written','human-ai-hybrid':'Human–AI hybrid',literature:'Literature'}[value];
        if(title)labels.append(el('span','nb-tag '+(value==='literature'?'nb-literature':'nb-authorship nb-'+value),title));
      }
      if(labels.childElementCount)main.append(labels);
      const votes=el('div','nb-row-votes'),vote=action('button',undefined,'nb-note-votes nb-vote-control');vote.setAttribute('aria-label','Upvote this note · '+note.upvotes+' upvotes');
      const arrow=svg('svg',{class:'nb-vote-arrow',viewBox:'0 0 16 16','aria-hidden':'true'});arrow.append(svg('path',{d:'M8 3 14 13H2Z'}));vote.append(arrow,el('span','nb-vote-total',note.upvotes));votes.append(vote);
      const identity=el('div','nb-row-identity');if(note.author)identity.append(action('a',(/^[A-Za-z0-9_]{3,32}$/.test(note.author)?'@':'')+note.author,'nb-owner nb-author-link'));
      row.append(votes,main,el('div','nb-entry-aside'),identity);item.append(row);target.append(item);
    }
    if(!data.notes.items.length)target.append(el('p','nb-empty','No published notes yet.'));
    if(data.notes.has_more){const pages=el('nav','nb-pagination');pages.setAttribute('aria-label','Note pages');pages.append(action('button','Show more','nb-button'));target.after(pages);}
  }
  function populate() {
    if(current==='about')return;
    if(failed){for(const target of content.querySelectorAll('[aria-busy=true],#kem-catalogue')){target.replaceChildren(el('p','home-highlight-status','Preview content is temporarily unavailable. Reload to try again.'));target.setAttribute('aria-busy','false');}return;}
    if(!data)return;
    ({home,challenge:schemes,bounties,notebook:notes})[current]();
  }
  function render(focus=false) {
    clearHeadingGlow();
    const route=location.hash.slice(1)||'home';current=routes.has(route)?route:'home';
    if(current!==route)history.replaceState(null,'','#home');
    content.replaceChildren(routes.get(current).content.cloneNode(true));
    for(const link of document.querySelectorAll('[data-preview-route]')){
      const active=link.dataset.previewRoute===current;link.classList.toggle('selected',active);
      if(active)link.setAttribute('aria-current','page');else link.removeAttribute('aria-current');
    }
    document.title=(content.querySelector('h1')?.textContent||'Crucible')+' — Preview';closeMenu();notice.hidden=true;populate();
    clearHeadingGlow = current==='home' ? headingGlow() : () => {};
    if(focus){scrollTo({top:0,behavior:'instant'});content.focus({preventScroll:true});}
  }
  document.addEventListener('click',event=>{
    const exit=event.target.closest('[data-preview-exit]');if(exit)return;
    const route=event.target.closest('[data-preview-route]');
    if(route){event.preventDefault();const hash='#'+route.dataset.previewRoute;if(location.hash===hash)closeMenu();else location.hash=hash;return;}
    if(event.target.closest('#primary-nav-toggle,#theme-toggle'))return;
    if(event.target.closest('button,a,input,select,textarea,summary')){event.preventDefault();explain();}
    if(!menu.contains(event.target))closeMenu();
  },true);
  // Block opening record links in a new tab and every form/input path too.
  document.addEventListener('auxclick',event=>{if(event.target.closest('a:not([data-preview-exit])')){event.preventDefault();explain();}},true);
  content.addEventListener('submit',event=>{event.preventDefault();explain();},true);
  content.addEventListener('pointerdown',event=>{if(event.target.closest('select')){event.preventDefault();explain();}},true);
  content.addEventListener('keydown',event=>{if(event.target.closest('input,select,textarea')&&!['Tab','Escape'].includes(event.key)){event.preventDefault();explain();}},true);
  toggle.addEventListener('click',()=>{const open=toggle.getAttribute('aria-expanded')!=='true';toggle.setAttribute('aria-expanded',String(open));document.querySelector('.primary-nav').classList.toggle('is-open',open);});
  document.addEventListener('keydown',event=>{if(event.key==='Escape'){notice.hidden=true;if(toggle.getAttribute('aria-expanded')==='true'){closeMenu();toggle.focus({preventScroll:true});}}});
  window.addEventListener('hashchange',()=>render(true));
  const abort=new AbortController();window.addEventListener('pagehide',event=>{
    closeMenu();clearTimeout(noticeTimer);
    // A cached document resumes these listeners and any pending listing read.
    // Its visibility handler already pauses the heading animation while hidden.
    if(!event.persisted){clearHeadingGlow();abort.abort();}
  });
  render();
  fetch('/api/preview',{credentials:'omit',cache:'no-store',redirect:'error',signal:abort.signal}).then(response=>{
    if(!response.ok)throw Error('Preview unavailable');return response.json();
  }).then(value=>{data=value;populate();}).catch(error=>{if(error.name!=='AbortError'){failed=true;populate();}});
})();
