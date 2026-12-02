/* Read-only Regions map, mounted inside the research notebook. */
(() => {
  'use strict';
  function mount(root, {currentReleases = () => [], loadReleases = async () => {}, loadNotes = async () => window.CRUCIBLE_NOTES} = {}) {
    const data = window.CRUCIBLE_LANDSCAPE;
    let notes = window.CRUCIBLE_NOTES || null;
    const {el, body, tag, noteHref} = window.NoteUI;
    const $ = selector => root.querySelector(selector);
    const schemes = new Map(data.schemes.map(s => [s.id, s]));
    const families = new Map(data.families.map(f => [f.id, f]));
    const domains = new Map(data.domains.map(d => [d.id, d]));
    const assumptions = new Map(data.assumptions.map(a => [a.id, a]));
    const challengeIDs = () => new Set((currentReleases() || []).filter(r => r.version != null).map(r => r.id));
    let noteById = notes ? new Map(notes.notes.map(n => [n.id, n])) : null;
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
      card.append(el('p', 'detail-summary', scheme.summary));
      const actions = el('div', 'detail-actions');
      const read = el('a', '', 'Read research note'); read.href = noteHref(scheme.note_ref.note_id, scheme.note_ref.revision);
      actions.append(read);
      // The map's scoring snapshot is historical context, not navigation
      // authority. Resolve actions against the shell's current catalogue.
      const addReleaseActions = () => {
        const releases = currentReleases();
        const release = Array.isArray(releases) && releases.find(item => item.id === id && item.version != null);
        if (!release || actions.querySelector('.challenge-action')) return;
        const href = '#scheme/' + encodeURIComponent(release.id) + '/' + encodeURIComponent(release.version);
        const challenge = el('a', 'challenge-action', 'Open challenge');
        challenge.href = '#challenge/' + encodeURIComponent(release.id) + '/' + encodeURIComponent(release.version) + '?view=challenge';
        const parameters = el('a', '', 'View parameters');
        parameters.href = href;
        actions.prepend(challenge); actions.append(parameters);
      };
      addReleaseActions();
      card.append(actions);
      const related = [...new Set(data.relationships.filter(r => r.from === id || r.to === id)
        .map(r => r.from === id ? r.to : r.from))].map(key => schemes.get(key)).filter(Boolean);
      if (related.length) {
        const section = el('section','related-schemes'); section.append(el('h3','','Related schemes'));
        for (const other of related) {
          const button = el('button','related-button',other.name); button.type = 'button';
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
          const retry = el('button', 'map-links-retry', 'Retry challenge links'); retry.type = 'button';
          retry.addEventListener('click', refreshLinks); actions.append(retry);
        }).finally(() => { linksPending = false; });
      };
      refreshLinks();
    }
    function withNotes(renderNote) {
      if (destroyed || !visible) return;
      if (notes) { renderNote(); return; }
      const pending = el('div', 'map-reading'); pending.setAttribute('aria-busy', 'true');
      const status = el('p', 'sr-only', 'Loading research note…'); status.setAttribute('role', 'status');
      pending.append(status); popup('Research note', pending);
      const token = detailRequest;
      Promise.resolve().then(loadNotes).then(value => {
        if (destroyed || !visible || token !== detailRequest || !modal.open) return;
        if (!Array.isArray(value?.notes)) throw new Error('Research notes unavailable.');
        notes = value; noteById = new Map(notes.notes.map(note => [note.id, note]));
        renderNote();
      }).catch(() => {
        if (destroyed || !visible || token !== detailRequest || !modal.open) return;
        const message = el('div'); message.append(el('p', '', 'The research note could not be loaded.'));
        const retry = el('button', 'related-button', 'Try again'); retry.type = 'button';
        retry.addEventListener('click', () => withNotes(renderNote)); message.append(retry);
        popup('Research note', message);
      });
    }
    function openNote(id, revision) {
      const note = noteById.get(id), content = note?.revisions.find(r => r.revision === revision);
      if (!content) return;
      const article = el('article', 'map-note');
      article.append(el('h2', '', content.title));
      const tags = el('div', 'note-tags'); content.tags.forEach(value => tags.append(tag(value))); article.append(tags);
      article.append(el('h3', '', 'Claim'), el('p', '', content.claim),
        el('h3', '', 'Conditions & scope'), el('p', '', content.conditions), body(content.body));
      if (content.references.length) {
        article.append(el('h3', '', 'Sources'));
        const list = el('ol', 'note-sources');
        for (const reference of content.references) {
          const item = el('li'), link = el('a', '', reference.title + ' ↗');
          link.href = reference.url; link.target = '_blank'; link.rel = 'noopener noreferrer';
          item.append(link, el('p', '', reference.scope)); list.append(item);
        }
        article.append(list);
      }
      if (notes.extensions?.editorial_selection?.archived?.[id]) article.append(el('p', 'detail-footnote', 'Archived background reference. Retained for existing citations.'));
      article.append(el('p', 'detail-footnote', 'Curated research note · revision ' + revision + '. Descriptive source material; not a mathematical certification.'));
      if (state.selected) {
        const back = el('button', 'related-button', '← Back to scheme'); back.type = 'button';
        back.addEventListener('click', () => openScheme(state.selected)); article.append(back);
      }
      popup('Research note', article);
    }
    function notesWithTag(value) {
      const article = el('article', 'map-note'); article.append(el('h2', '', value ? 'Notes tagged ' + window.NoteUI.label(value) : 'Map research notes'));
      const list = el('div', 'map-note-list');
      for (const note of notes.notes) {
        if (Object.hasOwn(notes.extensions?.editorial_selection?.archived || {}, note.id)) continue;
        const latest = note.revisions[note.revisions.length - 1];
        if (value && !latest.tags.includes(value)) continue;
        const button = el('button', '', latest.title); button.type = 'button';
        button.addEventListener('click', () => openNote(note.id, latest.revision)); list.append(button);
      }
      article.append(list); popup('Research notes', article);
    }
    function onClick(event) {
      const link = event.target.closest('a'); if (!link) return;
      const href = link.getAttribute('href') || '';
      const match = href.match(/^(?:\/map\/)?notes\.html(?:#(.*))?$/);
      if (!match) return;
      event.preventDefault();
      let parts; try { parts = (match[1] || '').split('/').map(decodeURIComponent); } catch { return; }
      if (parts[0] === 'note') withNotes(() => openNote(parts[1], Number(parts[2])));
      else withNotes(() => notesWithTag(parts[0] === 'tag' ? parts[1] : ''));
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
    root.addEventListener('click', onClick);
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
        window.removeEventListener('resize', onResize); root.removeEventListener('click', onClick);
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
