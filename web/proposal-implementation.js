/* Implementation follows a recorded decision; it never activates a release. */
(() => {
  'use strict';
  const labels = {awaiting_publication:'Awaiting publication', awaiting_review:'Awaiting review', awaiting_implementation:'Accepted', in_progress:'Implementation in progress', completed:'Implemented', changes_requested:'Needs revision', declined:'Declined', retracted:'Retracted', withdrawn:'Withdrawn', superseded:'Superseded', test_review:'Test review only', withheld:'Review unavailable', retired:'Retired request'};
  const node = (tag, text, cls) => { const n = document.createElement(tag); if (text !== undefined) n.textContent = text; if (cls) n.className = cls; return n; };
  const label = status => labels[status] || 'Progress unavailable';
  const dateLabel = value => typeof value === 'number' && Number.isFinite(value) && value > 0 ? new Date(value * 1000).toLocaleDateString('en-GB', {day:'numeric',month:'short',year:'numeric',timeZone:'UTC'}) : '';
  const endpoint = (kind, id) => '/api/proposal-implementations/' + encodeURIComponent(kind) + '/' + encodeURIComponent(id);
  // One presentation of existing decisions; these labels never grant authority.
  function status(record, kind = 'research') {
    if (record.source_withdrawn_by_author || record.proposal_case?.closed === 'withdrawn') return 'withdrawn';
    if (record.withdrawn_source) return 'withheld';
    if (!record.assessment && record.proposal_case?.is_current === false) return 'superseded';
    if (record.retracted) return 'retracted';
    const decision = kind === 'scheme' ? record.status : record.assessment?.outcome ?? record.status;
    if (record.retired && !record.assessment) return 'retired';
    if (record.assessment?.test_only_self_review || record.test_only_self_review) return 'test_review';
    if (decision === 'changes_requested') return 'changes_requested';
    if (['decline','declined'].includes(decision)) return 'declined';
    if (['approved','recommend'].includes(decision)) {
      return ['awaiting_implementation','in_progress','completed'].includes(record.implementation?.status)
        ? record.implementation.status : 'awaiting_implementation';
    }
    if (record.review_available === false) return 'awaiting_publication';
    return 'awaiting_review';
  }
  function mountStatus(host, {record, kind, review = null, action = null, ...options}) {
    const state = status(record, kind), initial = record.implementation;
    const progress = valid(initial, kind, record.id) && initial.status === state ? initial :
      {kind, target_id:record.id, status:state, eligible:false, can_update:false, events:[]};
    return mount(host, {...options, initial:progress, kind, targetId:record.id,
      proposal:{review:review || record.assessment, action}});
  }
  function evidenceLink(value) {
    if (typeof value !== 'string' || !value.trim()) throw Error('Add an HTTPS evidence link or an exact note citation.');
    const base = new URL(window.location.href), link = new URL(value.trim(), base.origin + '/');
    if (link.username || link.password) throw Error('Evidence links must not contain credentials.');
    if (link.origin === base.origin && link.hash.startsWith('#notebook?')) {
      const fields = new URLSearchParams(link.hash.slice(10)), revision = Number(fields.get('revision'));
      if (fields.has('loc') && (fields.size !== 5 || !fields.has('passage') || !/^P\.[1-9][0-9]{0,9}$/.test(fields.get('loc') || '') || Number(fields.get('loc').slice(2)) > 2147483647)) throw Error('Use the copied loc link with its exact source.');
      if (link.pathname !== '/' || link.search || !fields.get('note') || !Number.isSafeInteger(revision) || revision < 1 || !/^[a-f0-9]{64}$/.test(fields.get('sha256') || '')) throw Error('Use the exact note link from “Cite this note”, including its revision and content hash.');
      const allowed = new Set(['note','revision','sha256','location','note_section','statement','argument','passage','loc']);
      if ([...fields.keys()].some(key => !allowed.has(key) || fields.getAll(key).length !== 1) || ['location','note_section','statement','argument','passage'].filter(key => fields.has(key)).length > 1) throw Error('Use one exact note or passage citation.');
      if (fields.has('passage') && !/^p1-(?:b|s-[a-z][a-z0-9-]{0,63})-(?:0|[1-9][0-9]{0,4})-[1-9][0-9]{0,4}$/.test(fields.get('passage'))) throw Error('Use a passage citation copied from its saved note.');
      return '/#notebook?' + fields;
    }
    if (link.protocol !== 'https:' || link.port && link.port !== '443') throw Error('External evidence needs an HTTPS link on its standard port.');
    return link.href;
  }
  function valid(record, kind, id, compact = false) {
    return record && record.kind === kind && record.target_id === id && Object.hasOwn(labels, record.status) &&
      typeof record.eligible === 'boolean' && typeof record.can_update === 'boolean' &&
      (!record.eligible || typeof record.decision_id === 'string' && record.decision_id && (compact || /^[a-f0-9]{64}$/.test(record.decision_sha256 || '')));
  }
  function mount(host, {initial, kind, targetId, api, current, onChange = () => {}, proposal = null}) {
    if (!valid(initial, kind, targetId)) return;
    const box = node('section', undefined, 'proposal-implementation' + (proposal ? ' proposal-progress' : '')); host.append(box);
    let record = initial, request = 0;
    const present = () => current() && box.isConnected;
    const linkList = evidence => {
      const list = node('ul', undefined, 'implementation-evidence');
      for (const item of evidence || []) {
        try {
          const href = evidenceLink(item.url), link = node('a', item.label || 'Evidence'); link.href = href;
          if (!href.startsWith('/#')) { link.target = '_blank'; link.rel = 'noopener noreferrer'; }
          const row = node('li'); row.append(link); list.append(row);
        } catch { list.append(node('li', 'Evidence link unavailable')); }
      }
      return list;
    };
    function render() {
      if (!present()) return;
      box.replaceChildren();
      box.dataset.status = record.status;
      const heading = node('div', undefined, 'implementation-heading');
      heading.append(node('h3', proposal ? 'Proposal — ' + label(record.status) : 'Implementation'));
      if (!proposal) heading.append(node('span', label(record.status), 'implementation-status'));
      else heading.querySelector('h3').className = 'implementation-status';
      box.append(heading);
      if (!proposal && record.eligible) {
        const steps = node('ol', undefined, 'implementation-steps'); steps.setAttribute('aria-label', 'Implementation progress');
        for (const status of [...(proposal ? ['awaiting_review'] : []),'awaiting_implementation','in_progress','completed']) {
          const step = node('li', proposal ? ({awaiting_review:'Review',awaiting_implementation:'Accepted',in_progress:'In progress',completed:'Completed'})[status] : label(status)); if (status === record.status) step.setAttribute('aria-current', 'step'); steps.append(step);
        }
        box.append(steps);
      }
      if (record.responsible?.handle) box.append(node('p', 'Responsible · ' + record.responsible.handle, 'implementation-meta'));
      else if (record.actor?.handle) box.append(node('p', ['Updated by ' + record.actor.handle, dateLabel(record.updated_at)].filter(Boolean).join(' · '), 'implementation-meta'));
      const events = Array.isArray(record.events) ? record.events : [], latest = events.find(event => event.id === record.head_event_id);
      if (latest) {
        if (!['Marked implemented.','Accepted for implementation.'].includes(latest.summary)) box.append(node('p', latest.summary, 'implementation-update'));
        if (latest.evidence?.length) box.append(linkList(latest.evidence));
      }
      if (proposal) {
        const review = proposal.review;
        if (review) {
          const feedback = node(latest ? 'details' : 'div', undefined, 'proposal-feedback');
          if (latest) feedback.append(node('summary', 'Review decision'));
          if (review.reviewer?.handle) feedback.append(node('p', ['Reviewed by ' + review.reviewer.handle,dateLabel(review.created_at)].filter(Boolean).join(' · '), 'implementation-meta'));
          const findings = review.findings || review.notes;
          if (findings) feedback.append(node('p', findings, 'implementation-update'));
          if (review.limitations) {
            const remaining = node(record.status === 'changes_requested' ? 'div' : 'details', undefined, 'proposal-review-limits');
            remaining.append(node(record.status === 'changes_requested' ? 'h4' : 'summary', record.status === 'changes_requested' ? 'To address' : 'Review scope'), node('p', review.limitations, 'implementation-update'));
            feedback.append(remaining);
          }
          if (review.evidence) {
            const evidence = node('details', undefined, 'proposal-review-limits');
            evidence.append(node('summary', 'Review evidence'), node('p', review.evidence, 'implementation-update')); feedback.append(evidence);
          }
          if (review.checks) {
            const checks = node('details', undefined, 'proposal-review-limits'); checks.append(node('summary', 'Review checks'));
            for (const [key,title] of Object.entries({sources:'Sources',mathematics:'Mathematics',reproduction:'Reproduction',correctness:'Correctness',tier_design:'Default progression',parameter_selection:'Parameter selection'})) {
              const value = review.checks[key]; if (value === undefined) continue;
              checks.append(node('p', title + ': ' + ({checked:'checked within the review’s scope',not_checked:'not checked',gaps:'gaps found',true:'reviewed',false:'not reviewed'})[String(value)], 'implementation-meta'));
            }
            feedback.append(checks);
          }
          box.append(feedback);
        }
        const next = {awaiting_review:'A reviewer will assess the submitted version. No action is needed from you.',
          awaiting_implementation:'Accepted for follow-through. Implementation has not started yet.',
          in_progress:'Implementation is underway. Updates and evidence appear here.',
          completed:'The agreed work is recorded as completed; see the evidence above.',
          changes_requested:'Address the feedback in your source note, then submit it for another review.',
          declined:'This submission is closed. The published note remains available.',
          retracted:'This request has been withdrawn. Its earlier review remains recorded.',
          test_review:'This test decision does not replace independent review.',
          withheld:'A source is no longer available for this review.',retired:'This request type is no longer used.'}[record.status];
        if (next && ['awaiting_implementation','test_review','withheld','retired'].includes(record.status)) box.append(node('p', next, 'proposal-next-step'));
        if (proposal.action) {
          const action = proposal.action, link = node(action.run ? 'button' : 'a', action.label, 'text-button proposal-next-action');
          if (action.run) { link.type = 'button'; link.addEventListener('click', () => { if (present()) action.run(); }); }
          else if (typeof action.href === 'string' && action.href.startsWith('#')) link.href = action.href;
          else return;
          box.append(link);
        }
      }
      if (events.length > 1) {
        const history = node('details', undefined, 'implementation-history'); history.append(node('summary', 'Earlier updates'));
        for (const event of events.filter(value => value.id !== record.head_event_id).reverse()) {
          const entry = node('article'); entry.append(node('strong', label(event.status)), node('p', event.summary));
          if (event.actor?.handle) entry.append(node('p', ['Recorded by ' + event.actor.handle,dateLabel(event.created_at)].filter(Boolean).join(' · '), 'implementation-meta'));
          if (event.evidence?.length) entry.append(linkList(event.evidence)); history.append(entry);
        }
        box.append(history);
      }
      if (!proposal) box.append(node('p', record.eligible ? 'Tracks delivery of the approved next step. Completion does not certify research, activate a challenge or award points.' :
        events.length ? 'Earlier progress remains recorded. This decision is no longer eligible for implementation updates.' :
          'Implementation starts after an independent approval of this proposal.', 'implementation-scope'));
      if (record.can_update === true && record.eligible === true && Array.isArray(record.events)) editor();
    }
    function editor() {
      if (record.status === 'completed') return;
      const trigger = node('button', 'Mark implemented', 'nb-button implementation-complete'); trigger.type = 'button';
      const dialog = node('dialog', undefined, 'nb-dialog nb-publish-dialog'); dialog.setAttribute('aria-label', 'Mark implemented?');
      const heading = node('div', undefined, 'nb-dialog-heading'); heading.append(node('h2', 'Mark implemented?'));
      const form = node('form', undefined, 'nb-form'); form.append(node('p', 'Confirm that the accepted proposal has been implemented.', 'nb-publication-intro'));
      const error = node('p', '', 'nb-error'); error.setAttribute('role', 'alert');
      const actions = node('div', undefined, 'nb-form-actions'), cancel = node('button', 'Cancel', 'nb-button'), submit = node('button', 'Mark implemented', 'nb-button nb-primary');
      cancel.type = 'button'; submit.type = 'submit'; actions.append(cancel, submit); form.append(error, actions); dialog.append(heading, form); box.append(trigger, dialog);
      let pending = null, busy = false;
      const close = () => { if (busy) return; dialog.close(); if (present()) trigger.focus(); };
      trigger.addEventListener('click', () => { if (!present() || dialog.open) return; dialog.showModal(); cancel.focus(); });
      cancel.addEventListener('click', close); dialog.addEventListener('cancel', event => { event.preventDefault(); close(); });
      form.addEventListener('submit', async event => {
        event.preventDefault(); if (busy || !present() || !dialog.open) return;
        pending ||= {decision_id:record.decision_id, expected_event_id:record.head_event_id || null,
          status:'completed', summary:'Marked implemented.', evidence:[], idempotency_key:crypto.randomUUID()};
        busy = true; submit.disabled = cancel.disabled = true; error.textContent = '';
        try {
          const result = await api(endpoint(kind, targetId) + '/events', pending);
          if (!present()) return;
          const receipt = result.event;
          if (!valid(result.implementation, kind, targetId) || result.implementation.decision_id !== pending.decision_id ||
              !receipt?.id || receipt.id === pending.expected_event_id || receipt.status !== pending.status ||
              receipt.summary !== pending.summary || !Array.isArray(receipt.evidence) || receipt.evidence.length) throw Error('Completion could not be confirmed.');
          record = result.implementation; pending = null; dialog.close(); render(); onChange(record);
        } catch (failure) {
          if (!present()) return;
          if ([401,403,404].includes(failure.status)) {
            dialog.close(); box.replaceChildren(node('p', 'Implementation progress is no longer available.', 'implementation-meta')); return;
          }
          const uncertain = !failure.status || failure.status >= 500;
          error.textContent = failure.message + (uncertain ? ' Retry to confirm the same action.' : '');
          if (!uncertain) pending = null;
          submit.textContent = uncertain ? 'Retry confirmation' : 'Mark implemented';
          if (failure.status === 409) {
            submit.disabled = true;
            const refresh = node('button', 'Refresh', 'nb-link'); refresh.type = 'button';
            refresh.addEventListener('click', () => { dialog.close(); void load(); }); error.append(' ', refresh);
          }
        } finally { if (present()) { busy = false; cancel.disabled = false; if (!error.querySelector('button')) submit.disabled = false; } }
      });
    }
    async function load() {
      const token = ++request;
      if (!present() || !record.decision_id) return;
      try {
        const result = await api(endpoint(kind, targetId) + '?' + new URLSearchParams({decision_id:record.decision_id}));
        if (!present() || token !== request) return;
        if (!valid(result.implementation, kind, targetId) || result.implementation.decision_id !== record.decision_id) throw Error('Implementation progress could not be verified.');
        record = result.implementation; render();
      } catch (error) {
        if (!present() || token !== request) return;
        if ([401,403,404].includes(error.status)) { box.replaceChildren(node('p', 'Implementation progress is no longer available.', 'implementation-meta')); return; }
        box.querySelector('.implementation-read-error')?.remove();
        const message = node('p', 'Progress could not be refreshed. ', 'implementation-read-error');
        const retry = node('button', 'Try again', 'text-button'); retry.type = 'button'; retry.addEventListener('click', load); message.append(retry); box.append(message);
      }
    }
    render(); if (!Array.isArray(initial.events) && initial.decision_id) void load();
  }
  window.CrucibleImplementation = Object.freeze({mount, mountStatus, status, label, valid, evidenceLink});
})();
