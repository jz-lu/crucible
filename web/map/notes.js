/* Old map bookmarks use the ordinary reader, including historical revisions. */
(() => {
  'use strict';
  let parts;
  try { parts = location.hash.slice(1).split('/').map(decodeURIComponent); }
  catch { parts = []; }
  const fields = new URLSearchParams();
  if (parts[0] === 'note' && parts.length === 3 && /^[a-z0-9][a-z0-9-]*$/.test(parts[1]) &&
      /^[1-9][0-9]*$/.test(parts[2]) && Number.isSafeInteger(Number(parts[2]))) {
    fields.set('note', 'curated:' + parts[1]);
    fields.set('revision', parts[2]);
  } else if (parts[0] === 'tag' && parts.length === 2 && parts[1]) {
    fields.set('tag', parts[1]);
  }
  // Old bookmarks did not carry hashes. Preserve their revision; the normal
  // reader resolves it. Never replace an old citation with a new foundation.
  location.replace('/#notebook' + (fields.size ? '?' + fields : ''));
})();
