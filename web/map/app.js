/* Read-only Regions map, mounted inside the research notebook. */
(() => {
  'use strict';
  function mount(root, {currentReleases = () => [], loadReleases = async () => {},
    schemePath = (release, section = 'scheme') => '#' + section + '/' + encodeURIComponent(release.id) + '/' + encodeURIComponent(release.version)} = {}) {
    const data = window.CRUCIBLE_LANDSCAPE;
    const {el} = window.NoteUI;
    const $ = selector => root.querySelector(selector);
    const schemes = new Map(data.schemes.map(s => [s.id, s]));
    const families = new Map(data.families.map(f => [f.id, f]));
    const domains = new Map(data.domains.map(d => [d.id, d]));
    const assumptions = new Map(data.assumptions.map(a => [a.id, a]));
    const offersChallenge = release => release.generation_admission?.admitted !== false;
    const challengeIDs = () => new Set((currentReleases() || []).filter(r => r.version != null && offersChallenge(r)).map(r => r.id));
    const map = $('#landscape'), modal = $('#mobile-details'), detail = $('#mobile-inspector');
    const search = $('#search'), state = {challenges:false, query:'', selected:null, domain:null, connections:true};
    let visible = true, destroyed = false, renderedWidth = 0, rendered = false, detailRequest = 0, returnFocus = null;
    let availabilityKnown = Boolean(currentReleases()?.length), availabilityError = false, availabilityRead = null, renderedReleaseState = '';
    const releaseState = () => JSON.stringify([availabilityKnown,availabilityError,[...challengeIDs()].sort()]);
    function releaseAvailability(refresh = false) {
      if (availabilityKnown && !refresh) return Promise.resolve();
      if (availabilityRead) return availabilityRead;
      availabilityError = false;
      availabilityRead = Promise.resolve().then(loadReleases).then(() => {
        if (destroyed) return;
        if (!Array.isArray(currentReleases())) throw new Error('Challenge availability unavailable.');
        availabilityKnown = true;
        if (visible && renderedReleaseState !== releaseState()) render();
      }).catch(error => { if (!destroyed) { availabilityError = true; if (visible) render(); } throw error; })
        .finally(() => { availabilityRead = null; });
      return availabilityRead;
    }
    function matching() {
      const challenges = challengeIDs();
      return data.schemes.filter(s => {
        if (state.challenges && !challenges.has(s.id)) return false;
        const family = families.get(s.family), domain = domains.get(family.domain);
        const names=window.LandscapeViews.schemeNames(s);
        return [s.name,names.short,names.full,s.id,s.summary,...s.tags,family.name,domain.name,...s.assumptions.map(id => assumptions.get(id).name)]
          .join(' ').toLowerCase().includes(state.query.toLowerCase());
      });
    }
    function render() {
      if (destroyed) return;
      // Measure before clearing the graph, so layout never observes an empty map.
      renderedWidth = map.clientWidth; rendered = true;
      renderedReleaseState = releaseState();
      const entries = matching(); map.replaceChildren(); map.classList.add('alternative-view');
      $('.workspace').dataset.view = 'regions';
      window.LandscapeViews.render('regions', map, entries, {
        width:renderedWidth, domains:data.domains, families:data.families, relationships:data.relationships,
        schemes:data.schemes, challenges:challengeIDs(), onlyChallenges:state.challenges,
        domain:state.domain, connections:state.connections, query:state.query,
        selected:state.selected, select:openScheme, openRegion
      });
      const count = state.domain ? entries.filter(s => families.get(s.family).domain === state.domain).length : entries.length;
      $('#map-count').textContent = count + (count === 1 ? ' KEM' : ' KEMs');
      if (!count) map.append(el('p', 'empty', 'No matches. Try another search or turn off Challenges only.'));
      const filter = $('#challenges-only'); filter.disabled = !availabilityKnown;
      filter.setAttribute('aria-pressed',String(state.challenges));
      $('#show-connections').setAttribute('aria-pressed',String(state.connections));
      $('#show-connections').hidden = Boolean(state.domain);
      $('#challenge-availability').textContent = availabilityKnown ? '' : availabilityError ? 'Challenge availability unavailable.' : 'Loading challenge availability…';
      $('#retry-challenges').hidden = !availabilityError;
      connectionCaption();
    }
    function connectionCaption() {
      $('#filter-description').textContent = state.domain ? 'Select a scheme to see its details and related schemes.' :
        state.connections ? 'Lines show recorded comparisons, not security reductions.' : 'Select a category title to see every name.';
    }
    function openRegion(id, previous = state.domain) {
      state.domain = id; render();
      if (id) $('#map-region-'+id)?.focus({preventScroll:true});
      else map.querySelector('[data-region="'+previous+'"] .region-heading-button')?.focus({preventScroll:true});
    }
    function popup(title, content) {
      detailRequest++;
      $('#mobile-detail-title').textContent = title;
      detail.replaceChildren(content);
      if (!modal.open) modal.showModal();
      modal.scrollTop = 0;
    }
    function openScheme(id) {
      const scheme = schemes.get(id); if (!scheme) return;
      if (!modal.open) returnFocus = root.activeElement || document.activeElement;
      state.selected = id;
      for (const node of map.querySelectorAll('[data-scheme]')) {
        const selected = node.dataset.scheme === id;
        node.classList.toggle('is-selected', selected); node.setAttribute('aria-pressed', String(selected));
      }
      const card = el('article', 'detail-card');
      card.append(el('p', 'detail-path', families.get(scheme.family).name), el('h2', '', scheme.name));
      const sourceOf = ref => data.sources.find(source => source.id === ref.published_source);
      const notes = scheme.implementation_notes;
      if (notes) {
        const credits = el('p', 'map-credits');
        const proposal = el('a', '', notes.proposal.proposer);
        proposal.href = sourceOf(notes.proposal).url;
        const by = el('span', '', 'Proposed by '); by.append(proposal);
        credits.append(by, el('span', '', 'Reference code by ' + notes.author));
        card.append(credits);
      }
      card.append(el('p', 'detail-summary', scheme.summary));
      const actions = el('div', 'detail-actions');
      const read = el('a', '', 'Read research note');
      const ref = scheme.note_ref;
      read.href = ref.published_source ? sourceOf(ref).url :
        '#notebook?' + new URLSearchParams({note:'curated:' + ref.note_id,
          revision:ref.revision, sha256:ref.content_sha256});
      actions.append(read);
      const supplement = el('div', 'map-supplement');
      card.append(actions, supplement);
      function candidateParameters(profiles) {
        const section = el('details', 'map-parameters');
        section.append(el('summary', 'parameter-toggle', 'View candidate parameters'),
          el('p', '', profiles.description));
        const scroll = el('div', 'parameter-scroll');
        scroll.tabIndex = 0;
        scroll.setAttribute('role', 'region');
        scroll.setAttribute('aria-label', profiles.caption);
        const table = el('table');
        table.setAttribute('aria-label', profiles.caption);
        const head = el('thead'), heading = el('tr');
        for (const column of profiles.columns) {
          const cell = el('th', '', column);
          cell.scope = 'col'; heading.append(cell);
        }
        head.append(heading);
        const body = el('tbody');
        for (const values of profiles.rows) {
          const row = el('tr');
          for (const value of values) row.append(el('td', '', String(value)));
          body.append(row);
        }
        table.append(head, body);
        scroll.append(table); section.append(scroll);
        return section;
      }
      function challengePolicy({reason, history_retained}) {
        const policy = el('details', 'challenge-policy');
        const summary = el('summary', '', history_retained ? 'Challenges paused' : 'Challenges unavailable');
        const icon = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
        icon.setAttribute('viewBox', '0 0 16 16'); icon.setAttribute('aria-hidden', 'true');
        const path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
        for (const [name, value] of Object.entries({d:'M5 7V4a3 3 0 0 1 6 0v3M3.5 7h9v7h-9z',fill:'none',stroke:'currentColor','stroke-width':'1.4','stroke-linejoin':'round'})) path.setAttribute(name, value);
        icon.append(path); summary.prepend(icon);
        policy.append(summary, el('p', '', history_retained ?
          'This scheme is used in deployed products. Past solves and points are preserved.' :
          reason === 'deployed_scheme' ?
          'Crucible does not offer challenges for schemes that protect widely deployed systems.' :
          'New challenges are not enabled for this release.'));
        return policy;
      }
      // A current overview supersedes candidate parameters, even on locked
      // schemes. Wait for the catalogue before treating an entry as map-only.
      const addReleaseActions = () => {
        const releases = currentReleases();
        if (!Array.isArray(releases) || (!availabilityKnown && !releases.length)) return;
        const release = releases.find(item => item.id === id && item.version != null);
        const key = JSON.stringify([release?.version, release?.generation_admission]);
        if (actions.dataset.release === key) return;
        actions.dataset.release = key;
        const open = actions.querySelector('.scheme-action');
        supplement.replaceChildren();
        if (release) {
          const link = open || el('a', 'scheme-action', 'Open scheme');
          link.href = schemePath(release);
          if (!open) actions.prepend(link);
          if (!offersChallenge(release)) supplement.append(challengePolicy(release.generation_admission));
        } else {
          open?.remove();
          if (scheme.parameter_table) supplement.append(candidateParameters(scheme.parameter_table));
        }
      };
      if (notes) {
        const section = el('details', 'map-review');
        section.append(el('summary', '', 'Implementation notes'));
        for (const ref of notes.references) {
          const source = sourceOf(ref);
          const link = el('a', '', source.title);
          link.href = source.url;
          section.append(link, el('p', '', source.scope));
        }
        card.append(section);
      }
      addReleaseActions();
      const related = new Map();
      for (const relation of data.relationships) {
        if (relation.from !== id && (relation.to !== id || relation.from_card_only)) continue;
        const other = relation.from === id ? relation.to : relation.from;
        if (schemes.has(other) && !related.has(other)) related.set(other, relation);
      }
      if (related.size) {
        const section = el('section','related-schemes'); section.append(el('h3','','Related schemes'));
        for (const [otherId, relation] of related) {
          const other = schemes.get(otherId);
          const button = el('button','related-button'); button.type = 'button';
          button.append(el('strong','',other.name), el('span','',relation.label));
          button.addEventListener('click',() => openScheme(other.id)); section.append(button);
        }
        card.append(section);
      }
      popup('Scheme', card);
      const token = detailRequest;
      const current = () => !destroyed && visible && modal.open && token === detailRequest;
      let linksPending = false;
      const refreshLinks = () => {
        if (linksPending) return;
        linksPending = true;
        actions.querySelector('.map-links-retry')?.remove();
        releaseAvailability(true).then(() => {
          if (current()) addReleaseActions();
        }).catch(() => {
          if (!current()) return;
          const retry = el('button', 'map-links-retry', 'Retry scheme links'); retry.type = 'button';
          retry.addEventListener('click', refreshLinks); actions.append(retry);
        }).finally(() => { linksPending = false; });
      };
      refreshLinks();
    }
    function centerNetwork() {
      const bounds = map.getBoundingClientRect();
      const inset = bounds.height <= window.innerHeight - 48 ? (window.innerHeight - bounds.height) / 2 : 24;
      window.scrollTo({top:Math.max(0, window.scrollY + bounds.top - inset),
        behavior:window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth'});
    }
    $('#challenges-only').addEventListener('click', () => {
      if (!availabilityKnown) return;
      state.challenges = !state.challenges; render(); centerNetwork();
    });
    $('#show-connections').addEventListener('click', () => {
      if (state.domain) return;
      state.connections = !state.connections;
      $('#show-connections').setAttribute('aria-pressed',String(state.connections));
      map.querySelector('.region-board')?.classList.toggle('show-connections',state.connections);
      connectionCaption();
    });
    $('#retry-challenges').addEventListener('click', () => { void releaseAvailability().catch(() => {}); });
    search.addEventListener('input', () => { state.query = search.value.trim(); render(); });
    $('#close-details').addEventListener('click', () => modal.close());
    modal.addEventListener('click', event => {
      if (event.target !== modal || !Number.isFinite(event.clientX) || !Number.isFinite(event.clientY)) return;
      const bounds = modal.getBoundingClientRect();
      if (event.clientX < bounds.left || event.clientX > bounds.right ||
          event.clientY < bounds.top || event.clientY > bounds.bottom) modal.close();
    });
    modal.addEventListener('close', () => {
      detailRequest++;
      const previous = state.selected; state.selected = null;
      if (!destroyed) {
        for (const node of map.querySelectorAll('[data-scheme]')) {
          node.classList.remove('is-selected'); node.setAttribute('aria-pressed', 'false');
        }
        if (visible) {
          const target = returnFocus?.isConnected && !returnFocus.hidden ? returnFocus : map.querySelector('[data-scheme="'+previous+'"]:not([hidden])');
          (target || search).focus();
        }
      }
    });
    const onKey = event => { if (event.key === 'Escape' && !modal.open && state.domain) { event.preventDefault(); openRegion(null); } };
    root.addEventListener('keydown',onKey);
    // Hover does not move keyboard focus into the shadow tree. Listen on its
    // owning document so Escape can dismiss a name from either input method.
    const keyTarget=root.ownerDocument||root;
    const onNameEscape=event=>{
      if(event.key==='Escape'&&visible&&window.LandscapeViews.dismissFullNames(map)){
        event.preventDefault();event.stopPropagation();
      }
    };
    keyTarget.addEventListener('keydown',onNameEscape,true);
    // ResizeObserver runs before paint: replace the old geometry in that same
    // cycle instead of briefly stretching a mobile SVG across a desktop width.
    // A height-only observation after rendering must keep the current DOM.
    const onResize = () => {
      if (!destroyed && visible && map.clientWidth > 0 && map.clientWidth !== renderedWidth) render();
    };
    const observer = typeof ResizeObserver === 'function' ? new ResizeObserver(onResize) : null;
    if (observer) observer.observe(map);
    else window.addEventListener('resize', onResize);
    return {
      show() { if (!destroyed) { visible = true; if (!rendered || map.clientWidth !== renderedWidth || renderedReleaseState !== releaseState()) render(); void releaseAvailability().catch(() => {}); } },
      hide() { visible = false; detailRequest++; window.LandscapeViews.dismissFullNames(map); if (modal.open) modal.close(); },
      destroy() {
        destroyed = true; visible = false; detailRequest++; observer?.disconnect();
        window.removeEventListener('resize', onResize);
        root.removeEventListener('keydown',onKey);
        keyTarget.removeEventListener('keydown',onNameEscape,true);
        window.LandscapeViews.dismissFullNames(map);
        if (modal.open) modal.close();
      }
    };
  }
  window.CrucibleResearchMap = Object.freeze({mount});
  // Existing direct links enter the same notebook shell instead of a second page.
  if (document.getElementById('landscape')) window.location.replace('/#notebook?view=map');
})();
