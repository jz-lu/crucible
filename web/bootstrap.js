// Apply the saved appearance before the main interface is parsed.
(() => {
  if (window.CrucibleTheme || typeof document === 'undefined') return;
  const root = document.documentElement;
  if (typeof root?.setAttribute !== 'function') return;
  const key = 'crucible.theme', valid = value => value === 'light' || value === 'dark';
  let media = null, selected = null;
  try { media = window.matchMedia('(prefers-color-scheme: dark)'); } catch {}
  try { const saved = window.localStorage.getItem(key); if (valid(saved)) selected = saved; } catch {}
  const bound = new WeakSet();
  function apply() {
    const theme = selected || (media?.matches ? 'dark' : 'light');
    root.setAttribute('data-theme',theme);
    document.querySelector('meta[name="theme-color"]')?.setAttribute('content',theme === 'dark' ? '#171a18' : '#ebede6');
    const button = document.querySelector('#theme-toggle');
    if (button) {
      button.setAttribute('aria-pressed',String(theme === 'dark'));
      button.setAttribute('aria-label','Switch to '+(theme === 'dark' ? 'light' : 'dark')+' mode');
      button.setAttribute('title',button.getAttribute('aria-label'));
      if (!bound.has(button)) { button.addEventListener('click',toggle); bound.add(button); }
    }
    const icon = document.querySelector('#site-icon');
    const iconURL = icon?.getAttribute('data-icon-' + (media?.matches ? 'dark' : 'light'));
    if (iconURL && icon.getAttribute('href') !== iconURL) icon.setAttribute('href',iconURL);
  }
  function toggle() {
    selected = root.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
    try { window.localStorage.setItem(key,selected); } catch {}
    apply();
  }
  window.CrucibleTheme = Object.freeze({apply,toggle}); apply();
  if (document.readyState === 'loading') document.addEventListener('readystatechange',apply);
  media?.addEventListener?.('change',apply);
  window.addEventListener?.('storage',event => { if (event.key === key) { selected = valid(event.newValue) ? event.newValue : null; apply(); } });
})();

