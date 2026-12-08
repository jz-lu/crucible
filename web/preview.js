// This document has no member controllers, credentials, private reads or writes.
// Its only persisted preference is the shared light/dark theme in bootstrap.js.
(() => {
  'use strict';
  const content = document.querySelector('#preview-content');
  const routes = new Map(['home','challenge','bounties','notebook','people','about'].map(name =>
    [name, document.querySelector('#preview-' + name)]));
  const menu = document.querySelector('#primary-nav-panel'), toggle = document.querySelector('#primary-nav-toggle');
  function closeMenu() {
    toggle.setAttribute('aria-expanded','false');
    document.querySelector('.primary-nav').classList.remove('is-open');
  }
  function render(focus = false) {
    const route = location.hash.slice(1) || 'home';
    const name = routes.has(route) ? route : 'home';
    if (name !== route) history.replaceState(null,'','#home');
    content.replaceChildren(routes.get(name).content.cloneNode(true));
    for (const link of document.querySelectorAll('[data-preview-route]')) {
      const active = link.dataset.previewRoute === name;
      link.classList.toggle('selected',active);
      if (active) link.setAttribute('aria-current','page'); else link.removeAttribute('aria-current');
    }
    document.title = (content.querySelector('h1')?.textContent || 'Crucible') + ' — Preview';
    closeMenu();
    if (focus) { scrollTo({top:0,behavior:'instant'}); content.focus({preventScroll:true}); }
  }
  for (const button of document.querySelectorAll('[data-preview-route]')) button.addEventListener('click',()=>{
    const target = '#'+button.dataset.previewRoute;
    if(location.hash === target) closeMenu(); else location.hash=target;
  });
  toggle.addEventListener('click',()=>{
    const open = toggle.getAttribute('aria-expanded') !== 'true';
    toggle.setAttribute('aria-expanded',String(open));
    document.querySelector('.primary-nav').classList.toggle('is-open',open);
  });
  document.addEventListener('click',event=>{if(!menu.contains(event.target)&&!toggle.contains(event.target))closeMenu();});
  document.addEventListener('keydown',event=>{if(event.key==='Escape'&&toggle.getAttribute('aria-expanded')==='true'){closeMenu();toggle.focus({preventScroll:true});}});
  // Defence in depth for synthetic controls whose disabled attributes a visitor
  // removes. No real handlers or API adapter exist even if this guard is removed.
  for(const kind of ['click','submit']) content.addEventListener(kind,event=>{
    if(kind==='submit'||event.target.closest('button,a,input,select,textarea,summary'))event.preventDefault();
  },true);
  const header=document.querySelector('.site-header');
  const size=()=>document.documentElement.style.setProperty('--preview-header',header.getBoundingClientRect().height+'px');
  new ResizeObserver(size).observe(header);size();
  window.addEventListener('hashchange',()=>render(true));
  window.addEventListener('pagehide',closeMenu);
  render();
})();
