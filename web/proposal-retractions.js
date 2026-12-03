/* Explicit author decisions. Authored note tags cannot manufacture this state. */
(() => {
  'use strict';
  const node = (tag, text, cls) => { const n = document.createElement(tag); if (text !== undefined) n.textContent = text; if (cls) n.className = cls; return n; };
  function mount(host, {record, kind, api, current, onSuccess}) {
    if (record.retracted) {
      const box = node('section', undefined, 'proposal-retraction');
      box.append(node('strong', 'Retracted'));
      if (record.retraction?.reason) box.append(node('p', record.retraction.reason, 'proposal-retraction-reason'));
      const ref = record.retraction?.supporting_note;
      if (ref?.note_id && Number.isSafeInteger(ref.revision) && /^[a-f0-9]{64}$/.test(ref.content_sha256 || '')) {
        const link = node('a', 'Read supporting note →', 'text-button');
        link.href = '#notebook?' + new URLSearchParams({note:ref.note_id,revision:String(ref.revision),sha256:ref.content_sha256}); box.append(link);
      }
      box.append(node('p', 'Withdrawn by the proposer. The original evidence and review history remain available.', 'field-hint'));
      host.append(box); return;
    }
    if (record.can_retract !== true || window.CrucibleImplementation?.status(record, kind) === 'completed') return;
    const trigger = node('button', 'Retract proposal', 'nb-button'); trigger.type = 'button';
    const dialog = node('dialog', undefined, 'nb-dialog nb-publish-dialog'); dialog.setAttribute('aria-label', 'Retract proposal?');
    const heading = node('div', undefined, 'nb-dialog-heading'); heading.append(node('h2', 'Retract proposal?'));
    const form = node('form', undefined, 'nb-form');
    form.append(node('p', 'Your note and previous reviews will remain available.', 'nb-publication-intro'));
    const error = node('p', '', 'nb-error'); error.setAttribute('role', 'alert');
    const actions = node('div', undefined, 'nb-form-actions');
    const cancel = node('button', 'Cancel', 'nb-button'); cancel.type = 'button';
    const submit = node('button', 'Retract proposal', 'nb-button nb-primary'); submit.type = 'submit';
    actions.append(cancel, submit); form.append(error, actions); dialog.append(heading, form); host.append(trigger, dialog);
    let pending = null, busy = false, backdrop = false;
    const present = () => current() && dialog.isConnected;
    const close = () => { if (busy) return; dialog.close(); if (current() && trigger.isConnected) trigger.focus(); };
    trigger.addEventListener('click', () => { if (!present() || dialog.open) return; dialog.showModal(); cancel.focus(); });
    cancel.addEventListener('click', close);
    dialog.addEventListener('cancel', event => { event.preventDefault(); close(); });
    const outside = event => { if (event.target !== dialog) return false; const box = dialog.getBoundingClientRect(); return event.clientX < box.left || event.clientX > box.right || event.clientY < box.top || event.clientY > box.bottom; };
    dialog.addEventListener('pointerdown', event => { backdrop = event.isPrimary && event.button === 0 && outside(event); });
    dialog.addEventListener('pointercancel', () => { backdrop = false; });
    dialog.addEventListener('click', event => { const began = backdrop; backdrop = false; if (began && outside(event)) close(); });
    form.addEventListener('submit', async event => {
      event.preventDefault(); if (busy || !present() || !dialog.open) return;
      pending ||= {idempotency_key:crypto.randomUUID(),
        ...(kind === 'scheme' ? {expected_revision:record.revision,content_sha256:record.content_sha256} : {packet_sha256:record.packet_sha256})};
      busy = true; submit.disabled = cancel.disabled = true; error.textContent = '';
      try {
        const path = kind === 'scheme' ? '/api/protocol/proposals/' : '/api/notebook/research-requests/';
        const result = await api(path + encodeURIComponent(record.id) + '/retraction', pending);
        if (!present()) return;
        const receipt = kind === 'scheme' ? result.proposal : result.request;
        if (receipt?.id !== record.id || receipt.retracted !== true) throw Error('The retraction receipt could not be confirmed.');
        pending = null; dialog.close(); await onSuccess();
      } catch (failure) {
        if (!present()) return;
        const uncertain = !failure.status || failure.status >= 500;
        error.textContent = failure.message + (uncertain ? ' Retry to confirm the same retraction.' : '');
        if (!uncertain) pending = null;
        submit.textContent = uncertain ? 'Retry retraction' : 'Retract proposal';
      } finally { if (present()) { busy = false; submit.disabled = cancel.disabled = false; } }
    });
  }
  window.CrucibleRetractions = Object.freeze({mount});
})();