// Public route structure only: no account, scheme description or research data
// is needed to choose the first frame. Unknown routes stay deliberately neutral.
(() => {
  if (window.CruciblePendingPage) return;
  if (typeof document !== 'undefined' && document.documentElement?.hasAttribute?.('data-public-preview')) return;
  const presentationKey = 'crucible.pending-presentation';
  const bountyAvailable = () => window.CrucibleFeatures?.bounties !== false &&
    (typeof document === 'undefined' ||
      (document.documentElement || document.querySelector?.('html'))?.getAttribute?.('data-bounties-enabled') !== 'false');
  function remember(allowed) {
    if (typeof allowed !== 'boolean') return;
    // This hint changes only the public frame on the next document load. It
    // contains no identity or rights and is never used to authorize a request.
    try { window.sessionStorage.setItem(presentationKey, allowed ? 'workspace' : 'gate'); } catch {}
  }
  function describe(hash = window.location?.hash || '') {
    if (typeof hash !== 'string' || hash.length > 4096) return {page: 'neutral', title: 'Crucible'};
    const [path, query = ''] = hash.split('?');
    const params = new URLSearchParams(query);
    if (path === '#challenge' && params.get('view') === 'map') return {page: 'notebook-map', title: 'All schemes (map)'};
    if (['', '#', '#home'].includes(path)) return {page: 'home', title: 'Crucible'};
    if (path === '#challenge') return {page: 'catalogue', title: 'Schemes'};
    if (path === '#activity') return {page: 'activity', title: 'My activity'};
    if (path === '#people') return {page: 'people', title: 'Leaderboard'};
    if (path === '#about') return {page: 'about', title: 'About us'};
    const legacyBounty = path === '#notebook' && !params.has('location') &&
      params.get('review') !== '1' && params.get('research_review') !== '1' &&
      (['bounties', 'guide'].includes(params.get('view')) || params.has('bounty') || params.get('compose') === 'bounty');
    if (path === '#bounties' || legacyBounty) {
      if (!bountyAvailable()) return {page: 'notebook-notes', title: 'Notes'};
      return {page: params.has('bounty') || params.get('compose') === 'bounty' ? 'list' : 'notebook-bounties', title: 'Bounties'};
    }
    if (path === '#notebook') {
      if (params.get('review') === '1' || params.get('research_review') === '1') return {page: 'list', title: 'Review center'};
      if (params.has('note') || params.has('research_request') || params.has('research') || params.has('bounty') || params.get('compose') === 'bounty') return {page: 'list', title: 'Notes'};
      const view = params.get('view');
      return {page: ['bounties', 'guide'].includes(view) ? 'notebook-bounties' : view === 'timeline' ? 'notebook-timeline' : view === 'map' ? 'notebook-map' : 'notebook-notes', title: view === 'map' ? 'All schemes (map)' : view === 'timeline' ? 'Timeline' : 'Notes'};
    }
    if (path === '#person') return {page: 'profile', title: 'Your profile'};
    if (path.startsWith('#person/')) {
      let title = 'Profile';
      try {
        const value = decodeURIComponent(path.slice('#person/'.length));
        if (value && value.length <= 100 && !/[\/\u0000-\u001f\u007f]/.test(value)) title = value;
      } catch { /* Malformed addresses never become markup or private reads. */ }
      return {page: 'profile', title};
    }
    if (/^#scheme\/[^/]+\/[^/]+\/assumptions$/.test(path)) return {page: 'list', title: 'Assumptions'};
    if (/^#scheme\/[^/]+\/[^/]+$/.test(path)) return {page: 'chart', title: 'Scheme'};
    if (/^#challenge\/[^/]+\/[^/]+$/.test(path)) return {page: 'list', title: 'Challenge'};
    if (path === '#reviews' || (path === '#propose' && params.get('review') === '1')) return {page: 'list', title: 'Review center'};
    const title = {'#propose': 'Propose a scheme', '#connect': 'Connect an agent',
      '#join': 'Join Crucible', '#signup': 'Join Crucible', '#auth': 'Sign in', '#reset-password': 'Reset password'}[path];
    return {page: 'neutral', title: title || 'Crucible'};
  }
  function section(hash = window.location?.hash || '') {
    if (typeof hash !== 'string' || hash.length > 4096) return null;
    const [path, query = ''] = hash.split('?'), params = new URLSearchParams(query);
    if (path === '#reviews' || params.get('review') === '1' || params.get('research_review') === '1') return null;
    if (path === '#bounties' || path === '#notebook' && !params.has('location') &&
        (['bounties', 'guide'].includes(params.get('view')) || params.has('bounty') || params.get('compose') === 'bounty')) return bountyAvailable() ? 'bounties' : 'notebook';
    if (path === '#notebook' && params.get('view') === 'map' && !['location', 'note', 'research', 'research_request'].some(key => params.has(key))) return 'challenge';
    if (['#challenge', '#propose'].includes(path) || /^#(?:scheme|challenge)\//.test(path)) return 'challenge';
    return {'#people': 'people', '#notebook': 'notebook', '#about': 'about', '#research': 'research'}[path] || null;
  }
  function configureNotebookFrame(frame, params = new URLSearchParams()) {
    if (!frame) return;
    // Only bounded public selections belong in an unauthenticated frame. Never
    // copy search text, identifiers, results or permissions from the URL/cache.
    const select = (name, choices, fallback) => {
      const input = frame.querySelector('[data-frame-select="' + name + '"]');
      if (input) input.value = choices.includes(params.get(name)) ? params.get(name) : fallback;
    };
    select('filter', ['all','mine','human','proposals'], 'all');
    select('order', ['newest','upvotes'], 'newest');
    select('sort', ['points-high','points-low'], 'points-high');
    const status = ['mine','solutions','past'].includes(params.get('status')) ? params.get('status') : 'open';
    const phaseOptions = status === 'solutions' ? {all:'All statuses',pending:'Awaiting review',declined:'Not accepted',awarded:'Awarded',not_reviewed:'Not reviewed',approved_no_award:'Approved, no award'}
      : {all:'All statuses',draft:'Drafts',pending:'Awaiting review',changes_requested:'Changes requested',active:'Active',completed:'Completed',closed_bounty:'Closed',declined:'Not accepted',withdrawn:'Withdrawn',cancelled:'Cancelled'};
    const phase = frame.querySelector('[data-frame-select="phase"]');
    if (phase) phase.replaceChildren(...Object.entries(phaseOptions).map(([value,label]) => {const option=document.createElement('option');option.value=value;option.textContent=label;return option;}));
    select('phase', Object.keys(phaseOptions), 'all');
    const collectionLabel = frame.querySelector('.bty-count');
    if (collectionLabel) collectionLabel.textContent = status === 'solutions' ? 'Your solutions' : status === 'mine' ? 'Your bounties' : status === 'past' ? 'Past bounties' : 'Active bounties';
    for (const kind of ['open','mine','solutions','past']) {
      const tab = frame.querySelector('[data-bounty-frame-kind="' + kind + '"]');
      if (tab) tab.setAttribute('aria-pressed', String(status === kind));
    }
    for (const [selector, visible] of [['.bty-personal-intro',['mine','solutions'].includes(status)],
      ['[data-bounty-frame-sort]',status === 'open'],['[data-bounty-frame-phase]',['mine','solutions'].includes(status)]]) {
      const part = frame.querySelector(selector); if (part) part.hidden = !visible;
    }
    const personalCopy = frame.querySelector('.bty-personal-intro p'), workflow = frame.querySelector('.bty-personal-intro .nb-workflow');
    if (personalCopy) personalCopy.textContent = status === 'solutions' ? 'Your submitted solutions, grouped by bounty. Open an entry to see its submissions and feedback.' : 'Your bounty drafts, proposals and admitted bounties, with the most recently updated first.';
    if (workflow) workflow.hidden = status === 'solutions';
    const entries = frame.querySelector('[data-bounty-frame-entries]');
    if (entries) {
      entries.classList.toggle('bty-grid', status === 'open');
      entries.classList.toggle('bty-management-list', status !== 'open');
    }
  }
  function apply() {
    if (typeof document === 'undefined') return;
    const root = document.documentElement || document.querySelector('html');
    if (typeof root?.setAttribute !== 'function') return;
    // app.js owns the resolved gate, including errors. A late bootstrap or
    // queued DOM-ready callback must not overwrite that newer state.
    if (document.body && document.body.getAttribute('data-access-pending') !== 'true') {
      // The app can win the script race. Copy only its resolved presentation
      // label; do not change its completed gate, heading or navigation.
      const resolved = document.body.getAttribute('data-access-view');
      if (resolved === 'workspace' || resolved === 'gate') remember(resolved === 'workspace');
      return;
    }
    const access = document.querySelector('#access-workspace');
    if (access && access.getAttribute('aria-busy') !== 'true') return;
    let hint;
    try { hint = window.sessionStorage.getItem(presentationKey); } catch {}
    const described = describe();
    const route = described.page === 'home' ? {page: 'gate', title: 'Beta'} : hint === 'gate' ? {page: 'gate', title: 'Beta'} :
      hint !== 'workspace' && described.page === 'catalogue' ? {page: 'neutral', title: 'Crucible'} : described;
    root.setAttribute('data-pending-page', route.page);
    if (route.page === 'gate') root.setAttribute('data-beta-landing',
      new URLSearchParams((window.location?.hash || '').split('?')[1] || '').get('layout') === 'left' ? 'left' : 'centered');
    else root.removeAttribute('data-beta-landing');
    const home = document.querySelector('#home-workspace');
    if (home) home.hidden = true;
    const branding = document.querySelector('#access-branding');
    if (branding) branding.hidden = route.page !== 'gate';
    root.classList.toggle('pending-notebook', ['Notes', 'All schemes (map)', 'Timeline', 'Bounties'].includes(route.title));
    const title = document.querySelector('#access-title');
    if (title) { title.textContent = route.title; title.removeAttribute('aria-hidden'); title.setAttribute('aria-level', route.page === 'gate' ? '2' : '1'); }
    if (route.page === 'activity') {
      const requested = new URLSearchParams((window.location?.hash || '').split('?')[1] || '').get('kind');
      const kind = requested === 'notes' ? 'notes' : requested === 'bounties' && bountyAvailable() ? 'bounties' : 'schemes';
      root.setAttribute('data-pending-activity', kind);
      for (const name of ['schemes', 'bounties', 'notes']) {
        const tab = document.querySelector('#activity-frame [data-activity-frame-kind=' + name + ']');
        if (tab) {tab.setAttribute('aria-pressed', String(kind === name)); tab.hidden = name === 'bounties' && !bountyAvailable();}
      }
      const link = document.querySelector('#activity-frame [data-activity-frame-label]');
      if (link) link.textContent = kind === 'notes' ? 'All your notes' : kind === 'bounties' ? 'All your bounties' : '';
      const solutions = document.querySelector('#activity-frame [data-activity-frame-solutions]');
      if (solutions) solutions.hidden = kind !== 'bounties';
      const sectionHeading = document.querySelector('#activity-frame .activity-section-heading');
      if (sectionHeading) sectionHeading.hidden = kind === 'schemes';
    }
    const notebookTitle = document.querySelector('#notebook-frame-template .nb-heading h1');
    if (notebookTitle) notebookTitle.textContent = route.title;
    configureNotebookFrame(document.querySelector('#notebook-frame-template'),
      new URLSearchParams((window.location?.hash || '').split('?')[1] || ''));
    const selected = route.page === 'gate' ? null : section();
    for (const kind of ['challenge', 'bounties', 'people', 'notebook', 'research', 'about']) {
      const selector = '#nav-' + kind;
      const tab = document.querySelector(selector);
      if (!tab) continue;
      tab.classList.toggle('selected', kind === selected);
      if (kind === selected) tab.setAttribute('aria-current', 'page');
      else tab.removeAttribute('aria-current');
    }
    return route;
  }
  window.CruciblePendingPage = Object.freeze({describe, section, apply, remember, configureNotebookFrame});
  apply();
  if (typeof document !== 'undefined' && typeof (document.documentElement || document.querySelector('html'))?.setAttribute === 'function') {
    // Interactive fires once parsing finishes, before a stalled deferred app
    // script can hold DOMContentLoaded. The route frame must not wait for it.
    if (document.readyState === 'loading') document.addEventListener('readystatechange', apply, {once: true});
    window.addEventListener?.('hashchange', apply);
  }
})();

// Keep the logo's reserved frame, but paint the whole decoded image at once.
// This is independent of access/API readiness. Without this small script the
// normal image remains a fallback; a failed image still leaves the wordmark.
(() => {
  if (typeof document === 'undefined') return;
  const root = document.querySelector('html');
  if (!root || root.classList.contains('decode-brand-marks')) return;
  // A late script must not re-hide a completed image that can already be on
  // screen. Only incomplete images need the decode gate introduced below.
  for (const image of document.querySelectorAll('.brand-mark')) {
    if (image.complete && image.naturalWidth) image.dataset.logoReady = 'true';
  }
  root.classList.add('decode-brand-marks');
  const pending = new WeakSet();
  function reveal(image) {
    if (!image?.classList?.contains('brand-mark') || !image.complete || !image.naturalWidth || pending.has(image)) return;
    const source = image.currentSrc || image.src;
    pending.add(image);
    const finish = () => {
      pending.delete(image);
      if (image.complete && image.naturalWidth && (image.currentSrc || image.src) === source) image.dataset.logoReady = 'true';
    };
    // Some browsers reject decode() for an otherwise valid completed image.
    // Completion plus naturalWidth provides the ordinary load-event fallback.
    if (typeof image.decode === 'function') image.decode().then(finish, finish);
    else finish();
  }
  document.addEventListener('load', event => reveal(event.target), true);
  const scan = () => document.querySelectorAll('.brand-mark').forEach(reveal);
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', scan, {once: true});
  else scan();
})();

// Start the access check while the larger UI scripts are still downloading.
// app.js consumes this one response through its normal API/error handling.
(() => {
  if (window.CrucibleSessionBootstrap) return;
  if (typeof document !== 'undefined' && document.documentElement?.hasAttribute?.('data-public-preview')) return;
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 20000);
  const response = fetch('/api/session', {
    method: 'GET', credentials: 'same-origin', cache: 'no-store',
    headers: {Accept: 'application/json'}, signal: controller.signal
  });
  // The UI may not be ready yet when a connection fails. Retain the rejection
  // for its consumer without emitting an unhandled-rejection event meanwhile.
  response.catch(() => {});
  window.CrucibleSessionBootstrap = {response, controller, finish: () => clearTimeout(timeout)};
})();

// Warm only the public document behind an entry/exit link when someone points
// at it or focuses it. This does not execute the destination's scripts, request
// participant data, or replace normal navigation and its fresh access check.
(() => {
  if (typeof document === 'undefined' || !document.head || typeof document.createElement !== 'function') return;
  const warmed = new Set();
  function warm(event) {
    if (window.navigator?.connection?.saveData) return;
    const link = event.target?.closest?.('#access-preview, [data-preview-exit]');
    if (!link) return;
    let url;
    try { url = new URL(link.href, window.location.href); } catch { return; }
    if (url.origin !== window.location.origin) return;
    const preview = url.pathname === '/preview' && !url.search;
    const entry = url.pathname === '/' && ['', '?entry=join', '?entry=signin'].includes(url.search);
    if (!preview && !entry) return;
    url.hash = '';
    if (warmed.has(url.href)) return;
    warmed.add(url.href);
    const hint = document.createElement('link');
    hint.rel = 'prefetch'; hint.as = 'document'; hint.href = url.href;
    document.head.append(hint);
  }
  document.addEventListener('pointerover', warm, {passive: true});
  document.addEventListener('focusin', warm);
})();
