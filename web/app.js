'use strict';

const $ = selector => document.querySelector(selector);
const homeOnInitialLoad = isHomeRoute();
// Keep the research interface dormant while the first MVP focuses on numerical challenges.
const RESEARCH_ENABLED = false;
// Honor the explicit release capability when it is supplied by the server.
const bountyFeatureAvailable = () => window.CrucibleFeatures?.bounties !== false &&
  (document.documentElement || document.querySelector('html'))?.getAttribute?.('data-bounties-enabled') !== 'false';
const state = {
  auth: {}, authPanel: 'signin', githubBusy: false, githubPending: false, githubCompleteBusy: false, authCallbackBusy: false, githubLinkContext: null,
  passwordResetToken: null, passwordResetBusy: false, passwordRecoveryBusy: false, authRecoveryEntry: false,
  invitationPresented: null, invitationInspection: 0, invitationRequest: 0, invitationResendAt: 0,
  signupToken: null, signupPresented: null, signupRequest: 0, signupBusy: false,
  access: null, sessionResolved: false, invitationToken: null, invitationBusy: false, invitationDelivery: null, invitationIssue: null,
  returnRoute: null, protectedLoaded: false, canManageBetaAccess: false, canInviteParticipants: false, canModerateAccounts: false,
  user: null, csrf: '', canReviewProposals: false, canSelfReviewProposals: false, schemes: [], profile: null, challenge: null,
  generationAdmission: null, methods: [], view: 'leaderboard', authMode: 'login', round: null,
  timeOffset: 0, ready: false, catalogueLoaded: false, challengeLoading: false, issueBusy: false,
  submitBusy: false, pendingAttempt: null, roundRefreshing: false,
  challengeRequest: 0, leaderboardRequest: 0, submissionChallenge: null,
  leaderboardDataKey: null, leaderboardPendingKey: null,
  historyRequest: 0, recoveryRequest: 0, catalogueRequest: 0, catalogueRevision: null, recoveryScoring: null, sessionRevision: 0,
  peopleRequest: 0, personRequest: 0, personHandle: null, personDataKey: null,
  people: [], peoplePagination: null,
  connectCode: null, connectRequest: 0, connection: null, connectBusy: false,
  agentTokenRequest: 0,
  agentTokens: [], agentTokenPagination: null,
  agentInstructionsKey: null, agentHandoff: null, challengeStartIntent: null, profileMetadataPending: null,
  screen: 'catalogue', reviewSection: 'flagged', schemeId: null, schemeVersion: null,
  overviewMetrics: {computation: 'keygen', security: 'ram'},
  importBusy: false, recoveryImportRequest: 0, submissionFormRevision: 0, submissionDraftBaseline: null,
};
let toastTimer;
const feedbackDraft = {owner:null, request:0, busy:false, sent:false};
let roundRetryAt = 0;
let sessionSynchronization = null, sessionSynchronizationError = null;
let documentEpoch = 0, documentRetired = false, initializationRequest = 0;
let newcomerOrientation = null, orientationSuspended = false, orientationReturnRoute = null;
let accountPoints = null, accountPointsLoad = null, accountPointsEpoch = 0, accountPointsAt = 0, accountPointsTimer = null;
let initializationPending = false, resumeInitialization = false;
let registrationController = null;
const researcherEditor = {account: null, request: 0, base: null, pending: null, open: false, busy: false, loading: false, conflict: false, contextRequired: false, guarded: false};
function ownsDocument(epoch) { return !documentRetired && documentEpoch === epoch; }
window.addEventListener('pagehide', () => {
  resumeInitialization = initializationPending || !state.sessionResolved || browsingRequests.size > 0 || Boolean(state.signupToken);
  documentRetired = true; documentEpoch++;
  // A restored document must not attach to requests owned by its retired visit.
  // Keep completed snapshots; detach only in-flight handoffs and read owners.
  catalogueLoad = null; mapCatalogueLoad = null; releaseLoads.clear();
  accountPointsEpoch++; accountPointsLoad = null; accountPointsAt = 0;
  if (accountPointsTimer !== null) clearTimeout(accountPointsTimer); accountPointsTimer = null;
  pendingReads.clear(); intendedReads.clear(); warmedReads.clear(); notebookEarlyReads.clear(); readViewEpoch++;
  sessionSynchronization = null; state.roundRefreshing = false;
  state.challengeStartIntent = null;
  notebookWorkspace?.invalidateReads?.(); reviewNotebookWorkspace?.invalidateReads?.();
  window.CrucibleResources?.invalidateReads?.();
  suspendResearcherEditor();
  resetSignupRequest();
  if (feedbackDraft.busy) resetFeedback(true);
});
window.addEventListener('pageshow', event => {
  documentRetired = false;
  const resume = event.persisted && resumeInitialization;
  resumeInitialization = false;
  if (resume) void initialize();
});
let notebookWorkspace = null;
let reviewNotebookWorkspace = null;
let proposalNoteEditor = null;
let proposalNoteEditorRequest = 0;
let notebookAssets = null;
let notebookAssetsReady = false;
const notebookAssetLoads = new Map();
const notebookAssetAttempts = new Map(); // Four fixed asset paths; no account data.
let notebookShowRequest = 0;
let catalogueLoad = null;
let mapCatalogueLoad = null;
let mapReleases = null;
// Navigation contains labels/progress only. Charts and challenge controls must
// resolve an exact complete release through this separate, page-memory cache.
const releaseDetails = new Map();
const releaseLoads = new Map();
let releaseGeneration = 0;
let navigationProjection = false;
let workspaceLoadRequest = 0;
const routeLoadingPanel = $('#route-loading');
// Only previously authorized read results live here, never credentials or rights.
// Revalidate reads on entry, sharing in-flight or recent user-intent requests.
// Bound both lifetime and size; nothing is persisted in browser storage.
const readViews = new Map();
const pendingReads = new Map();
const intendedReads = new Map();
const warmedReads = new Map();
const notebookEarlyReads = new Map();
let browseWarmScheduled = null, browseWarmRunning = false, browseWarmState = null;
let browseWarmIntent = null;
const BROWSE_WARM_BYTES = 4 * 1024 * 1024, BROWSE_WARM_JOBS = 24;
let readViewEpoch = 0;
// Page coordinates contain only cursors. Authorized summary rows use the same
// bounded, expiring in-memory cache as other views, never browser storage.
const activityPages = new Map();
const reviewProposalPages = new Map();
const activityRequests = new Map();
let activityKind = 'schemes';
let renderedReads = new WeakMap();
function invalidateReadViews({resourceReports = true, activityKinds = null} = {}) {
  const preservedActivity = activityKinds === null ? [] : [...readViews].filter(([key]) =>
    key.startsWith('activity:') && !activityKinds.some(kind => key.startsWith('activity:' + kind + ':')));
  if (activityKinds === null) activityPages.clear();
  else for (const kind of activityKinds) activityPages.delete(kind);
  reviewProposalPages.clear();
  readViews.clear();
  for (const [key, entry] of preservedActivity) readViews.set(key, entry);
  pendingReads.clear(); intendedReads.clear(); renderedReads = new WeakMap(); readViewEpoch++;
  warmedReads.clear(); notebookEarlyReads.clear(); referenceTimings.clear(); clearReviewProposals();
  if (resourceReports) window.CrucibleResources?.clear();
  browseWarmScheduled = null; browseWarmIntent = null;
}
function primeRead(key, path) {
  for (const [oldKey, entry] of intendedReads) if (entry.done && Date.now() - entry.at >= 10000) intendedReads.delete(oldKey);
  if (!hasAccess() || navigator.connection?.saveData || cachedRead(key) || pendingReads.has(key) || intendedReads.has(key) || intendedReads.size + pendingReads.size >= 2) return;
  const task = api(path, undefined, {readRecovery: true}), entry = {task, at: Date.now(), done: false};
  task.then(() => { entry.done = true; }, () => { if (intendedReads.get(key) === entry) intendedReads.delete(key); });
  intendedReads.set(key, entry);
}
function readAgain(key, path) {
  const intended = intendedReads.get(key); intendedReads.delete(key);
  const warmed = warmedReads.get(key); warmedReads.delete(key);
  if (pendingReads.has(key)) return pendingReads.get(key);
  const response = intended && Date.now() - intended.at < 10000 ? intended.task :
    warmed && Date.now() - warmed.at < 10000 ? Promise.resolve(warmed.data) : api(path, undefined, {readRecovery: true});
  const task = response.finally(() => { if (pendingReads.get(key) === task) pendingReads.delete(key); });
  pendingReads.set(key, task); return task;
}
function cachedRead(key) {
  const entry = readViews.get(key);
  if (!entry || Date.now() - entry.at > 300000) { readViews.delete(key); return null; }
  readViews.delete(key); readViews.set(key, entry);
  return entry.data;
}
function rememberRead(key, data) {
  const text = JSON.stringify(data);
  readViews.delete(key);
  if (text.length > 500000) return;
  readViews.set(key, {data, at: Date.now(), size: text.length});
  let size = [...readViews.values()].reduce((sum, entry) => sum + entry.size, 0);
  while (readViews.size > 32 || size > 2000000) {
    const first = readViews.keys().next().value;
    size -= readViews.get(first).size; readViews.delete(first);
  }
}
function paintRead(key, target, data, render) {
  const signature = JSON.stringify(data), old = renderedReads.get(target);
  if (old?.key === key && old.signature === signature && old.child === target.firstChild) return;
  render(data);
  renderedReads.set(target, {key, signature, child: target.firstChild});
}
function forbiddenRead(error) { return [401, 403, 404, 410].includes(error.status); }
function readRefreshError(key, target, error, retry, cached) {
  readViews.delete(key);
  if (cached && !forbiddenRead(error)) toast('Refresh failed. ' + error.message);
  else showInlineError(target, error.message, retry);
}
function browseWarmAllowed() {
  // A background mount would replace a visible loading frame or its Try again button.
  if ((!notebookWorkspace && !$('#notebook-workspace').hidden) ||
      (!reviewNotebookWorkspace && !$('#review-notebook-workspace').hidden)) return false;
  return !documentRetired && hasAccess() && state.user && state.ready && !document.hidden && !navigator.connection?.saveData;
}
function browseWarmDialogOpen() {
  // Reading the guide is a chance to prepare the next pages. Actual sign-in,
  // editing and submission dialogs still reserve the connection for that work.
  return [...document.querySelectorAll('dialog')].some(dialog => dialog.open && !dialog.classList.contains('orientation-tour'));
}
function scheduleBrowseWarmup() {
  if (!browseWarmAllowed() || browseWarmScheduled || browseWarmRunning) return;
  const token = {}; browseWarmScheduled = token;
  // Give the selected view a paint before requesting any optional metadata.
  setTimeout(() => {
    if (browseWarmScheduled !== token) return;
    const run = () => {
      if (browseWarmScheduled !== token) return;
      browseWarmScheduled = null; void runBrowseWarmup();
    };
    const idle = () => window.requestIdleCallback ? window.requestIdleCallback(run, {timeout: 1000}) : run();
    if (window.requestAnimationFrame) window.requestAnimationFrame(idle); else idle();
  }, 200);
}
function warmBytes(value) { return new TextEncoder().encode(JSON.stringify(value)).length; }
function prepareResourceReport(scheme, speculative = true) {
  if (!hasAccess() || !scheme) return Promise.resolve({bytes: 0});
  return window.CrucibleResources?.load(scheme, api, () => redrawResourceCharts(scheme), {speculative}) || Promise.resolve({bytes: 0});
}
function primeRouteResources(scheme) {
  // A selected overview can fetch its independent report alongside the release
  // description. Neither request creates a challenge or grants access.
  if (/^#scheme\/[^/]+\/[^/?]+(?:\?|$)/.test(window.location.hash)) void prepareResourceReport(scheme, false);
}
async function warmRead(key, path, project) {
  if (cachedRead(key)) return 0;
  const epoch = readViewEpoch;
  const data = await readAgain(key, path);
  if (!hasAccess() || epoch !== readViewEpoch) return 0;
  return rememberWarmRead(key, data, project(data));
}
function rememberWarmRead(key, data, value) {
  const bytes = warmBytes(data);
  if (value && bytes <= 500000) {
    rememberRead(key, value);
    // Consume a just-warmed response once; later visits revalidate normally.
    warmedReads.set(key, {data, at: Date.now()});
  }
  return bytes;
}
function browseWarmJobs() {
  const jobs = [], add = (key, run) => jobs.push({key, run});
  add('notebook:setup', async () => { await ensureNotebookAssets(); if (browseWarmAllowed()) getNotebookWorkspace(); return 0; });
  // Prepare the main lists before optional graph reports can consume the
  // bounded background budget. Foreground reads remain independent of this queue.
  add('notebook:list', () => notebookWorkspace?.warm?.('list'));
  if (bountyFeatureAvailable()) add('notebook:bounties', () => notebookWorkspace?.warm?.('bounties'));
  add('people', () => warmRead('people', '/api/people?limit=50&offset=0&include_records=false', data =>
    Array.isArray(data.people) && data.people.every(person => typeof person.handle === 'string' && person.handle) ?
      {people: data.people, pagination: data.pagination, scoring: data.scoring} : null));
  const activity = activityPageState(activityKind);
  const firstActivity = activityFirstPath(activityKind);
  add('activity:first:' + activityKind, () => warmActivityPage(activityKind, firstActivity));
  add('notebook:timeline', () => notebookWorkspace?.warm?.('timeline'));
  if (state.canReviewProposals) for (const kind of ['list', 'next']) {
    const section = 'flagged';
    add(section + ':' + kind, () => window.CrucibleNotebook && getNotebookWorkspace(true).warm(kind, section));
  }
  add('navigation', async () => {
    if (state.catalogueLoaded) return 0;
    await loadAuthorizedCatalogue(); return state.catalogueLoaded ? warmBytes(state.schemes) : 0;
  });
  const current = state.schemes;
  const preferred = [routeRelease(), browseWarmIntent].filter(Boolean);
  const ordered = [...preferred.map(value => current.find(item => item.id === value.id && String(item.version) === String(value.version))), ...current]
    .filter((value, index, values) => value && values.indexOf(value) === index).slice(0, 8);
  const releaseJobs = scheme => {
    const key = releaseKey(scheme.id, scheme.version);
    add('release:' + key, async () => {
      // One bounded scheme job, at most two independent reads. Charge both
      // responses without adding eight jobs beyond the reviewer's queue limit.
      const hadRelease = Boolean(completeRelease(scheme.id, scheme.version));
      const results = await Promise.allSettled([loadRelease(scheme.id, scheme.version), prepareResourceReport(scheme)]);
      const resourceBytes = results[1].status === 'fulfilled' ? results[1].value?.bytes || 0 : 0;
      return resourceBytes + (hadRelease ? 0 : warmBytes(completeRelease(scheme.id, scheme.version) || null));
    });
  };
  // The viewed or most recently intended release precedes other graph data.
  if (ordered[0]) releaseJobs(ordered[0]);
  if (state.user) {
    const handle = state.user.handle;
    add('person:' + handle, () => warmRead('person:' + handle.toLowerCase(), '/api/people/' + encodeURIComponent(handle) + '?include_milestones=false',
      data => data.person?.handle?.toLowerCase() === handle.toLowerCase() ? data.person : null));
  }
  add('notebook:map', () => notebookWorkspace?.warm?.('map'));
  // At most one page ahead of the selected page, scheduled under the existing
  // idle/concurrency/byte bounds. Warming never recursively follows cursors.
  const nextActivity = activity.paths[activity.index + 1];
  if (state.screen === 'activity' && nextActivity) add('activity:next:' + activityKind + ':' + nextActivity,
    () => warmActivityPage(activityKind, nextActivity));
  for (const scheme of ordered.slice(1)) releaseJobs(scheme);
  return jobs;
}
async function runBrowseWarmup() {
  if (!browseWarmAllowed() || browseWarmRunning) return;
  if (protectedRequests.size || browseWarmDialogOpen() || state.issueBusy || state.submitBusy) {
    scheduleBrowseWarmup(); return;
  }
  if (browseWarmState?.epoch !== readViewEpoch) browseWarmState = {epoch: readViewEpoch, done: new Set(), bytes: 0};
  const batch = browseWarmState;
  if (batch.done.size >= BROWSE_WARM_JOBS || batch.bytes >= BROWSE_WARM_BYTES) return;
  const job = browseWarmJobs().find(item => !batch.done.has(item.key));
  if (!job) return;
  batch.done.add(job.key); browseWarmRunning = true;
  try {
    const result = await job.run();
    const bytes = typeof result === 'number' ? result : result?.bytes;
    if (batch.epoch === readViewEpoch) batch.bytes += typeof bytes === 'number' && Number.isFinite(bytes) ? Math.max(0, bytes) : 0;
  } catch { /* Optional reads never replace the selected page with an error. */ }
  finally { browseWarmRunning = false; scheduleBrowseWarmup(); }
}
let assumptionsWorkspace = null;
const referenceTimings = new Map();
const REFERENCE_TIMING_MAX_AGE_MS = 60000;
const protectedRequests = new Set();
const browsingRequests = new Set();
const dialogTriggers = new WeakMap();
const authDialog = $('#auth-dialog');
const challengeStartDialog = $('#challenge-start-dialog');
let challengeStartChoice = null;
const submissionDialog = $('#submission-dialog');
const recoveryDialog = $('#recovery-dialog');
const findingDialog = $('#finding-dialog');
const pointsHelpDialog = $('#points-help-dialog');
const schemeAssumptionsDialog = $('#scheme-assumptions-dialog');
const challengeRulesDialog = $('#challenge-rules');
const research = {
  visible: false, targets: [], target: null, kind: 'scheme', findings: [],
  nextBefore: null, request: 0, editing: null, followup: null, saving: false, recoveries: [], recoveriesRequest: 0
};
const RECOVERY_FILE_MAX_BYTES = 128 * 1024;
const PROPOSAL_FILE_MAX_BYTES = 48 * 1024;
const proposals = {
  specification: null, digest: null, pending: null, receipt: null,
  validating: false, submitting: false, validationRequest: 0, submitRequest: 0,
  listRequest: 0, detailRequest: 0, listUser: null, detailId: null, notePageCount: 1,
  reviewMode: false, revisingId: null, revisionBase: null, detailRecord: null,
  reviewRequest: 0, reviewBusy: false, reviewPending: null, reviewDrafts: new Map(),
  agentRevision: null, agentRouteKey: null, agentKeys: {draft: null, revision: null}
};

function normalizeAIModel(value = '', label = 'AI model(s)') {
  if (typeof value !== 'string' || [...value].length > 300) {
    throw new Error(`${label} must be text of at most 300 characters.`);
  }
  // With the Unicode flag, the surrogate range matches only unpaired surrogates.
  if (/[\u0000\uD800-\uDFFF]/u.test(value)) {
    throw new Error(`${label} must be valid Unicode text without null characters.`);
  }
  return value.trim();
}

// Versioned data contract: imports never execute code or submit an answer.
function readRecoveryDocument(text) {
  if (typeof text !== 'string' || new TextEncoder().encode(text).length > RECOVERY_FILE_MAX_BYTES) {
    throw new Error('Choose a JSON file no larger than 128 KB.');
  }
  let value;
  try { value = JSON.parse(text.replace(/^\uFEFF/, '')); }
  catch { throw new Error('This file is not valid JSON. Use the downloadable template, without Markdown code fences.'); }
  if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error('The result must be a JSON object.');
  const allowed = ['format', 'challenge_id', 'candidate', 'method', 'compute', 'ai_model', '_instructions'];
  if (Object.keys(value).some(key => !allowed.includes(key))) throw new Error('The result contains an unrecognized field. Use the template’s field names.');
  if (value.format !== 'crucible-recovery-v1') throw new Error('Set format to "crucible-recovery-v1", as in the template.');
  if (typeof value.challenge_id !== 'string' || !/^[A-Za-z0-9_-]{1,100}$/.test(value.challenge_id)) throw new Error('challenge_id must be the exact identifier from a downloaded challenge or result template.');
  if (Object.hasOwn(value, '_instructions') && (!value._instructions || typeof value._instructions !== 'object' ||
      Array.isArray(value._instructions) || Object.values(value._instructions).some(item => typeof item !== 'string'))) {
    throw new Error('_instructions must be an object containing text, or it can be removed.');
  }
  return value;
}
function parseRecoveryFile(text, challenge) {
  const value = readRecoveryDocument(text);
  function object(input, name, allowed) {
    if (!input || typeof input !== 'object' || Array.isArray(input)) throw new Error(`${name} must be a JSON object.`);
    if (Object.keys(input).some(key => !allowed.includes(key))) throw new Error(`${name} contains an unrecognized field. Use the template's field names.`);
  }
  function string(input, name, max, required = true) {
    if (typeof input !== 'string' || [...input].length > max || (required && !input.trim())) {
      throw new Error(`${name} must be ${required ? 'nonblank text' : 'text'} of at most ${max} characters.`);
    }
    return input.trim();
  }
  if (!challenge || value.challenge_id !== challenge.id) throw new Error('This file belongs to a different challenge. Use the template for this exact instance.');
  const keyBytes = sharedKeyBytes(challenge);
  if (keyBytes === null) throw new Error('This challenge does not declare a supported shared-key length.');
  if (typeof value.candidate !== 'string' || !new RegExp(`^[0-9a-fA-F]{${keyBytes * 2}}$`).test(value.candidate)) {
    throw new Error(`candidate must contain exactly ${keyBytes * 2} hexadecimal characters for this ${keyBytes}-byte key.`);
  }
  object(value.method, 'method', ['name', 'pseudocode']);
  const method = {
    name: string(value.method.name, 'method.name', 100),
    pseudocode: string(value.method.pseudocode, 'method.pseudocode', 15000)
  };
  if (new TextEncoder().encode(JSON.stringify(method)).length > 64 * 1024) {
    throw new Error('The method’s JSON encoding must fit within 64 KiB. Shorten the pseudocode or remove escaped control characters.');
  }
  object(value.compute, 'compute', ['hardware', 'workers', 'wall_seconds', 'precomputation', 'peak_memory', 'notes']);
  const compute = value.compute;
  if (!Number.isInteger(compute.workers) || compute.workers < 1 || compute.workers > 1000000) {
    throw new Error('compute.workers must be an integer from 1 to 1000000.');
  }
  if (typeof compute.wall_seconds !== 'number' || !Number.isFinite(compute.wall_seconds) || compute.wall_seconds < 0 || compute.wall_seconds > 315576000) {
    throw new Error('compute.wall_seconds must be a number from 0 to 315576000, in seconds.');
  }
  return {
    format: value.format, challenge_id: value.challenge_id, candidate: value.candidate.toLowerCase(), method,
    ai_model: normalizeAIModel(value.ai_model, 'ai_model'),
    compute: {
      hardware: string(compute.hardware, 'compute.hardware', 500),
      workers: compute.workers, wall_seconds: compute.wall_seconds,
      precomputation: string(compute.precomputation, 'compute.precomputation', 2000),
      peak_memory: string(compute.peak_memory, 'compute.peak_memory', 300),
      notes: string(compute.notes === undefined ? '' : compute.notes, 'compute.notes', 2000, false)
    }
  };
}

function recoveryTemplate(challenge) {
  const keyBytes = sharedKeyBytes(challenge);
  return {
    format: 'crucible-recovery-v1', challenge_id: challenge.id, candidate: '',
    method: {name: '', pseudocode: ''},
    ai_model: '',
    compute: {hardware: '', workers: 1, wall_seconds: null, precomputation: '', peak_memory: '', notes: ''},
    _instructions: {
      file: 'Save one UTF-8 JSON object as a .json file, at most 131072 bytes (128 KiB), including these instructions. No Markdown fences or JSON comments. Escape line breaks inside strings as \\n.',
      fields: 'Required: format, challenge_id, candidate, method.name, method.pseudocode, compute.hardware, compute.workers, compute.wall_seconds, compute.precomputation, compute.peak_memory. Optional: ai_model, compute.notes and this _instructions object. No other fields are accepted.',
      instructions: 'You may keep or remove _instructions. If kept, it must be an object of text values. It is guidance only, ignored when submitting; editing it cannot change validation rules.',
      format: 'Keep format exactly "crucible-recovery-v1". Required text fields and the null attack-time placeholder must be filled in before import.',
      challenge_id: 'Use the exact challenge.id from the downloaded challenge contract or this template. The website looks up that instance and selects its scheme, release, and parameter profile automatically, even if another profile is displayed. It must belong to the signed-in account, still be open, and have no final answer. Do not replace this ID with a level number or parameter-set name.',
      candidate: `The complete ${keyBytes}-byte shared secret: exactly ${keyBytes * 2} hexadecimal characters. Uppercase or lowercase accepted; no spaces, line breaks, or 0x prefix.`,
      'method.name': 'Required nonblank text, at most 100 Unicode characters; a short descriptive name for the attack.',
      'method.pseudocode': 'Required nonblank text, at most 15000 Unicode characters. Describe the algorithm, key derivation, and preparation. The method object must also fit within a 65536-byte JSON request, including escapes. Pseudocode is stored as text, never executed.',
      ai_model: 'Optional participant-reported text, at most 300 Unicode characters before trimming outer whitespace. Name the AI model(s) that implemented this result, including exact versions when known. Do not guess a model or version. Omit or leave empty when not reported; blank does not establish that no AI was used. Null and null characters are not accepted; text must be valid Unicode.',
      'compute.hardware': 'Required nonblank text, at most 500 Unicode characters. Describe the CPU/GPU model and configuration used.',
      'compute.workers': 'Required JSON number: an integer from 1 through 1000000. State the number of parallel workers; do not quote the number or use a boolean.',
      'compute.wall_seconds': 'Required finite JSON number from 0 through 315576000; fractions are allowed. Report attack wall-clock time in seconds, not the time since the challenge was downloaded. Replace null; do not quote the number.',
      'compute.precomputation': 'Required nonblank text, at most 2000 Unicode characters. Describe preparation, its cost, and reused data, or write "None".',
      'compute.peak_memory': 'Required nonblank text, at most 300 Unicode characters. Give an estimate with units, or write "Not measured".',
      'compute.notes': 'Optional text, at most 2000 Unicode characters. Include measurement uncertainty or other relevant details. An omitted or empty string is allowed; null is not.',
      text: 'Text limits apply before trimming outer whitespace. Required text cannot consist only of whitespace. Keep method, AI model and compute declarations accurate; they are participant-reported.',
      deadline: `This instance closes at ${utcDate(challenge.ends_at)}. The complete final answer must reach the server strictly before that deadline. Importing a file does not extend the deadline or submit an answer.`,
      submission: 'Review the imported fields, then explicitly submit. Each instance accepts one well-formed final answer, whether correct or incorrect. If a submission outcome is uncertain, retry the same answer; do not replace it with another file.',
      publication: 'A correct recovery may publish your handle, method, pseudocode, AI model annotation, and compute declaration with the result. Do not include passwords, API tokens, or other credentials.'
    }
  };
}

function node(tag, text, className) {
  const element = document.createElement(tag);
  if (text !== undefined && text !== null) element.textContent = String(text);
  if (className) element.className = className;
  return element;
}
function setText(selector, text) { $(selector).textContent = text ?? ''; }
// Decorate action arrows without replacing their buttons or event handlers.
function actionArrowDirection(glyph) { return {'←':'back','↗':'up','↙':'down','↓':'vertical-down','↑':'vertical-up','↘':'down-right','↖':'up-left'}[glyph] || 'forward'; }
function decorateActionArrows(root = document) {
  const selector = 'button,a.button,a.text-button,a.nb-button,a.nb-link,.home-section-heading > a';
  const actions = [...(root.matches?.(selector) ? [root] : []),...root.querySelectorAll(selector)];
  const visit = element => {
    if (element.matches?.('.action-arrow,svg,code,pre')) return;
    if (element.tagName === 'SPAN' && !element.childElementCount && /^[→↗←↙↓↑↘↖]$/.test(element.textContent.trim())) { const glyph = element.textContent.trim(); element.classList.add('action-arrow'); element.setAttribute('data-direction',actionArrowDirection(glyph)); return; }
    for (const child of [...(element.childNodes || [])]) {
      if (child.nodeType === 3 && /[→↗←↙↓↑↘↖]/.test(child.textContent)) {
        const fragment = document.createDocumentFragment();
        for (const part of child.textContent.split(/([→↗←↙↓↑↘↖])/)) {
          if (/^[→↗←↙↓↑↘↖]$/.test(part)) { const arrow = node('span',part,'action-arrow'); arrow.setAttribute('data-direction',actionArrowDirection(part)); fragment.append(arrow); }
          else if (part) fragment.append(document.createTextNode(part));
        }
        child.replaceWith(fragment);
      } else if (child.nodeType === 1) visit(child);
    }
  };
  for (const action of actions) visit(action);
}
decorateActionArrows();
if (typeof MutationObserver === 'function') {
  const pending = new Set(); let scheduled = false;
  const watch = new MutationObserver(records => {
    for (const record of records) {
      const target = record.target.nodeType === 1 ? record.target : record.target.parentElement;
      const action = target?.closest?.('button,a'); if (action) pending.add(action);
      for (const added of record.addedNodes || []) if (added.nodeType === 1) pending.add(added);
    }
    if (!pending.size || scheduled) return;
    scheduled = true; queueMicrotask(() => { scheduled = false; if (documentRetired) { pending.clear(); return; } for (const root of pending) if (root.isConnected) decorateActionArrows(root); pending.clear(); });
  });
  const start = () => watch.observe(document.body,{childList:true,subtree:true,characterData:true}); start();
  window.addEventListener('pagehide',() => { watch.disconnect(); pending.clear(); });
  window.addEventListener('pageshow',event => { if (event.persisted) { start(); decorateActionArrows(); } });
}
function setError(selector, message) {
  const target = $(selector);
  target.textContent = message || '';
  target.hidden = !message;
}
function toast(message) {
  clearTimeout(toastTimer);
  setText('#toast', message);
  $('#toast').hidden = false;
  toastTimer = setTimeout(() => { $('#toast').hidden = true; }, 5000);
}
function utcTime(seconds, withSeconds = true) {
  if (!Number.isFinite(Number(seconds))) return 'Not recorded';
  return new Date(Number(seconds) * 1000).toISOString().slice(11, withSeconds ? 19 : 16) + ' UTC';
}
function utcDate(seconds) {
  if (!Number.isFinite(Number(seconds))) return 'Not recorded';
  const value = new Date(Number(seconds) * 1000).toISOString();
  return value.slice(0, 10) + ' · ' + value.slice(11, 19) + ' UTC';
}
function duration(seconds) {
  const value = Math.max(0, Number(seconds) || 0);
  if (value < 1) return value.toFixed(3) + 's';
  if (value < 60) return value.toFixed(value < 10 ? 2 : 1) + 's';
  return Math.floor(value / 60) + 'm ' + String(Math.floor(value % 60)).padStart(2, '0') + 's';
}
function now() { return (Date.now() + state.timeOffset) / 1000; }
function profileId(profile = state.profile) { return profile?.profile_id || profile?.id || ''; }
function instanceSize(profile) { return profile && Object.hasOwn(profile, 'stage_number') ? profile.stage_number : profile?.instance_size ?? profile?.parameter_bits; }
function stagePosition(profile) { return profile?.stage_position ?? instanceSize(profile); }
function intermediateConfiguration(profile) { return profile != null && Object.hasOwn(profile, 'stage_number') && profile.stage_number === null; }
function namedParameters(scheme, profile = null) {
  return scheme?.selection_kind === 'parameter-set' || profile?.profile_kind === 'standard-parameter-set';
}
function researchTiers(scheme, profile = null) {
  return profile?.profile_kind === 'research-tier' || scheme?.profile_kind === 'research-tier' ||
    scheme?.profiles?.some(item => item.profile_kind === 'research-tier');
}
function exactProfileRecords(scheme, profile = null) {
  return scheme?.record_inheritance === false || profile?.record_inheritance === false || namedParameters(scheme, profile);
}
function profileLabel(profile, scheme = null) {
  return namedParameters(scheme, profile) ? profile?.profile_label || profile?.name || profileId(profile) :
    (profile?.stage_label && profile.stage_label.replace(/^Stage(?=\s)/, 'Level')) || (instanceSize(profile) == null ? profile?.native_parameter_label || profileId(profile) : 'Level ' + instanceSize(profile));
}
function orderedProfiles(scheme) {
  return (scheme?.profiles || []).filter(profile => !scheme?.default_progression || Number.isSafeInteger(instanceSize(profile))).slice().sort((a, b) => namedParameters(scheme) ?
    (a.profile_order ?? 0) - (b.profile_order ?? 0) : instanceSize(a) - instanceSize(b));
}
function recoveredProfileIds(scheme) {
  if (scheme && historyRetired(scheme)) return [];
  if (Array.isArray(scheme?.recovered_profile_ids)) return scheme.recovered_profile_ids;
  if (Array.isArray(scheme?.profile_recoveries)) return scheme.profile_recoveries.map(record => record.profile_id);
  return scheme?.largest_recovered_profile_id ? [scheme.largest_recovered_profile_id] : [];
}
function recordProfileLabel(record) {
  const scheme = availableReleases().find(item => item.id === record.scheme_id && String(item.version) === String(record.scheme_version));
  const profile = scheme?.profiles?.find(item => profileId(item) === record.profile_id);
  if (profile) return profileLabel(profile, scheme);
  if (namedParameters(scheme, record)) return record.profile_label || record.profile_id;
  return Number.isSafeInteger(record.tier ?? record.instance_size) ? 'Level ' + (record.tier ?? record.instance_size) : record.profile_id;
}
function initialSecurityEstimate(scheme, profile) {
  const model = scheme?.initial_security_model;
  const estimate = profile?.initial_security_estimate;
  return typeof model?.id === 'string' && model.id && estimate?.model_id === model.id &&
    Number.isFinite(estimate.bits) && estimate.bits >= 0 ? estimate.bits : null;
}
function securityReferences(scheme, metric) {
  if (metric === 'ram') {
    const evidence = graphNoteSource(scheme)?.attack_comparison;
    return state.ramAttackComparisons && evidence?.format === 'crucible-ram-attack-comparison-v1' &&
      evidence.scheme_id === scheme.id && String(evidence.version) === String(scheme.version) &&
      evidence.computation_model_id === 'crucible-bit-ram-v1' && /^[a-f0-9]{64}$/.test(evidence.analysis_sha256 || '') &&
      Array.isArray(evidence.models) && Array.isArray(evidence.estimates) ? evidence : null;
  }
  if (metric === 'quantum') {
    const evidence = graphNoteSource(scheme)?.quantum_attack_comparison;
    if (evidence) return evidence.format === 'crucible-quantum-attack-comparison-v1' &&
      evidence.scheme_id === scheme.id && String(evidence.version) === String(scheme.version) &&
      evidence.computation_model_id === 'logical-clifford-toffoli-v1' && /^[a-f0-9]{64}$/.test(evidence.analysis_sha256 || '') &&
      Array.isArray(evidence.models) && Array.isArray(evidence.estimates) ? evidence : null;
  }
  const evidence = scheme?.security_references;
  const value = evidence?.metrics?.[metric];
  if (!(evidence?.format === 'crucible-security-references-v1' && evidence.scheme_id === scheme.id &&
    String(evidence.version) === String(scheme.version) && Array.isArray(value?.models) && Array.isArray(value?.estimates))) return null;
  // Historical Core-SVP figures remain in the frozen evidence. Current quantum
  // plots require the exact logical-circuit account validated above; they must
  // not briefly fall back to a differently priced estimate while it loads.
  if (metric === 'quantum') {
    const qualitative = value.models.filter(model => model?.unit === 'Qualitative; no numerical work estimate');
    return {explanation: value.estimates.length ? 'No quantum estimate in the logical-circuit model is available for this release.' : value.explanation,
      models: qualitative, estimates: []};
  }
  return value;
}
function securityReference(scheme, profile, metric) {
  // Frozen release references remain intact. Later literature evidence is
  // separately identified, and applies only to the explicitly named profile.
  const frozen = metric === 'classical' ? initialSecurityEstimate(scheme, profile) : null;
  if (frozen !== null) return {bits: frozen, model: scheme.initial_security_model};
  const evidence = securityReferences(scheme, metric);
  const estimates = (evidence?.estimates || []).filter(item => item?.profile_id === profileId(profile));
  if (estimates.length !== 1) return null;
  const estimate = estimates[0];
  const models = evidence.models.filter(model => model?.id === estimate.model_id);
  const quantumBound = metric === 'quantum' && evidence?.format === 'crucible-quantum-attack-comparison-v1';
  const binding = metric === 'ram' || quantumBound ? graphNoteSource(scheme)?.graph_models?.[estimate.model_id] : null;
  const retainedReference = binding?.presentation?.numeric_curve_unchanged === true &&
    ['withdrawn', 'unselected'].includes(binding.presentation.current_status) &&
    argumentRosterRoute(binding.presentation) && exactNoteRoute(binding.presentation.conclusion_source);
  if (metric === 'ram' && (estimate.computation_model_id !== 'crucible-bit-ram-v1' ||
      estimate.success_lower_bound !== '1/2' || binding?.metric !== 'ram' ||
      (!exactNoteRoute(binding?.source) && !retainedReference) ||
      models.some(model => model.computation_model_id !== 'crucible-bit-ram-v1' || model.unit !== 'log2 bit operations'))) return null;
  if (quantumBound && (estimate.computation_model_id !== 'logical-clifford-toffoli-v1' ||
      binding?.metric !== 'quantum' || (!exactNoteRoute(binding?.source) && !retainedReference) ||
      !Number.isFinite(estimate.logical_qubits_log2) || estimate.logical_qubits_log2 < 0 ||
      models.some(model => model.computation_model_id !== 'logical-clifford-toffoli-v1' ||
        model.unit !== 'log2 Toffoli gates' || model.success_target !== '1/2'))) return null;
  return models.length === 1 && ['id', 'label', 'unit'].every(key => typeof models[0][key] === 'string' && models[0][key].trim()) && typeof estimate.bits === 'number' && Number.isFinite(estimate.bits) && estimate.bits >= 0 ?
    {bits: estimate.bits, model: models[0], estimate} : null;
}
function supportingNoteLink(note) {
  if (typeof note?.id !== 'string' || !note.id.startsWith('curated:') || !Number.isSafeInteger(note.revision) ||
      note.revision < 1 || !/^[a-f0-9]{64}$/.test(note.content_sha256 || '')) return null;
  const link = node('a', 'Supporting research note', 'text-button');
  link.href = '#notebook?' + new URLSearchParams({note: note.id, revision: note.revision, sha256: note.content_sha256});
  return link;
}
function estimateBits(value) { return value.toLocaleString('en-US', {maximumFractionDigits: 1}); }
function attackReferenceModel(scheme) {
  const model = scheme?.initial_security_model;
  return researchTiers(scheme) || model?.kind === 'attack-reference' || model?.status === 'limited-reference' || model?.estimate_kind === 'attack-upper-bound';
}
function tierNote(scheme, profile) {
  if (namedParameters(scheme, profile)) return 'Named parameter sets are distinct challenge targets, not a level progression. Recoveries do not transfer between them.';
  const context = profile?.stage_context;
  if (intermediateConfiguration(profile)) return context?.before_stage != null && context?.after_stage != null ? `Between Levels ${context.before_stage} and ${context.after_stage}. ${profile.native_parameter_label || 'A reviewed intermediate configuration.'}` : 'A reviewed configuration outside the default progression.';
  const estimate = initialSecurityEstimate(scheme, profile);
  if (estimate !== null) return `${attackReferenceModel(scheme) ? 'Initial classical attack reference' : 'Initial classical estimate'}: ≈${estimateBits(estimate)} bits.`;
  const published = securityReference(scheme, profile, 'classical');
  if (published) return `Published classical attack reference: ${estimateBits(published.bits)} (${published.model.unit}). See Protocol for its scope.`;
  return 'Levels follow this scheme’s default progression through reviewed configurations.';
}
function availableReleases() { return state.schemes.flatMap(scheme => [scheme, ...(scheme.previous_releases || [])]); }
function releaseKey(id, version) { return JSON.stringify([id, String(version)]); }
function completeRelease(id, version) {
  const cached = releaseDetails.get(releaseKey(id, version));
  if (cached?.revision === state.catalogueRevision) return cached.scheme;
  // Older servers ignore the new projection argument and return full metadata.
  // Keep that deployment/rollback path without treating navigation as complete.
  if (!navigationProjection) return availableReleases().find(scheme => scheme.id === id && String(scheme.version) === String(version));
  return null;
}
function selectedScheme() {
  return completeRelease(state.schemeId, state.schemeVersion);
}
function selectionKey() { return JSON.stringify([state.schemeId, state.schemeVersion, profileId()]); }
// Public routes can have readable names without changing pinned release IDs,
// API requests, cached evidence or historical links.
function publicSchemeId(id) { return id === 'teaching-dh-kem' ? 'finite-field-dh' : id; }
function internalSchemeId(id) { return id === 'finite-field-dh' ? 'teaching-dh-kem' : id; }
function schemePath(scheme, section = 'scheme') {
  return '#' + section + '/' + encodeURIComponent(publicSchemeId(scheme.id)) + '/' + encodeURIComponent(scheme.version);
}
function canonicalizeSchemeRoute(release) {
  if (publicSchemeId(release.id) === release.id) return;
  const previous = window.location.hash;
  const canonical = previous.replace(/^(#(?:scheme|challenge)\/)[^/]+\//,
    '$1' + encodeURIComponent(publicSchemeId(release.id)) + '/');
  if (canonical === previous) return;
  const saved = window.history.state;
  window.history.replaceState(saved?.crucibleRoute === previous ? {...saved, crucibleRoute:canonical} : saved, '', canonical);
}
function schemeRoute(scheme, profile, view = 'leaderboard') {
  if (participationRedirect(scheme, view)) return overviewRoute(scheme, profile);
  const query = new URLSearchParams({profile: profileId(profile), view});
  return schemePath(scheme, 'challenge') + '?' + query;
}
function overviewRoute(scheme, profile = null) {
  return schemePath(scheme) +
    (profile ? '?' + new URLSearchParams({profile: profileId(profile)}) : '');
}
function assumptionsRoute(scheme, profile = null, claim = null) {
  const query = new URLSearchParams();
  if (profile) query.set('profile', profileId(profile));
  if (claim) query.set('claim', claim);
  return schemePath(scheme) + '/assumptions' + (query.size ? '?' + query : '');
}
function renderAssumptions(scheme, profile, query) {
  $('#assumptions-back').href = overviewRoute(scheme, profile);
  setText('#assumptions-title', scheme.name);
  setText('#assumptions-context', `Release ${scheme.version}${profile ? ' · ' + profileLabel(profile, scheme) : ''}`);
  if (!assumptionsWorkspace) assumptionsWorkspace = window.CrucibleAssumptions.create({
    root: $('#assumptions-content'), api, route: assumptionsRoute,
    isVisible: () => hasAccess() && state.screen === 'assumptions',
    account: () => state.user?.id || null
  });
  assumptionsWorkspace.show(scheme, profile, query.get('claim'));
}
function navigate(hash) {
  const source = window.location.hash;
  closePrimaryNavigation();
  if (window.location.hash === hash) applyRoute();
  else window.location.hash = hash;
  resetNavigationScroll({destination: hash, source});
}
function navigateTop(hash) {
  navigate(hash);
}
function bountyTabTransition(source, destination) {
  const [before,oldQuery = ''] = String(source || '').split('?'), [after,newQuery = ''] = String(destination || '').split('?');
  if (before !== after || !['#bounties','#reviews'].includes(after)) return false;
  const oldParams = new URLSearchParams(oldQuery), newParams = new URLSearchParams(newQuery);
  if (!oldParams.get('bounty') || oldParams.get('bounty') !== newParams.get('bounty') ||
      oldParams.has('compose') || newParams.has('compose')) return false;
  const tabs = ['brief','notes','reviews','contributions'];
  if (![oldParams,newParams].every(params => tabs.includes(params.get('detail') || 'brief'))) return false;
  // Direct solution links infer the queue until a decision writes the explicit
  // phase. The deferred page reset must not scroll the focused receipt away.
  if (after === '#reviews') {
    for (const params of [oldParams, newParams]) {
      if (params.get('section') === 'bounties' && !params.has('phase') && params.get('detail') === 'contributions') {
        params.set('phase', 'solutions');
      }
    }
  }
  oldParams.delete('detail'); newParams.delete('detail'); oldParams.sort(); newParams.sort();
  return oldParams.toString() === newParams.toString();
}
function resetNavigationScroll({destination = null, source = null} = {}) {
  if (orientationSuspended && document.querySelector('.orientation-target')) return;
  if (bountyTabTransition(source,destination)) return;
  // Exact note destinations own their scroll once the reader renders. A cached
  // reader can finish before this call or its next frame; resetting afterward
  // would hide the selected passage even though the right text has focus.
  const [path, query] = (destination || '').split('?');
  if (['#notebook', '#reviews'].includes(path)) {
    const params = new URLSearchParams(query);
    if (params.get('loc') || params.get('note') &&
        ['passage', 'note_section', 'statement', 'argument', 'location'].some(key => params.get(key))) return;
  }
  window.scrollTo({top: 0, left: 0, behavior: 'instant'});
  const route = window.location.hash, epoch = documentEpoch;
  window.requestAnimationFrame?.(() => {
    // A tour may have revealed its target since navigation began. Its instant
    // scroll is final; the deferred page reset must not move it back again.
    if (orientationSuspended && document.querySelector('.orientation-target')) return;
    if (ownsDocument(epoch) && window.location.hash === route) window.scrollTo({top:0,left:0,behavior:'instant'});
  });
}
// Explicit navigation starts at the top; Back/Forward retain the browser's
// per-entry position. Mark visited fragment entries so hashchange can tell
// history traversal from a new link without treating every revisit as a click.
function markHistoryRoute() {
  if ('state' in window.history) window.history.replaceState({...window.history.state, crucibleRoute:window.location.hash}, '');
}
if ('scrollRestoration' in window.history) window.history.scrollRestoration = 'auto';
markHistoryRoute();
function validPersonHandle(handle) { return typeof handle === 'string' && /^[A-Za-z0-9_]{3,32}$/.test(handle); }
function personRoute(handle) { return '#person/' + encodeURIComponent(handle); }
function profileRouteBelongsTo(user) {
  const match = window.location.hash.split('?')[0].match(/^#person\/([^/]+)$/);
  try { return Boolean(user?.handle && match && decodeURIComponent(match[1]).toLowerCase() === user.handle.toLowerCase()); }
  catch { return false; }
}
function resolveOwnProfileRoute() {
  if (window.location.hash.split('?')[0] !== '#person' || !hasAccess()) return false;
  const destination = state.user ? personRoute(state.user.handle) : '#home';
  window.history.replaceState(null, '', destination); state.returnRoute = destination;
  return true;
}
function siteOrigin() { return new URL(window.location.href).origin; }
function connectionCode(value) {
  const code = String(value || '').trim().toUpperCase().replace(/-/g, '');
  return /^[A-Z0-9]{8}$/.test(code) ? code.slice(0, 4) + '-' + code.slice(4) : null;
}
function isHomeRoute() { return ['', '#', '#home'].includes(window.location.hash.split('?')[0]); }
function landingLayout() {
  return new URLSearchParams(window.location.hash.split('?')[1] || '').get('layout') === 'left' ? 'left' : 'centered';
}
function hasAccess() { return state.sessionResolved && state.access?.allowed === true; }
const invitationMessages = {
  invitation_redeemed: 'This invitation has already been used. Sign in to your existing account.',
  invitation_expired: 'This invitation has expired. Sign in if you have already joined, or contact your inviter for a new link.',
  invitation_unavailable: 'This invitation is unavailable. Sign in if you have already joined, or contact your inviter for a new link.'
};
function clearInvitation() {
  clearSignup();
  resetInvitationRequest();
  state.invitationToken = null; state.invitationDelivery = null; state.invitationIssue = null;
  state.invitationPresented = null;state.invitationInspection++;state.invitationResendAt = 0;
  $('#access-code').value = '';
}
function resetInvitationRequest() {
  // An old delivery/redeem response must not own controls in a later session,
  // including a logout followed by a return to the same account and link.
  state.invitationRequest++;state.invitationBusy = false;
}
function clearAcceptedInvitation() {
  if (!hasAccess()) return false;
  const joining = ['#join', '#signup'].includes(window.location.hash.split('?')[0]);
  clearInvitation();
  if (joining) window.history.replaceState(null, '', safeAuthReturnRoute(state.returnRoute));
  return joining;
}
function showInvitationIssue(error, invitationToken = state.invitationToken) {
  if (!Object.hasOwn(invitationMessages, error?.code)) return false;
  if (state.invitationToken !== invitationToken) return true;
  state.invitationIssue = error.code; state.invitationDelivery = null;
  $('#access-code').value = ''; $('#auth-password').value = '';
  if (authDialog.open) showInvitationIssuePanel();
  renderAccessGate();
  return true;
}
function showInvitationIssuePanel() {
  if (state.invitationIssue === 'invitation_redeemed') {
    setAuthMode('login');$('#auth-password-options').open = !state.auth?.github_enabled;showAuthPanel('signin');
    return;
  }
  setText('#auth-title', state.invitationIssue === 'invitation_expired' ? 'Invitation expired' : 'Invitation unavailable');
  setText('#auth-description', 'Ask your inviter for a new link to create your account.');
  showAuthPanel('invitation-issue');
}
async function presentInvitation(force = false, sendVerification = false) {
  const token = state.invitationToken, account = state.user?.id;
  if (!token || hasAccess() || (!force && state.invitationPresented === token)) return;
  state.invitationPresented = token;
  if (state.auth?.registration_flow && !state.user && registrationController) {
    await registrationController.open(token);return;
  }
  const inspection = ++state.invitationInspection;
  setText('#auth-title', 'Checking invitation…'); setText('#auth-description', '');
  showAuthPanel('invitation-check');
  try {
    await api('/api/access/invitations/inspect', {token});
    if (inspection !== state.invitationInspection || state.invitationToken !== token || state.user?.id !== account || !authDialog.open) return;
    state.invitationIssue = null;
    if (state.user) await openPendingVerification(sendVerification);
    else { setAuthMode('register'); openAuth(); }
  } catch (error) {
    if (inspection !== state.invitationInspection || state.invitationToken !== token || state.user?.id !== account || !authDialog.open) return;
    if (!showInvitationIssue(error, token)) {
      setText('#auth-title', 'Invitation could not be checked');setText('#auth-description', error.message);
      showAuthPanel('invitation-issue');
    }
  }
}
function captureInvitation() {
  const [path, query = ''] = window.location.hash.split('?');
  if (path === '#signup') {
    const token = new URLSearchParams(query).get('token');
    if (!/^crs_[A-Za-z0-9_-]{43}$/.test(token || '')) {
      clearInvitation();setError('#access-error', 'This signup link is incomplete. Open the full link you received.');return;
    }
    if (token !== state.signupToken) { clearInvitation();state.signupToken = token;setError('#access-error', ''); }
    return;
  }
  if (state.signupToken) {
    clearSignup();
    if (['signup', 'signup-check'].includes(state.authPanel) && authDialog.open) authDialog.close();
  }
  if (path !== '#join') return;
  const token = new URLSearchParams(query).get('token');
  if (!token || token.length > 512 || !/^[A-Za-z0-9_-]+$/.test(token)) {
    clearInvitation();
    setError('#access-error', 'This invitation link is incomplete. Open the full link you received.');
    return;
  }
  if (token && token.length <= 512 && /^[A-Za-z0-9_-]+$/.test(token) && token !== state.invitationToken) {
    resetInvitationRequest();
    state.invitationToken = token;
    state.invitationIssue = null;
    state.invitationDelivery = null;
    $('#access-code').value = '';
    setError('#access-error', '');
  }
}
function publicSignupRoute() {
  const signup = state.publicSignup;
  if (state.access?.mode !== 'beta' || hasAccess() || ['revoked', 'suspended'].includes(state.access?.status) ||
      !signup || !Number.isFinite(signup.expires_at) || signup.expires_at <= now()) return null;
  try {
    const url = new URL(signup.url);
    return url.origin === siteOrigin() && url.pathname === '/' && !url.search &&
      /^#signup\?token=crs_[A-Za-z0-9_-]{43}$/.test(url.hash) ? url.hash : null;
  } catch (_) { return null; }
}
function renderAccessGate() {
  if (hasAccess()) {
    clearAcceptedInvitation();
    void loadAuthorizedWorkspace().catch(error => globalError(error.message));
    return;
  }
  $('#access-workspace').removeAttribute('data-catalogue-pending');
  $('#access-loading-preview').hidden = true;
  $('#access-workspace').setAttribute('aria-busy', 'false');
  if (state.screen !== 'access' && window.location.hash && !['#join', '#signup'].includes(window.location.hash.split('?')[0]) && !authenticationRoute()) state.returnRoute = window.location.hash;
  state.screen = 'access'; showWorkspace('access');
  const blocked = ['revoked', 'suspended'].includes(state.access?.status);
  const publicSignup = Boolean(publicSignupRoute());
  const gateTitle = blocked ? 'Access unavailable' : publicSignup ? 'Open beta' : 'Private beta';
  if (isHomeRoute()) state.returnRoute = '#home';
  setText('#access-title', gateTitle);
  $('#access-title').setAttribute('aria-level', '2');
  setText('#access-description', blocked ? 'Your beta access is not active. Contact the person who invited you.' : state.user ? 'Verify your email to enter.' : publicSignup ? 'Create an account to join, or sign in.' : 'An invitation is required to join.');
  $('#access-auth-actions').hidden = Boolean(state.user) || blocked;
  $('#access-resume').hidden = !state.user || blocked;
  $('#access-pending-signout').hidden = !state.user;
  $('#access-continue').hidden = true;
  renderAuthMethods(); renderVerificationControls();
  $('#access-request-join').hidden = Boolean(state.user) || blocked || publicSignup;
  if (window.location.hash.split('?')[0] === '#request-to-join' && !state.user && !blocked && !$('#join-request-dialog').open) openJoinRequest();
  document.title = gateTitle + ' — Crucible';
  if (state.signupToken && !blocked && state.signupPresented !== state.signupToken) void presentSignup();
  else if (state.invitationToken && !blocked && state.invitationPresented !== state.invitationToken) void presentInvitation();
}
function clearSignup() {
  resetSignupRequest();state.signupToken = null;
  $('#auth-signup-form').reset();setError('#auth-signup-error', '');
}
function resetSignupRequest() {
  state.signupPresented = null;state.signupRequest++;state.signupBusy = false;
  $('#auth-signup-submit').disabled = false;
}
async function presentSignup(force = false) {
  const token = state.signupToken, account = state.user?.id, csrf = state.csrf, lifecycle = documentEpoch;
  if (!token || hasAccess() || (!force && state.signupPresented === token)) return;
  state.signupPresented = token;
  if (state.auth?.registration_flow && !state.user && registrationController) {
    await registrationController.open(token);return;
  }
  const request = ++state.signupRequest;
  const current = () => ownsDocument(lifecycle) && request === state.signupRequest && token === state.signupToken && account === state.user?.id && csrf === state.csrf && authDialog.open;
  setText('#auth-title', 'Checking signup link…');setText('#auth-description', '');showAuthPanel('signup-check');
  try {
    // The session already validated this exact public link. Avoid another
    // round trip before showing its form; issuance still checks it server-side.
    // Separately shared links retain their own expiry/single-use inspection.
    const knownPublicLink = publicSignupRoute() === '#signup?token=' + token;
    const link = knownPublicLink ? {single_use: false} : await api('/api/access/signup-links/inspect', {token});
    if (!current()) return;
    setText('#auth-title', 'Join Crucible');
    setText('#auth-description', (link.single_use ? 'This invitation admits one person. ' : '') +
      (state.user ? 'Enter your email to receive a verification code.' : 'Enter your email, then create your account. We’ll email a verification code after that.'));
    showAuthPanel('signup');$('#auth-signup-email').focus();
  } catch (error) {
    if (!current()) return;
    state.invitationIssue = error.code || null;
    setText('#auth-title', error.code === 'invitation_expired' ? 'Signup link expired' : 'Signup link unavailable');
    setText('#auth-description', error.message);showAuthPanel('invitation-issue');
  }
}
function signupExpiry(timestamp) {
  return new Date(timestamp * 1000).toLocaleString(undefined, {dateStyle: 'medium', timeStyle: 'short'});
}
$('#auth-signup-form').addEventListener('submit', async event => {
  event.preventDefault();
  if (state.authPanel !== 'signup' || state.signupBusy || !$('#auth-signup-form').reportValidity()) return;
  const token = state.signupToken, account = state.user?.id, csrf = state.csrf, request = ++state.signupRequest, lifecycle = documentEpoch;
  const current = () => ownsDocument(lifecycle) && request === state.signupRequest && token === state.signupToken && account === state.user?.id && csrf === state.csrf && authDialog.open && state.authPanel === 'signup';
  state.signupBusy = true;$('#auth-signup-submit').disabled = true;setError('#auth-signup-error', '');
  try {
    const result = await api('/api/access/signup-links/invitations', {token, email: $('#auth-signup-email').value.trim()});
    if (!current()) return;
    const url = new URL(result.invitation.url);
    if (url.origin !== siteOrigin() || !/^#join\?token=cri_[A-Za-z0-9_-]{43}$/.test(url.hash)) throw new Error('The invitation could not be opened. Try again.');
    window.history.replaceState(null, '', url.hash);captureInvitation();
    await presentInvitation(true, true);
  } catch (error) {
    if (!current()) return;
    if (error.code === 'invitation_redeemed' && !state.user) {
      state.invitationIssue = error.code;
      signInExistingAccount($('#auth-signup-signin'));
    } else setError('#auth-signup-error', error.message);
  }
  finally { if (current()) { state.signupBusy = false;$('#auth-signup-submit').disabled = false; } }
});
$('#auth-signup-signin').addEventListener('click', () => signInExistingAccount($('#auth-signup-signin')));
function clearProtectedState() {
  resetFeedback();
  newcomerOrientation?.cancel();
  clearAccountPoints();
  clearHomeHighlights();
  clearSchemeAssumptions();
  resetResearcherEditor();
  invalidateReadViews();
  referenceTimings.clear(); window.CrucibleResources?.clear();
  window.CrucibleGraphPoints?.clear(); noteJustifications.clear(); state.noteOrigin = null;
  assumptionsWorkspace?.clear();
  notebookWorkspace?.setAccount(null); proposalNoteEditor?.setAccount(null);
  reviewNotebookWorkspace?.setAccount(null);
  const reloadShell = state.protectedLoaded;
  state.protectedLoaded = false;
  state.ready = false;
  state.catalogueLoaded = false;
  catalogueLoad = null;
  releaseDetails.clear(); releaseLoads.clear(); releaseGeneration++;
  navigationProjection = false; workspaceLoadRequest++;
  mapCatalogueLoad = null; mapReleases = null;
  for (const controller of protectedRequests) controller.abort();
  for (const key of ['catalogueRequest', 'challengeRequest', 'leaderboardRequest', 'historyRequest', 'recoveryRequest', 'peopleRequest', 'personRequest', 'connectRequest']) state[key]++;
  state.schemes = []; state.catalogueRevision = null; state.recoveryScoring = null; state.generationAdmission = null; state.people = []; state.profile = null; state.challenge = null; state.methods = [];
  state.schemeId = null; state.schemeVersion = null; state.personHandle = null; state.personDataKey = null;
  state.pendingAttempt = null; state.submissionChallenge = null; state.connection = null; state.round = null;
  state.challengeStartIntent = null; state.challengeLoading = false;
  state.canReviewProposals = false; state.canSelfReviewProposals = false; state.canManageBetaAccess = false; state.canInviteParticipants = false;
  resetParticipantInvitations();
  resetJoinRequestQueue();
  state.canModerateAccounts = false; resetModerationAccounts();
  resetAgentSettings(); resetAgentInstructions(); resetProposalAccount(state.user?.id);
  research.request++; research.recoveriesRequest++; research.targets = []; research.target = null; research.findings = []; research.recoveries = [];
  for (const selector of ['#kem-catalogue', '#people-content', '#person-content', '#leaderboard-content', '#history-content', '#activity-bounties', '#activity-notes', '#activity-proposals', '#recovery-content', '#connect-content', '#target-catalogue', '#home-guide-content']) $(selector).replaceChildren();
  clearOverviewCharts();
  for (const dialog of document.querySelectorAll('dialog')) {
    if (dialog.id === 'join-request-dialog' && !state.user && !['revoked','suspended'].includes(state.access?.status)) continue;
    if (dialog.open && dialog !== authDialog) dialog.close();
  }
  resetSubmissionForm();
  // A fresh shell also releases notebook closures and private data held by the
  // previous page. The next bootstrap stays on the access screen, without a loop.
  if (reloadShell && typeof window.location.reload === 'function') window.location.reload();
}
async function loadAuthorizedCatalogue() {
  if (!hasAccess()) return false;
  if (catalogueLoad) return catalogueLoad;
  const account = state.user?.id, csrf = state.csrf, request = ++state.catalogueRequest, lifecycle = documentEpoch;
  const current = () => ownsDocument(lifecycle) && hasAccess() && account === state.user?.id && csrf === state.csrf && request === state.catalogueRequest;
  const task = (async () => {
    let data;
    try { data = await api('/api/schemes?projection=navigation', undefined, {readRecovery: true}); }
    catch (error) {
      if (!current() || !routeNeedsCatalogue()) return false;
      throw error;
    }
    if (!current()) return false;
    installNavigation(data);
    state.catalogueLoaded = true;
    state.ready = true;
    state.protectedLoaded = true;
    // A slow catalogue request must not reload an independent page entered
    // meanwhile. Its eventual data is available when a scheme route needs it.
    if (routeNeedsCatalogue()) applyRoute();
    return true;
  })();
  catalogueLoad = task;
  try { return await task; }
  finally { if (catalogueLoad === task) catalogueLoad = null; }
}
const RELEASE_PROGRESS_FIELDS = ['generation_admission', 'participant_count', 'proposed_by', 'recovered_profile_ids', 'largest_recovered_profile_id', 'next_profile_id', 'profile_recoveries', 'first_recovery', 'recovery_summary'];
function installNavigation(data) {
  if (!Array.isArray(data.schemes) || (data.projection && data.projection !== 'navigation')) throw new Error('Scheme navigation could not be loaded.');
  const revision = data.catalogue_revision || null;
  const previousRevision = state.catalogueRevision;
  const releases = data.schemes.flatMap(scheme => [scheme, ...(scheme.previous_releases || [])]);
  const keys = new Set();
  for (const scheme of releases) {
    if (!scheme || typeof scheme.id !== 'string' || !scheme.id || scheme.version == null ||
        !Array.isArray(scheme.profiles) || keys.has(releaseKey(scheme.id, scheme.version))) throw new Error('Scheme navigation could not be loaded.');
    keys.add(releaseKey(scheme.id, scheme.version));
  }
  if (state.catalogueRevision !== null && state.catalogueRevision !== revision) {
    invalidateReadViews();
    releaseLoads.clear(); releaseGeneration++;
  }
  state.schemes = data.schemes;
  state.catalogueRevision = revision;
  if (Object.hasOwn(data,'recovery_scoring')) {
    const scoring = data.recovery_scoring;
    state.recoveryScoring = scoring && typeof scoring.policy_id === 'string' && Number.isSafeInteger(scoring.record_advance_points) && scoring.record_advance_points > 0 &&
      Array.isArray(scoring.enrolled_releases) && scoring.enrolled_releases.every(item => typeof item?.id === 'string' && typeof item.version === 'string') ? scoring : null;
  } else if (previousRevision !== revision) state.recoveryScoring = null;
  navigationProjection = data.projection === 'navigation';
  for (const [key, entry] of releaseDetails) {
    const current = data.schemes.find(item => item.id === entry.scheme.id);
    if (entry.revision !== revision || !keys.has(key) || (entry.currentVersion != null && String(entry.currentVersion) !== String(current?.version))) releaseDetails.delete(key);
  }
  if (!navigationProjection) {
    for (const scheme of releases) releaseDetails.set(releaseKey(scheme.id, scheme.version), {revision, scheme});
  } else {
    for (const scheme of releases) {
      const entry = releaseDetails.get(releaseKey(scheme.id, scheme.version));
      if (!entry) continue;
      const updated = {...entry.scheme};
      for (const field of RELEASE_PROGRESS_FIELDS) {
        if (Object.hasOwn(scheme, field)) updated[field] = scheme[field]; else delete updated[field];
      }
      entry.scheme = updated;
    }
  }
}
function routeRelease() {
  const match = window.location.hash.split('?')[0].match(/^#(?:scheme|challenge)\/([^/]+)\/([^/]+)(?:\/assumptions)?$/);
  if (!match) return null;
  try {
    const id = internalSchemeId(decodeURIComponent(match[1])), version = decodeURIComponent(match[2]);
    return id && version && id.length <= 100 && version.length <= 100 ? {id, version} : null;
  } catch { return null; }
}
function challengeReadKey(id, version, profile) {
  return 'challenge:' + JSON.stringify([state.round?.id, id, String(version), profile]);
}
function challengeReadPath(id, version, profile) {
  return '/api/challenges?' + new URLSearchParams({profile_id: profile, scheme_id: id, scheme_version: version, summary: 'true'});
}
function primeRouteChallenge(target) {
  if (!target) return;
  const known = availableReleases().find(scheme => scheme.id === target.id && String(scheme.version) === String(target.version));
  if (known && participationLocked(known)) return;
  const params = new URLSearchParams(window.location.hash.split('?')[1] || '');
  const profile = params.get('profile');
  if (params.get('view') !== 'challenge' || !profile || profile.length > 200) return;
  // Read only the explicitly visited selection while its description loads.
  // Generation still requires the normal confirmed round or deliberate action.
  primeRead(challengeReadKey(target.id, target.version, profile), challengeReadPath(target.id, target.version, profile));
}
async function loadMapCatalogue() {
  if (!hasAccess()) return;
  if (state.catalogueLoaded || mapReleases) return;
  if (mapCatalogueLoad) return mapCatalogueLoad;
  const account = state.user?.id, csrf = state.csrf, lifecycle = documentEpoch;
  const task = (async () => {
    const data = await api('/api/schemes?projection=map', undefined, {readRecovery: true});
    if (!ownsDocument(lifecycle) || !hasAccess() || account !== state.user?.id || csrf !== state.csrf) return;
    if (data.projection !== 'map' || !Array.isArray(data.schemes) || data.schemes.some(item =>
      !item || typeof item.id !== 'string' || !item.id || typeof item.version !== 'string' || !item.version)) {
      throw new Error('Scheme links could not be loaded. Please try again.');
    }
    mapReleases = data.schemes;
  })();
  mapCatalogueLoad = task;
  try { await task; }
  finally { if (mapCatalogueLoad === task) mapCatalogueLoad = null; }
}
async function loadRelease(id, version) {
  if (!hasAccess()) return false;
  const key = releaseKey(id, version);
  if (state.catalogueLoaded && completeRelease(id, version)) return true;
  if (releaseLoads.has(key)) return releaseLoads.get(key);
  const account = state.user?.id, csrf = state.csrf, generation = releaseGeneration, lifecycle = documentEpoch;
  const current = () => ownsDocument(lifecycle) && hasAccess() && account === state.user?.id && csrf === state.csrf && generation === releaseGeneration;
  const task = (async () => {
    const data = await api('/api/schemes?' + new URLSearchParams({projection: 'release', scheme_id: id, version}), undefined, {readRecovery: true});
    if (!current()) return false;
    let scheme = data.scheme;
    if (!data.projection && Array.isArray(data.schemes)) scheme = data.schemes.flatMap(item => [item, ...(item.previous_releases || [])]).find(item => item.id === id && String(item.version) === String(version));
    if ((data.projection && data.projection !== 'release') || !scheme || scheme.id !== id || String(scheme.version) !== String(version) || !Array.isArray(scheme.profiles) || !scheme.protocol) throw new Error('This scheme release could not be loaded.');
    const revision = data.catalogue_revision || null;
    if (state.catalogueLoaded && revision !== state.catalogueRevision) throw new Error('Scheme information changed. Refresh the page to load the current description.');
    const latest = state.schemes.find(item => item.id === id);
    if (state.catalogueLoaded && data.projection === 'release' && String(data.current_version) !== String(latest?.version)) throw new Error('The current scheme release changed. Refresh the page to continue.');
    releaseDetails.set(key, {revision, scheme, currentVersion: data.current_version});
    return true;
  })();
  releaseLoads.set(key, task);
  try { return await task; }
  finally { if (releaseLoads.get(key) === task) releaseLoads.delete(key); }
}
function cataloguePreview() {
  const wrap = node('div', undefined, 'kem-table-wrap catalogue-preview loading-preview');
  wrap.setAttribute('aria-hidden', 'true');
  const table = node('table', undefined, 'kem-table'), head = node('thead'), headings = node('tr'), body = node('tbody');
  const labels = ['KEM', 'Proposed by', 'Largest recovery', 'Recovered by', 'Participants'];
  for (const label of labels) {
    const heading = node('th', label, label === 'Largest recovery' ? 'recovery-heading' : '');
    if (label === 'Largest recovery') {
      const line = node('span', undefined, 'recovery-heading-label');
      line.append(node('span', label));
      heading.replaceChildren(line);
    }
    headings.append(heading);
  }
  head.append(headings);
  for (let index = 0; index < 6; index++) {
    const row = node('tr');
    for (const [column, label] of labels.entries()) {
      const cell = node('td');
      if (column) cell.dataset.label = label;
      cell.append(node('span', undefined, 'catalogue-placeholder')); row.append(cell);
    }
    body.append(row);
  }
  table.append(head, body); wrap.append(table);
  return wrap;
}
function routeLoadingTarget() {
  return state.screen === 'catalogue' ? $('#kem-catalogue') : routeLoadingPanel;
}
function showRouteLoading() {
  const path = window.location.hash.split('?')[0], release = routeRelease();
  const known = release && availableReleases().find(item => item.id === release.id && String(item.version) === release.version);
  let profileName = 'Profile';
  try {
    const handle = path.match(/^#person\/([^/]+)$/)?.[1];
    const decoded = handle && decodeURIComponent(handle);
    if (decoded && decoded.length <= 100 && !/[\u0000-\u001f\u007f]/.test(decoded)) profileName = decoded;
  } catch { /* Malformed profile URLs never become display markup. */ }
  const title = known?.name || (release ? 'Scheme' : path.startsWith('#person/') ? profileName : path === '#bounties' ? 'Bounties' : path === '#notebook' ? 'Notes' : path === '#reviews' ? 'Review center' : path === '#propose' ? 'Propose a scheme' : 'Schemes');
  const profileRoute = path.startsWith('#person/');
  routeLoadingPanel.classList.toggle('profile-route-preview', profileRoute);
  state.screen = 'loading';
  state.challengeRequest++; state.leaderboardRequest++; state.peopleRequest++; state.personRequest++;
  const params = new URLSearchParams(window.location.hash.split('?')[1] || '');
  const intent = state.challengeStartIntent;
  if (intent && (!release || release.id !== intent.schemeId || release.version !== intent.schemeVersion ||
      params.get('profile') !== intent.profileId || params.get('view') !== 'challenge')) state.challengeStartIntent = null;
  if (!release && ['', '#challenge'].includes(path)) {
    const target = $('#kem-catalogue');
    state.screen = 'catalogue';
    if (!target.querySelector('.catalogue-preview')) {
      const status = node('span', 'Loading schemes', 'sr-only'); status.setAttribute('role', 'status');
      target.replaceChildren(status, cataloguePreview());
    }
    target.setAttribute('aria-busy', 'true');
    const weekly = $('#catalogue-weekly');
    if (!weekly.firstElementChild) {
      weekly.hidden = false; weekly.classList.add('catalogue-weekly-pending');
      weekly.setAttribute('aria-hidden', 'true');
    }
    $('#refresh-catalogue').disabled = true;
    showWorkspace('catalogue');
    document.title = title + ' — Crucible';
    return;
  }
  if (routeLoadingPanel.dataset.route === window.location.hash && routeLoadingPanel.getAttribute('aria-busy') === 'true') {
    showWorkspace('loading'); return;
  }
  routeLoadingPanel.dataset.route = window.location.hash;
  if (profileRoute) {
    const titleRow = node('div', undefined, 'profile-title-row'); titleRow.append(node('h1', title));
    const heading = node('div', undefined, 'catalogue-heading profile-heading'); heading.append(titleRow);
    quietReadStatus(routeLoadingPanel, 'Loading profile…');
    routeLoadingPanel.append(heading, personPreview());
    routeLoadingPanel.setAttribute('aria-busy', 'true');
    showWorkspace('loading'); document.title = title + ' — Crucible';
    return;
  }
  if (/^#scheme\/[^/]+\/[^/]+$/.test(path)) {
    const frame = $('[data-pending-layout="chart"]').cloneNode(true);
    frame.classList.remove('pending-page-preview'); frame.removeAttribute('data-pending-layout');
    frame.querySelector('.pending-scheme-title').textContent = title;
    quietReadStatus(routeLoadingPanel, 'Loading scheme…'); routeLoadingPanel.append(frame);
    routeLoadingPanel.setAttribute('aria-busy', 'true');
    showWorkspace('loading'); document.title = title + ' — Crucible';
    return;
  }
  routeLoadingPanel.replaceChildren(node('h1', title));
  routeLoadingPanel.setAttribute('aria-busy', 'true');
  const status = node('p', 'Loading…', 'sr-only'); status.setAttribute('role', 'status');
  const preview = node('div', undefined, 'loading-preview'); preview.setAttribute('aria-hidden', 'true');
  for (let index = 0; index < 4; index++) {
    const row = node('div', undefined, 'loading-preview-row'); row.append(node('span'), node('span')); preview.append(row);
  }
  routeLoadingPanel.append(status, preview);
  showWorkspace('loading');
  document.title = title + ' — Crucible';
}
function routeNeedsCatalogue() {
  const [path, query = ''] = window.location.hash.split('?');
  if (path === '#challenge' && new URLSearchParams(query).get('view') === 'map') return false;
  if (isHomeRoute() || ['#about', '#people', '#activity', '#connect', '#invitations'].includes(path)) return false;
  // Profile records still need the catalogue's mapping from native parameters
  // to human stage labels. Keep that dependency until the record API supplies it.
  // Notebook visualizations load their small release-link index independently.
  if (['#notebook', '#bounties'].includes(path)) return false;
  return true;
}
async function loadAuthorizedWorkspace(focus = false) {
  if (!hasAccess()) return false;
  resolveOwnProfileRoute();
  state.ready = true;
  state.protectedLoaded = true;
  if (routeNeedsCatalogue() && !state.catalogueLoaded) {
    showRouteLoading();
    // showWorkspace transfers focus only if the reader stays on this loading frame.
    if (focus && window.location.hash.split('?')[0] === '#reviews') routeLoadingPanel.focus({preventScroll:true});
    const catalogue = loadAuthorizedCatalogue();
    // Deep links can overlap the two independent reads. The response revision
    // must match navigation before a complete release can reach a renderer.
    const target = routeRelease();
    primeRouteChallenge(target);
    primeRouteResources(target);
    if (target) void loadRelease(target.id, target.version).catch(() => {});
    const person = window.location.hash.split('?')[0].match(/^#person\/([^/]+)$/);
    if (person) {
      try {
        const handle = decodeURIComponent(person[1]);
        if (handle && handle.length <= 100) primeRead('person:' + handle.toLowerCase(), '/api/people/' + encodeURIComponent(handle) + '?include_milestones=false');
      } catch { /* Invalid routes do not prefetch another account. */ }
    }
    return catalogue;
  }
  applyRoute();
  return true;
}
function reviewerRoute(section = 'flagged', values = {}) {
  section = ['schemes', 'research'].includes(section) ? 'proposals' : section === 'publication' ? 'flagged' : section;
  return '#reviews?' + new URLSearchParams({section, ...values});
}
function reviewSurface() {
  if (state.reviewSection !== 'proposals') return state.reviewSection;
  const query = new URLSearchParams(window.location.hash.split('?')[1] || '');
  return query.has('proposal') ? 'scheme-detail' : query.has('statement_update') || query.has('statement_target') ? 'statement-detail' : query.has('research_request') ? 'change-detail' : 'proposals';
}
function proposalPageActive() {
  return state.screen === 'propose' || (state.screen === 'reviews' && reviewSurface() === 'scheme-detail' && state.canReviewProposals);
}
function renderReviewAccountLink() {
  // Publish the profile heading and its optional actions together. The account
  // menu remains available immediately after the session is verified.
  $('#profile-review-link').hidden = !ownsViewedProfile() || !canUseReviewCenter() || !state.personDataKey;
  $('#review-center-button').hidden = !canUseReviewCenter();
  renderAccountSignIn();
}
const joinApplication = {pending:null, requestId:null, busy:false, complete:false, resendKey:null, email:'', result:null, generation:0};
// Request progress lasts for this document; a page refresh starts blank.
try { window.sessionStorage.removeItem('crucible.join-request'); } catch {}
function joinRequestMessage(result) {
  if (['received','already_pending'].includes(result?.status)) return (result.status === 'received' ? 'Your request has been received.' : 'Your request is already pending review.') + ' We’ll email you at ' + joinApplication.email + ' after review.';
  return result?.message || '';
}
function canUseReviewCenter() { return hasAccess() && Boolean(state.user) && (state.canReviewProposals || state.canInviteParticipants || state.canModerateAccounts); }
function accessReviewSection() { return ['requests','invitations','accounts'].includes(state.reviewSection) ? state.reviewSection : null; }
function accessPortalActive(section) { return state.screen === 'reviews' && accessReviewSection() && (!section || state.reviewSection === section); }

function resetJoinApplication() {
  joinApplication.generation++;
  joinApplication.pending = null; joinApplication.requestId = null; joinApplication.busy = false; joinApplication.complete = false; joinApplication.resendKey = null; joinApplication.email = ''; joinApplication.result = null;
  for (const key of ['name','email','institution','role','about','code']) $('#join-request-' + key).value = '';
  setText('#join-request-status', ''); setError('#join-request-error', '');
  $('#join-request-next-actions').replaceChildren();setText('#join-request-expiry','');$('#join-request-expiry').hidden=true;
  if ($('#join-request-dialog').open) $('#join-request-dialog').close();
  renderJoinApplication();
}
function renderJoinApplication() {
  const first = !joinApplication.requestId && !joinApplication.complete;
  $('#join-request-dialog').classList.toggle('is-complete',joinApplication.complete);
  $('#join-request-intro').hidden = !first;
  $('#join-request-verification-copy').hidden = first || joinApplication.complete;
  setText('#join-request-title', joinApplication.complete ? (joinApplication.result?.status === 'already_invited' ? 'You’re invited!' : joinApplication.result?.next_action === 'wait' ? 'Access requested' : 'Your access status') : joinApplication.requestId ? 'Verify your email' : 'Request to join Crucible');
  setText('#join-request-verification-copy', 'Enter the eight-digit code sent to ' + joinApplication.email + '. The code expires in 10 minutes. Check your spam folder if it hasn’t arrived.');
  setText('#access-request-join', joinApplication.complete ? (joinApplication.result?.next_action === 'wait' ? 'Access requested' : 'View access status') : joinApplication.requestId ? 'Continue request' : 'Request to join');
  if (joinApplication.complete) setText('#join-request-status', joinRequestMessage(joinApplication.result));
  $('#join-request-status').hidden = !$('#join-request-status').textContent;
  $('#join-request-next-actions').hidden = !$('#join-request-next-actions').children.length;

  $('#join-request-form').hidden = Boolean(joinApplication.requestId) || joinApplication.complete;
  $('#join-request-verification').hidden = !joinApplication.requestId || joinApplication.complete;
  for (const key of ['name','email','institution','role','about']) $('#join-request-' + key).disabled = joinApplication.busy || Boolean(joinApplication.pending);
  for (const key of ['submit','verify','resend']) $('#join-request-' + key).disabled = joinApplication.busy;
  setText('#join-request-submit', joinApplication.busy ? 'Sending…' : joinApplication.pending ? 'Retry same request' : 'Submit');
}
function openJoinRequest() {
  if (state.user || hasAccess()) return;
  const signup = publicSignupRoute();
  if (signup && !joinApplication.requestId && !joinApplication.complete) { navigateTop(signup); return; }
  if (authDialog.open) authDialog.close();
  renderJoinApplication();
  if (!$('#join-request-dialog').open) openDialog($('#join-request-dialog'), $('#access-request-join'));
  (joinApplication.complete ? $('#join-request-close') : joinApplication.requestId ? $('#join-request-code') : $('#join-request-name')).focus();
}
function joinApplicationOwner() {
  const account = state.user?.id, lifecycle = documentEpoch, generation = joinApplication.generation;
  return () => ownsDocument(lifecycle) && state.user?.id === account && generation === joinApplication.generation;
}
async function submitJoinApplication(event) {
  event.preventDefault(); if (joinApplication.busy || joinApplication.complete || joinApplication.requestId) return;
  const owner = joinApplicationOwner();
  if (!joinApplication.pending) joinApplication.pending = {request_id:crypto.randomUUID(), ...Object.fromEntries(['name','email','institution','role','about'].map(key => [key,$('#join-request-' + key).value.trim()]))};
  joinApplication.email = joinApplication.pending.email;
  joinApplication.busy = true; renderJoinApplication(); setError('#join-request-error','');
  try {
    const result = await api('/api/access/join-requests', joinApplication.pending);
    if (!owner()) return;
    joinApplication.requestId = result.request_id; joinApplication.pending = null;
    setText('#join-request-status', '');
    if ($('#join-request-dialog').open) $('#join-request-code').focus();
  } catch (error) {
    if (!owner()) return;
    if ([400,422].includes(error.status)) joinApplication.pending = null;
    setError('#join-request-error',error.message);
  } finally { if (owner()) { joinApplication.busy = false; renderJoinApplication(); } }
}
async function verifyJoinApplication(event) {
  event.preventDefault(); if (joinApplication.busy || joinApplication.complete || !joinApplication.requestId) return;
  const owner = joinApplicationOwner(); joinApplication.busy = true; renderJoinApplication(); setError('#join-request-error','');
  try {
    const result = await api('/api/access/join-requests/' + encodeURIComponent(joinApplication.requestId) + '/verify', {code:$('#join-request-code').value});
    if (!owner()) return;
    joinApplication.complete = true; joinApplication.result = result; $('#join-request-code').value = ''; setText('#join-request-status',joinRequestMessage(result));
    const actions = $('#join-request-next-actions'); actions.replaceChildren();
    $('#join-request-expiry').hidden=!result.expires_at;
    setText('#join-request-expiry',result.expires_at?'Your invitation expires on '+signupExpiry(result.expires_at)+'.':'');
    if (result.next_action === 'sign_in') {
      const button=node('button','Continue to sign in','button button-primary');button.type='button';
      button.addEventListener('click',()=>{$('#join-request-dialog').close();setAuthMode('login');openAuth($('#access-sign-in'));});actions.append(button);
    } else if (result.next_action === 'open_invitation' && result.invitation_url) {
      const url=new URL(result.invitation_url,window.location.href);
      if (url.origin===new URL(window.location.href).origin && /^#join\?token=cri_[A-Za-z0-9_-]{43}$/.test(url.hash)) {
        const link=node('a','Create an account','button button-primary');link.href=url.href;actions.append(link);
      }
    } else if (result.next_action === 'contact_support') {
      const link=node('a','Contact support','button button-quiet');link.href='mailto:support@crucible.fail';actions.append(link);
    }
  } catch (error) { if (owner()) setError('#join-request-error',error.message); }
  finally { if (owner()) { joinApplication.busy = false; renderJoinApplication(); } }
}
async function resendJoinApplication() {
  if (joinApplication.busy || joinApplication.complete || !joinApplication.requestId) return;
  const owner = joinApplicationOwner(); joinApplication.busy = true; renderJoinApplication(); setError('#join-request-error','');
  if (!joinApplication.resendKey) joinApplication.resendKey = crypto.randomUUID();
  try {
    const result = await api('/api/access/join-requests/' + encodeURIComponent(joinApplication.requestId) + '/resend', {request_id:joinApplication.resendKey});
    if (!owner()) return;
    joinApplication.resendKey = null; setText('#join-request-status','A new code has been sent.');
  } catch (error) { if (owner()) { if (error.status) joinApplication.resendKey = null; setError('#join-request-error',error.message); } }
  finally { if (owner()) { joinApplication.busy = false; renderJoinApplication(); } }
}
const joinRequestQueue = {request:0,offset:0,next:null,busy:false};
function joinRequestListForRefresh() {
  // Move the live status back outside the list before replacing the cards.
  const list = $('#join-requests-list');
  const notice = $('#join-requests-status'), error = $('#join-requests-error');
  if (notice.parentElement === list || error.parentElement === list) list.before(notice, error);
  return list;
}
function resetJoinRequestQueue() {
  joinRequestQueue.request++; joinRequestQueue.offset = 0; joinRequestQueue.next = null; joinRequestQueue.busy = false;
  joinRequestListForRefresh().replaceChildren(); setText('#join-requests-status',''); setError('#join-requests-error','');
  $('#join-requests-previous').hidden = true; $('#join-requests-next').hidden = true;
}
function loadAccessPortal() {
  renderInvitationControls();
  const section = accessReviewSection();
  return section === 'accounts' ? loadModerationAccounts() : section === 'requests' ? loadJoinRequests() : section === 'invitations' ? loadParticipantInvitations() : Promise.resolve();
}
function focusQueueCard(card) {
  if (!card) return;
  card.tabIndex = -1;
  card.focus({preventScroll:true});
  card.scrollIntoView?.({block:'center'});
}
async function loadJoinRequests(focusIndex = null) {
  renderInvitationControls();
  const target = joinRequestListForRefresh();
  if (!hasAccess() || !state.canInviteParticipants) { target.replaceChildren(node('p','Admin permission is required to view join requests.')); return; }
  const owner = invitationAccountOwner(), request = ++joinRequestQueue.request, offset = joinRequestQueue.offset, status = $('#join-requests-filter').value || 'pending';
  const current = () => owner() && accessPortalActive('requests') && request === joinRequestQueue.request;
  target.setAttribute('aria-busy','true'); target.replaceChildren(node('p','Loading join requests…'));
  $('#join-requests-previous').hidden = true; $('#join-requests-next').hidden = true;
  try {
    const result = await api('/api/access/join-requests?status=' + encodeURIComponent(status) + '&limit=20&offset=' + offset);
    if (!current()) return;
    if (offset && !result.requests.length) {
      joinRequestQueue.offset = Math.max(0, offset - 20);
      return loadJoinRequests(0);
    }
    joinRequestQueue.next = result.next_offset; target.replaceChildren();
    if (!result.requests.length) target.append(node('p',status === 'pending' ? 'No pending requests. New email-verified applications will appear here.' : 'No ' + status + ' requests.'));
    for (const [index, row] of result.requests.entries()) {
      const card = node('article',undefined,'join-request-card');
      const identity=node('div',undefined,'join-request-identity'),heading=node('div',undefined,'join-request-heading');
      heading.append(node('h2',row.name));
      identity.append(heading,node('p',row.email,'join-request-email'));
      const details=node('p',undefined,'join-request-details');
      for(const value of [row.role,row.institution].filter(Boolean))details.append(node('span',value));
      if(details.childElementCount)identity.append(details);
      const requested=node('time','Requested '+signupExpiry(row.created_at),'join-request-date');
      requested.dateTime=new Date(row.created_at*1000).toISOString();identity.append(requested);card.append(identity);
      const actions = node('div',undefined,'invitation-actions join-request-actions');card.append(actions);
      if (row.about) { const about=node('p',row.about,'join-request-about');card.append(about); }
      const outcome=node('div',undefined,'join-request-outcome');
      if (row.status !== 'pending') outcome.append(node('p',(row.status === 'approved' ? 'Approved' : 'Declined') + ' by @' + row.reviewed_by + ' · ' + signupExpiry(row.reviewed_at)));
      if (row.invitation_status) outcome.append(node('p',row.joined_at ? 'Joined · ' + signupExpiry(row.joined_at) : 'Invitation: ' + ({available:'waiting for signup',expired:'expired',revoked:'revoked'}[row.invitation_status] || row.invitation_status)));
      const notifications = row.notifications || {};
      if(notifications.failed || row.status!=='pending')outcome.append(node('p',notifications.failed ? 'Notification delivery failed.' : notifications.pending ? 'Notification emails queued.' : notifications.sent ? 'Notification emails sent.' : 'No email delivery recorded.','join-request-delivery'+(notifications.failed?' is-error':'')));
      if(outcome.childElementCount)card.append(outcome);
      if (row.status === 'pending') for (const [decision,label] of [['approve','Approve & send invitation'],['decline','Decline']]) {
        const button = node('button',label,'text-button'+(decision==='decline'?' join-request-decline':''));
        button.type = 'button'; button.disabled = joinRequestQueue.busy;
        button.addEventListener('click', () => {
          const original = [...actions.children];
          actions.classList.add('is-confirming');
          actions.replaceChildren(node('p',decision === 'approve' ? 'Email this applicant an invitation?' : 'Decline this request and email the applicant?','join-request-confirmation'));
          const confirm = node('button',decision === 'approve' ? 'Confirm approval' : 'Confirm decline','button button-small '+(decision==='approve'?'button-primary':'join-request-confirm-decline')); confirm.type='button';
          confirm.addEventListener('click',() => void decideJoinRequest(row,decision,index));
          const cancel = node('button','Cancel','text-button');cancel.type='button';cancel.addEventListener('click', () => {
            actions.classList.remove('is-confirming');
            actions.replaceChildren(...original);
            button.focus();
          });
          actions.append(confirm,cancel);confirm.focus();
        }); actions.append(button);
      }
      if (notifications.failed) {
        const retry = node('button','Retry failed emails','text-button');retry.type='button';retry.disabled=joinRequestQueue.busy;
        retry.addEventListener('click',() => void decideJoinRequest(row,'retry-notifications',index));actions.append(retry);
      }
      target.append(card);
    }
    if (Number.isInteger(focusIndex)) {
      const next = target.children[Math.min(focusIndex, target.childElementCount - 1)];
      const message = $('#join-requests-error').hidden ? $('#join-requests-status') : $('#join-requests-error');
      if (next && message.textContent) {
        next.before(message);
        focusQueueCard(message);
      } else focusQueueCard(next);
    }
    $('#join-requests-previous').hidden = offset === 0; $('#join-requests-next').hidden = result.next_offset == null;
  } catch (error) { if (current()) showInlineError(target,error.message,loadJoinRequests); }
  finally { if (current()) target.setAttribute('aria-busy','false'); }
}
async function decideJoinRequest({id,name}, decision, index) {
  if (joinRequestQueue.busy || !state.canInviteParticipants || !hasAccess()) return;
  const owner = invitationAccountOwner(), request = joinRequestQueue.request;
  joinRequestQueue.busy = true; setError('#join-requests-error',''); setText('#join-requests-status','');
  const target = $('#join-requests-list'); for (const button of target.querySelectorAll('button')) button.disabled = true;
  try {
    const retry = decision === 'retry-notifications';
    await api('/api/access/join-requests/' + encodeURIComponent(id) + '/' + (retry ? 'retry-notifications' : 'decision'), retry ? {} : {decision});
    if (!owner() || request !== joinRequestQueue.request || !accessPortalActive('requests')) return;
    setText('#join-requests-status',name + ' · ' + (retry ? 'Failed emails have been queued for retry.' : decision === 'approve' ? 'Approved. The invitation email is queued. Access begins when the applicant joins.' : 'Declined. The decision email is queued.'));
  } catch (error) {
    if (owner() && request === joinRequestQueue.request && accessPortalActive('requests')) setError('#join-requests-error',error.message + ' Refresh to check the recorded decision before retrying.');
  } finally {
    if (owner()) {
      joinRequestQueue.busy = false;
      if (accessPortalActive('requests')) await loadJoinRequests(request === joinRequestQueue.request ? index : null);
    }
  }
}
const moderationAccounts = {request:0,offset:0,next:null,query:null,busy:false,drafts:new Map(),pending:new Map()};
function resetModerationAccounts() {
  moderationAccounts.request++; moderationAccounts.offset=0;moderationAccounts.next=null;moderationAccounts.query=null;
  moderationAccounts.busy=false;moderationAccounts.drafts.clear();moderationAccounts.pending.clear();
  $('#moderation-accounts-list').replaceChildren();setText('#moderation-status','');setError('#moderation-error','');
  $('#moderation-search').value='';$('#moderation-previous').hidden=true;$('#moderation-next').hidden=true;$('#moderation-pagination').hidden=true;setText('#moderation-page','');
  $('#moderation-accounts-tab').hidden=!hasAccess() || !state.canModerateAccounts;
}
function ownsModerationView(owner,request) {
  return owner() && state.canModerateAccounts && accessPortalActive('accounts') && request===moderationAccounts.request;
}
function moderationAccountOwner() {
  const account=state.user?.id,csrf=state.csrf,lifecycle=documentEpoch;
  return ()=>ownsDocument(lifecycle)&&account===state.user?.id&&csrf===state.csrf&&hasAccess()&&state.canModerateAccounts;
}
async function loadModerationAccounts(focusFirst = false) {
  renderInvitationControls();const target=$('#moderation-accounts-list');
  if (!hasAccess() || !state.canModerateAccounts) {target.replaceChildren(node('p','Admin permission is required to manage accounts.'));return;}
  const params=new URLSearchParams(window.location.hash.split('?')[1]),selected=params.get('account');
  const q=(params.get('q')||'').trim().replace(/^@/,''),status=['all','flagged','suspended','revoked'].includes(params.get('status'))?params.get('status'):'current';
  const query=JSON.stringify([selected,q,status]);if(moderationAccounts.query!==query){moderationAccounts.query=query;moderationAccounts.offset=0;}
  $('#moderation-search').value=q;$('#moderation-filter').value=status;
  const owner=moderationAccountOwner(),request=++moderationAccounts.request,offset=moderationAccounts.offset;
  target.setAttribute('aria-busy','true');target.replaceChildren(node('p','Loading accounts…'));
  $('#moderation-previous').hidden=true;$('#moderation-next').hidden=true;$('#moderation-pagination').hidden=true;
  try {
    const result=await api(selected?'/api/access/accounts/'+encodeURIComponent(selected):'/api/access/accounts?q='+encodeURIComponent(q)+'&status='+status+'&limit=10&offset='+offset);
    if(!ownsModerationView(owner,request))return;
    if(!selected&&Number.isInteger(result.total)&&offset>0&&offset>=result.total){moderationAccounts.offset=Math.max(0,Math.ceil(result.total/10)-1)*10;return loadModerationAccounts(focusFirst);}
    const rows=selected?[result.account]:result.accounts;moderationAccounts.next=selected?null:result.next_offset;
    target.replaceChildren();if(!rows.length)target.append(node('p',status==='flagged'&&!q?'No flagged accounts.':'No accounts match this search. Try another username or filter.'));
    for(const row of rows) {
      const card=node('article',undefined,'moderation-account');card.dataset.accountId=row.id;
      const heading=node('div',undefined,'moderation-heading'),title=node('h2');
      const profile=node(row.membership==='pending'?'span':'a','@'+row.handle,'moderation-username');if(row.membership!=='pending')profile.href=personRoute(row.handle);title.append(profile);heading.append(title);
      const badges=node('div',undefined,'moderation-badges');
      const badge=(label,kind)=>badges.append(node('span',label,'moderation-badge is-'+kind));
      if(row.suspended)badge('Suspended','suspended');
      else if(row.membership==='active')badge('Active','active');
      else badge(row.membership==='revoked'?'Access revoked':'Pending','inactive');
      if(row.flagged&&!row.can_flag)badge('Flagged','flagged');
      if(row.admin)badge('Administrator','reviewer');
      else if(row.reviewer)badge('Reviewer','reviewer');
      heading.append(badges);card.append(heading);
      const actions=node('div',undefined,'invitation-actions moderation-actions');
      if(row.can_flag) {
        const button=node('button',row.flagged?'Clear flag':'Flag','text-button moderation-flag-button');button.type='button';button.disabled=moderationAccounts.busy;
        button.setAttribute('aria-label',row.flagged?'Clear flag':'Flag account');button.setAttribute('aria-pressed',String(row.flagged));
        button.addEventListener('click',()=>void submitAccountModeration(row.id,row.flagged?'clear_flag':'flag',''));actions.append(button);
      }
      if(row.can_suspend&&(row.suspended||row.membership==='active')){
        const label=row.suspended?(row.membership==='active'?'Restore access':'Remove suspension'):'Suspend';
        const button=node('button',label,'text-button '+(row.suspended?'moderation-restore-button':'moderation-suspend-button'));
        button.setAttribute('aria-label',row.suspended?label:'Suspend account');button.type='button';button.disabled=moderationAccounts.busy;
        button.addEventListener('click',()=>openAccountModeration(card,row,row.suspended?'restore':'suspend'));actions.append(button);
      }
      if(row.can_delete && $('#account-delete-dialog')){
        const button=node('button','Delete account','text-button moderation-suspend-button');button.type='button';button.disabled=moderationAccounts.busy;
        button.addEventListener('click',()=>openAccountDeletion(row,button));actions.append(button);
      }
      const historyButton=node('button','Show moderation history','text-button moderation-history-toggle'),history=node('div',undefined,'moderation-history');historyButton.type='button';
      history.id='moderation-history-'+row.id;history.hidden=true;history.setAttribute('role','region');history.setAttribute('aria-label','Moderation history for @'+row.handle);
      historyButton.setAttribute('aria-controls',history.id);historyButton.setAttribute('aria-expanded','false');historyButton.setAttribute('aria-label','Show moderation history');
      let historyLoaded=false,historyRequest=0;
      const loadHistory=async()=>{
        const attempt=++historyRequest;
        const present=()=>ownsModerationView(owner,request)&&card.isConnected&&!history.hidden&&attempt===historyRequest;
        history.setAttribute('aria-busy','true');history.replaceChildren(node('p','Loading history…'));
        try {const value=await api('/api/access/accounts/'+encodeURIComponent(row.id));if(!present())return;
          history.replaceChildren();if(!value.history.length)history.append(node('p','No moderation history.'));
          for(const event of value.history){const entry=node('article');entry.append(node('p',({flag:'Flagged',clear_flag:'Flag cleared',suspend:'Suspended',restore:'Restored'}[event.action]||event.action)+' by '+event.actor+' · '+signupExpiry(event.created_at),'field-hint'));if(event.note)entry.append(node('p',event.note));history.append(entry);}
          if(value.next_offset!=null)history.append(node('p','Showing the 20 most recent entries.','field-hint'));
          historyLoaded=true;
        }catch(error){if(present())showInlineError(history,error.message,loadHistory);}
        finally{if(present())history.removeAttribute('aria-busy');}
      };
      historyButton.addEventListener('click',()=>{
        const expanded=history.hidden;history.hidden=!expanded;
        historyButton.setAttribute('aria-expanded',String(expanded));historyButton.textContent=expanded?'Hide history':'History';historyButton.setAttribute('aria-label',expanded?'Hide moderation history':'Show moderation history');
        if(!expanded){historyRequest++;history.removeAttribute('aria-busy');return;}
        if(!historyLoaded)void loadHistory();
      });historyButton.textContent='History';actions.append(historyButton);card.append(actions,history);target.append(card);
      const pending=moderationAccounts.pending.get(row.id);if(pending)openAccountModeration(card,row,pending.action);
    }
    if (focusFirst === true) focusQueueCard(target.querySelector('.moderation-account'));
    $('#moderation-previous').hidden=offset===0;$('#moderation-next').hidden=moderationAccounts.next==null;
    $('#moderation-pagination').hidden=Boolean(selected)||(offset===0&&moderationAccounts.next==null);
    setText('#moderation-page','Page '+(Math.floor(offset/10)+1)+(Number.isInteger(result.total)?' of '+Math.max(1,Math.ceil(result.total/10)):''));
  } catch(error){if(ownsModerationView(owner,request))showInlineError(target,error.message,loadModerationAccounts);}
  finally{if(ownsModerationView(owner,request))target.setAttribute('aria-busy','false');}
}
function openAccountModeration(card,row,action) {
  card.querySelector('.moderation-action-form')?.remove();
  const labels={flag:'Save flag',clear_flag:'Clear flag',suspend:'Confirm suspension',restore:'Confirm restoration',discard:'Discard registration'};
  const pending=moderationAccounts.pending.get(row.id),draft=moderationAccounts.drafts.get(row.id);
  if(pending)action=pending.action;
  const form=node('form',undefined,'moderation-action-form');
  form.append(node('h3',({flag:'Flag account',clear_flag:'Clear flag',suspend:'Suspend account',restore:'Restore access',discard:'Discard unfinished registration'}[action])+' · @'+row.handle));
  if(action==='suspend')form.append(node('p','This signs the account out, revokes its agent tokens and blocks access until restored.'));
  if(action==='restore')form.append(node('p','This removes the suspension. Revoked access stays revoked, and the person must sign in again.'));
  if(action==='discard')form.append(node('p','Release this username and remove the unfinished sign-in credentials. This cannot be undone; the person can start a new registration. Accounts that have joined or contributed cannot be discarded.'));
  const flagAction=['flag','clear_flag','discard'].includes(action);
  const label=node('label',action==='suspend'?'Reason for suspension (required)':'Admin note (optional)');
  const note=node('textarea');note.id='moderation-note-'+row.id;label.setAttribute('for',note.id);note.maxLength=4000;note.rows=3;note.required=action==='suspend';
  note.value=pending?.note || (draft?.action===action?draft.note:action==='flag'?row.flag_note||'':'');note.disabled=Boolean(pending)||moderationAccounts.busy;
  note.addEventListener('input',()=>moderationAccounts.drafts.set(row.id,{action,note:note.value}));if(!flagAction)form.append(label,note);
  const controls=node('div',undefined,'invitation-actions'),confirm=node('button',pending?'Retry same action':labels[action],'button button-small '+(['suspend','discard'].includes(action)?'moderation-confirm-suspension':action==='restore'?'button-primary':'button-quiet'));confirm.type='submit';confirm.disabled=moderationAccounts.busy;
  const cancel=node('button','Cancel','text-button');cancel.type='button';cancel.disabled=Boolean(pending)||moderationAccounts.busy;cancel.addEventListener('click',()=>{moderationAccounts.drafts.delete(row.id);form.remove();});
  controls.append(confirm,cancel);form.append(controls);form.addEventListener('submit',event=>{event.preventDefault();void submitAccountModeration(row.id,action,note.value,row.handle);});card.append(form);
  if(!pending)(flagAction?confirm:note).focus();
}
async function submitAccountModeration(id,action,note,handle) {
  if(moderationAccounts.busy||!state.canModerateAccounts||!hasAccess())return;
  const owner=moderationAccountOwner(),query=moderationAccounts.query;if(!moderationAccounts.pending.has(id))moderationAccounts.pending.set(id,{request_id:crypto.randomUUID(),action,note:note.trim(),...(action==='discard'?{expected_handle:handle}:{})});
  const payload=moderationAccounts.pending.get(id);moderationAccounts.busy=true;setError('#moderation-error','');
  for(const control of $('#moderation-accounts-list').querySelectorAll('button,textarea'))control.disabled=true;
  try {const discarding=payload.action==='discard';const receipt=await api('/api/access/accounts/'+encodeURIComponent(id)+(discarding?'/discard-registration':'/moderation'),discarding?{request_id:payload.request_id,expected_handle:payload.expected_handle}:payload);if(!owner())return;
    moderationAccounts.pending.delete(id);moderationAccounts.drafts.delete(id);
    if(['suspend','restore','discard'].includes(payload.action))invalidateReadViews({resourceReports:false,activityKinds:[]});
    if(discarding){
      setText('#moderation-status','@'+receipt.released_handle+': Unfinished registration discarded. The username is available again.');
      const [path,search='']=window.location.hash.split('?'),params=new URLSearchParams(search);
      if(params.get('account')===id){params.delete('account');window.history.replaceState(null,'',path+'?'+params);}
    } else if(moderationAccounts.query===query)setText('#moderation-status',['flag','clear_flag'].includes(payload.action)?'':'@'+receipt.account.handle+': '+({suspend:'Account suspended. Existing sessions and agent tokens have been revoked.',restore:'Suspension removed. Account access is '+receipt.account.membership+'.'}[payload.action]));
  }catch(error){if(owner()){if([400,403,404,409,422].includes(error.status))moderationAccounts.pending.delete(id);setError('#moderation-error',error.message+(moderationAccounts.pending.has(id)?' Retry the same action to recover its receipt.':''));}}
  finally{if(owner()){moderationAccounts.busy=false;if(accessPortalActive())await loadAccessPortal();}}
}
const participantInvitations = {request: 0, offset: 0, next: null, pending: null, resends: new Map(), busy: false};
function resetParticipantInvitations() {
  participantInvitations.request++; participantInvitations.offset = 0; participantInvitations.next = null;
  participantInvitations.pending = null; participantInvitations.resends.clear(); participantInvitations.busy = false;
  $('#participant-invitations-list').replaceChildren(); $('#participant-invitation-email').value = '';
  setText('#participant-invitation-status', ''); setError('#participant-invitation-error', '');
  renderInvitationControls();
}
function invitationAccountOwner() {
  const account = state.user?.id, csrf = state.csrf, lifecycle = documentEpoch;
  return () => ownsDocument(lifecycle) && account === state.user?.id && csrf === state.csrf && hasAccess() && state.canInviteParticipants;
}
function renderInvitationControls() {
  $('#review-center-button').hidden = !canUseReviewCenter();
  $('#participant-invitation-form').hidden = !hasAccess() || !state.canInviteParticipants;
  $('#participant-invitation-email').disabled = participantInvitations.busy || Boolean(participantInvitations.pending);
  $('#participant-invitation-send').disabled = participantInvitations.busy;
  setText('#participant-invitation-send', participantInvitations.busy ? 'Sending…' : participantInvitations.pending ? 'Retry same request' : 'Send invitation');
  const section = accessReviewSection();
  $('#sent-invitations-panel').hidden = section !== 'invitations' || !state.canInviteParticipants;
  $('#join-requests-panel').hidden = section !== 'requests' || !state.canInviteParticipants;
  $('#moderation-accounts-panel').hidden = section !== 'accounts' || !state.canModerateAccounts;
  for (const [id,value,allowed] of [['join-requests-tab','requests',state.canInviteParticipants],['sent-invitations-tab','invitations',state.canInviteParticipants],['moderation-accounts-tab','accounts',state.canModerateAccounts]]) {
    const link=$('#'+id); link.hidden=!hasAccess() || !allowed;
    if (section === value) link.setAttribute('aria-current','page'); else link.removeAttribute('aria-current');
  }
}
function invitationDeliveryLabel(row) {
  const labels = {sent: 'Email sent', failed: 'Email send failed or unconfirmed', sending: 'Email sending; outcome pending', unknown: 'Email outcome unknown'};
  return labels[row.delivery?.status] || 'No email delivery recorded';
}
async function loadParticipantInvitations() {
  renderInvitationControls();
  const target = $('#participant-invitations-list');
  if (!state.canInviteParticipants) { target.replaceChildren(node('p', 'Admin permission is required to invite participants.')); return; }
  const request = ++participantInvitations.request, owner = invitationAccountOwner(), offset = participantInvitations.offset;
  const current = () => owner() && accessPortalActive('invitations') && request === participantInvitations.request;
  target.setAttribute('aria-busy', 'true'); target.replaceChildren(node('p', 'Loading invitations…'));
  $('#invitations-previous').hidden = true; $('#invitations-next').hidden = true;
  try {
    const result = await api('/api/access/invitations?limit=20&offset=' + offset);
    if (!current()) return;
    participantInvitations.next = result.next_offset;
    target.replaceChildren();
    if (!result.invitations.length) target.append(node('p', 'No invitations yet. Send your first invitation above.'));
    for (const row of result.invitations) {
      const card = node('article', undefined, 'participant-invitation');
      const joined = row.status === 'redeemed';
      const content=node('div',undefined,'participant-invitation-content'),heading=node('div',undefined,'participant-invitation-heading');
      heading.append(node('h2',row.email),node('span',joined?'Joined':({available:'Pending',expired:'Expired',revoked:'Revoked',locked:'Verification locked'}[row.status]||'Unavailable'),'moderation-badge '+(joined?'is-active':row.status==='available'?'is-pending':'is-inactive')));
      content.append(heading);
      const metadata=joined?'Joined '+signupExpiry(row.joined_at):row.status==='expired'?'Expired '+signupExpiry(row.expires_at):['available','locked'].includes(row.status)?'Expires '+signupExpiry(row.expires_at):'';
      if(metadata)content.append(node('p',metadata,'field-hint'));
      if(!joined)content.append(node('p',invitationDeliveryLabel(row),'field-hint invitation-delivery'+(['failed','unknown'].includes(row.delivery?.status)?' is-error':'')));
      card.append(content);
      const actions = node('div', undefined, 'invitation-actions');
      if (row.joined_handle && state.canModerateAccounts) {
        const valid=validPersonHandle(row.joined_handle),link=node(valid?'a':'span',(valid?'@':'')+row.joined_handle,'text-button');
        if(valid){link.setAttribute('aria-label','Manage @'+row.joined_handle);link.href='#reviews?section=accounts&q='+encodeURIComponent(row.joined_handle)+'&status=all';}actions.append(link);
      }
      if (['available','expired'].includes(row.status)) {
        if (row.delivery && row.status === 'available') {
          const resend = node('button', participantInvitations.resends.has('resend:'+row.id) ? 'Retry same resend' : 'Resend email', 'text-button');
          resend.type = 'button'; resend.disabled = participantInvitations.busy;
          resend.addEventListener('click', () => void participantInvitationAction(row.id, 'resend', resend)); actions.append(resend);
        }
        if (row.delivery) {
          const renew = node('button',participantInvitations.resends.has('renew:'+row.id) ? 'Retry same renewal' : 'Renew for 7 days','text-button');
          renew.type='button';renew.disabled=participantInvitations.busy;renew.title='Keep this recipient and link, set expiry to seven days from now, and email the new deadline.';
          renew.addEventListener('click',()=>void participantInvitationAction(row.id,'renew',renew));actions.append(renew);
        }
      }
      if(actions.childElementCount)card.append(actions);
      target.append(card);
    }
    $('#invitations-previous').hidden = offset === 0; $('#invitations-next').hidden = result.next_offset == null;
  } catch (error) {
    if (current()) showInlineError(target, error.message, loadParticipantInvitations);
  } finally { if (current()) target.setAttribute('aria-busy', 'false'); }
}
async function sendParticipantInvitation(event) {
  event.preventDefault();
  if (participantInvitations.busy || !state.canInviteParticipants || !hasAccess()) return;
  const owner = invitationAccountOwner();
  if (!participantInvitations.pending) participantInvitations.pending = {email: $('#participant-invitation-email').value.trim(), expires_in_days: 7, request_id: crypto.randomUUID()};
  const payload = participantInvitations.pending;
  participantInvitations.busy = true; renderInvitationControls(); setError('#participant-invitation-error', '');
  try {
    const receipt = await api('/api/access/invitations/send', payload);
    if (!owner()) return;
    participantInvitations.pending = null; $('#participant-invitation-email').value = '';
    setText('#participant-invitation-status', invitationDeliveryLabel(receipt.invitation) + ' to ' + receipt.invitation.email + '.');
    participantInvitations.offset = 0;
  } catch (error) {
    if (!owner()) return;
    if ([400, 422].includes(error.status)) participantInvitations.pending = null;
    setError('#participant-invitation-error', error.message + (participantInvitations.pending ? ' Retry the same request to check its receipt without sending a duplicate invitation.' : ' Check the email address and try again.'));
  } finally {
    if (owner()) { participantInvitations.busy = false; renderInvitationControls(); if (accessPortalActive('invitations')) await loadParticipantInvitations(); }
  }
}
async function participantInvitationAction(id, action, trigger) {
  if (!['resend','renew'].includes(action) || participantInvitations.busy || !state.canInviteParticipants || !hasAccess()) return;
  const owner = invitationAccountOwner();
  const key=action+':'+id;
  if (!participantInvitations.resends.has(key)) participantInvitations.resends.set(key, {request_id: crypto.randomUUID()});
  const payload = participantInvitations.resends.get(key);
  participantInvitations.busy = true; trigger.disabled = true; renderInvitationControls(); setError('#participant-invitation-error', '');
  try {
    const receipt = await api('/api/access/invitations/' + encodeURIComponent(id) + '/' + action, payload);
    if (!owner()) return;
    participantInvitations.resends.delete(key);
    setText('#participant-invitation-status', action === 'renew' ? 'Invitation renewed. Expires '+signupExpiry(receipt.invitation.expires_at)+'. '+invitationDeliveryLabel(receipt.invitation)+'.' : invitationDeliveryLabel(receipt.invitation) + '.');
  } catch (error) { if (owner()) setError('#participant-invitation-error', error.message); }
  finally { if (owner()) { participantInvitations.busy = false; renderInvitationControls(); if (accessPortalActive('invitations')) await loadParticipantInvitations(); } }
}
let reviewProposalsGeneration = 0;
function clearReviewProposals() {
  reviewProposalsGeneration++;
  $('#review-argument-updates')?.remove();
  for (const kind of ['schemes', 'changes', 'implementations']) {
    $('#review-' + kind + '-list').replaceChildren();
    $('#review-' + kind + '-list').removeAttribute('aria-busy');
    $('#review-' + kind + '-pages').replaceChildren();
  }
}
// Keep a single set of controls and one draft for both screen sizes. On a
// narrow screen the same fields open over the reader, preserving its place.
let reviewPaneSequence = 0;
function mountReviewPane(host, editor, title, context = '') {
  const existing = editor.closest('.review-pane');
  if (existing) {
    existing.querySelector('.review-pane-context').textContent = context;
    existing.querySelector('.review-pane-toggle').setAttribute('aria-expanded','false');
    existing.querySelector('.review-pane-fields').scrollTop = 0;
    return;
  }
  const layout = node('div',undefined,'review-reading-layout');
  const reading = node('div',undefined,'review-reading-copy');
  const pane = node('aside',undefined,'review-pane');
  pane.setAttribute('aria-label', title);
  const toggle = node('button',title,'review-pane-toggle');
  toggle.type = 'button';
  const fields = node('div',undefined,'review-pane-fields');
  fields.id = 'review-fields-' + ++reviewPaneSequence;
  const caption = node('p',context,'review-pane-context');
  toggle.setAttribute('aria-controls',fields.id);
  toggle.setAttribute('aria-expanded','false');
  const expand = open => {
    toggle.setAttribute('aria-expanded',String(open));
    fields.scrollTop = 0;
    if (!open) toggle.focus({preventScroll:true});
  };
  toggle.addEventListener('click',()=>expand(toggle.getAttribute('aria-expanded') !== 'true'));
  pane.addEventListener('keydown',event=>{
    if (event.key === 'Escape' && !event.defaultPrevented && toggle.getAttribute('aria-expanded') === 'true') {
      event.preventDefault(); expand(false);
    }
  });
  for (const child of [...host.children]) if (child !== editor) reading.append(child);
  fields.append(caption, editor);
  pane.append(toggle,fields);
  layout.append(reading,pane);
  host.append(layout);
  window.CrucibleMath?.scheduleReadingLayout?.();
}
window.CrucibleReviewPane = {mount:mountReviewPane};

function queueEntry(record, scheme, type) {
  const source = scheme ? record.source_note : record.primary_source;
  const revision = scheme ? record.revision : source?.revision;
  const title = scheme ? source?.title?.trim() || record.specification.name : record.title;
  const mine = scheme ? record.author?.id === state.user?.id : record.self_review;
  const label = scheme && title !== record.specification.name ? record.specification.name : type;
  const action = mine && !state.canManageBetaAccess ? (state.canSelfReviewProposals ? 'Test review' : 'Another reviewer needed')
    : mine && !scheme && !record.admin_self_review && !record.can_review ? 'Another reviewer needed'
    : record.can_review === false ? 'View details' : 'Review proposal';
  const meta = [label, Number.isSafeInteger(revision) && 'Revision ' + revision,
    scheme ? proposalStatusLabel(record.status) : 'Awaiting assessment', record.author?.handle,
    Number.isFinite(source?.submitted_at ?? record.created_at) && utcDate(source?.submitted_at ?? record.created_at)].filter(Boolean).join(' · ');
  return {id:record.id,revision,title,meta,action};
}

function showReviewProposals() {
  clearReviewProposals();
  const implementing = new URLSearchParams(window.location.hash.split('?')[1] || '').get('phase') === 'implementation';
  for (const phase of ['review','implementation']) {
    const active = (phase === 'implementation') === implementing, link = $('#review-phase-' + phase);
    if (active) link.setAttribute('aria-current', 'page'); else link.removeAttribute('aria-current');
  }
  for (const kind of ['schemes','changes']) $('#review-' + kind + '-list').closest('section').hidden = implementing;
  $('#review-implementations').hidden = !implementing;
  const generation = reviewProposalsGeneration, account = state.user?.id, credential = state.csrf, lifecycle = documentEpoch, reads = readViewEpoch;
  const owns = () => ownsDocument(lifecycle) && state.user?.id === account && state.csrf === credential && reads === readViewEpoch;
  const current = () => generation === reviewProposalsGeneration && ownsDocument(lifecycle) && hasAccess() &&
    state.canReviewProposals && state.user?.id === account && state.csrf === credential && state.screen === 'reviews' && reviewSurface() === 'proposals';
  if (implementing) { showImplementationQueue(current, owns); return; }
  if (state.statementWorkflowAvailable) {
    const target = node('div'); target.id = 'review-argument-updates';
    $('#review-proposals-workspace').append(target);
    void ensureNotebookAssets().then(() => {
      if (current()) return window.CrucibleStatementWorkflow?.updatesList(target, {api, navigate, current, reviewOnly:true});
    }).catch(() => { if (current()) showInlineError(target, 'Argument updates could not be opened.', showReviewProposals); });
  }
  const changeTypes = {general_proposal:'Proposal',visualization_nomination:'Content or visualization change', procedure:'Pipeline or process change',
    scoring_nomination:'Challenge scoring', map_nomination:'Map inclusion', highlight_nomination:'Highlight a result', source_check:'Source check'};
  for (const kind of ['schemes', 'changes']) {
    const target = $('#review-' + kind + '-list'), pages = $('#review-' + kind + '-pages');
    let {cursors, page} = reviewProposalPages.get(kind) || {cursors:[null], page:0};
    let request = 0;
    const load = async () => {
      const token = ++request, cursor = cursors[page], key = 'review-proposals:' + kind + ':' + (cursor || '');
      const present = () => current() && request === token;
      if (!current()) return;
      const paint = data => {
        reviewProposalPages.set(kind, {cursors, page});
        paintRead(key, target, data, result => {
          target.replaceChildren();
          for (const record of result.records) {
            const link = node('a', undefined, 'proposal-list-entry');
            link.href = reviewerRoute('proposals', kind === 'schemes' ? {proposal:record.id, proposal_revision:String(record.revision)} : {research_request:record.id});
            link.append(node('span', record.title, 'proposal-list-name'), node('span', record.meta, 'proposal-list-meta'),node('span',record.action,'review-entry-open')); target.append(link);
          }
          if (!result.records.length) showEmpty(target, kind === 'schemes' ? 'No scheme proposals awaiting review.' : 'No proposed changes awaiting review.');
        });
        pages.replaceChildren();
        if (page || data.next_after) {
          const previous = node('button', 'Previous page', 'text-button'); previous.type = 'button'; previous.disabled = page === 0;
          previous.addEventListener('click', () => { if (present() && page) { page--; void load(); } });
          const next = node('button', 'Next page', 'text-button'); next.type = 'button'; next.disabled = !data.next_after;
          next.addEventListener('click', () => { if (present() && data.next_after) { cursors = [...cursors.slice(0, page + 1), data.next_after]; page++; void load(); } });
          pages.append(previous, node('span', 'Page ' + (page + 1)), next);
        }
      };
      const cached = cachedRead(key);
      if (cached) paint(cached);
      else { setLoading(target, kind === 'schemes' ? 'Loading scheme proposals…' : 'Loading proposed changes…'); pages.replaceChildren(); }
      target.setAttribute('aria-busy', 'true');
      for (const control of pages.querySelectorAll('button')) control.disabled = true;
      const query = new URLSearchParams({limit:'25'});
      if (kind === 'changes') query.set('review', 'true');
      if (cursor) query.set('after', cursor);
      try {
        const data = await readAgain(key, (kind === 'schemes' ? '/api/protocol/review-queue?' : '/api/notebook/research-requests?') + query);
        if (!present()) return;
        const records = kind === 'schemes' ? data.proposals : data.requests;
        if (!Array.isArray(records) || records.length > 25 || records.some(record => kind === 'schemes' ? !validProposal(record) :
            !record || typeof record.id !== 'string' || !record.id || typeof record.title !== 'string' || !Object.hasOwn(changeTypes, record.purpose)) ||
            data.next_after != null && (typeof data.next_after !== 'string' || !data.next_after || data.next_after === cursor || cursors.slice(0, page + 1).includes(data.next_after))) {
          throw Error('This proposal group could not be loaded.');
        }
        if (page && !records.length && !data.next_after) {
          cursors = cursors.slice(0, page);
          page--;
          return load();
        }
        const compact = {records:records.map(record => queueEntry(record, kind === 'schemes',
          kind === 'schemes' ? 'Scheme proposal' : changeTypes[record.purpose])), next_after:data.next_after || null};
        rememberRead(key, compact); paint(compact);
      } catch (error) {
        if (owns() && forbiddenRead(error)) {
          invalidateReadViews();
          reviewNotebookWorkspace?.setAccount(null); reviewNotebookWorkspace?.hide();
          proposals.detailRequest++; proposals.listRequest++; clearProposalReview();
          $('#proposal-detail-content').replaceChildren(); $('#proposal-list').replaceChildren();
          if (state.screen === 'reviews' && reviewSurface() === 'proposals') {
            for (const group of ['schemes', 'changes']) showInlineError($('#review-' + group + '-list'), error.message, showReviewProposals);
          }
          return;
        }
        if (!present()) return;
        const expired = error.status === 422 && cursor;
        if (expired) { readViews.delete(key); reviewProposalPages.delete(kind); cursors = [null]; page = 0; pages.replaceChildren(); }
        if (cached && !expired) {
          renderedReads.delete(target);
          const retry = node('button', 'Try again', 'text-button'); retry.type = 'button'; retry.addEventListener('click', load);
          target.append(node('p', 'This group could not be refreshed. ' + error.message, 'error-message'), retry);
        } else showInlineError(target, error.message, load);
      } finally { if (present()) target.removeAttribute('aria-busy'); }
    };
    void load();
  }
}
function showImplementationQueue(current, owns) {
  const target = $('#review-implementations-list'), pages = $('#review-implementations-pages');
  let {cursors, page} = reviewProposalPages.get('implementations') || {cursors:[null], page:0};
  let request = 0;
  const load = async () => {
    if (!current()) return;
    const token = ++request, cursor = cursors[page], key = 'review-implementations:' + (cursor || '');
    const present = () => current() && token === request;
    const paint = result => {
      reviewProposalPages.set('implementations', {cursors, page});
      paintRead(key, target, result, data => {
        target.replaceChildren();
        for (const record of data.implementations) {
          const link = node('a', undefined, 'proposal-list-entry');
          link.href = reviewerRoute('proposals', {phase:'implementation', ...(record.kind === 'scheme' ? {proposal:record.target_id} : {research_request:record.target_id})});
          link.append(node('span', record.title, 'proposal-list-name'), node('span', window.CrucibleImplementation.label(record.status) +
            (record.actor?.handle ? ' · Updated by ' + record.actor.handle : ''), 'proposal-list-meta')); target.append(link);
        }
        if (!data.implementations.length) showEmpty(target, 'No approved next steps to implement yet.');
      });
      pages.replaceChildren();
      if (page || result.next_after) {
        const previous = node('button', 'Previous page', 'text-button'), next = node('button', 'Next page', 'text-button');
        previous.type = next.type = 'button'; previous.disabled = page === 0; next.disabled = !result.next_after;
        previous.addEventListener('click', () => { if (present() && page) { page--; void load(); } });
        next.addEventListener('click', () => { if (present() && result.next_after) { cursors = [...cursors.slice(0,page + 1), result.next_after]; page++; void load(); } });
        pages.append(previous, node('span', 'Page ' + (page + 1)), next);
      }
    };
    const cached = cachedRead(key); if (cached) paint(cached);
    target.setAttribute('aria-busy', 'true'); for (const control of pages.querySelectorAll('button')) control.disabled = true;
    try {
      const result = await readAgain(key, '/api/proposal-implementations?' + new URLSearchParams({scope:'review',limit:'25',...(cursor ? {after:cursor} : {})}));
      if (!present()) return;
      if (!Array.isArray(result.implementations) || result.implementations.length > 25 || result.implementations.some(record =>
          !['scheme','research'].includes(record?.kind) || typeof record.target_id !== 'string' || !record.target_id || typeof record.title !== 'string' ||
          !window.CrucibleImplementation.valid(record, record.kind, record.target_id, true)) ||
          result.next_after != null && (typeof result.next_after !== 'string' || !result.next_after || cursors.slice(0, page + 1).includes(result.next_after))) throw Error('Implementation progress could not be loaded.');
      rememberRead(key, result); paint(result);
    } catch (error) {
      if (owns() && forbiddenRead(error)) {
        invalidateReadViews(); reviewNotebookWorkspace?.setAccount(null); reviewNotebookWorkspace?.hide();
        proposals.detailRequest++; proposals.listRequest++; clearProposalReview();
        $('#proposal-detail-content').replaceChildren(); $('#proposal-list').replaceChildren();
        if (state.screen === 'reviews' && reviewSurface() === 'proposals') showInlineError(target, error.message, showReviewProposals);
        return;
      }
      if (!present()) return;
      if (error.status === 422 && cursor) { readViews.delete(key); reviewProposalPages.delete('implementations'); cursors = [null]; page = 0; pages.replaceChildren(); }
      if (cached && error.status !== 422) {
        renderedReads.delete(target); const retry = node('button', 'Try again', 'text-button'); retry.type = 'button'; retry.addEventListener('click', load);
        target.append(node('p', 'Progress could not be refreshed.', 'error-message'), retry);
      } else showInlineError(target, error.message, load);
    } finally { if (present()) target.removeAttribute('aria-busy'); }
  };
  void load();
}
function renderReviewPage(query) {
  const params = new URLSearchParams(query), surface = reviewSurface();
  const allowed = canUseReviewCenter(), accessSection = accessReviewSection();
  const sectionAllowed = allowed && (accessSection === 'accounts' ? state.canModerateAccounts : accessSection ? state.canInviteParticipants : state.canReviewProposals);
  clearReviewProposals();
  $('#review-navigation').hidden = !allowed;
  $('#review-access-message').hidden = sectionAllowed;
  const context = $('#review-context');
  context.hidden = !sectionAllowed || state.reviewSection === 'flagged' || Boolean(accessSection) || Boolean(params.get('note') || params.get('bounty') || ['scheme-detail','change-detail'].includes(surface));
  context.textContent = state.reviewSection === 'flagged' ? '' :
    state.reviewSection === 'bounties' ? 'Review proposed tasks and submitted solutions.' :
    'Assess proposals and follow approved work through integration.';
  for (const section of ['flagged', 'proposals', 'bounties']) {
    const link = $('#review-nav-' + section), selected = state.reviewSection === section;
    link.hidden = !state.canReviewProposals;
    if (selected) link.setAttribute('aria-current', 'page'); else link.removeAttribute('aria-current');
  }
  $('#review-proposals-workspace').hidden = !sectionAllowed || surface !== 'proposals';
  $('#review-notebook-workspace').hidden = Boolean(accessSection) || !sectionAllowed || ['scheme-detail', 'proposals'].includes(surface);
  $('#proposal-workspace').hidden = !sectionAllowed || surface !== 'scheme-detail';
  $('#invitations-workspace').hidden = !sectionAllowed || !accessSection;
  $('#invitations-refresh').hidden = !sectionAllowed || !accessSection;
  renderInvitationControls();
  if (accessSection || !sectionAllowed) {
    if (accessSection && sectionAllowed) void loadAccessPortal();
    // An admin tab is still the same reviewer session. A permission loss is not.
    if (!sectionAllowed || !state.canReviewProposals) reviewNotebookWorkspace?.setAccount(null);
    reviewNotebookWorkspace?.hide(); return;
  }
  if (surface === 'proposals') { showReviewProposals(); return; }
  if (surface === 'scheme-detail') { params.set('review', '1'); enterProposalPage(params, true); return; }
  if (['flagged', 'reviewed'].includes(surface)) {
    params.set('review', '1');
    for (const key of ['research', 'research_review', 'research_request']) params.delete(key);
  } else if (surface === 'change-detail') {
    params.set('research', '1'); params.set('research_review', '1');
    for (const key of ['review', 'note', 'revision']) params.delete(key);
  }
  showNotebook(params, true);
}
function loadNotebookAsset(path, stylesheet = false) {
  if (notebookAssetLoads.has(path)) return notebookAssetLoads.get(path);
  const attempt = (notebookAssetAttempts.get(path) || 0) + 1;
  notebookAssetAttempts.set(path, attempt);
  // A removed element may leave its request stalled. A retry needs a distinct
  // URL to avoid sharing that browser request; admission still uses this path.
  const url = path + (attempt > 1 ? '?asset_attempt=' + attempt : '');
  const element = node(stylesheet ? 'link' : 'script');
  if (stylesheet) { element.rel = 'stylesheet'; element.href = url; }
  else { element.async = true; element.src = url; }
  const task = new Promise((resolve, reject) => {
    let settled = false;
    const timer = setTimeout(() => finish(new Error('The notebook took too long to load. Please try again.')), 15000);
    function finish(error) {
      if (settled) return;
      settled = true; clearTimeout(timer); element.onload = element.onerror = null;
      if (error) {
        element.remove();
        if (notebookAssetLoads.get(path) === task) notebookAssetLoads.delete(path);
        reject(error);
      } else resolve();
    }
    element.onload = () => finish();
    element.onerror = () => {
      const error = new Error('The notebook could not be loaded. Please try again.');
      error.code = 'notebook_asset_failed';
      finish(error);
    };
  });
  notebookAssetLoads.set(path, task);
  (stylesheet ? document.querySelector('head') : document.body).append(element);
  return task;
}
function ensureNotebookAssets() {
  if (!hasAccess()) return Promise.reject(new Error('Sign in to open the notebook.'));
  if (window.CrucibleNotebook && (!notebookAssetLoads.size || notebookAssetsReady)) return Promise.resolve();
  return notebookAssets ||= (async () => {
      // These scripts define independent globals; dependencies are read only
      // after this readiness barrier. Independent execution also lets a retry
      // succeed while a removed, timed-out script request is still stalled.
      const results = await Promise.allSettled([
        loadNotebookAsset('/notebook/notebook.css', true),
        ...['/notebook/seed.js', '/notebook/store.js', '/notebook/statement-workflow.js', '/notebook/notebook.js'].map(src => loadNotebookAsset(src))
      ]);
      const failures = results.filter(result => result.status === 'rejected').map(result => result.reason);
      // Hitting the deadline still requires an explicit retry, even if another file failed earlier.
      if (failures.length) throw failures.find(error => error.code !== 'notebook_asset_failed') || failures[0];
      if (!hasAccess()) throw new Error('Sign in to open the notebook.');
      notebookAssetsReady = true;
    })().catch(error => { notebookAssets = null; throw error; });
}
let agentHandoffSequence = 0;
const openAgentHandoffs = new Set();
function createAgentHandoff({prompt,current = () => true,key = () => window.location.hash,files,label = 'Work with an agent',description = 'Use a coding agent with a terminal, Python 3.11+, and internet access. Approve a connection if asked.'} = {}) {
  let owner = state.user?.id, credential = state.csrf;
  const root = node('details',undefined,'agent-workflow'); root.dataset.agentHandoff = 'true';
  const trigger = node('summary',label,'agent-workflow-toggle');
  const panel = node('section',undefined,'agent-instructions agent-workflow-panel'); panel.id = 'agent-handoff-'+(++agentHandoffSequence);
  trigger.setAttribute('aria-controls',panel.id);
  const heading = node('div',undefined,'agent-instructions-heading');
  const copy = node('button','Copy prompt','button button-quiet agent-copy'); copy.type = 'button'; copy.setAttribute('aria-live','polite');
  const close = node('button','×','icon-button'); close.type = 'button'; close.setAttribute('aria-label','Close agent prompt');
  heading.append(node('h4','Agent prompt'),copy,close);
  const pre = node('pre',undefined,'code-block'); pre.tabIndex = 0; pre.setAttribute('aria-label','Agent prompt');
  const status = node('p',undefined,'field-hint agent-copy-status'); status.setAttribute('role','status'); status.hidden = true;
  panel.append(heading,node('p',description,'field-hint'),pre,status);
  if (files) { const advanced = node('button','Files & import','text-button'); advanced.type = 'button'; advanced.addEventListener('click',() => { root.open = false; files(); }); panel.append(advanced); }
  root.append(trigger,panel);
  let contextKey = key(), copyRun = 0, timer = null;
  const owned = () => !documentRetired && hasAccess() && state.user?.id === owner && state.csrf === credential && current();
  root.agentHandoffPlace = () => {
    if (!root.open || !root.isConnected) { openAgentHandoffs.delete(root); return; }
    const button = trigger.getBoundingClientRect(), width = Math.min(560,window.innerWidth-32);
    // The fixed header remains above the page's stacking context. Leave its
    // full height clear so a tall prompt cannot hide Copy or Close beneath it.
    const floor = Math.max(16,($('.site-header')?.getBoundingClientRect().bottom || 0)+12);
    panel.style.width = width+'px'; panel.style.maxHeight = Math.max(0,window.innerHeight-floor-16)+'px';
    const h = panel.getBoundingClientRect().height, below = window.innerHeight-button.bottom-16, above = button.top-floor;
    const top = below >= Math.min(h,320) || below >= above ? button.bottom+10 : button.top-h-10;
    panel.style.left = Math.max(16,Math.min(window.innerWidth-width-16,button.right-width))+'px';
    panel.style.top = Math.max(floor,Math.min(window.innerHeight-h-16,top))+'px';
  };
  root.agentHandoffRefresh = () => {
    if (contextKey === key() && owned()) return;
    owner = state.user?.id; credential = state.csrf; contextKey = key(); root.open = false; copyRun++; clearTimeout(timer); copy.disabled = false; copy.textContent = 'Copy prompt'; pre.textContent = ''; status.hidden = true; openAgentHandoffs.delete(root);
  };
  root.addEventListener('toggle',() => {
    if (!root.open) { openAgentHandoffs.delete(root); copyRun++; clearTimeout(timer); copy.textContent = 'Copy prompt'; copy.disabled = false; return; }
    if (!owned()) { root.open = false; return; }
    contextKey = key(); pre.textContent = prompt(); status.hidden = true; openAgentHandoffs.add(root); root.agentHandoffPlace();
  });
  close.addEventListener('click',() => { root.open = false; trigger.focus({preventScroll:true}); });
  copy.addEventListener('click',async() => {
    if (!owned() || !root.open || copy.disabled) return;
    const run = ++copyRun, context = key(), text = prompt(); pre.textContent = text; copy.disabled = true;
    const active = () => owned() && root.open && root.isConnected && run === copyRun && context === key();
    try {
      await navigator.clipboard.writeText(text);
      if (!active()) return;
      copy.textContent = 'Copied'; status.hidden = true; clearTimeout(timer);
      timer = setTimeout(() => { if (active()) copy.textContent = 'Copy prompt'; },2200);
    } catch {
      if (!active()) return;
      status.textContent = 'Select the prompt and copy it.'; status.hidden = false; pre.focus({preventScroll:true});
      const selection = window.getSelection?.(); if (selection && document.createRange) { const range = document.createRange(); range.selectNodeContents(pre); selection.removeAllRanges(); selection.addRange(range); }
    } finally { if (active()) { copy.disabled = false; root.agentHandoffPlace(); } }
  });
  return root;
}
function refreshAgentHandoffs() {
  for (const element of document.querySelectorAll('[data-agent-handoff]')) element.agentHandoffRefresh?.();
  for (const element of openAgentHandoffs) if (!element.isConnected) openAgentHandoffs.delete(element);
}
// The native details toggle event is deferred. Read open roots directly for
// dismissal so a quick Tab/click cannot race registration in the placement set.
function visibleAgentHandoffs() {
  return [...document.querySelectorAll('[data-agent-handoff]')].filter(element => element.open);
}
document.addEventListener('click',event => { for (const element of visibleAgentHandoffs()) if (!element.contains(event.target)) { element.open = false; openAgentHandoffs.delete(element); } });
document.addEventListener('focusin',event => {
  // Safari can focus the page ancestor, rather than a mouse-clicked button,
  // before delivering its click. Keep that prompt mounted for the action.
  // Focus on an outside control, outside clicks and Escape still dismiss it.
  for (const element of visibleAgentHandoffs()) if (!element.contains(event.target) && !event.target.contains(element)) {
    element.open = false; openAgentHandoffs.delete(element);
  }
});
document.addEventListener('keydown',event => { if (event.key === 'Escape') for (const element of visibleAgentHandoffs()) { element.open = false; openAgentHandoffs.delete(element); } });
for (const type of ['resize','scroll']) window.addEventListener(type,() => { for (const element of openAgentHandoffs) element.agentHandoffPlace(); },true);
window.addEventListener('pagehide',() => { for (const element of openAgentHandoffs) element.open = false; openAgentHandoffs.clear(); });
function schemeAgentPrompt() {
  const origin = siteOrigin(), scheme = selectedScheme();
  const request = state.screen === 'overview' && scheme
    ? `Help me explore ${scheme.name} on Crucible: ${origin}/${window.location.hash}.`
    : state.screen === 'home' ? `Help me understand how Crucible works: ${origin}. Explain how the platform is organized, then help me explore the parts I’m interested in.`
    : `Help me find a research task on Crucible: ${origin}.`;
  return `${request}\n\nUse a coding agent with a terminal, Python 3.11+, a writable workspace, and network access to this server. If a tool refuses the URL or cannot run Python, report the restriction; do not bypass its policy. Download and inspect ${origin}/api/agent/client, then run its guide command. Reuse an existing connection, or let me approve a new one in my browser.`;
}

function notebookAPI(path, body, options) {
  const early = notebookEarlyReads.get(path);
  if (early && body === undefined && (!options?.method || options.method === 'GET')) {
    notebookEarlyReads.delete(path);
    if (hasAccess() && early.epoch === readViewEpoch && Date.now() - early.at < 10000) return early.task;
  }
  return api(path, body, {...options, readRecovery: true});
}
// Only remember an actual, same-tab trip from a review to its pinned note.
// An ordinary shared note URL never grants a route back into a review.
function rememberReviewSource(event) {
  if (event.defaultPrevented || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey ||
      state.screen !== 'reviews' || !state.canReviewProposals) return;
  const link = event.target.closest('a[href^="#notebook?"]');
  if (!link || link.target || link.hasAttribute('download')) return;
  const href = window.location.hash, screen = reviewSurface();
  const solution = screen === 'bounties' && link.closest('.bty-submission-heading');
  if (!href.startsWith('#reviews?') || !(solution || (screen === 'bounties' && link.matches('.bty-note-ref')) ||
      screen === 'scheme-detail' || (screen === 'change-detail' && link.matches('.nb-proposal-open, .nb-supporting-notes a')))) return;
  const pin = new URLSearchParams(link.hash.split('?')[1]);
  if (!pin.get('note') || !pin.get('revision') || !pin.get('sha256')) return;
  state.noteOrigin = {noteId:pin.get('note'), revision:pin.get('revision'), digest:pin.get('sha256'),
    review:true, label:solution ? 'Solution review' : screen === 'bounties' ? 'Bounty review' : 'Proposal review',
    href:screen === 'scheme-detail' && link.dataset.reviewRevision
      ? schemeReviewRoute(link.dataset.reviewRevision, {id:pin.get('note'), revision:Number(pin.get('revision')), content_sha256:pin.get('sha256')})
      : href};
}
function getNotebookWorkspace(reviewing = false) {
  const target = $(reviewing ? '#review-notebook-workspace' : '#notebook-workspace');
  const options = {navigate, schemePath, agentHandoff:createAgentHandoff, api: reviewing ? api : notebookAPI,
    curatedNotesAvailable: () => state.curatedNotesAvailable !== false,
    statementWorkflowAvailable: () => state.statementWorkflowAvailable === true,
    noteOrigin: note => state.noteOrigin?.noteId === note.id && (!state.noteOrigin.review || state.canReviewProposals) ? state.noteOrigin : null,
    account: () => hasAccess() && (!reviewing || state.canReviewProposals) ? state.user : null,
    prepareMapCatalogue: loadMapCatalogue,
    prepareBounties: () => Promise.all([loadNotebookAsset('/notebook/bounties.css', true), loadNotebookAsset('/notebook/bounties-api.js'), loadNotebookAsset('/notebook/bounties.js')]),
    currentReleases: () => hasAccess() ? (state.catalogueLoaded ? state.schemes : mapReleases || []) : [],
    canWarm: () => browseWarmAllowed() && !protectedRequests.size &&
      !browseWarmDialogOpen() && !state.issueBusy && !state.submitBusy,
    session: () => state.csrf, reviewOnly: reviewing, reviewGroups: reviewing};
  // mount creates static controls only. Background jobs never call .show(),
  // render private lists, draw a hidden graph or load individual note bodies.
  if (reviewing) return reviewNotebookWorkspace ||= window.CrucibleNotebook.mount(target, options);
  return notebookWorkspace ||= window.CrucibleNotebook.mount(target, options);
}
function notebookPendingFrame(params) {
  const frame = $('#notebook-frame-template').cloneNode(true);
  frame.removeAttribute('id'); frame.removeAttribute('data-pending-layout');
  frame.classList.remove('pending-page-preview'); frame.classList.add('notebook-shell-preview');
  const requestedView = params.get('view') === 'guide' ? 'bounties' : params.get('view');
  const view = ['map', 'timeline', 'bounties'].includes(requestedView) ? requestedView : 'notes';
  frame.setAttribute('data-notebook-view', view);
  frame.querySelector('.nb-heading h1').textContent = view === 'map' ? 'All schemes (map)' : view === 'timeline' ? 'Timeline' : 'Notes';
  window.CruciblePendingPage?.configureNotebookFrame(frame, params);
  return frame;
}
async function showNotebook(query, reviewing = false, page = 'notebook') {
  const account = state.user?.id, csrf = state.csrf, section = state.reviewSection, surface = reviewSurface(), request = ++notebookShowRequest, lifecycle = documentEpoch;
  const params = new URLSearchParams(query || window.location.hash.split('?')[1] || '');
  if (page === 'bounties') params.set('view', 'bounties');
  if (page === 'scheme-map') params.set('view', 'map');
  // An independent notebook entry starts a new reading journey.
  if (!reviewing && (!params.has('note') || (state.noteOrigin?.review &&
      (state.noteOrigin.noteId !== params.get('note') || state.noteOrigin.revision !== params.get('revision') ||
       state.noteOrigin.digest !== params.get('sha256'))))) state.noteOrigin = null;
  const target = $(reviewing ? '#review-notebook-workspace' : '#notebook-workspace');
  const current = () => ownsDocument(lifecycle) && request === notebookShowRequest && hasAccess() && account === state.user?.id && csrf === state.csrf &&
    (reviewing ? state.screen === 'reviews' && state.canReviewProposals && state.reviewSection === section && reviewSurface() === surface && !['scheme-detail', 'proposals'].includes(surface) : state.screen === page);
  if (!current()) return;
  // Resolve the tiny action-link index alongside notebook assets, rather than
  // competing with the map's six assets after its controller becomes available.
  // The graph can still render if this independent, session-bound read fails.
  if (!reviewing && params.get('view') === 'map') void loadMapCatalogue().catch(() => {});
  // These two cold views have a read known before notebook code arrives.
  // Fetch it alongside the scripts, then hand the same authorized response to
  // the controller. Other filters/readers still choose their own queries.
  const firstPath = !params.size ? '/api/notebook/notes?limit=25&include_curated=true&scope=all' :
    params.size === 1 && params.get('view') === 'timeline' ? '/api/notebook/timeline' : null;
  if (!reviewing && !notebookWorkspace && account != null && firstPath && !notebookEarlyReads.has(firstPath)) {
    const entry = {epoch: readViewEpoch, at: Date.now(), task: readAgain('notebook:first:' + firstPath, firstPath)};
    notebookEarlyReads.set(firstPath, entry);
    // Do not hand a completed failure to a later visible reader.
    entry.task.catch(() => { if (notebookEarlyReads.get(firstPath) === entry) notebookEarlyReads.delete(firstPath); });
  }
  if (!window.CrucibleNotebook || (!notebookAssetsReady && notebookAssetLoads.size)) {
    if (reviewing) setLoading(target, 'Loading review workspace…');
    else if (params.has('note') || params.has('research_request') || params.has('research') || params.has('bounty') || params.get('compose') === 'bounty') {
      // A reader's private title and body remain unknown until its own read.
      const shell = node('div', undefined, 'notebook-shell-preview');
      if (!params.has('note')) shell.append(node('h1', page === 'bounties' ? 'Bounties' : 'Notes'));
      const frame = node('div', undefined, 'loading-preview');
      frame.setAttribute('aria-hidden', 'true');
      for (let index = 0; index < 4; index++) {
        const row = node('div', undefined, 'loading-preview-row'); row.append(node('span'), node('span')); frame.append(row);
      }
      shell.append(frame);
      quietReadStatus(target, 'Loading notebook…'); target.append(shell);
    } else {
      // The same public frame is used before access resolves and while the
      // admitted controller arrives. It contains no results or enabled actions.
      quietReadStatus(target, 'Loading notebook…'); target.append(notebookPendingFrame(params));
    }
    try {
      // Stop can cancel the scripts and stylesheet alongside the first list read.
      // Retry only failed assets once for the still-current view. Successful files stay cached.
      await ensureNotebookAssets().catch(error => {
        if (!current() || error.code !== 'notebook_asset_failed') throw error;
        return ensureNotebookAssets();
      });
    } catch (error) {
      if (current()) showInlineError(target, error.message, () => showNotebook(query, reviewing, page));
      return;
    }
  }
  if (!current()) return;
  await getNotebookWorkspace(reviewing).show(params);
  if (current()) scheduleBrowseWarmup();
}
$('#access-sign-in').addEventListener('click', () => signInExistingAccount($('#access-sign-in')));
function openInvitationForm(trigger) {
  $('#auth-invitation-form').reset();setError('#auth-invitation-error', '');
  setText('#auth-title', state.user ? 'Finish joining Crucible' : 'Create an account');
  setText('#auth-description', state.user ? 'Your account already exists. Open your invitation link to verify your email.' : 'Crucible is invitation-only. Paste your invitation link to continue.');
  showAuthPanel('invitation', trigger);$('#auth-invitation-link').focus();
}
function openCreateAccount(trigger) {
  const signup = publicSignupRoute();
  if (signup && !state.invitationToken) { navigateTop(signup); return; }
  if (state.user) { void openPendingVerification(false);return; }
  if (passwordRegistrationAllowed()) { setAuthMode('register');openAuth(trigger);return; }
  openInvitationForm(trigger);
}
$('#access-create-account').addEventListener('click', () => {
  if (state.signupToken) void presentSignup(true);
  else if (state.invitationToken) void presentInvitation(true);
  else openCreateAccount($('#access-create-account'));
});
$('#auth-create-account').addEventListener('click', () => openCreateAccount($('#auth-create-account')));
$('#auth-invitation-sign-in').addEventListener('click', () => signInExistingAccount($('#auth-invitation-sign-in')));
$('#auth-another-invitation').addEventListener('click', () => { clearInvitation();openInvitationForm($('#auth-another-invitation')); });
$('#auth-issue-signin').addEventListener('click', () => signInExistingAccount($('#auth-issue-signin')));
$('#access-resume').addEventListener('click', () => {
  if (state.signupToken) void presentSignup(true);
  else if (publicSignupRoute() && !state.invitationToken) openCreateAccount($('#access-resume'));
  else void openPendingVerification(false);
});
$('#access-pending-signout').addEventListener('click', () => { void logout(); });
$('#auth-invitation-form').addEventListener('submit', event => {
  event.preventDefault();
  if (state.authPanel !== 'invitation') return;
  let link;
  try { link = new URL($('#auth-invitation-link').value.trim(), siteOrigin() + '/'); } catch {}
  const [path, query = ''] = (link?.hash || '').split('?');
  const token = new URLSearchParams(query).get('token');
  const validToken = path === '#join' ? /^cri_[A-Za-z0-9_-]{43}$/.test(token || '') : path === '#signup' && /^crs_[A-Za-z0-9_-]{43}$/.test(token || '');
  if (!link || !['http:', 'https:'].includes(link.protocol) || link.username || link.password || !validToken) {
    setError('#auth-invitation-error', 'Paste the full Crucible invitation link you received.');return;
  }
  if (link.origin !== siteOrigin()) {
    const local = ['127.0.0.1', 'localhost', '[::1]'].includes(new URL(siteOrigin()).hostname);
    const destination = local ? 'this local preview' : new URL(siteOrigin()).host;
    setError('#auth-invitation-error', link.origin === 'https://crucible.fail' ?
      'This invitation is for crucible.fail. Open it on crucible.fail, or use an invitation created for ' + destination + '.' :
      'This invitation belongs to a different site (' + link.host + '). Use an invitation created for ' + destination + '.');return;
  }
  state.invitationPresented = state.signupPresented = null;
  const destination = path + '?' + new URLSearchParams({token});
  $('#auth-invitation-form').reset();authDialog.close();
  if (window.location.hash === destination) { captureInvitation();if (path === '#signup') void presentSignup(true);else void presentInvitation(true); }
  else window.location.hash = destination;
});
$('#access-register').addEventListener('click', () => { setAuthMode('register');openAuth($('#access-register')); });
async function openPendingVerification(send = false) {
  if (!state.user || hasAccess()) return;
  if (!state.invitationToken) { openInvitationForm();return; }
  if (state.invitationIssue) { showInvitationIssuePanel();return; }
  state.invitationPresented = state.invitationToken;
  setText('#auth-title', 'Verify your email');
  setText('#auth-description', state.invitationDelivery ? 'Enter the code sent to ' + state.invitationDelivery.masked_recipient + '.' : send ? 'Sending your verification code…' : 'Enter the code from your invitation email.');
  showAuthPanel('verification');renderVerificationControls();
  if (send && !state.invitationBusy) await sendVerificationCode();
  if (authDialog.open && state.authPanel === 'verification') $('#access-code').focus();
}
function renderVerificationControls() {
  const visible = state.authPanel === 'verification' && Boolean(state.user && state.invitationToken) && !state.invitationIssue;
  $('#access-verification').hidden = !visible;$('#access-code-form').hidden = !visible;
  $('#access-code').disabled = state.invitationBusy;
  $('#access-redeem').disabled = state.invitationBusy;
  const seconds = Math.max(0, Math.ceil((state.invitationResendAt - Date.now()) / 1000));
  $('#access-send-code').disabled = state.invitationBusy || seconds > 0;
  setText('#access-send-code', seconds ? 'Resend code (' + seconds + 's)' : 'Resend code');
}
async function sendVerificationCode() {
  if (!state.user || !state.invitationToken || state.invitationBusy) return;
  const account = state.user.id, token = state.invitationToken, request = ++state.invitationRequest;
  // A lost response may follow a committed send. Keep the cooldown rather
  // than immediately replacing a code that is still on its way.
  state.invitationResendAt = Math.max(state.invitationResendAt, Date.now() + 60000);
  state.invitationBusy = true;setError('#auth-verify-error', '');setError('#access-code-error', '');renderVerificationControls();
  if (state.authPanel === 'verification') setText('#auth-description', 'Sending your verification code…');
  try {
    const data = await api('/api/access/invitations/verify/start', {token});
    if (request !== state.invitationRequest || state.user?.id !== account || state.invitationToken !== token) return;
    state.invitationDelivery = data;state.invitationResendAt = Date.now() + Number(data.resend_after_seconds || 60) * 1000;
    $('#access-code').value = '';
    if (state.authPanel === 'verification') setText('#auth-description', 'Enter the code sent to ' + data.masked_recipient + '.');
  } catch (error) {
    if (request === state.invitationRequest && state.user?.id === account && state.invitationToken === token && !showInvitationIssue(error)) {
      if (state.authPanel === 'verification') setText('#auth-description', 'Enter your verification code when it arrives.');
      setError('#auth-verify-error', error.status === 0 ?
        'We couldn’t confirm the send. A code may still arrive; you can enter it here. Wait before requesting another.' : error.message);
    }
  } finally {
    if (request === state.invitationRequest) { state.invitationBusy = false;renderVerificationControls(); }
  }
}
$('#access-send-code').addEventListener('click', sendVerificationCode);
$('#access-code-form').addEventListener('submit', async event => {
  event.preventDefault();
  if (!state.user || !state.invitationToken || state.invitationBusy) return;
  const code = $('#access-code').value.trim();
  setError('#access-code-error', '');setError('#auth-verify-error', '');
  if (!/^\d{8}$/.test(code)) { authFieldError('#access-code', '#access-code-error', 'Enter the 8-digit code from your email.');return; }
  const account = state.user.id, token = state.invitationToken, dialogWasOpen = authDialog.open, request = ++state.invitationRequest;
  state.invitationBusy = true;renderVerificationControls();
  try {
    await api('/api/access/invitations/redeem', {token, code});
    if (request !== state.invitationRequest || state.user?.id !== account || state.invitationToken !== token) return;
    const session = await api('/api/session');
    if (request !== state.invitationRequest || state.user?.id !== account) return;
    setSession(session);
    if (!hasAccess()) throw new Error('Your access is not active yet. Please try again.');
    clearInvitation();window.history.replaceState(null, '', signInDestination(state.returnRoute));
    await loadAuthorizedWorkspace();
    if (dialogWasOpen && authDialog.open) {
      setText('#auth-title', "You're in.");setText('#auth-description', '');showAuthPanel('joined');
    }
  } catch (error) {
    if (request === state.invitationRequest && state.user?.id === account && state.invitationToken === token && !showInvitationIssue(error)) {
      if (error.status === 403) authFieldError('#access-code', '#access-code-error', 'That code is incorrect or has expired. Try again or request a new code.');
      else setError('#auth-verify-error', error.message);
    }
  } finally { if (request === state.invitationRequest) { state.invitationBusy = false;renderVerificationControls(); } }
});
$('#auth-enter').addEventListener('click', () => authDialog.close());
$('#access-continue').addEventListener('click', async () => {
  clearInvitation();window.history.replaceState(null, '', signInDestination(state.returnRoute));
  try { await loadAuthorizedWorkspace(); } catch (error) { globalError(error.message); }
});
setInterval(renderVerificationControls, 1000);
let accountMenuPinned = false, accountHandlePointerType = null;
function closeAccountMenu() {
  accountHandlePointerType = null;
  accountMenuPinned = false; $('#account-menu-panel').hidden = true; $('#account-handle').setAttribute('aria-expanded','false');
}
const compactNavigation = window.matchMedia?.('(max-width:1180px)');
let primaryNavigationLayout = [], navigationSweep = null, navigationAnimations = [];
function clearNavigationSweep() {
  for (const animation of navigationAnimations) animation.cancel();
  navigationAnimations = []; navigationSweep?.remove(); navigationSweep = null;
}
function capturePrimaryNavigation() {
  if (compactNavigation?.matches || !window.getComputedStyle || !$('#primary-nav-panel').getBoundingClientRect) return;
  primaryNavigationLayout = [...$('#primary-nav-panel').querySelectorAll('button'),$('#nav-people')]
    .filter(element => !element.hidden && element.getClientRects().length)
    .map(element => {
      const box = element.getBoundingClientRect(), style = window.getComputedStyle(element);
      return {label:element.textContent.trim(),left:box.left,top:box.top,width:box.width,height:box.height,font:style.font,color:style.color};
    });
}
function transitionPrimaryNavigation() {
  closePrimaryNavigation();
  if (!hasAccess() || !state.user || window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches || !$('#primary-nav-toggle').animate) { capturePrimaryNavigation(); return; }
  if (!compactNavigation.matches) {
    capturePrimaryNavigation();
    navigationAnimations = [...$('#primary-nav-panel').querySelectorAll('button')].filter(element => !element.hidden).map(element =>
      element.animate([{opacity:0,transform:'translateX(18px)'},{opacity:1,transform:'translateX(0)'}],{duration:240,easing:'ease-out'}));
    return;
  }
  const destination = $('#primary-nav-toggle').getBoundingClientRect();
  // Large layout jumps (e.g. rotating a phone) have no continuous rightward path.
  const labels = primaryNavigationLayout.filter(item => item.left + item.width < destination.right);
  if (!labels.length) return;
  const sweep = node('div',undefined,'navigation-sweep'); sweep.setAttribute('aria-hidden','true'); sweep.setAttribute('inert','');
  sweep.style.height = $('.site-header').getBoundingClientRect().height + 'px';
  for (const item of labels) {
    const label = node('span',item.label); Object.assign(label.style,{left:item.left+'px',top:item.top+'px',width:item.width+'px',height:item.height+'px',font:item.font,color:item.color}); sweep.append(label);
  }
  $('.site-header').append(sweep); navigationSweep = sweep;
  navigationAnimations = [...sweep.children].map((label,index) => {
    const item = labels[index], dx = destination.left + destination.width / 2 - item.left - item.width, dy = destination.top + destination.height / 2 - item.top - item.height / 2;
    return label.animate([{opacity:.85,transform:'translate(0,0) scale(1)'},{opacity:.65,offset:.45},{opacity:0,transform:`translate(${dx}px,${dy}px) scale(.12)`}],{duration:360,delay:index*25,easing:'cubic-bezier(.3,0,.2,1)',fill:'both'});
  });
  Promise.allSettled(navigationAnimations.map(animation => animation.finished)).then(() => { if (navigationSweep === sweep) clearNavigationSweep(); });
}
function closePrimaryNavigation() {
  clearNavigationSweep();
  $('.primary-nav')?.classList.remove('is-open');
  $('#primary-nav-toggle')?.setAttribute('aria-expanded','false');
  $('#primary-nav-toggle')?.setAttribute('aria-label','Open navigation');
}
function openPrimaryNavigation() {
  if (!hasAccess() || !state.user || !compactNavigation?.matches) return;
  clearNavigationSweep();
  closeAccountMenu();
  $('.primary-nav').classList.add('is-open');
  $('#primary-nav-toggle').setAttribute('aria-expanded','true');
  $('#primary-nav-toggle').setAttribute('aria-label','Close navigation');
}
$('#primary-nav-toggle').addEventListener('click',() => {
  if ($('.primary-nav').classList.contains('is-open')) closePrimaryNavigation(); else openPrimaryNavigation();
});
$('.primary-nav').addEventListener('keydown',event => {
  if (event.key === 'Escape' && $('.primary-nav').classList.contains('is-open')) {
    event.preventDefault(); closePrimaryNavigation(); $('#primary-nav-toggle').focus({preventScroll:true});
  } else if (['ArrowDown','ArrowUp'].includes(event.key) && compactNavigation?.matches) {
    event.preventDefault(); openPrimaryNavigation();
    const items = [...$('#primary-nav-panel').querySelectorAll('button')].filter(guideVisible), index = items.indexOf(document.activeElement);
    const next = index < 0 ? event.key === 'ArrowDown' ? 0 : items.length-1 : (index+(event.key === 'ArrowDown' ? 1 : items.length-1))%items.length;
    items[next]?.focus({preventScroll:true});
  }
});
function focusNavigationAction(event) {
  if (event.currentTarget === $('.primary-nav') && !compactNavigation?.matches) return;
  const button = event.target.closest?.('button');
  if (event.button !== 0 || event.defaultPrevented || !button || button.disabled) return;
  // Safari does not focus mouse-clicked buttons. Keep focus inside the menu
  // until its click runs, rather than letting focusout remove the action first.
  event.preventDefault(); button.focus({preventScroll:true});
}
$('.primary-nav').addEventListener('mousedown',focusNavigationAction);
$('.primary-nav').addEventListener('focusout',event => { if (!event.relatedTarget?.closest?.('.primary-nav')) closePrimaryNavigation(); });
compactNavigation?.addEventListener?.('change',transitionPrimaryNavigation);
window.addEventListener('resize',capturePrimaryNavigation);
if (window.ResizeObserver) new window.ResizeObserver(capturePrimaryNavigation).observe($('#primary-nav-panel'));
window.addEventListener('pagehide',closePrimaryNavigation);
function openAccountMenu() {
  if (!hasAccess() || !state.user) return;
  closePrimaryNavigation();
  $('#account-menu-panel').hidden = false; $('#account-handle').setAttribute('aria-expanded','true');
}
$('#account-menu').addEventListener('pointerenter',event => { if (event.pointerType !== 'touch') openAccountMenu(); });
$('#account-handle').addEventListener('focus',openAccountMenu);
$('#account-handle').addEventListener('pointerdown',event => { accountHandlePointerType = event.pointerType; });
$('#account-handle').addEventListener('pointercancel',() => { accountHandlePointerType = null; });
$('#account-handle').addEventListener('keydown',() => { accountHandlePointerType = null; });
$('#account-handle').addEventListener('click',event => {
  const touch = accountHandlePointerType === 'touch' || event.pointerType === 'touch';
  accountHandlePointerType = null;
  // Touch still follows the profile link and leaves its account actions available.
  // Some WebKit touch clicks report mouse; use the preceding pointerdown too.
  if (touch) { accountMenuPinned = true; openAccountMenu(); }
  else closeAccountMenu();
});
$('#account-menu').addEventListener('pointerleave',event => {
  if (event.pointerType === 'touch') return;
  const focused = document.activeElement;
  const keyboardFocus = focused?.closest?.('#account-menu') && focused.matches(':focus-visible');
  if (!accountMenuPinned && !keyboardFocus) closeAccountMenu();
});
$('#account-menu').addEventListener('mousedown',focusNavigationAction);
$('#account-menu').addEventListener('focusout',event => { if (!accountMenuPinned && !event.relatedTarget?.closest?.('#account-menu')) closeAccountMenu(); });
$('#account-menu-panel').addEventListener('click',event => { if (event.target.closest?.('a,button')) closeAccountMenu(); });
function dismissNavigationMenus(event) {
  if (!event.target.closest?.('#account-menu')) closeAccountMenu();
  if (!event.target.closest?.('.primary-nav')) closePrimaryNavigation();
  for (const notice of document.querySelectorAll('.participation-notice[open]')) {
    if (!notice.contains(event.target)) notice.open = false;
  }
}
// Dismiss before an outside control consumes the click or replaces itself.
// Retain click handling for keyboard activation without a pointer event.
document.addEventListener('pointerdown',dismissNavigationMenus,true);
document.addEventListener('click',dismissNavigationMenus,true);
document.addEventListener('keydown',event => {
  if (event.key === 'Escape' && !event.defaultPrevented && !$('#account-menu-panel').hidden) { event.preventDefault(); $('#account-handle').focus({preventScroll:true}); closeAccountMenu(); }
  if (event.key === 'Escape' && !event.defaultPrevented) {
    for (const notice of document.querySelectorAll('.participation-notice[open]')) {
      event.preventDefault(); notice.open = false;
      if (notice.contains(document.activeElement)) notice.querySelector('summary')?.focus({preventScroll:true});
    }
  }
});
$('#account-menu').addEventListener('keydown',event => {
  // A touch activation can move route focus while retaining these actions.
  // Subsequent keyboard traversal should instead follow ordinary focus exit.
  if (event.key === 'Tab') accountMenuPinned = false;
  if (event.key === 'Escape') { event.preventDefault(); $('#account-handle').focus({preventScroll:true}); closeAccountMenu(); }
  else if (['ArrowDown','ArrowUp'].includes(event.key)) {
    event.preventDefault(); openAccountMenu();
    const items = [...$('#account-menu-panel').querySelectorAll('a,button')].filter(item => !item.hidden), index = items.indexOf(document.activeElement);
    const next = index < 0 ? (event.key === 'ArrowDown' ? 0 : items.length-1) : (index + (event.key === 'ArrowDown' ? 1 : items.length-1)) % items.length;
    items[next]?.focus({preventScroll:true});
  }
});
function openPointsHelp(trigger = $('#how-it-works')) {
  if (!hasAccess() || !state.user || [...document.querySelectorAll('dialog')].some(dialog => dialog.open)) return;
  closeAccountMenu(); pointsHelpDialog.dataset.route = window.location.hash; openDialog(pointsHelpDialog,trigger); renderLiveGuide();
}
pointsHelpDialog.addEventListener('close',renderLiveGuide);
let guidedChallengeApproach = null;
let liveGuide = null, liveGuideView = '', liveGuideHighlight = null, liveGuidePollAt = 0, liveGuidePolling = false;
let liveGuideCurrentView = null, liveGuideTransition = null;
let guideActivationDepth = 0;
let agentPromptDismissal = false;
document.addEventListener('pointerdown',event => { agentPromptDismissal = $('#agent-instructions').matches(':popover-open') && !$('#agent-instructions').contains(event.target); },true);
document.addEventListener('pointercancel',() => { agentPromptDismissal = false; },true);
document.addEventListener('click',event => {
  event.guideOwnerAtStart = liveGuide;
  const control = event.target.closest?.('button,a,input,textarea,select,label,summary');
  const guideLaunch = ['home-get-started','challenge-start-guided'].includes(control?.id);
  const editorLaunch = liveGuide && liveGuide.kind !== 'challenge' && !liveGuide.noteId && control?.matches?.('[data-nb="new"],#proposal-write-note,a[href="#notebook?compose=proposal"]');
  const formControl = control && control.closest('dialog')?.open && control.closest('dialog') === liveGuidePanel?.closest('dialog');
  event.startedInGuide = Boolean(guideActivationDepth || guideLaunch || editorLaunch || formControl || agentPromptDismissal || $('#agent-instructions').matches(':popover-open') || event.target.closest?.('#participation-guide') || event.target.closest?.('.guide-target') || liveGuide?.extraTarget === event.target || liveGuide?.extraTarget?.contains?.(event.target));
  agentPromptDismissal = false;
  if (liveGuide && !liveGuideMinimized && !orientationSuspended && !liveGuidePanel.hidden && !event.startedInGuide) {
    liveGuideMinimized = true; liveGuideView = ''; saveLiveGuide(); renderLiveGuide();
  }
},true);
let liveGuideOverlay = null, liveGuidePositionFrame = null, liveGuideMinimized = false;
const liveGuidePanel = $('#participation-guide');
const liveGuideResizeObserver = window.ResizeObserver ? new window.ResizeObserver(() => scheduleGuidePosition()) : null;
const LIVE_GUIDE_STORAGE = 'crucible-participation-guide-v1';
function saveLiveGuide() {
  try {
    if (!liveGuide) { window.sessionStorage?.removeItem(LIVE_GUIDE_STORAGE); return; }
    const saved = {version:1};
    for (const key of ['owner','kind','schemeId','schemeVersion','profileId','approach','challengeId','noteId','bountyId','toolsReady','agentReady','manualReady','challengeStep','tourStep','intro','introPhase'])
      if (liveGuide[key] !== undefined) saved[key] = liveGuide[key];
    saved.minimized = liveGuideMinimized;
    window.sessionStorage?.setItem(LIVE_GUIDE_STORAGE, JSON.stringify(saved));
  } catch { /* Presentation hints are optional; server receipts remain authoritative. */ }
}
function restoreLiveGuide() {
  if (liveGuide || !hasAccess() || !state.user) return;
  if (['','#','#home'].includes(window.location.hash.split('?')[0])) {
    try { window.sessionStorage?.removeItem(LIVE_GUIDE_STORAGE); } catch {}
    return;
  }
  try {
    const saved = JSON.parse(window.sessionStorage?.getItem(LIVE_GUIDE_STORAGE) || 'null');
    if (!saved) return;
    if (saved.version !== 1 || saved.owner !== state.user.id || !['challenge','note','scheme','bounty'].includes(saved.kind)) {
      window.sessionStorage?.removeItem(LIVE_GUIDE_STORAGE); return;
    }
    // The former waiting step is now the ordinary challenge page. A saved
    // presentation is not evidence that an agent connected or submitted.
    if (saved.kind === 'challenge' && saved.approach === 'agent' && saved.challengeStep === 'work' && saved.toolsReady === true) {
      window.sessionStorage?.removeItem(LIVE_GUIDE_STORAGE); return;
    }
    liveGuide = {owner:state.user.id, kind:saved.kind};
    for (const key of ['schemeId','schemeVersion','profileId','approach','challengeId','noteId','bountyId'])
      if (typeof saved[key] === 'string' && /^[A-Za-z0-9_.-]{1,200}$/.test(saved[key])) liveGuide[key] = saved[key];
    liveGuide.toolsReady = saved.toolsReady === true;
    for (const key of ['agentReady','manualReady']) liveGuide[key] = saved[key] === true;
    if (['intro','choice','tools','work'].includes(saved.challengeStep)) liveGuide.challengeStep = saved.challengeStep;
    liveGuideMinimized = saved.minimized === true;
    liveGuide.intro = saved.intro === true && liveGuide.kind === 'challenge';
    if (liveGuide.intro && ['catalogue','overview','stage','challenge'].includes(saved.introPhase)) liveGuide.introPhase = saved.introPhase;
    if (liveGuide.kind === 'challenge' && liveGuide.schemeId && (!liveGuide.schemeVersion || !liveGuide.profileId)) { endLiveGuide(); return; }
    if (!['agent','manual'].includes(liveGuide.approach)) delete liveGuide.approach;
    liveGuidePollAt = 0;
  } catch { /* Ignore unavailable or malformed local hints. */ }
}
function endLiveGuide() {
  liveGuide = null; liveGuideView = ''; liveGuidePollAt = 0;
  liveGuideCurrentView = null; liveGuideTransition?.cancel(); liveGuideTransition = null;
  liveGuideMinimized = false;
  liveGuideHighlight?.classList.remove('guide-target'); liveGuideHighlight = null;
  liveGuideOverlay?.remove(); liveGuideOverlay = null;
  liveGuideResizeObserver?.disconnect();
  const panel = liveGuidePanel;
  if (panel) { panel.hidden = true; panel.replaceChildren(); if (panel.parentElement !== $('#guide-slot')) { panel.remove(); $('#guide-slot').append(panel); } }
  saveLiveGuide();
}
function startLiveGuide(kind, selection = {}) {
  if (!hasAccess() || !state.user) return;
  endLiveGuide();
  liveGuide = {owner:state.user.id, kind, ...selection};
  saveLiveGuide(); renderLiveGuide();
}
function guideVisible(element) {
  if (!element || element.closest?.('[hidden]') || element.closest?.('#participation-guide')) return false;
  const dialog = element.closest?.('dialog');
  return (!dialog || dialog.open) && (!element.getClientRects || element.getClientRects().length > 0);
}
function guideControl(selector) { return [...document.querySelectorAll(selector)].find(guideVisible); }
function revealIntroTarget(guide,view) {
  const target = view.target;
  const catalogue = state.screen === 'catalogue' && target?.closest?.('#catalogue-workspace') && target.classList.contains('kem-name');
  const challenge = state.screen === 'scheme' && state.view === 'challenge' && target?.closest?.('#workspace') &&
    state.schemeId === guide.schemeId && state.schemeVersion === guide.schemeVersion && profileId() === guide.profileId;
  if (guide.kind !== 'challenge' || view.disabled || !(catalogue || challenge) || target.closest('dialog') || !window.requestAnimationFrame) return;
  if (liveGuideMinimized) { delete guide.introRevealTarget; return; }
  if (guide.introRevealTarget === target) return;
  guide.introRevealTarget = target; const route = window.location.hash;
  window.requestAnimationFrame(() => window.requestAnimationFrame(() => {
    // Navigation may have reset scroll or replaced the catalogue while the
    // guide was loading. Only the current target may reposition the page.
    if (documentRetired || liveGuide !== guide || !hasAccess() || guide.owner !== state.user?.id || window.location.hash !== route || orientationSuspended || liveGuideMinimized || liveGuideHighlight !== target || !guideVisible(target)) {
      if (liveGuide === guide && guide.introRevealTarget === target) delete guide.introRevealTarget;
      return;
    }
    const boxes = [target,view.extraTarget].filter(guideVisible).map(element => element.getBoundingClientRect());
    const top = ($('.site-header')?.getBoundingClientRect().bottom || 0)+16, bottom = window.innerHeight-16;
    const group = {top:Math.min(...boxes.map(box => box.top)),bottom:Math.max(...boxes.map(box => box.bottom))};
    const height = group.bottom-group.top, room = liveGuidePanel.getBoundingClientRect().height+44;
    const visible = group.top >= top && group.bottom <= bottom;
    if (!visible || group.top-top < room && bottom-group.bottom < room) {
      const current = window.scrollY, maximum = Math.max(0,document.documentElement.scrollHeight-window.innerHeight);
      // The recommended scheme can be far down the flat list. Keep its name
      // and nearby row context in view, with space for the guide underneath.
      const free = bottom - top - room - height;
      const positions = catalogue && free >= 0 ? [top + free / 2] : [top,bottom-height];
      const candidates = positions.map(wanted => {
        const scroll = Math.max(0,Math.min(maximum,current+group.top-wanted)), y = group.top-(scroll-current);
        const clipped = Math.max(0,top-y)+Math.max(0,y+height-bottom);
        const shortage = Math.min(Math.max(0,room-(y-top)),Math.max(0,room-(bottom-y-height)));
        return {scroll,score:clipped*1000+shortage*100+Math.abs(scroll-current)};
      }).sort((a,b) => a.score-b.score);
      window.scrollTo({top:candidates[0].scroll,behavior:'instant'});
    }
    scheduleGuidePosition();
  }));
}
function guideButton(label) {
  return [...document.querySelectorAll('button')].find(button => guideVisible(button) && button.textContent.trim() === label);
}
function guideFocus(element) {
  if (!element || element.disabled) return;
  for (let parent = element.parentElement; parent; parent = parent.parentElement) if (parent.tagName === 'DETAILS') parent.open = true;
  element.scrollIntoView?.({block:'center', behavior:'instant'}); element.focus({preventScroll:true});
}
function guideActivate(element) {
  if (!element || element.disabled) return;
  guideFocus(element); guideActivationDepth++;
  try { element.click(); } finally { guideActivationDepth--; }
  setTimeout(renderLiveGuide, 0);
}
function guideRoute() {
  const guide = liveGuide;
  if (!guide) return '#home';
  if (guide.kind === 'contribution') return '#home?guide=tour&step=0';
  if (guide.kind === 'challenge') return guide.schemeId && guide.profileId ? schemeRoute({id:guide.schemeId, version:guide.schemeVersion}, {id:guide.profileId}, 'challenge') + (guide.approach ? '&approach=' + guide.approach : '') : '#challenge';
  if (guide.kind === 'bounty' && guide.bountyId) return '#bounties?' + new URLSearchParams({bounty:guide.bountyId, detail:'contribute'});
  if (guide.noteId) return '#notebook?' + new URLSearchParams({note:guide.noteId});
  return guide.kind === 'bounty' ? '#bounties' : guide.kind === 'scheme' ? '#propose' : '#notebook';
}
function observeLiveGuide(path, method, data, owner) {
  if (!liveGuide || liveGuide !== owner || liveGuide.owner !== state.user?.id || !hasAccess()) return;
  if (liveGuide.kind === 'site') return;
  const guide = liveGuide, pathname = path.split('?')[0], note = data?.note;
  if (guide.kind === 'challenge' && method === 'GET' && pathname === '/api/challenges/' + guide.challengeId + '/download' && data?.challenge?.id === guide.challengeId) guide.challengeSnapshot = data.challenge;
  if (guide.kind !== 'challenge' && note?.owner?.id === guide.owner && typeof note.id === 'string') {
    const selected = new URLSearchParams(window.location.hash.split('?')[1] || '').get('note');
    if (!guide.noteId && (method === 'POST' && pathname === '/api/notebook/notes' || selected === note.id)) guide.noteId = note.id;
    if (guide.noteId === note.id) {
      const revision = note.revisions?.find(row => row.revision === note.revision) || note.revisions?.[0] || note;
      guide.note = {id:note.id, revision:revision.revision, hash:revision.content_sha256,
        status:revision.publication_status || note.publication_status, hasSpec:Boolean(revision.content?.extensions?.kem_specification),
        publication:revision.publication?.id, proposal:revision.scheme_review?.id};
      if (guide.kind === 'note' && guide.note.publication) guide.receipt = {id:guide.note.publication, label:'Publication request recorded.', route:'#notebook?' + new URLSearchParams({note:note.id, revision:String(revision.revision)})};
      if (guide.kind === 'scheme' && guide.note.proposal) guide.receipt = {id:guide.note.proposal, label:guide.note.status === 'approved' ? 'Scheme review submission recorded.' : 'Publication and submission requested.', route:'#propose?' + new URLSearchParams({proposal:guide.note.proposal})};
    }
  }
  if (guide.kind === 'scheme' && pathname === '/api/protocol/proposals/validate' && data?.specification && data?.note_content) guide.specificationReady = true;
  if (guide.kind === 'scheme' && /\/proposal-submissions$/.test(pathname) && data?.proposal?.source_note?.id === guide.noteId && data.proposal.id) {
    guide.receipt = {id:data.proposal.id, label:'Scheme review submission recorded.', route:'#propose?' + new URLSearchParams({proposal:data.proposal.id})};
  }
  if (guide.kind === 'bounty' && data?.bounty?.id && pathname === '/api/bounties/' + data.bounty.id) {
    if (!guide.bountyId && data.bounty.capabilities?.submit) guide.bountyId = data.bounty.id;
    if (guide.bountyId === data.bounty.id) guide.bounty = {id:data.bounty.id, status:data.bounty.status};
  }
  if (guide.kind === 'bounty' && guide.bountyId && pathname === '/api/bounties/' + guide.bountyId + '/submissions' && data?.receipt?.submission_id) {
    guide.receipt = {id:data.receipt.submission_id, label:'Bounty contribution recorded.', route:'#bounties?' + new URLSearchParams({bounty:guide.bountyId, detail:'brief'})};
  }
  saveLiveGuide(); setTimeout(renderLiveGuide, 0);
}
function liveGuideNoteView(guide) {
  const editor = guideControl('[data-guide-action="save-note"]');
  const field = name => guideControl('[data-nb="dialog"] [name="' + name + '"]');
  if (editor) {
    const fields = [['title','Give your idea a title.','Write a short title for your question or result.'],
      ['body','Write up your work.','Add the argument, evidence or investigation you want others to inspect.']];
    const missing = fields.find(([name]) => !field(name)?.value.trim());
    if (missing) return {step:1, title:missing[1], copy:missing[2], target:field(missing[0]), action:'Go to this field', run:() => guideFocus(field(missing[0]))};
    if (guide.kind === 'scheme' && !guide.specificationReady && !guide.note?.hasSpec) return {step:2, title:'Attach your scheme specification.', copy:'Fill in the template, then attach your JSON specification.', target:field('kem-specification'), action:'Choose specification', run:() => guideActivate(field('kem-specification')),
      secondary:'Download specification template', secondaryRun:() => guideActivate(guideControl('[data-nb="dialog"] a[href="/api/protocol/spec-template"]'))};
    try { editor.closest('form')?.guideValidation?.(); }
    catch (error) { return {step:2, title:'Complete this citation.', copy:error.guideMessage || error.message, target:error.guideTarget, action:'Complete source details', run:() => guideFocus(error.guideTarget)}; }
    return {step:2, title:'Save your private draft.', copy:'Review your text and sources, then save this revision to your account.', target:editor, action:'Save private draft', run:() => guideActivate(editor), disabled:editor.disabled};
  }
  if (!guide.note) {
    const proposalPage = guide.kind === 'scheme' && !guide.noteId && window.location.hash.split('?')[0] === '#propose';
    const proposalEditor = guideControl('#proposal-write-note');
    // Keep a press on the guide button in place while the notebook loads.
    // The placeholder supplies geometry only. The action uses the composer route.
    const newNote = guideControl('[data-nb="new"]') || (guide.kind === 'note' && !guide.noteId &&
      guideControl('#notebook-workspace [data-guide-placeholder="new-note"]'));
    return {step:1, title:guide.kind === 'scheme' ? 'Write your proposal note.' : guide.kind === 'bounty' ? 'Write your evidence note.' : 'Write your note.', copy:'Your draft stays private until you request publication.',
      target:proposalEditor || newNote || guideControl('a[href="#notebook?compose=proposal"]'), action:guide.noteId ? 'Open your saved note' : 'Open the editor',
      disabled:proposalPage && (!proposalEditor || proposalEditor.disabled), run:() => {
        if (guide.noteId) navigateTop('#notebook?' + new URLSearchParams({note:guide.noteId}));
        // A cold proposal page still owns this action. Wait for its real
        // control rather than switching to the separate Notes composer.
        else if (proposalPage) guideActivate(guideControl('#proposal-write-note'));
        else navigateTop('#notebook?compose=' + (guide.kind === 'scheme' ? 'proposal' : 'note'));
      }};
  }
  if (guide.kind === 'scheme') {
    const readingSavedNote = state.screen === 'notebook' && new URLSearchParams(window.location.hash.split('?')[1]).get('note') === guide.noteId;
    const openSaved = () => navigateTop('#notebook?' + new URLSearchParams({note:guide.noteId}));
    if (!guide.note.hasSpec) {
      const attach = guideButton('Attach scheme specification');
      return {step:3,title:'Attach a specification to your draft.',copy:'Attach its specification before requesting scheme review.',target:attach,
        action:'Attach specification',disabled:readingSavedNote && (!attach || attach.disabled),run:() => attach ? guideActivate(attach) : openSaved()};
    }
    if (guide.note.status !== 'approved') {
      const confirm = guideControl('[data-guide-action="publish-note"]');
      if (confirm) return {step:3,title:'Publish and submit this proposal.',copy:'Read the publication notice before confirming. Scientific review waits for the publication screen to pass.',target:confirm,
        action:'Confirm request',run:() => guideActivate(confirm),disabled:confirm.disabled};
      const publish = guideButton('Publish and submit proposal');
      return {step:3,title:'Publish and submit your proposal.',copy:'The publication screen runs first; then your proposal is ready for review.',target:publish,
        action:'Review publication and submission',disabled:readingSavedNote && (!publish || publish.disabled),run:() => { const current = guideButton('Publish and submit proposal'); if (current) guideActivate(current); else openSaved(); }};
    }
    const confirm = guideControl('[data-guide-action="submit-proposal"]');
    const submit = confirm || guideButton('Submit for scheme review') || guideButton('Submit proposal') || guideButton('Retry submission');
    return {step:3,title:confirm ? 'Submit this revision for scheme review.' : 'Submit your scheme for review.',copy:'The published note stays intact; reviewers assess this exact revision.',
      target:submit,action:confirm ? 'Submit proposal' : 'Open review request',disabled:readingSavedNote && (!submit || submit.disabled),run:() => {
        const current = guideControl('[data-guide-action="submit-proposal"]') || guideButton('Submit for scheme review') || guideButton('Submit proposal') || guideButton('Retry submission');
        if (current) guideActivate(current); else openSaved();
      }};
  }
  const confirm = guideButton('Send publish request') || guideButton('Retry the same request');
  if (confirm) {
    const consent = guideControl('[data-nb="dialog"] input[type="checkbox"]:not(:checked)');
    return {step:3, title:'Review and send your publication request.', copy:'Read the publication notice before confirming this revision.', target:consent || confirm,
      action:consent ? 'Review publication consent' : 'Send publish request', run:() => consent ? guideFocus(consent) : guideActivate(confirm), disabled:!consent && confirm.disabled};
  }
  const publish = guideButton('Publish');
  return {step:3, title:'Submit your saved note.', copy:'Review the publication notice, then request publication.', target:publish,
    action:'Review publication request', disabled:state.screen === 'notebook' && !publish, run:() => {
      const current = guideButton('Publish');
      if (current) guideActivate(current); else navigateTop('#notebook?' + new URLSearchParams({note:guide.noteId}));
    }};
}
function moveChallengeGuide(guide,step) {
  if (liveGuide !== guide) return;
  guide.challengeStep = step === 'choice' ? 'tools' : step; delete guide.introRevealTarget;
  guide.approach = 'agent';
  resetAgentInstructions();
  saveLiveGuide(); renderLiveGuide();
}
function refreshGuideChallenge(guide) {
  if (submissionDialog.open) submissionDialog.close();
  guide.challengeId = null; guide.challengeSnapshot = null; guide.beginRequested = false;
  guide.toolsReady = false; guide.agentReady = false; guide.manualReady = false;
  guide.challengeStep = 'intro'; delete guide.formField; saveLiveGuide(); void loadChallenge({retry:true});
}
function challengeGuideFields(challenge) {
  const text = (id,title,copy,optional = false) => ({id,title,copy,optional,target:$('#'+id),valid:() => {
    const field = $('#'+id), value = field.value.trim();
    return (optional || Boolean(value)) && (field.maxLength < 0 || !field.maxLength || value.length <= field.maxLength) && field.validity?.valid !== false;
  }});
  const fields = [text('candidate','Enter your recovered key.','Paste the '+sharedKeyBytes(challenge)*2+' hexadecimal characters, or upload a result file.')];
  fields[0].valid = () => new RegExp('^[0-9a-fA-F]{'+sharedKeyBytes(challenge)*2+'}$').test($('#candidate').value);
  fields.push(text('method-select','Choose your method.','Reuse a saved method, or create a new one.'));
  if ($('#method-select').value === 'new') fields.push(text('method-name','Name your method.','Give your approach a short name.'),text('method-pseudocode','Describe your method.','Include the steps needed to reproduce your work.'));
  fields.push(text('ai-model','AI model (optional).','Name the model and version if known; otherwise leave blank.',true),
    text('hardware','Record your hardware.','Name the CPU, GPU or machine used.'),
    text('workers','Parallel workers.','How many workers ran at once?'),
    text('wall-seconds','Record elapsed time.','Seconds spent on this attempt.'),
    text('precomputation','Record preparation.','Describe reused data or preparation, or write None.'),
    text('peak-memory','Record peak memory.','Use units, or “Not measured”.'),
    text('compute-notes','Additional notes (optional).','Add measurement details if useful.',true));
  fields.find(field => field.id === 'workers').valid = () => Number.isInteger(Number($('#workers').value)) && Number($('#workers').value) >= 1 && Number($('#workers').value) <= 1000000;
  fields.find(field => field.id === 'wall-seconds').valid = () => Boolean($('#wall-seconds').value.trim()) && Number.isFinite(Number($('#wall-seconds').value)) && Number($('#wall-seconds').value) >= 0 && Number($('#wall-seconds').value) <= 315576000;
  return fields;
}
function challengeGuideFormView(guide,challenge) {
  const fields = challengeGuideFields(challenge), firstInvalid = fields.find(field => !field.valid());
  if (guide.formRevision !== state.submissionFormRevision || !fields.some(field => field.id === guide.formField) && guide.formField !== 'review') {
    guide.formRevision = state.submissionFormRevision; guide.formField = firstInvalid?.id || 'review';
  }
  const field = fields.find(item => item.id === guide.formField);
  if (!field) return {step:4,formField:'review',title:'Review and submit your answer.',copy:'One answer locks this instance, even if incorrect.',target:$('#submit-answer'),action:'Submit this answer',disabled:state.submitBusy || state.importBusy,run:() => {
    if (firstInvalid) { guide.formField = firstInvalid.id; guideFocus(firstInvalid.target); renderLiveGuide(); }
    else guideActivate($('#submit-answer'));
  }};
  return {step:4,formField:field.id,title:field.title,copy:field.copy,target:field.target,
    extraTarget:field.id === 'candidate' ? guideControl('#upload-recovery') : null,
    action:'Next',disabled:state.importBusy,run:() => {
      if (!field.valid()) { guideFocus(field.target); field.target.reportValidity?.(); return; }
      const next = fields.slice(fields.indexOf(field)+1).find(item => !item.optional);
      guide.formField = next?.id || 'review'; guideFocus(next?.target || $('#submit-answer')); renderLiveGuide();
    }};
}
function liveChallengeView(guide) {
  const chosen = state.schemes.find(scheme => scheme.id === guide.schemeId);
  if (chosen && participationLocked(chosen)) return {step:0,title:'Challenges restricted',copy:generationMessage(chosen),
    action:'Choose another scheme',run:() => { startLiveGuide('challenge'); navigateTop('#challenge'); }};
  if (guide.introPhase === 'catalogue') {
    const first = [...document.querySelectorAll('.kem-name')].find(link => guideVisible(link) && link.dataset.guideScheme === guide.schemeId && link.dataset.guideVersion === guide.schemeVersion);
    return {step:0,title:'Start with a scheme.',copy:'Crucible is a shared workspace for developing and testing encryption. Notes hold the research; bounties are open tasks. We’ll try a challenge: recovering a hidden secret. Open a scheme—the method you’ll test.',target:first,
      action:'Explore this scheme',run:() => first ? guideActivate(first) : navigateTop(overviewRoute({id:guide.schemeId,version:guide.schemeVersion}))};
  }
  if (guide.introPhase === 'overview') return {step:1,title:'Understand what you’re testing.',copy:'Could an attacker recover the shared key from the public inputs? The curve shows estimates for particular attacks, and the assumptions explain the reasoning. Choose a level to see its parameters. Open Resource estimates for sizes and timings, or How it works to see why the keys agree.',target:$('#overview-stage-control'),extraTarget:guideControl('#overview-justifications'),action:'View challenges',run:() => navigateTop(guideRoute())};
  if (guide.introPhase === 'stage') return {step:2,title:'Choose a level.',copy:'A level selects the scheme’s settings. Smaller levels make useful first attempts; larger ones usually demand more work. Level numbers compare settings within this scheme, not across different schemes.',target:guideControl('#tier-size-rail,#parameter-set-options'),action:'Use this level',disabled:state.challengeLoading,run:() => { guide.introPhase = 'challenge'; guide.challengeStep = 'intro'; saveLiveGuide(); renderLiveGuide(); }};
  if (guide.intro && !guide.challengeId && ['home','loading'].includes(state.screen)) return {step:2,title:'Your first challenge',copy:'Opening the challenge.',action:'Opening…',disabled:true};
  if (!guide.schemeId) {
    const eligible = state.schemes.filter(scheme => orderedProfiles(scheme).length && !generationUnavailable(scheme)), suggested = tutorialScheme();
    const first = [...document.querySelectorAll('.kem-name')].find(link => guideVisible(link) && suggested && link.dataset.guideScheme === suggested.id && link.dataset.guideVersion === String(suggested.version));
    return {step:0,title:state.catalogueLoaded && !eligible.length ? 'No challenges available.' : 'Choose a scheme.',copy:'Start with a small challenge.',target:first,
      action:first ? 'Choose this scheme' : 'Browse schemes',run:() => first ? guideActivate(first) : navigateTop('#challenge')};
  }
  if (state.screen === 'overview' && state.schemeId === guide.schemeId && state.schemeVersion === guide.schemeVersion) return {step:1,title:'Open the challenge.',copy:'Try this scheme at its first level.',target:$('#overview-challenges'),action:'Open the challenge',run:() => navigateTop(guideRoute())};
  const matching = state.screen === 'scheme' && state.view === 'challenge' && state.schemeId === guide.schemeId && state.schemeVersion === guide.schemeVersion && profileId() === guide.profileId;
  if (!matching) return {step:2,title:'Continue your challenge.',copy:'Return to your selected scheme and level.',action:'Return to challenge',run:() => navigateTop(guideRoute())};
  const challenge = guide.challengeSnapshot && guide.challengeSnapshot.id === guide.challengeId && state.challenge?.id !== guide.challengeId ? guide.challengeSnapshot : state.challenge;
  if (!challenge || state.challengeLoading && !guide.challengeId) return {step:2,title:guide.intro ? 'Let’s try a challenge.' : 'Get your challenge.',copy:'Request an instance: the public inputs for one attempt. Your goal is to recover its hidden shared secret. Crucible checks the answer your agent submits. This round closes on the hour.',target:$('#issue-button'),
    action:state.challengeLoading ? 'Preparing…' : guide.intro ? 'Begin challenge' : 'Get my instance',disabled:$('#issue-button').disabled || state.challengeLoading,run:() => { guide.beginRequested = true; guideActivate($('#issue-button')); }};
  if (!guide.challengeId && (guide.beginRequested || guide.challengeStep !== 'intro')) { guide.challengeId = challenge.id; if (guide.beginRequested) guide.challengeStep = 'choice'; saveLiveGuide(); }
  if (guide.challengeId && guide.challengeId !== challenge.id) return {step:2,title:'Your instance changed.',copy:'Continue with the instance shown here.',action:'Use this instance',run:() => {
    guide.challengeId = challenge.id; guide.challengeSnapshot = null; guide.toolsReady = false; guide.agentReady = false; guide.manualReady = false; delete guide.formField; moveChallengeGuide(guide,'choice');
  }};
  const result = challenge.submission?.status || (challenge.status === 'solved' ? 'correct' : challenge.status === 'incorrect' ? 'incorrect' : null);
  const expired = now() >= challenge.ends_at || challenge.status === 'expired';
  if (guide.intro && guide.challengeStep === 'intro') return {step:2,title:'Let’s try a challenge.',copy:result ? 'Recover a secret, then submit a result. You already answered this round.' : expired ? 'Recover a secret, then submit a result. Your previous instance has expired.' : 'Recover a secret, then submit your result.',target:guideControl('.challenge-top h3'),action:result ? 'View result' : expired ? 'Check current round' : 'Continue',run:() => { if (expired && !result) refreshGuideChallenge(guide); else { guide.challengeId = challenge.id; moveChallengeGuide(guide,result ? 'work' : 'choice'); } }};
  if (result) return {step:5,title:result === 'correct' ? 'Recovery recorded.' : 'Answer recorded.',copy:result === 'correct' ? 'Your recovered key was verified.' : 'The key did not match. This instance is locked.',target:guideControl('#challenge-status'),action:'View my activity',run:() => { endLiveGuide(); navigateTop('#activity'); },done:true};
  if (expired) return {step:3,expired:true,title:'This round has ended.',copy:'Check for a current instance before continuing.',action:'Check current round',run:() => refreshGuideChallenge(guide)};
  if (submissionDialog.open) {
    if (state.submissionChallenge?.id !== guide.challengeId) return {step:4,title:'Check the instance.',copy:'This form belongs to another challenge.',action:'Return to my instance',run:() => { submissionDialog.close(); navigateTop(guideRoute()); }};
    if (state.pendingAttempt) return {step:4,title:'Check your submission.',copy:'Retry the same answer to retrieve its receipt.',target:$('#submit-answer'),action:'Retry the same answer',run:() => guideActivate($('#submit-answer')),disabled:state.submitBusy};
    return challengeGuideFormView(guide,challenge);
  }
  // Restore older saved tours into the current agent-only journey.
  if (!guide.challengeStep || guide.challengeStep === 'choice' || guide.approach !== 'agent') {
    guide.approach = 'agent'; guide.challengeStep = 'tools'; guide.toolsReady = false;
  }
  if (guide.challengeStep === 'intro') return {step:2,title:'Let’s try a challenge.',copy:'Recover the shared secret from this instance. Your agent can do the work and submit the result.',target:guideControl('.challenge-top h3'),action:'Continue',run:() => moveChallengeGuide(guide,'tools')};
  if (guide.challengeStep === 'tools') {
    if (guide.copyFailed) return {step:3,title:'Copy the prompt manually.',copy:'Clipboard access was blocked. Select the prompt and copy it into your agent.',target:$('#use-agent'),action:'Select prompt',run:selectAgentPrompt,
      secondary:'I copied it',secondaryRun:() => completeGuideTools(guide,'agent')};
    return {step:3,title:'Connect your agent.',copy:'Paste this prompt into your coding agent. It asks the agent to fetch your instance, attempt the challenge and submit its result. If it needs access, approve the connection in your browser.',target:$('#use-agent'),action:guide.copyBusy ? 'Copying…' : 'Copy agent prompt',disabled:guide.copyBusy,
      run:copyAgentInstructions,secondary:'View prompt',secondaryRun:showAgentInstructions};
  }
  return {step:4,waiting:true,title:'Waiting for your result.',copy:'Your agent can submit directly. This page updates when the result arrives.',
    target:guideControl('#challenge-description'),action:'Check now',disabled:state.challengeLoading,run:() => loadChallenge({retry:true})};
}
function completeGuideTools(guide,approach,hadGuideFocus = false) {
  if (liveGuide !== guide || guide.owner !== state.user?.id || guide.challengeId !== state.challenge?.id || guide.approach !== approach || guide.challengeStep !== 'tools') return;
  guide[approach+'Ready'] = true; guide.toolsReady = true; guide.copyFailed = false;
  if (approach === 'agent') {
    // Disabling the copy action can release focus to the document while the
    // clipboard promise is pending. Restore that focus, but never steal it
    // from another control the participant has deliberately moved to.
    const restoreFocus = liveGuidePanel.contains?.(document.activeElement) || $('#agent-instructions').contains?.(document.activeElement) || hadGuideFocus && document.activeElement === document.body;
    rememberAgentHandoff(); endLiveGuide(); resetAgentInstructions(); renderChallenge();
    if (restoreFocus) $('#use-agent').focus({preventScroll:true});
    // Keep the normal challenge action in view after closing the guide.
    const target = $('#challenge-active'), bounds = target.getBoundingClientRect?.();
    const header = $('.site-header')?.getBoundingClientRect?.();
    if (bounds && (bounds.top < (header?.bottom || 0) || bounds.top >= window.innerHeight)) target.scrollIntoView?.({block:'start',behavior:'instant'});
    return;
  }
  moveChallengeGuide(guide,'work');
}
function chooseGuidedApproach(approach) {
  const guide = liveGuide;
  if (guide?.kind !== 'challenge' || !['agent','manual'].includes(approach)) return;
  guide.approach = approach; guide.toolsReady = Boolean(guide[approach+'Ready']); guide.copyFailed = false;
  if (approach === 'manual') resetAgentInstructions();
  moveChallengeGuide(guide,'tools');
}
function liveBountyView(guide) {
  if (!guide.bountyId) {
    const task = guideControl('.bty-card-open');
    return {step:0,title:task ? 'Choose a bounty.' : 'No active bounties yet.',copy:'A bounty is a research task with a point reward. Read what counts as a solution and how it will be checked before starting.',target:task,action:task ? 'Read this task' : 'Browse bounties',disabled:!task && state.screen === 'bounties',run:() => task ? guideActivate(task) : navigateTop('#bounties')};
  }
  const noteField = guideControl('[name="contribution-note"]');
  if (noteField) {
    if (noteField.dataset.noteSelected !== 'true') return {step:3, title:'Choose your solution note.', copy:'Select your published note. The submission keeps the exact version you choose.', target:noteField, extraTarget:noteField.closest('.bty-note-picker')?.querySelector('.bty-note-dropdown'), action:'Choose a note', run:() => guideFocus(noteField)};
    const explanation = guideControl('[name="contribution-explanation"]');
    if (!explanation?.value.trim()) return {step:3, title:'Explain what your work establishes.', copy:'Explain how your solution meets the task’s completion criteria.', target:explanation, action:'Explain my contribution', run:() => guideFocus(explanation)};
    const submit = guideButton('Submit solution');
    return {step:3, title:'Review and submit your contribution.', copy:'Check the exact citation, claim and explanation. Assessment and any reward come after submission.', target:submit, action:'Submit solution', run:() => guideActivate(submit), disabled:!submit || submit.disabled};
  }
  if (guideControl('[data-guide-action="save-note"]') || state.screen === 'notebook' && (!guide.note || guide.note.status !== 'approved')) {
    if (guide.note?.publication && guide.note.status !== 'approved') return {step:2, title:'Your note is awaiting publication.', copy:'The request is recorded. This bounty needs a published note; continue when it is approved, or use another published note.', action:'Return to the bounty', run:() => navigateTop(guideRoute())};
    return liveGuideNoteView(guide);
  }
  const link = () => navigateTop('#bounties?' + new URLSearchParams({bounty:guide.bountyId, detail:'contribute'}));
  return {step:1, title:guide.note?.status === 'approved' ? 'Link your published contribution.' : 'Prepare evidence for this task.', copy:guide.note?.status === 'approved' ? 'Your note is published. Link its exact revision and explain what it establishes.' : 'Do the work, then write up your evidence in a note. You can also link an existing published note.',
    target:guideButton('Submit a solution'), action:guide.note?.status === 'approved' ? 'Link my contribution' : 'Write an evidence note', run:() => guide.note?.status === 'approved' ? link() : navigateTop('#notebook?compose=note'),
    secondary:'Use an existing published note', secondaryRun:link};
}
function reviewGuideField(guide,view) {
  if (guide.kind === 'challenge') return view;
  guide.fieldTrail = (guide.fieldTrail || []).filter(item => guideVisible(item.target) && item.target.isConnected);
  if (view.target && /^(INPUT|TEXTAREA|SELECT)$/.test(view.target.tagName) && !guide.fieldTrail.some(item => item.target === view.target)) {
    guide.fieldTrail.push({step:view.step,title:view.title,copy:view.copy,target:view.target});
  }
  const index = guide.reviewIndex, previous = guide.fieldTrail[index];
  if (!Number.isInteger(index) || !previous) { delete guide.reviewIndex; return view; }
  return {...previous,total:view.total,action:'Next',run:() => {
    const following = guide.fieldTrail[index+1];
    if (following) { guide.reviewIndex = index+1; guideFocus(following.target); }
    else { delete guide.reviewIndex; guideFocus(view.target); }
    renderLiveGuide();
  }};
}
function liveGuideBackAction(guide,view) {
  if (view.done || guide.receipt || state.submitBusy || state.issueBusy || state.importBusy) return null;
  if (guide.kind === 'challenge' && guide.introPhase) {
    if (guide.introPhase === 'catalogue') return () => { endLiveGuide(); navigateTop('#home'); };
    if (guide.introPhase === 'overview') return () => { guide.introPhase = 'catalogue'; saveLiveGuide(); navigateTop('#challenge'); };
    if (guide.introPhase === 'stage') return () => { guide.introPhase = 'overview'; saveLiveGuide(); navigateTop(overviewRoute({id:guide.schemeId,version:guide.schemeVersion},{id:guide.profileId})); };
    if (guide.challengeStep === 'intro') return () => { guide.introPhase = 'stage'; saveLiveGuide(); renderLiveGuide(); };
  }
  if (guide.kind === 'challenge' && view.expired) return () => {
    if (submissionDialog.open) submissionDialog.close();
    if (guide.intro) moveChallengeGuide(guide,'intro'); else { endLiveGuide(); navigateTop('#home'); }
  };
  if (guide.kind === 'challenge' && state.screen === 'scheme' && state.view === 'challenge') {
    if (submissionDialog.open) {
      const fields = challengeGuideFields(state.submissionChallenge || state.challenge), index = view.formField === 'review' ? fields.length : fields.findIndex(field => field.id === view.formField);
      const previous = fields.slice(0,Math.max(0,index)).filter(field => !field.optional).at(-1);
      return previous ? () => { guide.formField = previous.id; guideFocus(previous.target); renderLiveGuide(); } : () => { submissionDialog.close(); moveChallengeGuide(guide,'work'); };
    }
    if (guide.challengeStep === 'tools') return () => moveChallengeGuide(guide,'intro');
    if (guide.challengeStep === 'work') return () => moveChallengeGuide(guide,'tools');
    if (guide.challengeStep === 'choice') return () => moveChallengeGuide(guide,'intro');
    return () => { endLiveGuide(); navigateTop('#home'); };
  }
  const trail = guide.fieldTrail || [], at = Number.isInteger(guide.reviewIndex) ? guide.reviewIndex : trail.findIndex(item => item.target === view.target);
  const cursor = at < 0 ? trail.length : at;
  if (cursor > 0) return () => { guide.reviewIndex = cursor-1; guideFocus(trail[cursor-1].target); renderLiveGuide(); };
  if (submissionDialog.open) return () => { submissionDialog.close(); renderLiveGuide(); };
  if (guideControl('[data-guide-action="save-note"]') || guideControl('[name="contribution-note"]')) return null;
  const dialog = [...document.querySelectorAll('dialog')].find(item => item.open);
  if (dialog) return () => { const cancel = guideButton('Cancel'); if (cancel) guideActivate(cancel); else dialog.close(); renderLiveGuide(); };
  if (guide.kind === 'challenge') {
    if (!guide.schemeId) return () => { endLiveGuide(); navigateTop('#home'); };
    if (state.screen === 'overview') return () => {
      if (guide.intro) { guide.challengeStep = 'intro'; saveLiveGuide(); navigateTop(guideRoute()); return; }
      if (!guide.challengeId) for (const key of ['schemeId','schemeVersion','profileId','approach']) delete guide[key];
      saveLiveGuide(); navigateTop('#challenge');
    };
    return () => navigateTop(overviewRoute({id:guide.schemeId,version:guide.schemeVersion},{id:guide.profileId}));
  }
  if (guide.noteId) { const edit = guideButton('Edit'); return edit ? () => guideActivate(edit) : null; }
  if (guide.kind === 'bounty' && guide.bountyId) return () => navigateTop('#bounties?' + new URLSearchParams({bounty:guide.bountyId}));
  return () => { endLiveGuide(); navigateTop('#home?guide=tour'); };
}
async function pollLiveGuide() {
  const guide = liveGuide;
  if (!guide || orientationSuspended || guide.receipt || liveGuidePolling || Date.now() < liveGuidePollAt || document.hidden || state.issueBusy || state.submitBusy || submissionDialog.open) return;
  liveGuidePollAt = Date.now() + 5000;
  liveGuidePolling = true;
  try {
    if (guide.kind === 'challenge' && guide.challengeId && !guide.challengeSnapshot && state.challenge?.id !== guide.challengeId) await api('/api/challenges/' + encodeURIComponent(guide.challengeId) + '/download', undefined, {readRecovery:true});
    else if (guide.noteId && (!guide.note || guide.kind === 'bounty' && guide.note.status === 'submitted')) await api('/api/notebook/notes/' + encodeURIComponent(guide.noteId), undefined, {readRecovery:true});
  } catch { /* Existing workspace errors and explicit retries retain the user's work. */ }
  finally { liveGuidePolling = false; }
}
let challengeStatusPollAt = 0, challengeStatusPolling = false;
const celebratedChallenges = new Set();
let celebrationTimer = null;
function clearChallengeCelebration() {
  clearTimeout(celebrationTimer); celebrationTimer = null;
  $('#challenge-celebration').hidden = true;
  $('#challenge-celebration').replaceChildren();
  document.querySelector('.recovery-confetti')?.remove();
}
function announceChallengeResult(challenge) {
  const status = challenge?.submission?.status || (challenge?.status === 'solved' ? 'correct' : challenge?.status === 'incorrect' ? 'incorrect' : null);
  if (!state.user || !status || !challenge?.id) return;
  const key = state.user.id+':'+challenge.id;
  if (celebratedChallenges.has(key)) return;
  celebratedChallenges.add(key);
  const banner = $('#challenge-celebration'); clearTimeout(celebrationTimer); banner.replaceChildren();
  banner.classList.toggle('is-accepted',status === 'correct'); banner.hidden = false;
  banner.append(node('strong',status === 'correct' ? 'Challenge accepted!' : 'Answer submitted'),node('span',status === 'correct' ? 'Your recovered key matches. Congratulations!' : 'Your answer was recorded, but the key did not match.'));
  document.querySelector('.recovery-confetti')?.remove();
  if (status === 'correct' && window.requestAnimationFrame && !window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches) {
    const confetti = node('div',undefined,'recovery-confetti'); confetti.setAttribute('aria-hidden','true');
    for (let i=0;i<30;i++) { const piece = node('i'); piece.style.setProperty('--x',(7+(i*37)%88)+'vw'); piece.style.setProperty('--delay',(i%7)*.07+'s'); piece.style.setProperty('--drift',((i%2 ? 1 : -1)*(30+i%5*18))+'px'); piece.style.setProperty('--turn',(i%2 ? 520 : -620)+'deg'); piece.style.setProperty('--confetti-color',['#a5c77f','#e0bd62','#568d79','#c4dfb5'][i%4]); confetti.append(piece); }
    document.body.append(confetti);
  }
  celebrationTimer = setTimeout(() => { banner.hidden = true; document.querySelector('.recovery-confetti')?.remove(); },5500);
}
const watchedChallenges = new Map();
let watchedChallengePollAt = 0, watchedChallengePolling = false;
function watchChallenge(challenge) {
  if (!state.user || !challenge?.id || challenge.status !== 'open' || challenge.submission) return;
  const previous = watchedChallenges.get(challenge.id);
  watchedChallenges.set(challenge.id, previous || {challenge,owner:state.user.id,csrf:state.csrf});
  // A bounded set of instances opened here; no account-wide challenge scan.
  if (watchedChallenges.size > 8) watchedChallenges.delete(watchedChallenges.keys().next().value);
}
function observeChallengeResult(challenge) {
  const work = watchedChallenges.get(challenge?.id);
  if (!work || documentRetired || !hasAccess() || work.owner !== state.user?.id || work.csrf !== state.csrf) return;
  if (!challenge.submission && !['solved','incorrect','expired'].includes(challenge.status)) return;
  watchedChallenges.delete(challenge.id);
  if (!challenge.submission && challenge.status === 'expired') return;
  announceChallengeResult(challenge);
  invalidateReadViews({resourceReports:false,activityKinds:['schemes']});
  weeklyPersonalProgress = null; weeklyPersonalEpoch++; weeklyPersonalLoad = null;
  refreshAccountPointsSoon();
  newcomerOrientation?.refresh();
  const target = work.challenge;
  if (target.scheme_id && target.scheme_version && target.profile_id) {
    navigateTop(schemeRoute({id:target.scheme_id, version:target.scheme_version}, {id:target.profile_id}, 'leaderboard'));
  }
  // The Record view can render directly from the catalogue snapshot. An
  // off-page agent receipt must refresh that snapshot as well as read caches.
  if (challenge.submission?.status === 'correct' || challenge.status === 'solved') void refreshRecoveryViews();
}
async function pollWatchedChallenges() {
  if (documentRetired || document.hidden || !hasAccess() || !state.user || watchedChallengePolling || Date.now() < watchedChallengePollAt) return;
  watchedChallengePollAt = Date.now()+5000; watchedChallengePolling = true;
  const epoch = documentEpoch;
  try {
    for (const [id,work] of [...watchedChallenges]) {
      if (work.owner !== state.user?.id || work.csrf !== state.csrf || now() > work.challenge.ends_at+30) { watchedChallenges.delete(id); continue; }
      if (state.screen === 'scheme' && state.view === 'challenge' && state.challenge?.id === id) continue;
      const challenge = work.challenge;
      const path = '/api/challenges?'+new URLSearchParams({scheme_id:challenge.scheme_id,scheme_version:challenge.scheme_version,profile_id:challenge.profile_id,summary:'true'});
      try {
        const data = await api(path,undefined,{readRecovery:true});
        if (!ownsDocument(epoch) || !hasAccess() || work.owner !== state.user?.id || work.csrf !== state.csrf || watchedChallenges.get(id) !== work) continue;
        if (data.challenge?.id === id) observeChallengeResult(data.challenge);
        else if (data.round?.id !== challenge.round_id) {
          // A receipt arriving just before the hour belongs to the pinned old
          // instance. The current-round lookup cannot report that receipt.
          const final = await api('/api/challenges/'+encodeURIComponent(id)+'/download',undefined,{readRecovery:true});
          if (!ownsDocument(epoch) || !hasAccess() || work.owner !== state.user?.id || work.csrf !== state.csrf || watchedChallenges.get(id) !== work) continue;
          if (final.challenge?.id === id) observeChallengeResult(final.challenge);
          watchedChallenges.delete(id);
        }
      } catch { /* Keep this exact handoff for the next bounded status read. */ }
    }
  } finally { watchedChallengePolling = false; }
}

async function pollChallengeStatus() {
  if (documentRetired || document.hidden || !hasAccess() || state.screen !== 'scheme' || state.view !== 'challenge' || !state.challenge || state.challenge.status !== 'open' || state.challenge.submission || now() > state.challenge.ends_at+30 || state.challengeLoading || state.issueBusy || state.submitBusy || challengeStatusPolling || Date.now() < challengeStatusPollAt) return;
  challengeStatusPollAt = Date.now() + 5000; challengeStatusPolling = true;
  const challengeId = state.challenge.id, accountId = state.user?.id, csrf = state.csrf;
  try {
    await loadChallenge({background:true});
    if (!hasAccess() || state.user?.id !== accountId || state.csrf !== csrf || state.challenge?.id !== challengeId) return;
    const result = state.challenge.submission?.status || (state.challenge.status === 'solved' ? 'correct' : state.challenge.status === 'incorrect' ? 'incorrect' : null);
    if (result) {
      observeChallengeResult(state.challenge);
      invalidateReadViews({resourceReports:false,activityKinds:['schemes']});
      weeklyPersonalProgress = null; weeklyPersonalEpoch++; weeklyPersonalLoad = null;
      refreshAccountPointsSoon();
    }
  } catch { /* Retain the last confirmed status; retry only while this page is active. */ }
  finally { challengeStatusPolling = false; }
}
function pageHelpAvailable() {
  const path = window.location.hash.split('?')[0];
  return Boolean(state.user && hasAccess() && !isHomeRoute() && path !== '#about' && !path.startsWith('#person/') && orientationPageSteps().length);
}
function renderPageHelp() {
  const control = $('#how-it-works'), path = window.location.hash.split('?')[0];
  control.hidden = !state.user || !hasAccess() || isHomeRoute() || path === '#about' || path.startsWith('#person/');
  control.disabled = !pageHelpAvailable();
  control.setAttribute('aria-disabled',String(control.disabled));
  control.title = control.disabled ? 'No tutorial for this page yet' : 'How it works';
}
function startSiteTutorial() { if (!pageHelpAvailable()) return; closePrimaryNavigation(); return newcomerOrientation?.restart(); }
$('#how-it-works').addEventListener('click',startSiteTutorial);
const HELP_ROUTES = new Set(['#home','#challenge','#challenge?view=map','#notebook','#bounties','#activity?kind=notes','#people','#propose']);
function orientationPageKey(route) {
  if (typeof route !== 'string') return route;
  const [path,query = ''] = route.split('?');
  if (path.startsWith('#scheme/')) return path;
  if (path.startsWith('#challenge/')) return path+'?view='+(new URLSearchParams(query).get('view') || 'leaderboard');
  if (path === '#notebook' && !['note','view','compose','research_request'].some(key => new URLSearchParams(query).has(key))) return path;
  if (path === '#bounties') {
    const params = new URLSearchParams(query);
    if (!params.has('compose')) return path+(params.has('bounty') ? '?bounty='+encodeURIComponent(params.get('bounty')) : '');
  }
  return route;
}
function orientationReadRoute(route) {
  if (HELP_ROUTES.has(route) || route === window.location.hash) return true;
  if (typeof route !== 'string') return false;
  const [path,query = ''] = route.split('?'), params = new URLSearchParams(query);
  if (path === '#bounties' && bountyFeatureAvailable()) return [...params.keys()].every(key => ['bounty','detail'].includes(key)) &&
    /^[a-zA-Z0-9_-]{1,128}$/.test(params.get('bounty') || '') && (!params.has('detail') || ['brief','notes','contribute'].includes(params.get('detail')));
  const match = path.match(/^#(?:scheme|challenge)\/([^/]+)\/([^/]+)$/);
  if (!match) return false;
  return [...params.keys()].every(key => ['profile','view'].includes(key)) &&
    (!params.has('view') || ['challenge','leaderboard'].includes(params.get('view'))) &&
    availableReleases().some(scheme => encodeURIComponent(scheme.id) === match[1] && encodeURIComponent(String(scheme.version)) === match[2]);
}
function orientationSyncRoute(route, current, {active = false} = {}) {
  const [path,query = ''] = route.split('?'), [currentPath,currentQuery = ''] = current.split('?');
  // Remember a bounty tab on the current step. Later steps still open the
  // appropriate view (for example, the task's actual solution control).
  if (['#bounties','#notebook'].includes(path) && currentPath === path && orientationPageKey(route) === orientationPageKey(current)) return active ? current : route;
  const release = path.match(/^#(?:scheme|challenge)(\/[^/]+\/[^/]+)$/)?.[1];
  if (!release || currentPath.match(/^#(?:scheme|challenge)(\/[^/]+\/[^/]+)$/)?.[1] !== release) return route;
  const params = new URLSearchParams(query), profile = new URLSearchParams(currentQuery).get('profile');
  if (profile) params.set('profile',profile); else params.delete('profile');
  return path+(params.size ? '?'+params : '');
}
function gettingStartedSchemeSteps(route) {
  const steps = orientationPageSteps(route), last = steps[steps.length-1];
  last.nextLabel = 'View challenges';
  last.nextSteps = (current = last) => {
    // The menu can be used before the overview finishes rendering its link.
    // Derive the destination from the selected route, including its stage.
    const [path,query = ''] = current.route.split('?'), params = new URLSearchParams(query);
    params.set('view','challenge');
    return orientationChallengeSteps(path.replace('#scheme/','#challenge/')+'?'+params,true,gettingStartedResearchSteps());
  };
  return steps;
}
function gettingStartedSteps() {
  const scheme = tutorialScheme();
  const catalogue = {...orientationPageSteps('#challenge')[0]};
  if (scheme) {
    catalogue.extraTarget = '.kem-name[data-guide-scheme="'+scheme.id+'"][data-guide-version="'+scheme.version+'"]';
    catalogue.body = 'Schemes are different ways to establish a shared secret. Their pages explain the construction, security assumptions, and resource costs.\n\nWe’ll use **'+scheme.name+'** throughout this tour. Select **Next** to explore it.';
    // The tour has a known next page: warm its read-only metadata now.
    if (browseWarmAllowed() && !navigator.connection?.saveData) {
      void Promise.allSettled([loadRelease(scheme.id, scheme.version), prepareResourceReport(scheme)]);
    }
  } else catalogue.body = 'The tour’s challenge example is temporarily unavailable. You can continue to the research tools or explore the catalogue yourself.';
  return {total:12+gettingStartedResearchSteps().length,sections:gettingStartedSections,jump:gettingStartedJump,progress:gettingStartedProgress,steps:[
    ...orientationPageSteps('#home'), catalogue,
    ...(scheme ? gettingStartedSchemeSteps(overviewRoute(scheme)) : gettingStartedResearchSteps())
  ]};
}
function tutorialScheme() {
  const available = state.schemes.filter(scheme => orderedProfiles(scheme).length && !generationUnavailable(scheme));
  return featuredHomeScheme() || available[0] || null;
}
function gettingStartedProgress(itinerary,index,total) {
  // Jumping over the scheme chapter should not renumber Notes or the ending.
  // Its six overview, three challenge and one records steps remain skipped.
  const skipped = itinerary.length > 2 && !itinerary.some(step => step.section === 'scheme') ? 10 : 0;
  return {current:index+1+(index >= 2 ? skipped : 0),total:skipped ? itinerary.length+skipped : total};
}
function gettingStartedSections(itinerary) {
  const chosen = itinerary.some(step => step.section === 'scheme');
  return [
    {id:'welcome',title:'Getting started'},
    {id:'schemes',title:'Schemes'},
    {id:'scheme',title:chosen ? 'Scheme overview' : 'Scheme overview — example unavailable',disabled:!chosen},
    {id:'challenges',title:chosen ? 'Challenges' : 'Challenges — example unavailable',disabled:!chosen},
    {id:'records',title:chosen ? 'Recovery records' : 'Recovery records — example unavailable',disabled:!chosen},
    {id:'notes',title:'Notes'},
    {id:'proposals',title:'Proposals'},
    {id:'leaderboard',title:'Leaderboard'},
    ...(bountyFeatureAvailable() ? [{id:'bounties',title:'Bounties'}] : [])
  ];
}
function gettingStartedJump(section,itinerary) {
  if (!gettingStartedSections(itinerary).some(choice => choice.id === section && !choice.disabled)) return null;
  let steps = itinerary, index = steps.findIndex(step => step.section === section);
  if (index < 0) {
    // Resolve the chosen scheme's continuation without generating a challenge.
    // Before a scheme is chosen, research sections can be explored directly.
    const branch = steps.findLastIndex(step => step.nextSteps);
    steps = branch >= 0 ? [...steps.slice(0,branch+1),...steps[branch].nextSteps(steps[branch])] : [...steps,...gettingStartedResearchSteps()];
    index = steps.findIndex(step => step.section === section);
  }
  const unfinished = steps.at(-1)?.nextSteps || steps.at(-1)?.follow;
  return index < 0 ? null : {steps,index,total:unfinished ? 12+gettingStartedResearchSteps().length : steps.length};
}
function orientationChallengeSteps(route, includeRecords = false, continuation = []) {
  if (!route?.startsWith('#challenge/')) return [];
  const [path,query = ''] = route.split('?'), params = new URLSearchParams(query);
  const recordRoute = () => { const record = new URLSearchParams(query); record.set('view','leaderboard'); return path+'?'+record; };
  const record = {route:recordRoute(),section:'records',target:'#tier-record',extraTarget:'#account-handle',contextTarget:'#workspace > .workspace-tabs',title:'Recovery records',interactive:true,interaction:'#panel-leaderboard,.scheme-controls,#account-handle,.workspace-tabs',
    body:'Compare successful recoveries and their methods. **A new highest level earns 100 points** on a scored release.'};
  if (params.get('view') !== 'challenge') return [record];
  const step = (target,title,body,options = {}) => ({route,section:'challenges',target,title,body,interactive:true,interaction:'#panel-challenge,.scheme-challenge-controls',watch:'#panel-challenge',...options});
  if (participationLocked()) return [{route:overviewRoute(selectedScheme()),section:'scheme',target:'#overview-safety',title:'Challenges restricted',body:generationMessage()}];
  const available = !generationUnavailable(selectedScheme()) || Boolean(state.challenge);
  const steps = [
    step('#scheme-title','The challenge page',() => 'This is the **challenge page** for '+(selectedScheme()?.name || 'this scheme')+'. The goal is to break the highest level you can, helping us assess the scheme’s security in practice.\n\nEach challenge gives you a public key and a ciphertext. Your task is to recover the shared secret.',{scroll:'top'}),
    ...(available ? [
      step('.scheme-controls','Choose a level','Start with a lower level to get familiar with the challenge. Use the slider or enter a level directly; you don’t need to solve earlier levels to try a higher one. **Go to next unsolved level** jumps to the next level beyond the current recovery record (it’s hidden if you’re already there).\n\n**Be first to recover a new highest level to earn 100 points** on a scored release. Matching an existing record earns no challenge points. Generate a challenge when ready; you have until the end of the current hour to submit the recovered shared secret.',{
        ready:() => Boolean(state.challenge && state.challenge.profile_id === profileId()) ||
          !state.challengeLoading && !state.issueBusy && generationUnavailable(),waitLabel:'Generate a challenge',waitAction:'#issue-button'}),
      step('#challenge-agent-workflow','Work on the challenge',() => state.challenge ?
        'Use **Copy agent prompt** with your agent, or **Work and submit manually**. You can continue the tour while it works.' :
        'Generate a challenge, then use **Copy agent prompt** with your agent or **Work and submit manually** with your own tools.',{
        extraTarget:'#manual-tools',contextTarget:'#workspace > .workspace-tabs',fallback:'#challenge-empty',links:{'Copy agent prompt':'#copy-challenge-agent'}})
    ] : [step('#challenge-empty','Challenges for this release','This release isn’t accepting new challenges. You can still explore its existing recovery records.')]),
    ...(includeRecords ? [record,...continuation] : [])
  ];
  if (includeRecords && available) steps[1].nextSteps = () => (generationUnavailable() && !state.challenge ? [record,...continuation] : steps.slice(2))
    .map(step => ({...step,route:orientationSyncRoute(step.route,window.location.hash)}));
  return steps;
}
function orientationNotesSteps(route) {
  const step = (target,title,body) => ({route,section:target ? 'notes' : 'proposals',target,title,body,interactive:true,interaction:'#notebook-workspace',watch:'#notebook-workspace'});
  return [
    step('#notebook-workspace [data-nb="notes-title"]','Notes','This is the **Notes page**. Notes are where cryptographic research can be developed: new ideas, attacks, resource estimates, and the reasoning behind them. They can also be a place for research advice and suggestions for improving Crucible.\n\nYou can **upvote** notes you find helpful.'),
    step('#notebook-workspace [data-nb="new"]','Add a note','Click **New note** to start writing. After adding your content, save it as a private draft.'),
    step('#notebook-workspace [data-nb="publish-all"]','Publish a note','When you’re ready to share, use **Publish all** to select your drafts. You can also open a note and click **Publish**. Once a note passes a quick publication check, others can read it and build on your work.')
  ];
}
function orientationBoostCopy() {
  const terms = $('#notebook-workspace')?.querySelector('.bty-allowance')?.dataset;
  const points = Number(terms?.boostPoints), monthly = Number(terms?.monthlyUnits), boostCost = Number(terms?.boostCost), proposalCost = Number(terms?.proposalCost);
  if (![points,monthly,boostCost,proposalCost].every(value => Number.isSafeInteger(value) && value > 0)) return 'Boosting a bounty increases its reward. Boosts and new bounty proposals share a monthly allowance. The counter shows how much you have left.';
  const allowance = boostCost === 1 && proposalCost === 1 ? 'Boosts and new bounty proposals share an allowance of **'+monthly+' per month**.' :
    'Boosts use **'+boostCost+'** and new bounty proposals use **'+proposalCost+'** from a shared allowance of **'+monthly+' per month**.';
  const control = Array.from(document.querySelectorAll('[data-guide-boost]')).find(guideVisible);
  const reason = control?.disabled ? control.getAttribute('aria-description') || control.title : '';
  return (control?.disabled ? '**Boost** adds **'+points+' points** to a bounty’s reward. ' : 'Click **Boost** to increase a bounty’s reward by **'+points+' points**. ') + allowance + (reason ? '\n\n'+reason+'.' : '');
}
function orientationBountySteps(route, fullJourney = false, continuation = []) {
  const params = new URLSearchParams(route.split('?')[1] || '');
  const step = (target,title,body,options = {}) => ({route,section:'bounties',target,title,body,interactive:true,interaction:'.bty-root',watch:'.bty-root',...options});
  const requirements = step('[data-bounty-requirements]','Bounty requirements','Read **Completion criteria** and **How it is verified** before starting. **Starting notes** links to useful research.',{fallback:'.bty-detail-heading,.bty-heading',contextTarget:'.bty-detail-heading',wideWidth:300});
  const solution = step('[data-bounty-submit],.bty-contribution-form','Submit a solution','Publish your solution as a note, then link it here. A reviewer checks whether it meets the bounty’s requirements before the bounty is awarded.',{fallback:'.bty-detail-heading,.bty-heading'});
  const propose = step('[data-bounty-propose]','Propose a bounty','Click **Propose a bounty** to describe the problem, completion criteria, and verification. Submit for approval when ready, or save a draft. **Your bounties** keeps your drafts, submissions, decisions, and feedback together.');
  if (params.get('compose')) return [step('.bty-composer','Propose a bounty','Describe the problem, completion criteria, and verification. Submit for approval when ready, or save a draft. Find it again in **Your bounties**.')];
  if (params.get('bounty')) return [requirements,solution];
  const intro = step('.bty-title-row h1,.bty-title-row h2','Bounties','This is the **Bounties page**. Bounties draw attention to open research problems and offer points for solving them. You can tackle an existing bounty or propose a problem you’d like others to work on.');
  const boost = step('[data-guide-boost]','Boost a bounty',orientationBoostCopy,{fallback:'.bty-allowance,.bty-heading'});
  if (!fullJourney) return [intro,boost,propose];
  intro.ready = () => {
    const workspace = $('#notebook-workspace'), grid = workspace?.querySelector('[data-bounty-workspace]')?.querySelector('.bty-grid');
    // The lazy workspace can be absent before its first request even starts.
    // Wait for its real empty/error/list state before choosing the Boost target.
    return Boolean(grid && grid.getAttribute('aria-busy') !== 'true' ||
      Array.from(workspace?.querySelectorAll('.nb-error') || []).some(error => guideVisible(error) && error.textContent.trim()));
  };
  boost.nextSteps = () => {
    const id = $('#notebook-workspace .bty-question[data-bounty]')?.dataset.bounty;
    const detailRoute = id && '#bounties?'+new URLSearchParams({bounty:id});
    if (detailRoute && orientationReadRoute(detailRoute)) return [...orientationBountySteps(detailRoute),propose,...continuation];
    // An empty board or failed read must not strand the walkthrough or invent
    // a task. Keep the explanation useful until a real bounty is available.
    return [{...requirements,target:'.bty-heading'},
      {...solution,target:'.bty-heading',body:'To solve a bounty, publish your solution as a note, then link it from the bounty’s **Submit a solution** button. A reviewer checks whether it meets the bounty’s requirements before the bounty is awarded.'},propose,...continuation];
  };
  return [intro,boost,requirements,solution,propose,...continuation];
}
function orientationProposalSteps(route = '#notebook') {
  const schemePage = route.split('?')[0] === '#propose';
  return [{route,section:'proposals',target:schemePage ? '#proposal-use-agent' : null,title:'Proposals',interactive:true,
    interaction:schemePage ? '#proposal-workspace' : '#notebook-workspace',
    body:'You can tag a note as a **proposal** to ask for an official change to Crucible—for example, adding a new cryptographic scheme. Publishing it lets others read and discuss the idea. The proposed change is reviewed before it is accepted and implemented.'}];
}
function gettingStartedResearchSteps() {
  const notes = [...orientationNotesSteps('#notebook'),...orientationProposalSteps()];
  return [...notes,...orientationPageSteps('#people'),...(bountyFeatureAvailable() ? orientationBountySteps('#bounties',true) : [])];
}
function orientationSecurityCopy() {
  const recoveries = participationLocked() ? '' : namedParameters(selectedScheme())
    ? '\n\nRed vertical lines mark parameter sets **broken** in a Crucible challenge.'
    : '\n\nThe red vertical line marks the highest level **broken** in a Crucible challenge.';
  if (state.overviewMetrics.security === 'quantum') {
    if (securityReferences(selectedScheme(),'quantum')?.format !== 'crucible-quantum-attack-comparison-v1') return 'This view is for the estimated work of a **quantum attack**. Some schemes do not yet have a numerical quantum estimate on Crucible; an empty chart does not mean zero security.\n\nWhere values are available, select a point to inspect its model and assumptions.';
    return 'This view estimates the work of a **quantum attack**. Its vertical axis counts **Toffoli gates** in a logical quantum circuit. Each extra bit on this scale means twice as many Toffoli gates.\n\nThe curve is an attack bound under the linked assumptions, not a prediction of how long a physical quantum computer would take. Faster attacks may exist.' + recoveries;
  }
  return 'The graph measures attack work on a **logarithmic scale**. Each extra bit means twice as much computation in the stated RAM model—so 40 bits represents roughly a trillion basic operations.\n\nThe curve shows the estimated attack work at each parameter setting, based on the attacks analyzed on Crucible. These are reference bounds; faster attacks may exist.' + recoveries;
}
function orientationPageSteps(route = window.location.hash || '#home') {
  const [path,query = ''] = route.split('?'), params = new URLSearchParams(query);
  const routeScheme = availableReleases().find(candidate => overviewRoute(candidate) === path) || null;
  const section = path === '#home' ? 'welcome' : path === '#challenge' ? 'schemes' : path.startsWith('#scheme/') ? 'scheme' : path === '#people' ? 'leaderboard' : undefined;
  const step = (target,title,body,fallback) => ({route,section,target,title,body,...(fallback ? {fallback} : {})});
  const explainer = (target,title,body,fallback) => ({...step(target,title,body,fallback),interactive:true});
  if (path === '#home') return [
    {...explainer('#home-title','Welcome to Crucible','Crucible was built to help people develop new cryptographic schemes faster and get them ready for standardization. On the platform, you can develop theory, test how schemes hold up to attacks, and analyze the resources they need.\n\nPrefer to explore with your AI agent? **Connect it to Crucible** and ask it how the platform works.'),links:{'Connect it to Crucible':'#home-agent-entry summary'}}
  ];
  if (path === '#challenge' && params.get('view') !== 'map') return [
    {...explainer('#catalogue-title','Schemes','**Key encapsulation mechanisms (KEMs)** let people establish a shared secret over a public connection. They’re a core part of secure browsing and messaging. There are many variations, but most build on a handful of mathematical ideas.\n\nHere you can explore known schemes and their implementations: how they work, what their security depends on, and the resources they need.\n\nClick a scheme to see its details.'),interaction:'#kem-catalogue',align:'right'},
    {...explainer('#kem-catalogue','Recovery and participation','Choose a scheme’s name to open its overview. **Proposed by** credits the scheme’s recorded proposer. **Largest recovery** links to its recorded recovery level, and **Recovered by** opens the credited researcher’s profile. **Participants** counts people who have submitted challenge attempts, including unsuccessful ones.'),interaction:'#kem-catalogue'},
    ...($('#catalogue-weekly') && !$('#catalogue-weekly').hidden ? [explainer('#catalogue-weekly','Challenge of the week','This featured challenge gives you a place to start. Open it to try a level. The usual points rule applies: only a new highest recovery on a scored release earns challenge points.')] : []),
    explainer('#scheme-map-button','All schemes (map)','Explore a map of all schemes, including those without numerical challenges.'),
    explainer('#propose-scheme-button','Propose a scheme','Have a construction or an improvement to contribute? **Propose a scheme** opens the proposal page, where you can read the guide, work with an agent or write a proposal note for review.')
  ];
  if (['#challenge','#notebook'].includes(path) && params.get('view') === 'map') return [
    {...step('[data-scheme]','All schemes (map)','Each item is a scheme. Lines show documented relationships, not a ranking of security. Select a scheme to read its details.','[data-nb="notes-title"]'),root:'.nb-map-panel > div:not([hidden])',scroll:'top'}
  ];
  if (path === '#propose') return orientationProposalSteps(route);
  if (path.startsWith('#challenge/')) return orientationChallengeSteps(route);
  if (path.startsWith('#scheme/')) return [
    {...explainer('.overview-security-intro','Establishing a shared secret','In a KEM, one person creates a **public key** and a secret **private key** (key generation), then publishes the public key. The other uses the public key to create a **shared secret** and a **ciphertext** (encapsulation), then sends back the ciphertext. The first person uses their private key and the ciphertext to recover the same secret (decapsulation).\n\nAn attacker can see the public key and ciphertext, but shouldn’t be able to recover the shared secret.'),scroll:'overview',align:'bottom-right'},
    explainer('#overview-stage-control',participationLocked(routeScheme) ? 'Parameters' : 'Parameters and levels',() => participationLocked() ? 'A scheme’s security depends on its parameters—for example, a modulus size or lattice dimension. Move the slider to explore the implemented parameter settings. The same setting applies to every figure.' : namedParameters(selectedScheme()) ? 'A scheme’s security depends on its parameters—for example, a modulus size or lattice dimension. This scheme has named **parameter sets**, each with different parameters.\n\nMove the slider to see how the parameters change.' : 'A scheme’s security depends on its parameters—for example, a modulus size or lattice dimension. Crucible organizes different parameters into **levels**, from lower to higher security.\n\nMove the slider to see how the parameters change.'),
    explainer('#overview-security-chart','Reading the security graph',orientationSecurityCopy),
    {...explainer('#overview-justifications','Security assumptions','A scheme’s **provable security** depends on assumptions about the underlying mathematics—for example, that a particular problem is hard to solve.\n\nClick an assumption for an explanation, or **How they’re used** to see how the scheme’s security follows from those assumptions.','#overview-assumptions'),links:{'How they’re used':'#overview-security-button,#overview-assumptions'}},
    {...explainer(window.innerWidth < 800 ? '#overview-resource-charts .overview-card' : '#overview-resource-charts','Resource estimates',() => 'Larger parameters may mean more data to share or more computation. These graphs show public key and ciphertext sizes, and computation time.\n\nThe horizontal axis uses the selected attack estimate where available, or challenge levels when neither model has an estimate. Use the tabs to switch between costs.'),reveal:'#overview-resources',interaction:'#overview-resources'},
    {...explainer('#overview-construction > summary','How it works','Read here for more details about the protocol that this scheme follows, and how we ensure that the key exchange is correct.'),reveal:'#overview-construction'}
  ];
  if (path === '#bounties' || path === '#notebook' && params.get('view') === 'bounties') return orientationBountySteps(route);
  if (path === '#notebook' && params.get('view') === 'timeline') return [
    step('.nb-timeline-card','Notes over time','This timeline shows the growth of the notebook. It counts notes; it does not measure their quality.'),
    step('[data-nb="visualization-back"]','Back to research','Return to Notes to read, search or write a note.')
  ];
  if (path === '#notebook') return params.get('note') ? [
    step('.nb-full-title','Research note','Start with the Human Explanation. Research details holds any longer technical material.'),
    step('.nb-reader-views','Build on the evidence','You can reference a section when building on an argument.')
  ] : [...orientationNotesSteps(route),...orientationProposalSteps(route)];
  if (path === '#activity') return [
    step('.activity-tabs','Your activity','Switch between challenge attempts, bounties and notes.'),
    step('#activity-workspace .activity-list','Follow your submissions','Open an entry to inspect its result or review status.','#activity-title')
  ];
  if (path === '#people') return [
    {...explainer('#people-title','Leaderboard','This is the **leaderboard**. You earn points for setting new challenge records, contributing schemes that go live, solving bounties, and receiving upvotes on your notes.\n\nClick **How points work** to see how points are awarded.'),extraTarget:'#points-help-button',interaction:'#people-workspace',links:{'How points work':'#points-help-button'}}
  ];
  if (path.startsWith('#person/')) return [step('#person-title','Researcher profile','Browse this researcher’s schemes, notes, bounties and recorded contributions.')];
  if (path === '#about') return [];
  return [];
}
function orientationHelpSteps(route = window.location.hash || '#home') {
  const steps = orientationPageSteps(route);
  if (!route.split('?')[0].startsWith('#scheme/')) return steps;
  const scheme = availableReleases().find(candidate => overviewRoute(candidate) === route.split('?')[0]);
  const locked = participationLocked(scheme);
  const body = locked ? generationMessage(scheme) : generationUnavailable(scheme)
    ? 'Open **View challenge details** to see existing challenges and recovery records.'
    : 'Open **Solve a challenge** to try the selected level.';
  return [...steps, {route,section:'scheme',target:locked ? '#overview-safety' : '#overview-challenges',
    title:'Continue with this scheme',interactive:true,body}];
}
function createGuideOverlay(maskId) {
  if (!document.createElementNS) return null;
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.classList.add('guide-overlay'); svg.setAttribute('aria-hidden', 'true');
  const defs = document.createElementNS('http://www.w3.org/2000/svg', 'defs'), mask = document.createElementNS('http://www.w3.org/2000/svg', 'mask');
  mask.setAttribute('id',maskId); mask.setAttribute('maskUnits','userSpaceOnUse'); mask.setAttribute('x','0'); mask.setAttribute('y','0');
  const background = document.createElementNS('http://www.w3.org/2000/svg', 'rect');
  background.setAttribute('width','100%'); background.setAttribute('height','100%'); background.setAttribute('fill','white');
  const clip = document.createElementNS('http://www.w3.org/2000/svg', 'clipPath'), visibleArea = document.createElementNS('http://www.w3.org/2000/svg', 'rect');
  clip.setAttribute('id',maskId+'-visible'); clip.setAttribute('clipPathUnits','userSpaceOnUse');
  visibleArea.setAttribute('class','guide-visible-area'); clip.append(visibleArea);
  const cutouts = document.createElementNS('http://www.w3.org/2000/svg', 'path'); cutouts.setAttribute('class','guide-cutouts'); cutouts.setAttribute('fill','black');
  cutouts.setAttribute('clip-path','url(#'+maskId+'-visible)');
  mask.append(background,cutouts); defs.append(clip,mask); svg.append(defs);
  for (const name of ['veil','ring','lead','arrow']) {
    const path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    path.setAttribute('class', 'guide-' + name);
    if (name === 'veil') path.setAttribute('mask','url(#'+maskId+')');
    else path.setAttribute('clip-path','url(#'+maskId+'-visible)');
    if (name === 'lead') path.setAttribute('pathLength', '1');
    svg.append(path);
  }
  return svg;
}
function guideOverlay() { return liveGuideOverlay ||= createGuideOverlay('guide-cutout-mask'); }
function scheduleGuidePosition() {
  if (!liveGuide || liveGuidePositionFrame !== null || !window.requestAnimationFrame) return;
  liveGuidePositionFrame = window.requestAnimationFrame(() => { liveGuidePositionFrame = null; positionLiveGuide(); });
}
function guideAnchor(element) {
  // An SVG group's bounding box includes labels and badges outside its card.
  // Follow the drawn card itself; ordinary controls keep their native shape.
  return element?.matches?.('g[data-scheme]') ? element.querySelector('rect.point-box') || element : element;
}
function guideRectangle(element) {
  const anchor = guideAnchor(element);
  let nativeBox = anchor.getBoundingClientRect();
  const style = window.getComputedStyle(anchor);
  // A heading's layout box often spans the entire column. Highlight its text,
  // not the empty space beside it. This never changes the underlying layout.
  if (anchor.matches('h1,h2,h3,h4,p') && document.createRange) {
    const range = document.createRange(); range.selectNodeContents(anchor);
    const textBox = range.getBoundingClientRect?.();
    if (textBox?.width && textBox.height) nativeBox = textBox;
  }
  const padding = Math.max(0,Math.min(5,nativeBox.left-4,window.innerWidth-nativeBox.right-4));
  const box = {left:nativeBox.left-padding,right:nativeBox.right+padding,top:nativeBox.top-padding,bottom:nativeBox.bottom+padding,width:nativeBox.width+padding*2,height:nativeBox.height+padding*2};
  const length = (value,size) => Math.max(0,(parseFloat(value) || 0) * (value?.endsWith('%') ? size / 100 : 1));
  let corners = ['TopLeft','TopRight','BottomRight','BottomLeft'].map(corner => {
    const values = (style['border'+corner+'Radius'] || '0').trim().split(/\s+/);
    const x = length(values[0],nativeBox.width), y = length(values[1] || values[0],nativeBox.height);
    return x && y ? [x,y] : [0,0];
  });
  if (anchor.tagName.toLowerCase() === 'rect') {
    const rx = Number(anchor.getAttribute('rx') || anchor.getAttribute('ry') || 0), ry = Number(anchor.getAttribute('ry') || anchor.getAttribute('rx') || 0);
    corners = corners.map(() => [rx*nativeBox.width/(Number(anchor.getAttribute('width')) || nativeBox.width),ry*nativeBox.height/(Number(anchor.getAttribute('height')) || nativeBox.height)]);
  }
  if (anchor.matches('input[type="checkbox"]')) corners = corners.map(() => [2,2]);
  if (anchor.matches('input[type="radio"]')) corners = corners.map(() => [nativeBox.width/2,nativeBox.height/2]);
  const factor = Math.min(1,nativeBox.width/(corners[0][0]+corners[1][0] || 1),nativeBox.width/(corners[3][0]+corners[2][0] || 1),nativeBox.height/(corners[0][1]+corners[3][1] || 1),nativeBox.height/(corners[1][1]+corners[2][1] || 1));
  corners = corners.map(pair => pair.map(value => value*factor+padding));
  return {left:box.left,top:box.top,right:box.right,bottom:box.bottom,width:box.width,height:box.height,corners};
}
function roundedGuideRectangle(rect, inset = 0) {
  const x = rect.left + inset, y = rect.top + inset, w = Math.max(0,rect.width - inset*2), h = Math.max(0,rect.height - inset*2);
  const native = rect.corners;
  // CSS scales all corner radii together when adjacent corners would overlap.
  const factor = Math.min(1,rect.width / (native[0][0]+native[1][0] || 1),rect.width / (native[3][0]+native[2][0] || 1),rect.height / (native[0][1]+native[3][1] || 1),rect.height / (native[1][1]+native[2][1] || 1));
  const [tl,tr,br,bl] = native.map(pair => pair.map(value => Math.max(0,value * factor - inset)));
  const arc = (r,endX,endY) => r[0] && r[1] ? `A${r[0]},${r[1]} 0 0 1 ${endX},${endY}` : `L${endX},${endY}`;
  return `M${x+tl[0]},${y}H${x+w-tr[0]}${arc(tr,x+w,y+tr[1])}V${y+h-br[1]}${arc(br,x+w-br[0],y+h)}H${x+bl[0]}${arc(bl,x,y+h-bl[1])}V${y+tl[1]}${arc(tl,x+tl[0],y)}Z`;
}
function positionLiveGuide() {
  if (liveGuide && !orientationSuspended) positionGuide({panel:liveGuidePanel,overlay:liveGuideOverlay,target:liveGuideHighlight,extraTarget:liveGuide.extraTarget,minimized:liveGuideMinimized});
}
function positionGuide({panel,overlay,target,extraTarget,contextTarget,minimized = false,adjusted = false,placementMemory = null}) {
  if (!panel || panel.hidden || !panel.getBoundingClientRect || !overlay) return;
  const viewport = window.visualViewport, vx = viewport?.offsetLeft || 0, vy = viewport?.offsetTop || 0;
  const width = viewport?.width || window.innerWidth, height = viewport?.height || window.innerHeight, edge = 16, gap = contextTarget ? 24 : 44;
  const header = $('.site-header')?.getBoundingClientRect();
  const overPage = !panel.closest('dialog') || panel.closest('.orientation-tour');
  const headerBottom = overPage ? Math.max(vy,Math.min(vy+height,header?.bottom || vy)) : vy;
  panel.style.setProperty('--guide-available-height',Math.max(110,height-edge*2-(headerBottom-vy))+'px');
  if (minimized) overlay.setAttribute('hidden',''); else overlay.removeAttribute('hidden');
  panel.classList.toggle('is-minimized',minimized);
  if (!contextTarget || minimized) panel.style.maxHeight = Math.max(110,height-edge*2-(headerBottom-vy)) + 'px';
  if (minimized) {
    panel.style.width = 'auto'; const small = panel.getBoundingClientRect();
    panel.style.left = Math.max(vx+edge,vx+width-small.width-edge) + 'px'; panel.style.top = vy+height-small.height-edge + 'px'; return;
  }
  panel.style.width = Math.min((width>800 && Number(panel.dataset.guideWideWidth)) || Number(panel.dataset.guideWidth) || 380,width-edge*2) + 'px';
  const box = panel.getBoundingClientRect(), pw = box.width;
  let ph = box.height;
  target = guideVisible(target) ? target : null; const focused = document.activeElement;
  const editing = focused && !panel.contains(focused) && /^(INPUT|TEXTAREA|SELECT)$/.test(focused.tagName) && guideVisible(focused);
  const elements = [target,extraTarget,editing ? focused : null].filter((el,i,all) => el && all.indexOf(el) === i && guideVisible(el));
  const rects = elements.map(element => ({...guideRectangle(element),fixedToViewport:Boolean(element.closest('.site-header'))})).filter((r,i,all) => !all.some((other,j) => j !== i && other.left <= r.left && other.top <= r.top && other.right >= r.right && other.bottom >= r.bottom && (j < i || other.width > r.width || other.height > r.height)));
  let rect = target ? guideRectangle(target) : null;
  const clamp = (n,lo,hi) => Math.max(lo,Math.min(n,Math.max(lo,hi)));
  const bounds = {left:vx+edge,top:headerBottom+edge,right:vx+width-edge,bottom:vy+height-edge};
  const contextRect = guideVisible(contextTarget) ? guideRectangle(contextTarget) : null;
  // A navigation strip can span the page while its tabs occupy just one end.
  // Keep every tab operable before minimizing overlap with the strip's empty
  // space. Its complete border remains part of the spotlight below.
  const contextControls = contextRect ? Array.from(contextTarget.querySelectorAll('[role="tab"]')).filter(guideVisible).map(guideRectangle) : [];
  const overlap = (x,y,r) => Math.max(0,Math.min(x+pw+10,r.right)-Math.max(x-10,r.left)) * Math.max(0,Math.min(y+ph+10,r.bottom)-Math.max(y-10,r.top));
  const extra = guideVisible(extraTarget) ? guideRectangle(extraTarget) : null;
  const projected = (r,element) => {
    const shift = r?.fixedToViewport || element?.closest('.site-header') ? 0 : placementMemory?.scrollShift || 0;
    return r && {...r,top:r.top-shift,bottom:r.bottom-shift};
  };
  const destination = projected(rect,target), destinationExtra = projected(extra,extraTarget);
  const placement = destination && destinationExtra ? {left:Math.min(destination.left,destinationExtra.left),top:Math.min(destination.top,destinationExtra.top),right:Math.max(destination.right,destinationExtra.right),bottom:Math.max(destination.bottom,destinationExtra.bottom)} : destination;
  if (contextTarget) {
    const maximum = Math.max(110,bounds.bottom-bounds.top);
    // Apply one final height only. Temporarily expanding a flex explanation
    // would reset its native scroll position on every scroll/layout event.
    // Use the space below the actual navigation, not a half-screen cap or
    // the leftover space below a tall target. Those can clip short prose.
    panel.style.maxHeight = maximum+'px'; ph = panel.getBoundingClientRect().height;
  }
  const bottomRight = [bounds.right-pw,bounds.bottom-ph];
  const candidates = placement ? [[placement.right+gap,placement.top],[placement.left-pw-gap,placement.top],[placement.left,placement.bottom+gap],[placement.left,placement.top-ph-gap],bottomRight,[bounds.left,bounds.top]] : [bottomRight];
  if (contextControls.length) candidates.push([bounds.right-pw,bounds.top]);
  if (panel.dataset.guideAlign === 'right') candidates.unshift([bounds.right-pw,bounds.top]);
  if (panel.dataset.guideAlign === 'bottom-right' && width>800) candidates.unshift([bounds.right-pw,bounds.bottom-ph]);
  const outlined = [...rects,...(contextRect ? [contextRect] : [])];
  // A full section can exceed a phone screen. Keep its heading visible above
  // the prompt while the reader scrolls through the highlighted content.
  const tallSection = placement && placement.bottom-placement.top > bounds.bottom-bounds.top && placement.left-bounds.left < pw+gap && bounds.right-placement.right < pw+gap;
  const lockedCandidate = placement && placementMemory?.locked && Number.isInteger(placementMemory.candidate) && placementMemory.candidate < candidates.length ? placementMemory.candidate : tallSection ? candidates.indexOf(bottomRight) : null;
  let best;
  for (const [index,[rawX,rawY]] of candidates.entries()) {
    if (lockedCandidate !== null && index !== lockedCandidate) continue;
    const x = clamp(rawX,bounds.left,bounds.right-pw), y = clamp(rawY,bounds.top,bounds.bottom-ph);
    const contextOcclusion = contextControls.reduce((sum,r) => sum+overlap(x,y,projected(r)),0);
    const score = outlined.reduce((sum,r) => sum+overlap(x,y,projected(r)),0)*1000 + Math.abs(x-rawX)+Math.abs(y-rawY)+index*60;
    if (!best || contextOcclusion < best.contextOcclusion || contextOcclusion === best.contextOcclusion && score < best.score) best = {x,y,score,index,contextOcclusion};
  }
  if (placementMemory && placement && !placementMemory.stationary && !placementMemory.fixed) placementMemory.candidate = best.index;
  if (placementMemory?.position && (placementMemory.fixed || placementMemory.manual || placementMemory.stationary && !rects.some(r => overlap(placementMemory.position.x,placementMemory.position.y,r) > 0))) {
    // Follow the page with the spotlight, while keeping the explanation in
    // viewport coordinates. Only clamp it if the available space changes.
    best.x = clamp(placementMemory.position.x,bounds.left,bounds.right-pw);
    best.y = placementMemory.preparing ? Math.max(bounds.top,placementMemory.position.y) : clamp(placementMemory.position.y,bounds.top,bounds.bottom-ph);
  }
  // Make room below the complete highlighted group, including a prompt preview.
  // Moving the scroll container preserves focus and the native control sizes.
  const modal = target?.closest('dialog');
  if (!adjusted && modal?.open && placement && rects.some(r => overlap(best.x,best.y,r) > 0)) {
    const frame = modal.getBoundingClientRect(), floor = Math.max(vy+edge,frame.top+12), ceiling = Math.min(vy+height-edge,frame.bottom-12);
    const h = placement.bottom-placement.top, maximum = Math.max(0,modal.scrollHeight-modal.clientHeight), before = modal.scrollTop;
    if (h+ph+gap <= ceiling-floor) {
      const options = [floor,ceiling-h].map(wanted => {
        const scroll = clamp(before+placement.top-wanted,0,maximum), y = placement.top-(scroll-before);
        const clipped = Math.max(0,floor-y)+Math.max(0,y+h-ceiling);
        const shortage = Math.min(Math.max(0,ph+gap-y+floor),Math.max(0,ph+gap-ceiling+y+h));
        return {scroll,score:clipped*1000+shortage*100+Math.abs(scroll-before)};
      }).sort((a,b) => a.score-b.score);
      modal.scrollTop = options[0].scroll;
      if (Math.abs(modal.scrollTop-before) > 1) return positionGuide({panel,overlay,target,extraTarget,minimized,adjusted:true});
    }
  }
  if (!adjusted && placement && !target?.closest('.site-header') && best.x < placement.right && best.x+pw > placement.left) {
    const shift = best.y >= placement.top ? Math.max(0,placement.bottom+gap-best.y) : Math.min(0,placement.top-gap-best.y-ph);
    const frame = modal?.open ? modal.getBoundingClientRect() : null;
    const floor = frame ? Math.max(vy+edge,frame.top+12) : bounds.top, ceiling = frame ? Math.min(vy+height-edge,frame.bottom-12) : bounds.bottom;
    const active = editing ? focused.getBoundingClientRect() : null;
    if (shift > 0 && placement.top-shift >= floor && (!active || active.top-shift >= floor) ||
        shift < 0 && placement.bottom-shift <= ceiling && (!active || active.bottom-shift <= ceiling)) {
      const before = modal?.open ? modal.scrollTop : window.scrollY;
      if (modal?.open) modal.scrollTop += shift; else window.scrollBy?.({top:shift,behavior:'instant'});
      const after = modal?.open ? modal.scrollTop : window.scrollY;
      if (Math.abs(after-before) > 1) return positionGuide({panel,overlay,target,extraTarget,minimized,adjusted:true});
    }
  }
  panel.style.left = best.x + 'px'; panel.style.top = best.y + 'px';
  if (placementMemory) placementMemory.position = {x:best.x,y:best.y};
  // CSS percentages exclude a desktop scrollbar; innerWidth includes it.
  // Match the SVG's actual viewport so its user units remain screen pixels.
  const svgBox = overlay.getBoundingClientRect(), fullWidth = svgBox.width, fullHeight = svgBox.height;
  overlay.setAttribute('viewBox',`0 0 ${fullWidth} ${fullHeight}`);
  // Page content scrolls behind the sticky header. Its cutout, outline and
  // connector must disappear there too; a tour of the header itself can use it.
  const clipTop = overPage && !elements.some(element => element.closest('.site-header')) ? headerBottom : vy;
  const visibleArea = overlay.querySelector('.guide-visible-area');
  visibleArea.setAttribute('x',0); visibleArea.setAttribute('y',clipTop);
  visibleArea.setAttribute('width',fullWidth); visibleArea.setAttribute('height',Math.max(0,Math.min(fullHeight,vy+height)-clipTop));
  const mask = overlay.querySelector('mask'); mask.setAttribute('width',fullWidth); mask.setAttribute('height',fullHeight);
  overlay.querySelector('.guide-veil').setAttribute('d',`M0,0H${fullWidth}V${fullHeight}H0Z`);
  // A luminance mask unions overlapping holes without expanding their bounds.
  const outlines = outlined.map(r => roundedGuideRectangle(r)).join(' ');
  overlay.querySelector('.guide-cutouts').setAttribute('d',outlines);
  overlay.querySelector('.guide-ring').setAttribute('d',outlines);
  const paintedBox = panel.getBoundingClientRect(), painted = {x:paintedBox.left,y:paintedBox.top};
  if (rect && extra) {
    const distance = r => Math.hypot(Math.max(r.left-painted.x-pw,painted.x-r.right,0),Math.max(r.top-painted.y-ph,painted.y-r.bottom,0));
    if (distance(extra) < distance(rect)) rect = extra;
  }
  let lead = '', arrow = '';
  if (rect && rect.bottom > clipTop && rect.top < vy+height && rect.right > vx && rect.left < vx+width) {
    let sx,sy,ex,ey,dx=0,dy=0;
    const middleX = (rect.left+rect.right)/2, middleY = (rect.top+rect.bottom)/2;
    if (painted.x >= rect.right+12 || painted.x+pw <= rect.left-12) {
      dx = painted.x >= rect.right+12 ? -1 : 1;
      sx = dx < 0 ? painted.x : painted.x+pw; sy = clamp(middleY,painted.y+26,painted.y+ph-26);
      ex = dx < 0 ? rect.right+7 : rect.left-7; ey = clamp(sy,rect.top+Math.min(12,rect.height/2),rect.bottom-Math.min(12,rect.height/2));
      const bend = Math.abs(ex-sx)*.45;
      lead = `M${sx},${sy}C${sx+dx*bend},${sy} ${ex-dx*bend},${ey} ${ex},${ey}`;
    } else if (painted.y >= rect.bottom+12 || painted.y+ph <= rect.top-12) {
      dy = painted.y >= rect.bottom+12 ? -1 : 1;
      sx = clamp(middleX,painted.x+26,painted.x+pw-26); sy = dy < 0 ? painted.y : painted.y+ph;
      ex = clamp(sx,rect.left+Math.min(12,rect.width/2),rect.right-Math.min(12,rect.width/2)); ey = dy < 0 ? rect.bottom+7 : rect.top-7;
      const bend = Math.abs(ey-sy)*.45;
      lead = `M${sx},${sy}C${sx},${sy+dy*bend} ${ex},${ey-dy*bend} ${ex},${ey}`;
    }
    if (lead) arrow = dx ? `M${ex-dx*7},${ey-4}L${ex},${ey}L${ex-dx*7},${ey+4}` : `M${ex-4},${ey-dy*7}L${ex},${ey}L${ex+4},${ey-dy*7}`;
  }
  overlay.querySelector('.guide-lead').setAttribute('d',lead); overlay.querySelector('.guide-arrow').setAttribute('d',arrow);
  return {overlap:outlined.reduce((sum,r) => sum+overlap(best.x,best.y,projected(r)),0)};
}

function renderLiveGuide() {
  const panel = liveGuidePanel;
  if (!panel) return;
  if (!hasAccess() || !state.user || liveGuide && liveGuide.owner !== state.user.id) { if (liveGuide) endLiveGuide(); return; }
  if (orientationSuspended || challengeStartDialog.open) return;
  if (pointsHelpDialog.open) { panel.hidden = true; liveGuideOverlay?.setAttribute('hidden',''); return; }
  if (state.screen === 'home') {
    panel.hidden = true; liveGuideOverlay?.setAttribute('hidden','');
    liveGuideHighlight?.classList.remove('guide-target'); liveGuideHighlight = null;
    // Home never resumes a saved walkthrough. Explicit start actions create a
    // fresh presentation; existing server instances remain available normally.
    if (!liveGuide) { try { window.sessionStorage?.removeItem(LIVE_GUIDE_STORAGE); } catch {} }
    return;
  }
  restoreLiveGuide();
  const guide = liveGuide;
  if (!guide) return;
  // Follow real navigation during the introduction. No challenge is issued
  // until the participant explicitly requests it on the challenge page.
  if (guide.introPhase === 'catalogue' && state.screen === 'overview') {
    const scheme = selectedScheme(), first = scheme && orderedProfiles(scheme)[0];
    if (first) { guide.schemeId = scheme.id; guide.schemeVersion = String(scheme.version); guide.profileId = profileId(first); guide.introPhase = 'overview'; saveLiveGuide(); }
  }
  const sameScheme = state.schemeId === guide.schemeId && state.schemeVersion === guide.schemeVersion;
  if (guide.introPhase === 'overview' && sameScheme && state.screen === 'scheme' && state.view === 'challenge') { guide.introPhase = 'stage'; saveLiveGuide(); }
  if (guide.introPhase === 'stage' && sameScheme && state.screen === 'scheme' && state.view === 'challenge' && state.profile) {
    if (guide.profileId !== profileId()) { guide.profileId = profileId(); guide.challengeId = null; guide.challengeSnapshot = null; saveLiveGuide(); }
  }
  const introductoryPage = guide.introPhase === 'catalogue' && state.screen === 'catalogue' || guide.introPhase === 'overview' && state.screen === 'overview' && sameScheme;
  if (guide.kind === 'challenge' && guide.intro && guide.schemeId && !introductoryPage && !(state.screen === 'scheme' && state.view === 'challenge' && sameScheme && profileId() === guide.profileId)) {
    panel.hidden = true; liveGuideOverlay?.setAttribute('hidden','');
    liveGuideHighlight?.classList.remove('guide-target'); liveGuideHighlight = null;
    return;
  }
  const refreshingChallenge = guide.kind === 'challenge' && state.challengeLoading && guide.challengeId && state.screen === 'scheme' && state.view === 'challenge' && state.schemeId === guide.schemeId && state.schemeVersion === guide.schemeVersion && profileId() === guide.profileId;
  if (refreshingChallenge && liveGuideCurrentView && !panel.hidden && !submissionDialog.open) {
    panel.setAttribute('aria-busy','true');
    for (const control of panel.querySelectorAll('.guide-next,.guide-back')) control.disabled = true;
    if (!guideVisible(liveGuideHighlight)) liveGuideOverlay?.setAttribute('hidden','');
    return;
  }
  panel.setAttribute('aria-busy','false');
  if (!liveGuideMinimized || state.screen !== 'home') setHomeFeatureLink(null);
  let view;
    if (guide.receipt) view = {step:4, done:true, title:guide.receipt.label, copy:guide.kind === 'note' ? 'Publication was requested for this revision. Check its status on the note.' : guide.kind === 'scheme' ? guide.note?.status === 'approved' ? 'This revision was submitted for review. The decision comes separately.' : 'Publication screening comes first. If it passes, this exact revision enters scheme review.' : 'Your contribution was received. This receipt does not imply an award.', action:'View submission', run:() => { const route = guide.receipt.route; endLiveGuide(); navigateTop(route); }};
  else if (guide.kind === 'contribution') view = {step:0, title:'Follow an idea.', copy:'Choose a contribution to follow through to submission.', target:guideControl('[data-contribution="note"]'), action:'Write a note', run:() => { const target = guideControl('[data-contribution="note"]'); if (target) guideActivate(target); else navigateTop(guideRoute()); }};
  else if (guide.kind === 'challenge') view = liveChallengeView(guide);
  else if (guide.kind === 'bounty') view = liveBountyView(guide);
  else view = liveGuideNoteView(guide);
  if (guide.intro && guide.kind === 'challenge') {
    view = guide.introPhase ? {...view,step:['catalogue','overview','stage'].includes(guide.introPhase) ? view.step : Math.min(4,view.step+1),total:5} : {...view,step:Math.max(0,view.step-2),total:2};
  }
  view = reviewGuideField(guide,view);
  const dialogs = [...document.querySelectorAll('dialog')].filter(element => element.open);
  const dialog = dialogs[dialogs.length - 1];
  panel.classList.toggle('is-waiting',Boolean(view.waiting));
  panel.classList.toggle('is-minimized',liveGuideMinimized);
  const host = dialog || $('#guide-slot'), overlay = guideOverlay();
  if (panel.parentElement !== host) { panel.remove(); host.append(panel); }
  if (overlay && overlay.parentElement !== host) { overlay.remove(); host.prepend(overlay); }
  panel.hidden = false;
  if (!view.target || !guideVisible(view.target)) view.target = guideControl(workspaceSelector(state.screen) + ' h1') || guideControl('#account-handle');
  revealIntroTarget(guide,view);
  const targetChanged = liveGuideHighlight !== (view.target || null) || guide.extraTarget !== view.extraTarget;
  guide.extraTarget = view.extraTarget;
  if (targetChanged) {
    liveGuideHighlight?.classList.remove('guide-target'); liveGuideHighlight = view.target || null; liveGuideHighlight?.classList.add('guide-target');
    liveGuideResizeObserver?.disconnect(); liveGuideResizeObserver?.observe(panel);
    if (liveGuideHighlight) liveGuideResizeObserver?.observe(guideAnchor(liveGuideHighlight));
    if (guide.extraTarget) liveGuideResizeObserver?.observe(guide.extraTarget);
  }
  liveGuideCurrentView = view;
  const key = JSON.stringify([guide.kind, view.step, view.title, view.copy, view.action, view.secondary, Boolean(view.choices), Boolean(view.done)]);
  const changed = key !== liveGuideView;
  if (changed) {
    const hadView = Boolean(liveGuideView);
    const guideHadFocus = panel.contains?.(document.activeElement), focusedClass = document.activeElement?.classList;
    const nextFocus = focusedClass?.contains('guide-back') ? '.guide-back' : focusedClass?.contains('guide-hide') ? '.guide-hide' : '.guide-next';
    liveGuideView = key;
    const top = node('div', undefined, 'live-guide-top');
    top.append(node('p', view.done ? 'Submission recorded' : guide.kind === 'contribution' ? 'Choose a path' : (view.step + 1) + ' / ' + (view.total || (guide.kind === 'challenge' ? 6 : 5)), 'live-guide-progress'));
    const minimize = node('button', liveGuideMinimized ? 'Continue guide' : 'Hide guide', 'guide-hide'); minimize.type = 'button';
    minimize.setAttribute('aria-label',minimize.textContent);
    minimize.addEventListener('click', () => { liveGuideMinimized = !liveGuideMinimized; liveGuideView = ''; saveLiveGuide(); renderLiveGuide(); }); top.append(minimize);
    const leave = node('button','×','guide-close'); leave.type = 'button'; leave.setAttribute('aria-label','Exit guide'); leave.title = 'Exit guide'; leave.addEventListener('click',endLiveGuide); top.append(leave);
    const title = node('h2', view.title); title.id = 'live-guide-title';
    const copy = node('p', view.copy, 'live-guide-copy');
    const actions = node('div', undefined, 'live-guide-actions' + (view.choices ? ' is-choice' : ''));
    const action = node('button', view.action, 'button button-primary guide-next'); action.type = 'button'; action.addEventListener('click', () => { if (liveGuide === guide) liveGuideCurrentView?.run?.(); }); if (view.choices) actions.append(action);
    if (view.secondary) { const secondary = node('button', view.secondary, 'text-button'); secondary.type = 'button'; secondary.addEventListener('click', () => { if (liveGuide === guide) liveGuideCurrentView?.secondaryRun?.(); }); actions.append(secondary); }
    const navigation = node('div',undefined,'guide-navigation');
    const back = node('button','Back','text-button guide-back'); back.type = 'button'; back.addEventListener('click',() => { if (liveGuide === guide) liveGuideBackAction(guide,liveGuideCurrentView)?.(); });
    navigation.append(back);
    if (!view.choices) navigation.append(action);
    panel.replaceChildren(top,title,copy,...(view.choices || view.secondary ? [actions] : []),navigation);
    if (guideHadFocus) panel.querySelector(nextFocus)?.focus({preventScroll:true});
    liveGuideTransition?.cancel(); liveGuideTransition = null;
    if (hadView && !liveGuideMinimized && !window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches) liveGuideTransition = title.animate?.([{opacity:.6,transform:'translateY(3px)'},{opacity:1,transform:'translateY(0)'}],{duration:120,easing:'ease-out'}) || null;
    overlay?.classList.remove('guide-arrive');
    // Read-only layout; no focus transfer or form changes while typing.
    if (overlay?.getBoundingClientRect) { void overlay.getBoundingClientRect(); overlay.classList.add('guide-arrive'); }
    const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName) && !document.activeElement?.closest?.('#participation-guide');
    const rect = view.target?.getBoundingClientRect?.();
    if (rect && view.target.closest('dialog')?.open && !typing && !liveGuideMinimized && (rect.top < 24 || rect.bottom > window.innerHeight - 24)) view.target.scrollIntoView?.({block:'center', behavior:'instant'});
  }
  panel.querySelector('.guide-next').disabled = Boolean(view.disabled);
  panel.querySelector('.guide-back').disabled = !liveGuideBackAction(guide,view);
  positionLiveGuide(); scheduleGuidePosition();
  void pollLiveGuide();
}
document.addEventListener('input', () => { if (liveGuide) setTimeout(renderLiveGuide, 0); });
document.addEventListener('change', () => { if (liveGuide) setTimeout(renderLiveGuide, 0); });
document.addEventListener('click', () => { if (liveGuide) setTimeout(renderLiveGuide, 0); });
document.addEventListener('focusin', scheduleGuidePosition);
document.addEventListener('scroll', scheduleGuidePosition, true);
window.addEventListener('resize', () => {
  if (liveGuide?.kind === 'challenge' && liveGuideCurrentView && !liveGuideMinimized && !/^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName)) { delete liveGuide.introRevealTarget; revealIntroTarget(liveGuide,liveGuideCurrentView); }
  const rect = liveGuideHighlight?.getBoundingClientRect?.();
  if (rect && !/^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName) && (rect.bottom < 24 || rect.top > window.innerHeight - 24)) liveGuideHighlight.scrollIntoView?.({block:'center', behavior:'instant'});
  scheduleGuidePosition();
});
window.visualViewport?.addEventListener('resize', scheduleGuidePosition);
window.visualViewport?.addEventListener('scroll', scheduleGuidePosition);
$('#download-button').addEventListener('click',event => {
  if (liveGuide?.kind === 'challenge' && liveGuide.challengeId === state.challenge?.id && liveGuide.approach === 'manual') {
    event.preventDefault(); void downloadGuidedInputs(liveGuide);
  }
});
$('#submission-dialog').addEventListener('focusin',event => {
  if (liveGuide?.kind !== 'challenge' || !submissionDialog.open || !state.submissionChallenge || event.target.closest?.('#participation-guide')) return;
  if (challengeGuideFields(state.submissionChallenge).some(field => field.id === event.target.id)) {
    liveGuide.formRevision = state.submissionFormRevision; liveGuide.formField = event.target.id; renderLiveGuide();
  }
});
$('#submission-dialog').addEventListener('close',() => { if (liveGuide?.kind === 'challenge') { liveGuideView = ''; renderLiveGuide(); } });
setInterval(() => {
  renderLiveGuide(); void pollChallengeStatus(); void pollWatchedChallenges();
  if (!document.hidden && !documentRetired && accountPointsAt && Date.now()-accountPointsAt >= 15000) void loadAccountPoints({refresh:true});
}, 1000);

function askChallengeGuide(trigger, scheme = null, profile = null) {
  if (!hasAccess() || !state.user || documentRetired || !scheme || !profile || !['home','catalogue'].includes(state.screen) || [...document.querySelectorAll('dialog')].some(dialog => dialog.open)) return;
  challengeStartChoice = {owner:state.user.id,csrf:state.csrf,epoch:documentEpoch,
    route:schemeRoute(scheme,profile,'challenge'),description:scheme.name+' · '+profileLabel(profile,scheme),
    selection:{schemeId:scheme.id,schemeVersion:String(scheme.version),profileId:profileId(profile)}};
  setHomeFeatureLink(null); endLiveGuide();
  navigateTop(challengeStartChoice.route);
}
function showChallengeStartChoice() {
  const choice = challengeStartChoice;
  if (!choice || choice.opened) return;
  if (!hasAccess() || state.user?.id !== choice.owner || state.csrf !== choice.csrf || !ownsDocument(choice.epoch) || window.location.hash !== choice.route) { challengeStartChoice = null; return; }
  if (state.screen !== 'scheme' || state.view !== 'challenge' || state.schemeId !== choice.selection.schemeId || state.schemeVersion !== choice.selection.schemeVersion || profileId() !== choice.selection.profileId || $('#workspace').hidden) return;
  if ([...document.querySelectorAll('dialog')].some(dialog => dialog.open)) { challengeStartChoice = null; return; }
  choice.opened = true; setText('#challenge-start-description',choice.description); $('#challenge-start-description').hidden = false;
  openDialog(challengeStartDialog,$('#workspace'));
  $('#challenge-start-guided').focus({preventScroll:true});
}
function chooseChallengeGuide(guided) {
  const choice = challengeStartChoice;
  if (!choice || !challengeStartDialog.open || !hasAccess() || state.user?.id !== choice.owner || state.csrf !== choice.csrf ||
      !ownsDocument(choice.epoch) || window.location.hash !== choice.route) { challengeStartDialog.close(); return; }
  challengeStartDialog.close(); challengeStartChoice = null;
  if (guided) startLiveGuide('challenge',{...choice.selection,intro:true,challengeStep:'intro'}); else endLiveGuide();
}
$('#challenge-start-guided').addEventListener('click',() => chooseChallengeGuide(true));
$('#challenge-start-own').addEventListener('click',() => chooseChallengeGuide(false));
function renderHomeAccount() {
  const member = hasAccess() && Boolean(state.user);
  $('#home-workspace').classList.toggle('is-member', member);
  $('#home-get-started').hidden = !member;
  $('#home-agent-entry').hidden = !member;
  $('#home-bounty-invitation').hidden = !member || !bountyFeatureAvailable();
  if (!member) { guidedChallengeApproach = null; $('#home-guide-content').replaceChildren(); endLiveGuide(); }
  if (member) renderLiveGuide();
}
let homeHighlights = null, homeHighlightsLoad = null, homeHighlightsEpoch = 0, homeIntroEpoch = 0;
async function startGettingStarted() {
  if (!hasAccess() || !state.user || documentRetired || $('#home-get-started').disabled) return;
  const epoch = ++homeIntroEpoch, account = state.user.id, csrf = state.csrf, lifecycle = documentEpoch, route = window.location.hash;
  const current = () => epoch === homeIntroEpoch && ownsDocument(lifecycle) && hasAccess() && state.user?.id === account && state.csrf === csrf && window.location.hash === route;
  newcomerOrientation?.cancel(); endLiveGuide(); closePrimaryNavigation();
  $('#home-intro-status').hidden = true;
  if (!state.catalogueLoaded) {
    // Reuse the home page's pending read. A still-loading catalogue is not
    // evidence that the fixed tour example is unavailable.
    $('#home-get-started').disabled = true; $('#home-get-started').setAttribute('aria-busy','true');
    try {
      if (!await loadAuthorizedCatalogue()) {
        if (current()) throw new Error('Catalogue unavailable');
        return;
      }
    } catch (_) {
      if (current()) {
        $('#home-intro-status').textContent = 'The scheme catalogue could not be loaded. Try Getting started again.';
        $('#home-intro-status').hidden = false;
      }
      return;
    } finally {
      if (epoch === homeIntroEpoch) { $('#home-get-started').disabled = false; $('#home-get-started').setAttribute('aria-busy','false'); }
    }
  }
  if (!current()) return;
  newcomerOrientation?.startJourney();
}
$('#home-get-started').addEventListener('click',startGettingStarted);
function clearHomeHighlights() {
  closeHomeFeatureHint();
  homeIntroEpoch++;
  weeklyPersonalEpoch++; weeklyPersonalProgress = null; weeklyPersonalLoad = null;
  $('#home-get-started').disabled = false; $('#home-get-started').setAttribute('aria-busy','false');
  $('#home-intro-status').hidden = true; $('#home-intro-status').textContent = '';
  homeHighlights = null; homeHighlightsLoad = null; homeHighlightsEpoch++;
  setHomeFeatureLink(null);
  for (const id of ['#home-featured-challenge','#home-bounty-list']) $(id).replaceChildren();
}
function featuredHomeScheme(timestamp = now()) {
  // Home and Schemes share one editorial pick. Portable catalogues can
  // omit MinRank. Never link to a release that cannot issue challenges.
  const eligible = id => state.schemes.find(scheme => scheme.id === id &&
    orderedProfiles(scheme).length && !generationUnavailable(scheme));
  return eligible('mr39') || eligible('frodokem') || null;
}
let weeklyPersonalProgress = null, weeklyPersonalLoad = null, weeklyPersonalEpoch = 0;
// Feature explanations live in the top layer so the cards' clipping and
// decorative effects cannot hide them. Links keep their normal click behavior.
let homeFeatureHint = null;
function closeHomeFeatureHint() {
  if (homeFeatureHint?.tip.matches(':popover-open')) homeFeatureHint.tip.hidePopover();
  homeFeatureHint = null;
}
for (const [areaSelector, anchorSelector, tipSelector] of [
  ['.home-propose-bounty','.home-propose-bounty','#home-propose-bounty-hint'],
  ['#home-weekly','.home-feature-explain','#home-challenge-hint']
]) {
  const area = $(areaSelector), tip = $(tipSelector);
  const anchor = area?.matches(anchorSelector) ? area : area?.querySelector(anchorSelector);
  // A rolling release may pair this script with the preceding HTML shell.
  if (!anchor || !tip) continue;
  let dismissed = false;
  const show = () => {
    if (dismissed || !tip.showPopover || !guideVisible(anchor)) return;
    if (homeFeatureHint?.tip === tip) return;
    closeHomeFeatureHint(); closeWeeklyRewardTooltip();
    tip.showPopover(); homeFeatureHint = {area,anchor,tip,show,dismiss:()=>{dismissed=true;}};
    const box = tip.getBoundingClientRect(), target = anchor.getBoundingClientRect(), edge = 12;
    const floor = ($('.site-header')?.getBoundingClientRect().bottom || 0)+edge;
    tip.style.left = Math.max(edge,Math.min(innerWidth-box.width-edge,target.left))+'px';
    const above = target.top-box.height-8, below = target.bottom+8;
    const placement = anchor.classList.contains('home-propose-bounty') && below+box.height <= innerHeight-edge
      ? below : above >= floor ? above : below;
    tip.style.top = Math.max(floor,Math.min(innerHeight-box.height-edge,placement))+'px';
  };
  anchor.addEventListener('pointerenter',event=>{if(event.pointerType !== 'touch'){dismissed=false;show();}});
  anchor.addEventListener('pointerleave',event=>{
    if(event.pointerType === 'touch')return;
    dismissed=true;
    if(homeFeatureHint?.tip === tip)closeHomeFeatureHint();
  });
  anchor.addEventListener('focus',()=>{
    dismissed=false;show();
    // Keyboard focus can scroll an off-screen title after the focus callback.
    requestAnimationFrame(()=>{if(document.activeElement===anchor)show();});
  });
  anchor.addEventListener('blur',()=>{dismissed=false;closeHomeFeatureHint();});
  if (anchor.tagName === 'BUTTON') anchor.addEventListener('click',()=>{dismissed=false;show();});
}
document.addEventListener('keydown',event=>{
  if (event.key === 'Escape' && homeFeatureHint) {homeFeatureHint.dismiss();closeHomeFeatureHint();}
});
document.addEventListener('pointerdown',event=>{
  if (homeFeatureHint && !homeFeatureHint.tip.contains(event.target) && event.target !== homeFeatureHint.anchor) closeHomeFeatureHint();
},true);
for (const type of ['scroll','resize']) window.addEventListener(type,()=>{
  const hint=homeFeatureHint; closeHomeFeatureHint();
  if (hint && (document.activeElement===hint.anchor || hint.anchor.matches(':hover'))) requestAnimationFrame(()=>{
    if(document.activeElement===hint.anchor || hint.anchor.matches(':hover'))hint.show();
  });
},true);
for (const type of ['hashchange','pagehide']) window.addEventListener(type,closeHomeFeatureHint,true);
let weeklyRewardTooltip = null;
function closeWeeklyRewardTooltip() {
  if (weeklyRewardTooltip?.explanation.matches(':popover-open')) weeklyRewardTooltip.explanation.hidePopover();
  weeklyRewardTooltip = null;
}
function positionWeeklyRewardTooltip(reward, explanation) {
  const anchor = reward.getBoundingClientRect(), box = explanation.getBoundingClientRect();
  const edge = 12, floor = ($('.site-header')?.getBoundingClientRect().bottom || 0)+edge;
  explanation.style.left = Math.max(edge,Math.min(window.innerWidth-box.width-edge,anchor.right-box.width))+'px';
  const below = anchor.bottom+10;
  explanation.style.top = Math.max(floor,Math.min(window.innerHeight-box.height-edge,below+box.height <= window.innerHeight-edge ? below : anchor.top-box.height-10))+'px';
}
function showWeeklyRewardTooltip(reward, explanation) {
  if (!reward.isConnected || !explanation.showPopover || !guideVisible(reward)) return;
  closeHomeFeatureHint();
  closeWeeklyRewardTooltip();
  explanation.showPopover(); weeklyRewardTooltip = {reward,explanation};
  positionWeeklyRewardTooltip(reward,explanation);
}
for (const type of ['scroll','resize']) window.addEventListener(type,() => {
  if (!weeklyRewardTooltip) return;
  closeWeeklyRewardTooltip();
},true);
for (const type of ['hashchange','pagehide']) window.addEventListener(type,closeWeeklyRewardTooltip,true);
document.addEventListener('keydown',event => { if (event.key === 'Escape') closeWeeklyRewardTooltip(); });
function weeklyPerson() {
  return weeklyPersonalProgress?.owner === state.user?.id && weeklyPersonalProgress?.csrf === state.csrf ? weeklyPersonalProgress.person : null;
}
function paintWeeklyProgress(card,scheme) {
  const profiles = orderedProfiles(scheme), named = namedParameters(scheme), person = weeklyPerson();
  const record = person?.records.find(row => row.scheme_id === scheme.id && String(row.scheme_version) === String(scheme.version));
  const best = record ? profiles.findIndex(row => profileId(row) === record.profile_id) : -1;
  const loading = !weeklyPersonalProgress || weeklyPersonalProgress.owner !== state.user?.id || Boolean(weeklyPersonalLoad);
  const label = card.querySelector('.weekly-personal-progress'), track = card.querySelector('.home-stage-track');
  label.textContent = person ? (named ? 'Your latest: ' : 'Your best: ')+(best < 0 ? 'no solves yet' : profileLabel(profiles[best],scheme)) : loading ? 'Your progress: —' : 'Your progress: unavailable';
  label.title = named ? 'Your latest verified solution in this release.' : 'Your highest verified solution in this release. The marker shows the community record.';
  const position = best+1;
  track.hidden = named;
  track.setAttribute('aria-busy',String(loading));
  if (person) track.setAttribute('aria-valuenow',position); else track.removeAttribute('aria-valuenow');
  track.setAttribute('aria-valuetext',label.textContent);
  card.querySelector('.home-stage-fill').style.width = person ? (100*position/profiles.length)+'%' : '0%';
  const reward = card.querySelector('.weekly-reward');
  const enrolled = state.recoveryScoring?.enrolled_releases.some(row => row.id === scheme.id && row.version === String(scheme.version));
  const frontier = Number(card.dataset.frontier);
  const available = enrolled && frontier < profiles.length-1;
  const stamp = JSON.stringify([available,state.recoveryScoring?.record_advance_points]);
  if (reward.dataset.stamp !== stamp) {
    if (weeklyRewardTooltip?.reward === reward) closeWeeklyRewardTooltip();
    reward.onpointerenter = reward.onpointerleave = card.onfocus = card.onblur = card.onpointerdown = null;
    reward.dataset.stamp = stamp; reward.replaceChildren(); card.removeAttribute('aria-describedby');
    if (available) {
      const points = node('span',undefined,'points-badge weekly-points '+(card.classList.contains('catalogue-weekly-card') ? 'catalogue-weekly-points' : 'home-weekly-points'));
      points.append(node('strong',pointAmount(state.recoveryScoring.record_advance_points)),node('span','points'));
      const explanation = node('span','Each eligible community-record advance earns '+state.recoveryScoring.record_advance_points+' points.','weekly-reward-caption');
      explanation.id = (card.classList.contains('catalogue-weekly-card') ? 'catalogue' : 'home')+'-weekly-reward-explanation'; explanation.setAttribute('role','tooltip');
      explanation.setAttribute('popover','manual');
      reward.onpointerenter = event => { if (event.pointerType !== 'touch') showWeeklyRewardTooltip(reward,explanation); };
      reward.onpointerleave = closeWeeklyRewardTooltip;
      // The whole card navigates. Its accessible description includes the
      // reward, but focusing or tapping it must never open a points popover.
      card.onpointerdown = closeWeeklyRewardTooltip;
      points.setAttribute('aria-label',state.recoveryScoring.record_advance_points+' points'); card.setAttribute('aria-describedby',explanation.id);
      reward.append(points,explanation);
    }
  }
}
function refreshWeeklyCards() {
  for (const card of document.querySelectorAll('[data-weekly-scheme]')) {
    const scheme = state.schemes.find(row => row.id === card.dataset.weeklyScheme && String(row.version) === card.dataset.weeklyVersion);
    if (scheme) paintWeeklyProgress(card,scheme);
  }
}
async function loadWeeklyPersonalProgress() {
  if (!hasAccess() || !state.user || documentRetired || weeklyPersonalLoad || weeklyPersonalProgress?.owner === state.user.id && weeklyPersonalProgress.csrf === state.csrf && Date.now()-weeklyPersonalProgress.at < 60000) return;
  const owner = state.user.id, handle = state.user.handle, csrf = state.csrf, epoch = ++weeklyPersonalEpoch, lifecycle = documentEpoch;
  const current = () => ownsDocument(lifecycle) && hasAccess() && state.user?.id === owner && state.csrf === csrf && epoch === weeklyPersonalEpoch;
  const task = (async () => {
    try {
      const data = await readAgain('person:'+handle.toLowerCase(),'/api/people/'+encodeURIComponent(handle)+'?include_milestones=false');
      if (!current()) return;
      if (!data?.person || data.person.handle?.toLowerCase() !== handle.toLowerCase() || !Array.isArray(data.person.records) || data.person.records.some(row => !row || typeof row.scheme_id !== 'string' || typeof row.profile_id !== 'string')) throw Error('Personal progress unavailable.');
      rememberWarmRead('person:'+handle.toLowerCase(), data, data.person);
      weeklyPersonalProgress = {owner,csrf,person:data.person,at:Date.now()};
      if (data.person.records.some(record => { const scheme = state.schemes.find(row => row.id === record.scheme_id && String(row.version) === String(record.scheme_version)); if (!scheme) return false; const profiles = orderedProfiles(scheme); return profiles.findIndex(row => profileId(row) === record.profile_id) > profiles.findIndex(row => profileId(row) === scheme.largest_recovered_profile_id); })) void refreshProfiles({background:true}).catch(() => {});
    } catch {
      if (current()) weeklyPersonalProgress = {owner,csrf,person:null,at:Date.now()};
    } finally { if (current()) { weeklyPersonalLoad = null; refreshWeeklyCards(); } }
  })();
  weeklyPersonalLoad = task;
  try { await task; } finally { if (weeklyPersonalLoad === task) weeklyPersonalLoad = null; }
}
function attachWeeklyStageExplorer(link, track, scheme, profiles, initial) {
  if (namedParameters(scheme) || !profiles.length) return;
  let selected = null;
  const initialIndex = profiles.indexOf(initial);
  const cursor = node('span',undefined,'weekly-stage-cursor'); cursor.setAttribute('aria-hidden','true');
  const preview = node('span',undefined,'weekly-stage-preview'); preview.setAttribute('aria-hidden','true');
  track.append(cursor,preview); track.classList.add('is-interactive');
  link.setAttribute('aria-keyshortcuts','ArrowLeft ArrowRight Home End');
  const choose = index => {
    selected = index;
    const profile = profiles[index ?? initialIndex], label = profileLabel(profile,scheme);
    link.href = schemeRoute(scheme,profile,'challenge');
    link.setAttribute('aria-label',scheme.name+' — try '+label+'. Use arrow keys to choose a level, then Enter to open.');
    cursor.hidden = preview.hidden = index === null;
    if (index !== null) {
      const position = 100*(index+1)/profiles.length;
      cursor.style.left = position+'%'; preview.style.left = 'clamp(42px, '+position+'%, calc(100% - 42px))';
      preview.textContent = label;
    }
  };
  const pointerIndex = event => {
    const box = track.getBoundingClientRect();
    return Math.max(0,Math.min(profiles.length-1,Math.round((event.clientX-box.left)/box.width*profiles.length)-1));
  };
  track.addEventListener('pointermove',event => { if (event.pointerType !== 'touch') choose(pointerIndex(event)); });
  track.addEventListener('pointerdown',event => { if (!event.button) choose(pointerIndex(event)); });
  track.addEventListener('pointerleave',event => { if (event.pointerType !== 'touch') choose(null); });
  // Other parts of the card keep their original next-challenge destination.
  link.addEventListener('pointerdown',event => { if (!track.contains(event.target)) choose(null); });
  link.addEventListener('keydown',event => {
    if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
    const position = selected ?? initialIndex;
    const next = {ArrowLeft:position-1,ArrowRight:position+1,Home:0,End:profiles.length-1};
    if (!(event.key in next)) return;
    event.preventDefault(); closeWeeklyRewardTooltip();
    choose(Math.max(0,Math.min(profiles.length-1,next[event.key])));
  });
  link.addEventListener('blur',() => choose(null));
  choose(null);
}
function createWeeklyChallengeCard(scheme, {compact = false} = {}) {
  const profiles = orderedProfiles(scheme), recovered = new Set(recoveredProfileIds(scheme));
  const frontier = Math.max(-1,profiles.findIndex(item => profileId(item) === scheme.largest_recovered_profile_id),...profiles.map((item,index) => recovered.has(profileId(item)) ? index : -1));
  const profile = profiles[frontier+1] || (exactProfileRecords(scheme) && profiles.find(item => !recovered.has(profileId(item)))) || profiles[0];
  const link = node('a',undefined,'weekly-challenge-card '+(compact ? 'catalogue-weekly-card' : 'home-weekly-card'));
  link.dataset.weeklyScheme = scheme.id; link.dataset.weeklyVersion = String(scheme.version); link.dataset.frontier = frontier;
  link.href = schemeRoute(scheme,profile,'challenge');
  link.addEventListener('click',event => {
    closeWeeklyRewardTooltip();
    if (event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault(); endLiveGuide(); navigateTop(link.getAttribute('href'));
  });
  const art = document.createElementNS('http://www.w3.org/2000/svg','svg'); art.setAttribute('viewBox','0 0 180 180'); art.setAttribute('class','home-weekly-art'); art.setAttribute('aria-hidden','true');
  for (const radius of [34,59,82]) { const circle = document.createElementNS('http://www.w3.org/2000/svg','circle'); circle.setAttribute('cx','90'); circle.setAttribute('cy','90'); circle.setAttribute('r',radius); art.append(circle); }
  for (const [x,y,r] of [[90,90,7],[90,8,5],[141,120,5],[62,71,4]]) { const dot = document.createElementNS('http://www.w3.org/2000/svg','circle'); dot.setAttribute('cx',x); dot.setAttribute('cy',y); dot.setAttribute('r',r); dot.setAttribute('class','home-orbit-dot'); art.append(dot); }
  link.append(art);
  const heading = node('div',undefined,'home-weekly-top'), copy = node('div',undefined,'weekly-target-copy');
  if (compact) { const label = node('span','Challenge of the week','catalogue-weekly-label'); const icon = $('#home-weekly-title svg')?.cloneNode(true); if (icon) label.prepend(icon); copy.append(label); }
  else copy.append(node('span','Scheme','weekly-scheme-label'));
  copy.append(node('h3',scheme.name)); heading.append(copy,node('div',undefined,'weekly-reward')); link.append(heading);
  const progress = node('div',undefined,'home-stage-progress'), labels = node('div',undefined,'home-stage-labels');
  const community = node('span',namedParameters(scheme) ? 'Community: '+profiles.filter(item => recovered.has(profileId(item))).length+'/'+profiles.length+' sets solved' : 'Record: '+(frontier < 0 ? 'none yet' : profileLabel(profiles[frontier],scheme)),'home-community-progress');
  community.title = 'The highest level solved by anyone. Your own progress is shown separately.';
  labels.append(node('span','Your progress: —','weekly-personal-progress'),community);
  const track = node('div',undefined,'home-stage-track'); track.setAttribute('role','progressbar');
  track.setAttribute('aria-label','Your verified progress'); track.setAttribute('aria-valuemin','0'); track.setAttribute('aria-valuemax',profiles.length);
  const fill = node('span',undefined,'home-stage-fill'), marker = node('span',undefined,'home-stage-marker weekly-frontier-marker');
  marker.setAttribute('aria-hidden','true'); marker.title = community.textContent;
  marker.hidden = frontier < 0; marker.style.left = (100*(frontier+1)/profiles.length)+'%';
  track.append(fill,marker); progress.append(labels,track); link.append(progress);
  const action = node('span',undefined,'weekly-challenge-action'); action.append(node('span','Try challenge')); link.append(action);
  attachWeeklyStageExplorer(link,track,scheme,profiles,profile);
  paintWeeklyProgress(link,scheme); void loadWeeklyPersonalProgress();
  return link;
}
function renderCatalogueWeekly() {
  const host = $('#catalogue-weekly'), scheme = featuredHomeScheme();
  host.classList.remove('catalogue-weekly-pending'); host.removeAttribute('aria-hidden');
  host.hidden = !hasAccess() || !state.user || !scheme; host.replaceChildren();
  if (!host.hidden) host.append(createWeeklyChallengeCard(scheme,{compact:true}));
}
function renderHomeHighlights() {
  if (!hasAccess() || !state.user || !homeHighlights) return;
  const {schemes, bounties} = homeHighlights;
  const challenge = $('#home-featured-challenge'), list = $('#home-bounty-list');
  challenge.replaceChildren(); list.replaceChildren();
  for (const [target, result, label] of [[challenge,schemes,'Challenge unavailable.'],[list,bounties,'Bounties unavailable.']]) {
    target.setAttribute('aria-busy','false');
    if (result.status === 'rejected') {
      const retry = node('button','Try again','button button-small button-quiet home-highlight-retry'); retry.type = 'button'; retry.addEventListener('click',() => { void loadHomeHighlights({refresh:true}); });
      target.append(node('p',label,'home-highlight-status'),retry);
    }
  }
  if (schemes.status === 'fulfilled') {
    const scheme = featuredHomeScheme();
    if (scheme) {
      challenge.append(createWeeklyChallengeCard(scheme));
    } else challenge.append(node('p','No challenges available.','home-highlight-status'));
  }
  $('#home-bounties').hidden = !bountyFeatureAvailable();
  if (bounties.status === 'fulfilled' && bountyFeatureAvailable()) {
    const rows = [...bounties.value].sort((a,b) => b.reward_points - a.reward_points || a.id.localeCompare(b.id)).slice(0,3);
    for (const [index,bounty] of rows.entries()) {
      const link = node('a',undefined,'home-bounty'); link.href = '#bounties?' + new URLSearchParams({bounty:bounty.id, detail:'brief', from:'home'});
      const rank = node('span',String(index+1).padStart(2,'0'),'home-bounty-rank'); rank.setAttribute('aria-hidden','true');
      const copy = node('div',undefined,'home-bounty-copy'); copy.append(node('h3',bounty.title));
      if (bounty.status === 'frozen') copy.append(node('span','Under review','home-feature-label'));
      const points = node('span',undefined,'points-badge home-bounty-points'); points.append(node('strong',pointAmount(bounty.reward_points)),node('span','points'));
      points.setAttribute('aria-label',bounty.reward_points.toLocaleString('en-US')+' points');
      link.append(rank,copy,points); list.append(link);
    }
    if (!rows.length) list.append(node('p','No open bounties.','home-highlight-status'));
  }
  renderLiveGuide();
  if (homeLinkedFeature) setHomeFeatureLink(homeLinkedFeature);
}
async function loadHomeHighlights({refresh = false} = {}) {
  if (!hasAccess() || !state.user) return;
  if (homeHighlightsLoad) return homeHighlightsLoad;
  if (!refresh && homeHighlights && Date.now() - homeHighlights.at < 60000) { renderHomeHighlights(); return; }
  const account = state.user.id, csrf = state.csrf, epoch = ++homeHighlightsEpoch, lifecycle = documentEpoch;
  const current = () => ownsDocument(lifecycle) && hasAccess() && state.user?.id === account && state.csrf === csrf && epoch === homeHighlightsEpoch;
  for (const id of ['#home-featured-challenge','#home-bounty-list']) {
    $(id).setAttribute('aria-busy','true');
    if (!homeHighlights) { const frame = node('div',undefined,'home-highlight-frame'); frame.setAttribute('aria-hidden','true'); $(id).replaceChildren(frame); }
  }
  $('#home-bounties').hidden = !bountyFeatureAvailable();
  const task = (async () => {
    const results = await Promise.allSettled([
      state.catalogueLoaded ? Promise.resolve(true) : loadAuthorizedCatalogue().then(loaded => { if (!loaded) throw Error('Challenge unavailable.'); }),
      bountyFeatureAvailable() ? api('/api/bounties?status=open&sort=points-high&limit=3',undefined,{readRecovery:true}).then(data => {
        if (!Array.isArray(data.bounties) || data.bounties.length > 3 || data.bounties.some(row => typeof row.id !== 'string' || !/^[A-Za-z0-9_.-]{1,200}$/.test(row.id) || typeof row.title !== 'string' || !['open','frozen'].includes(row.status) || !Number.isSafeInteger(row.reward_points) || row.reward_points < 0)) throw Error('Bounties unavailable.');
        return data.bounties;
      }) : Promise.resolve([])
    ]);
    if (!current()) return;
    homeHighlights = {at:Date.now(),schemes:results[0],bounties:results[1]}; renderHomeHighlights();
  })();
  homeHighlightsLoad = task;
  try { await task; } finally { if (homeHighlightsLoad === task) homeHighlightsLoad = null; }
}
let homeLinkedFeature = null, homePinnedFeature = null, homeFeatureFrame = null, homeFeatureTime = 0;
// Keep a different, continuous path for each panel for this document's lifetime.
// Pointer position chooses a point on the path; nothing roams while idle.
const homeFeatureSpots = [...document.querySelectorAll('[data-home-feature]')].map(element => ({
  element, target: document.getElementById(element.getAttribute('aria-controls')),
  pointer: null, keyboard: false, x: null, y: null, u: .5, v: .5, strength: 0, phraseStrength: 0,
  path: {reverse: element.dataset.homeFeature === 'challenge', phase: Math.random() * Math.PI * 2,
    waves: 1.1 + Math.random() * .65, amplitude: .16 + Math.random() * .08, inset: .14 + Math.random() * .06}
}));
function setHomeFeatureLink(feature) {
  if (!feature) homePinnedFeature = null;
  homeLinkedFeature = feature && state.screen === 'home' ? feature : null;
  const root = $('#home-entry');
  if (homeLinkedFeature) root.setAttribute('data-preview',homeLinkedFeature); else root.removeAttribute('data-preview');
  for (const control of document.querySelectorAll('[data-home-feature]')) {
    control.setAttribute('aria-pressed',String(Boolean(homeLinkedFeature && homePinnedFeature === control.dataset.homeFeature)));
    control.classList.toggle('is-feature-source',control.dataset.homeFeature === homeLinkedFeature);
  }
  const target = homeLinkedFeature === 'challenge' ? guideControl('.home-weekly') : homeLinkedFeature === 'bounties' ? guideControl('#home-bounties') : null;
  for (const element of document.querySelectorAll('.is-feature-linked')) if (element !== target) element.classList.remove('is-feature-linked');
  target?.classList.add('is-feature-linked');
  requestHomeFeatureFrame();
}
function requestHomeFeatureFrame() {
  if (homeFeatureFrame === null && !documentRetired && window.requestAnimationFrame) homeFeatureFrame = window.requestAnimationFrame(animateHomeFeatures);
}
function animateHomeFeatures(time) {
  homeFeatureFrame = null;
  if (documentRetired) return;
  const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches;
  const elapsed = homeFeatureTime ? Math.min(time - homeFeatureTime, 32) : 16;
  const follow = reduced ? 1 : 1 - Math.exp(-elapsed / 145), fade = reduced ? 1 : 1 - Math.exp(-elapsed / 95);
  homeFeatureTime = time;
  let unsettled = false;
  for (const spot of homeFeatureSpots) {
    const active = homeLinkedFeature === spot.element.dataset.homeFeature && state.screen === 'home';
    if (!active && spot.strength === 0 && spot.phraseStrength === 0) continue;
    const box = spot.element.getBoundingClientRect();
    const clamp = value => Math.max(0, Math.min(1, value));
    const px = spot.pointer && !reduced ? clamp((spot.pointer.x - box.left) / box.width) : .5;
    const py = spot.pointer && !reduced ? clamp((spot.pointer.y - box.top) / box.height) : .5;
    const x = px * box.width, y = py * box.height, path = spot.path;
    const t = path.reverse ? 1 - px : px;
    const u = path.inset + (1 - path.inset * 2) * t;
    const v = .5 + Math.sin(t * Math.PI * path.waves + path.phase) * path.amplitude + (py - .5) * .16;
    const phrase = active && (spot.pointer || spot.keyboard || homePinnedFeature) ? 1 : 0;
    if (spot.x === null || spot.strength < .002) { spot.x = x; spot.y = y; spot.u = u; spot.v = v; }
    spot.x += (x - spot.x) * follow; spot.y += (y - spot.y) * follow;
    spot.u += (u - spot.u) * follow; spot.v += (v - spot.v) * follow;
    spot.strength += ((active ? 1 : 0) - spot.strength) * fade;
    spot.phraseStrength += (phrase - spot.phraseStrength) * fade;
    if (!active && spot.strength < .002) spot.strength = 0;
    if (!phrase && spot.phraseStrength < .002) spot.phraseStrength = 0;
    spot.element.style.setProperty('--phrase-x', spot.x.toFixed(2) + 'px');
    spot.element.style.setProperty('--phrase-y', spot.y.toFixed(2) + 'px');
    spot.element.style.setProperty('--phrase-strength', spot.phraseStrength.toFixed(4));
    spot.target?.style.setProperty('--preview-x', (spot.u * 100).toFixed(3) + '%');
    spot.target?.style.setProperty('--preview-y', (spot.v * 100).toFixed(3) + '%');
    spot.target?.style.setProperty('--preview-strength', spot.strength.toFixed(4));
    if (Math.abs((active ? 1 : 0) - spot.strength) > .001 || Math.abs(phrase - spot.phraseStrength) > .001 ||
        (active && (Math.hypot(x - spot.x, y - spot.y) > .1 || Math.hypot(u - spot.u, v - spot.v) > .0002))) unsettled = true;
  }
  if (unsettled) requestHomeFeatureFrame(); else homeFeatureTime = 0;
}
for (const link of document.querySelectorAll('[data-home-feature]')) {
  const spot = homeFeatureSpots.find(item => item.element === link);
  const point = event => { spot.pointer = {x:event.clientX, y:event.clientY}; spot.keyboard = false; requestHomeFeatureFrame(); };
  link.addEventListener('pointerenter',event => { if (event.pointerType !== 'touch') { point(event); setHomeFeatureLink(link.dataset.homeFeature); } });
  link.addEventListener('pointermove',event => { if (event.pointerType !== 'touch') point(event); });
  link.addEventListener('pointerleave',() => { spot.pointer = null; if (document.activeElement !== link) setHomeFeatureLink(homePinnedFeature); else requestHomeFeatureFrame(); });
  link.addEventListener('focus',() => { spot.keyboard = !spot.pointer; setHomeFeatureLink(link.dataset.homeFeature); });
  link.addEventListener('blur',() => { spot.keyboard = false; setHomeFeatureLink(homePinnedFeature); });
  link.addEventListener('click',() => {
    if (liveGuide && state.screen === 'home') { liveGuideMinimized = true; liveGuideView = ''; renderLiveGuide(); }
    homePinnedFeature = homePinnedFeature === link.dataset.homeFeature ? null : link.dataset.homeFeature;
    setHomeFeatureLink(homePinnedFeature);
    if (homePinnedFeature) {
      const target = document.getElementById(link.getAttribute('aria-controls'));
      target?.scrollIntoView?.({block:'nearest',behavior:window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches ? 'instant' : 'smooth'});
    }
  });
}
document.addEventListener('click',event => { if (homePinnedFeature && !event.target.closest?.('[data-home-feature]')) setHomeFeatureLink(null); });
document.addEventListener('keydown',event => { if (event.key === 'Escape' && homePinnedFeature) setHomeFeatureLink(null); });
window.addEventListener('resize',requestHomeFeatureFrame);
document.addEventListener('scroll',requestHomeFeatureFrame,true);
window.addEventListener('blur',() => { for (const spot of homeFeatureSpots) { spot.pointer = null; spot.keyboard = false; } setHomeFeatureLink(null); });
window.addEventListener('pagehide',() => {
  if (homeFeatureFrame !== null) window.cancelAnimationFrame?.(homeFeatureFrame);
  homeFeatureFrame = null; homeFeatureTime = 0; setHomeFeatureLink(null);
  for (const spot of homeFeatureSpots) {
    spot.pointer = null; spot.keyboard = false; spot.strength = 0; spot.phraseStrength = 0;
    spot.element.style.setProperty?.('--phrase-strength','0'); spot.target?.style.setProperty?.('--preview-strength','0');
  }
});
function homeGuideLink(label, route, primary = false) {
  const link = node('a', label, primary ? 'button button-primary' : 'text-button'); link.href = route;
  link.addEventListener('click', event => { if (event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return; event.preventDefault(); navigateTop(route); });
  return link;
}
function homeGuideHeading(title, copy) {
  const heading = node('div', undefined, 'home-guide-heading'), titleNode = node('h1', title); titleNode.id = 'home-guide-title'; titleNode.tabIndex = -1;
  heading.append(titleNode, node('p', copy)); return heading;
}
async function renderHomeGuide(focus = false) {
  const params = new URLSearchParams(window.location.hash.split('?')[1] || ''), kind = params.get('guide');
  if (kind === 'site') { startSiteTutorial(); return; }
  const active = ['challenge','tour'].includes(kind);
  $('#home-entry').hidden = active; $('#home-walkthrough').hidden = !active;
  $('#home-workspace').setAttribute('aria-labelledby', active ? 'home-guide-title' : 'home-title');
  const content = $('#home-guide-content'); content.replaceChildren(); content.setAttribute('aria-busy', 'false');
  if (!active || !hasAccess() || !state.user) { if (!active && hasAccess() && state.user) void loadHomeHighlights(); return; }
  if (kind === 'challenge') {
    startLiveGuide('challenge'); navigateTop('#challenge'); return;
  }
  content.append(homeGuideLink('← Home', '#home'), homeGuideHeading('What would you like to contribute?', 'Choose something you’d like to do.'));
  const choices = node('div', undefined, 'home-contributions');
  for (const [value,title,copy] of [['note','Write a note','Develop an idea and submit it for publication.'],['bounty','Contribute to a bounty','Link evidence toward an open research task.'],['scheme','Propose a scheme','Prepare a proposal and submit it for review.']]) {
    if (value === 'bounty' && !bountyFeatureAvailable()) continue;
    const button = node('button', undefined, 'home-approach'); button.type = 'button'; button.dataset.contribution = value;
    button.append(node('strong', title), node('span', copy));
    button.addEventListener('click', () => { startLiveGuide(value); navigateTop(guideRoute()); }); choices.append(button);
  }
  content.append(choices);
  liveGuidePanel.hidden = true; liveGuideOverlay?.setAttribute('hidden','');
  document.title = 'Choose a contribution — Crucible';
  if (focus) $('#home-guide-title')?.focus({preventScroll:true});
}

function showHome(focus = false) {
  if (!hasAccess()) { renderAccessGate(); return; }
  if (['propose','reviews'].includes(state.screen)) leaveProposalPage();
  if (recoveryDialog.open) recoveryDialog.close(); state.challengeStartIntent = null; state.screen = 'home';
  state.challengeRequest++; state.leaderboardRequest++; state.historyRequest++; state.peopleRequest++; state.personRequest++;
  showWorkspace('home'); renderHomeAccount(); document.title = 'crucible — Build new cryptography.'; void renderHomeGuide(focus);
  scheduleBrowseWarmup();
}
function workspaceSelector(screen) {
  return {home: '#home-workspace', loading: '#route-loading', access: '#access-workspace', scheme: '#workspace', overview: '#overview-workspace', assumptions: '#assumptions-workspace', notebook: '#notebook-workspace', bounties: '#notebook-workspace', 'scheme-map': '#notebook-workspace', reviews: '#review-workspace', research: '#research-workspace', about: '#about-workspace', propose: '#proposal-workspace', people: '#people-workspace', activity: '#activity-workspace', person: '#person-workspace', connect: '#connect-workspace', invitations: '#review-workspace'}[screen] || '#catalogue-workspace';
}
function applyRoute(focus = false) {
  if (documentRetired) return;
  const routeRequest = ++workspaceLoadRequest, lifecycle = documentEpoch;
  if (authenticationRoute() && state.sessionResolved) { void handleAuthenticationRoute().catch(error => globalError(error.message)); return; }
  captureInvitation();
  clearAcceptedInvitation();
  if (hasAccess() && window.location.hash.split('?')[0] === '#request-to-join') window.history.replaceState(null, '', '#home');
  if (window.location.hash.split('?')[0] !== '#request-to-join' && $('#join-request-dialog').open) $('#join-request-dialog').close();
  resolveOwnProfileRoute();
  if (state.sessionResolved && (!hasAccess() || window.location.hash.split('?')[0] === '#join')) {
    renderAccessGate();
    if (focus) $('#access-workspace').focus({preventScroll:true});
    return;
  }
  if (isHomeRoute()) {
    if (!state.sessionResolved) return;
    const previous = state.screen; showHome(focus);
    if (focus && previous !== 'home') $(workspaceSelector(state.screen)).focus({preventScroll: true});
    return;
  }
  if (!state.ready) return;
  if (routeNeedsCatalogue() && !state.catalogueLoaded) {
    void loadAuthorizedWorkspace(focus).catch(error => {
      if (ownsDocument(lifecycle) && hasAccess() && routeRequest === workspaceLoadRequest) showInlineError(routeLoadingTarget(), error.message, initialize);
    });
    return;
  }
  const targetRelease = routeRelease();
  const knownRelease = targetRelease && availableReleases().some(scheme => scheme.id === targetRelease.id && String(scheme.version) === targetRelease.version);
  if (knownRelease) canonicalizeSchemeRoute(targetRelease);
  if (knownRelease && !completeRelease(targetRelease.id, targetRelease.version)) {
    const route = window.location.hash, account = state.user?.id, csrf = state.csrf;
    const current = () => ownsDocument(lifecycle) && hasAccess() && routeRequest === workspaceLoadRequest && window.location.hash === route && account === state.user?.id && csrf === state.csrf;
    showRouteLoading();
    primeRouteChallenge(targetRelease);
    primeRouteResources(targetRelease);
    const pendingFocus = document.activeElement;
    void loadRelease(targetRelease.id, targetRelease.version).then(loaded => {
      // A reader may open navigation or another control while the description
      // loads. Only complete the original focus handoff if they left it there;
      // showWorkspace separately transfers focus from the loading frame.
      if (loaded && current()) applyRoute(focus && document.activeElement === pendingFocus);
    }).catch(error => {
      if (current()) showInlineError(routeLoadingPanel, error.message, () => { state.catalogueLoaded = false; void loadAuthorizedWorkspace().catch(error => globalError(error.message)); });
    });
    return;
  }
  const previous = selectionKey();
  const previousScreen = state.screen;
  const previousView = state.view;
  let hash = window.location.hash || '#challenge';
  if (!RESEARCH_ENABLED && hash.split('?')[0] === '#research') {
    hash = '#challenge';
    window.history.replaceState(null, '', hash);
  }
  let [path, query = ''] = hash.split('?');
  const legacyParams = new URLSearchParams(query);
  if ((path === '#propose' && legacyParams.get('review') === '1') ||
      (path === '#notebook' && (legacyParams.get('review') === '1' || legacyParams.get('research_review') === '1'))) {
    const section = path === '#propose' || legacyParams.get('research_review') === '1' ? 'proposals' : 'flagged';
    legacyParams.delete('review'); legacyParams.delete('research'); legacyParams.delete('research_review');
    legacyParams.set('section', section); path = '#reviews'; query = legacyParams.toString();
    window.history.replaceState(null, '', path + '?' + query);
  }
  // Keep existing task links, including saved proposal selections. Passage
  // citations retain their original query so their exact-pin validator runs.
  if (path === '#notebook' && !legacyParams.has('location') &&
      (['bounties', 'guide'].includes(legacyParams.get('view')) || legacyParams.has('bounty') || legacyParams.get('compose') === 'bounty')) {
    legacyParams.delete('view'); path = '#bounties'; query = legacyParams.toString();
    window.history.replaceState(null, '', path + (query ? '?' + query : ''));
  }
  if (path === '#bounties' && !bountyFeatureAvailable()) {
    path = '#notebook'; query = '';
    window.history.replaceState(null, '', path);
  }
  if (path === '#notebook' && legacyParams.get('view') === 'map' &&
      !['location', 'note', 'research', 'research_request'].some(key => legacyParams.has(key))) {
    path = '#challenge'; query = legacyParams.toString();
    window.history.replaceState(null, '', path + '?' + query);
  }
  if (path === '#invitations') {
    const legacy = new URLSearchParams(query), tab = legacy.get('tab');
    legacy.delete('tab'); legacy.set('section', tab === 'requests' ? 'requests' : tab === 'accounts' ? 'accounts' : 'invitations');
    path = '#reviews'; query = legacy.toString(); window.history.replaceState(null, '', path + '?' + query);
  }
  const reviewParams = new URLSearchParams(query);
  if (path === '#reviews') {
    const section = reviewParams.get('section');
    state.reviewSection = ['schemes', 'research'].includes(section) ? 'proposals' : ['flagged', 'proposals', 'bounties', 'requests', 'invitations', 'accounts'].includes(section) ? section : 'flagged';
    if (section !== state.reviewSection) { reviewParams.set('section', state.reviewSection); query = reviewParams.toString(); window.history.replaceState(null, '', '#reviews?' + query); }
  }
  let scheme, profile, handle, view = 'leaderboard';
  let screen = path === '#connect' ? 'connect' : path === '#people' ? 'people' : path === '#activity' ? 'activity' : path === '#propose' ? 'propose' : path === '#reviews' ? 'reviews' : path === '#about' ? 'about' : path === '#bounties' ? 'bounties' : path === '#notebook' ? 'notebook' : path === '#research' ? 'research' : 'catalogue';
  if (path === '#challenge' && new URLSearchParams(query).get('view') === 'map') screen = 'scheme-map';
  let invalid = !['#challenge', '#notebook', '#bounties', '#research', '#about', '#propose', '#reviews', '#people', '#activity', '#connect', '#invitations'].includes(path);
  const personMatch = path.match(/^#person\/([^/]+)$/);
  if (personMatch) {
    try {
      handle = decodeURIComponent(personMatch[1]);
      if (handle && handle.length <= 100) { screen = 'person'; invalid = false; }
    } catch { /* Malformed handles do not select another profile. */ }
  }
  const match = path.match(/^#challenge\/([^/]+)\/([^/]+)$/);
  if (match) {
    try {
      const id = internalSchemeId(decodeURIComponent(match[1]));
      const version = decodeURIComponent(match[2]);
      scheme = completeRelease(id, version);
      const params = new URLSearchParams(query);
      profile = scheme?.profiles?.find(item => profileId(item) === params.get('profile'));
      if (!params.has('profile')) profile = scheme?.profiles?.find(item => profileId(item) === scheme.next_profile_id) || scheme?.profiles?.[0];
      if (scheme && profile) {
        screen = 'scheme';
        invalid = false;
        if (participationRedirect(scheme, params.get('view'))) {
          screen = 'overview';
          path = overviewRoute(scheme);
          query = new URLSearchParams({profile: profileId(profile)}).toString();
          window.history.replaceState(window.history.state, '', path + '?' + query);
        } else if (params.get('view') === 'protocol') {
          // Saved specification links now open the scheme explanation, keeping
          // the same release and exact parameter setting.
          screen = 'overview';
          path = overviewRoute(scheme);
          query = new URLSearchParams({profile: profileId(profile), section: 'how-it-works'}).toString();
          window.history.replaceState(null, '', path + '?' + query);
        } else {
          view = params.get('view') === 'challenge' ? 'challenge' : 'leaderboard';
          if (!params.has('profile')) window.history.replaceState(null, '', schemeRoute(scheme, profile, view));
        }
      }
    } catch { /* A malformed link must never select a different protocol. */ }
  }
  const overviewMatch = path.match(/^#scheme\/([^/]+)\/([^/]+)(\/assumptions)?$/);
  if (overviewMatch) {
    try {
      const id = internalSchemeId(decodeURIComponent(overviewMatch[1]));
      const version = decodeURIComponent(overviewMatch[2]);
      scheme = completeRelease(id, version);
      const params = new URLSearchParams(query);
      profile = scheme?.profiles?.find(item => profileId(item) === params.get('profile'));
      if (scheme && (!params.has('profile') || profile)) { screen = overviewMatch[3] ? 'assumptions' : 'overview'; invalid = false; }
    } catch { /* Unknown or malformed releases fail closed to the catalogue. */ }
  }
  state.screen = screen;
  state.personHandle = screen === 'person' ? handle : null;
  state.peopleRequest++;
  state.historyRequest++;
  if (previousScreen === 'activity' && screen !== 'activity' && recoveryDialog.open) recoveryDialog.close();
  state.personRequest++;
  state.connectRequest++;
  state.connection = null;
  state.connectBusy = false;
  state.connectCode = screen === 'connect' ? connectionCode(new URLSearchParams(query).get('code')) : null;
  resetAgentSettings();
  state.schemeId = ['scheme', 'overview', 'assumptions'].includes(screen) ? scheme.id : null;
  state.schemeVersion = ['scheme', 'overview', 'assumptions'].includes(screen) ? String(scheme.version) : null;
  state.profile = screen === 'scheme' ? profile : null;
  if (state.challengeStartIntent && !challengeStartSelectionMatches(state.challengeStartIntent, view)) state.challengeStartIntent = null;
  const changed = previous !== selectionKey();
  if (screen !== 'scheme' || changed) resetAgentInstructions();
  if (changed) {
    state.challengeRequest++;
    state.leaderboardRequest++;
    state.challenge = null;
    state.generationAdmission = null;
    state.challengeLoading = false;
    $('#challenge-error').hidden = true;
    $('#leaderboard-content').replaceChildren();
  }
  showWorkspace(screen);
  if (['propose', 'reviews'].includes(previousScreen) && (screen !== previousScreen || screen === 'reviews')) leaveProposalPage();
  if (screen === 'reviews') renderReviewPage(query);
  if (screen === 'propose') enterProposalPage(new URLSearchParams(query), previousScreen !== 'propose');
  const routeError = 'That KEM, version, or profile is unavailable. Choose a published KEM below.';
  if (invalid) globalError(routeError);
  else if ($('#global-message-text').textContent === routeError) globalError('');
  if (screen === 'scheme') {
    $('#scheme-back').href = overviewRoute(scheme, profile);
    renderView(view);
    renderProfiles();
    if (view === 'challenge' && (changed || previousScreen !== 'scheme' || previousView !== view)) loadChallenge();
    if (view === 'leaderboard' && (changed || previousView !== view || previousScreen !== 'scheme')) loadLeaderboard();
  }
  if (screen === 'catalogue') renderCatalogue();
  if (screen === 'overview') {
    renderOverview(scheme, profile);
    if (new URLSearchParams(query).get('section') === 'how-it-works') {
      $('#overview-construction').open = true;
    }
  }
  if (screen === 'assumptions') renderAssumptions(scheme, profile, new URLSearchParams(query));
  if (screen === 'people') loadPeople();
  if (screen === 'activity') showActivity();
  if (screen === 'person') loadPerson(handle);
  if (screen === 'connect') loadConnection();
  if (screen === 'notebook') {
    showNotebook(query);
  }
  if (screen === 'bounties') showNotebook(query, false, 'bounties');
  if (screen === 'scheme-map') showNotebook(query, false, 'scheme-map');
  document.title = ['scheme', 'overview'].includes(screen) ? scheme.name + (screen === 'overview' ? ' overview' : '') + ' — Crucible' : screen === 'person' ? handle + ' — Crucible' : screen === 'people' ? 'Leaderboard — Crucible' : screen === 'research' ? 'Research — Crucible' : screen === 'about' ? 'About us — Crucible' : screen === 'propose' ? 'Propose a scheme — Crucible' : 'Schemes — Crucible';
  if (screen === 'assumptions') document.title = `Assumptions · ${scheme.name} — Crucible`;
  if (screen === 'activity') document.title = 'My activity — Crucible';
  if (screen === 'connect') document.title = 'Connect an agent — Crucible';
  if (screen === 'notebook') document.title = (new URLSearchParams(query).get('view') === 'timeline' ? 'Timeline' : 'Notes') + ' — Crucible';
  if (screen === 'scheme-map') document.title = 'All schemes (map) — Crucible';
  if (screen === 'bounties') document.title = 'Bounties — Crucible';
  if (screen === 'reviews') document.title = 'Review center — Crucible';
  renderReviewAccountLink();
  const destination = $(workspaceSelector(screen));
  // A cached exact-note reader can focus its statement synchronously. Keep that
  // contextual handoff instead of replacing it with the outer workspace.
  if (focus && previousScreen !== screen && !(screen === 'notebook' && document.activeElement?.closest('#notebook-workspace') === destination)) destination.focus({preventScroll:true});
  if (screen === 'overview' && new URLSearchParams(query).get('section') === 'how-it-works') {
    $('#overview-construction').scrollIntoView?.({block:'start'});
    if (focus) $('#overview-construction').querySelector('summary').focus({preventScroll:true});
  }
  scheduleBrowseWarmup(); showChallengeStartChoice();
}
function sharedKeyBytes(challenge) {
  const bytes = challenge?.projection === 'summary' ? challenge.shared_secret_bytes : challenge?.public?.encoding?.shared_secret_bytes;
  return Number.isInteger(bytes) && bytes > 0 && bytes <= 4096 ? bytes : null;
}
function roundRemaining() { return state.round ? Math.max(0, Math.ceil(state.round.ends_at - now())) : null; }
function absorbClock(data) {
  // A delayed response from the previous hour must not reactivate its round.
  if (data?.round && state.round && data.round.id < state.round.id) return;
  if (Number.isFinite(Number(data?.server_time))) state.timeOffset = Number(data.server_time) * 1000 - Date.now();
  if (data?.round) {
    if (state.round?.id !== data.round.id) {
      state.challengeStartIntent = null;
    }
    state.round = data.round;
  }
  updateClock();
}
async function api(path, body, {raw = false, method = body === undefined ? 'GET' : 'POST', initialSession = false, readRecovery = false} = {}) {
  const lifecycle = documentEpoch, sessionOwner = state.sessionRevision, accountOwner = state.user?.id, csrfOwner = state.csrf;
  const guideOwner = liveGuide;
  const protectedRequest = !/^\/api\/(?:session(?:\?|$)|auth\/|access\/)/.test(path);
  const recoverRead = !raw && body === undefined && method === 'GET' &&
    (initialSession && path === '/api/session' || readRecovery && protectedRequest && !path.startsWith('/api/agent/'));
  const ownsRead = () => ownsDocument(lifecycle) && (!protectedRequest || hasAccess()) && (initialSession ? sessionOwner === state.sessionRevision :
    accountOwner === state.user?.id && csrfOwner === state.csrf);
  if (protectedRequest && !hasAccess()) {
    const error = new Error('Sign in with an active beta membership to continue.');
    error.status = 403;
    throw error;
  }
  let bootstrap;
  if (initialSession && path === '/api/session' && body === undefined && method === 'GET') {
    bootstrap = window.CrucibleSessionBootstrap?.response ? window.CrucibleSessionBootstrap : null;
    // Mark this before fetching if app.js wins the race. A late bootstrap
    // download must not launch another session request with an older lifecycle.
    window.CrucibleSessionBootstrap = {consumed: true};
  }
  const controller = bootstrap?.controller || new AbortController();
  if (protectedRequest) protectedRequests.add(controller);
  if (recoverRead) browsingRequests.add(controller);
  const timeout = bootstrap ? null : setTimeout(() => controller.abort(), body !== undefined && path.split('?')[0] === '/api/challenges' ? 30000 : 20000);
  try {
    let response;
    const fetchResponse = () => fetch(path, {
      method, credentials: 'same-origin', cache: 'no-store', signal: controller.signal,
      headers: body === undefined ? {Accept: 'application/json'} : {
        Accept: 'application/json', 'Content-Type': 'application/json', 'X-CSRF-Token': state.csrf
      },
      ...(body === undefined ? {} : {body: JSON.stringify(body)})
    });
    try {
      try { response = await (bootstrap?.response || fetchResponse()); }
      catch (failure) {
        // Stop-loading and transient network loss have the same browser error.
        // Only explicitly selected browsing reads recover once, under their original deadline;
        // neither a server response nor a write is ever retried here.
        if (!recoverRead || failure?.name !== 'TypeError' || controller.signal.aborted || !ownsRead()) throw failure;
        response = await fetchResponse();
      }
    } catch {
      const error = new Error(controller.signal.aborted ? 'The server took too long to respond. Please try again.' : 'The server could not be reached. Check your connection and try again.');
      error.status = 0;
      error.code = controller.signal.aborted ? 'response_timeout' : 'network_unreachable';
      throw error;
    }
    let data;
    const bodyInUse = response.bodyUsed === true || response.body?.locked === true;
    try { data = raw && response.ok ? await response.text() : await response.json(); } catch (failure) {
      if (controller.signal.aborted || response.ok) {
        // Fetch can resolve at the headers and fail later while reading its
        // body. Distinguish that interruption from bad JSON or a service page;
        // never log the body or replay a request whose outcome may be unknown.
        const interrupted = !bodyInUse && ['TypeError', 'AbortError'].includes(failure?.name);
        const html = /^text\/html(?:\s*;|\s*$)/i.test(response.headers?.get?.('Content-Type') || '');
        const error = new Error(controller.signal.aborted ? 'The server took too long to respond. Please try again.' :
          interrupted ? 'The connection was interrupted before the response finished. Please try again.' :
          html && !bodyInUse ? 'The server returned an unexpected page. Please try again.' :
          'The server returned an unreadable response. Please try again.');
        error.status = 0;
        error.code = controller.signal.aborted ? 'response_timeout' : interrupted ? 'response_interrupted' :
          bodyInUse ? 'response_already_read' : html ? (response.redirected ? 'unexpected_response_redirect' : 'unexpected_response_page') :
          failure?.name === 'SyntaxError' ? 'invalid_json_response' : 'response_unreadable';
        throw error;
      }
      data = {};
    }
    if (!response.ok) {
      const invitationCode = Object.hasOwn(invitationMessages, data?.detail?.code) ? data.detail.code : null;
      const detail = typeof data?.detail === 'string' ? data.detail : invitationCode ? data.detail.message : null;
      const fallback = response.status === 429 ? 'Too many requests. Wait a moment and try again.' :
        response.status === 401 ? 'Your session has ended. Sign in again to continue.' :
        response.status === 403 ? 'This request could not be authorized. Refresh your session and try again.' :
        'The request could not be completed. Please try again.';
      const error = new Error(detail || fallback);
      error.status = response.status;
      if (invitationCode) error.code = invitationCode;
      if (path === '/api/me/profile' && ['profile_revision_conflict', 'profile_idempotency_conflict'].includes(data?.code)) error.code = data.code;
      if (!invitationCode && (protectedRequest || path.startsWith('/api/access/')) && state.access?.mode === 'beta' && [401, 403].includes(response.status)) {
        // Recheck membership without making a rejected child request await its parent refresh.
        void synchronizeSession();
      }
      if (Array.isArray(data?.errors)) error.fieldErrors = data.errors.filter(item => item && typeof item.path === 'string' && typeof item.message === 'string');
      throw error;
    }
    if (protectedRequest && !hasAccess()) {
      const error = new Error('Beta access is no longer active.'); error.status = 403; throw error;
    }
    // This exact format check creates no proposal or note; other writes retain
    // conservative invalidation, including unknown paths and methods.
    const leavesResearchUnchanged = method === 'POST' && ['/api/protocol/proposals/validate','/api/feedback'].includes(path);
    if (protectedRequest && !['GET', 'HEAD'].includes(method) && !leavesResearchUnchanged) {
      const voteWrite = method === 'POST' && /^\/api\/notebook\/notes\/[^/?]+\/rating$/.test(path);
      // These exact actions change participant content/progress, never the
      // separately published measurement corpus. Unknown writes still clear it.
      const unrelatedToResources = voteWrite || method === 'PUT' && path === '/api/me/profile' || method === 'POST' && (
        ['/api/notebook/notes', '/api/notebook/import', '/api/challenges', '/api/methods'].includes(path) ||
        /^\/api\/notebook\/notes\/[^/?]+\/(?:revisions|publication-requests|publication-reviews)$/.test(path) ||
        /^\/api\/notebook\/statement-workflow\/updates(?:\/[^/?]+\/review)?$/.test(path) ||
        /^\/api\/proposal-implementations\/(?:scheme|research)\/[^/?]+\/events$/.test(path) ||
        /^\/api\/challenges\/[^/?]+\/submit$/.test(path));
      const activityKinds = /^\/api\/notebook\//.test(path) ? ['notes', 'proposals', 'bounties'] :
        /^\/api\/bounties(?:\/|$)/.test(path) ? ['bounties'] :
        /^\/api\/challenges\/[^/?]+\/submit$/.test(path) ? ['schemes'] :
        ['/api/challenges', '/api/methods', '/api/me/profile'].includes(path) ? [] : null;
      invalidateReadViews({resourceReports: !unrelatedToResources, activityKinds});
      // Notebook voting reconciles its live counts without discarding in-flight
      // readers or immutable bodies. Scores in profiles still refresh above.
      if (!voteWrite) {
        notebookWorkspace?.invalidateReads?.(); reviewNotebookWorkspace?.invalidateReads?.();
        if (path.startsWith('/api/notebook/')) invalidateNoteJustifications();
      }
      weeklyPersonalProgress = null; weeklyPersonalEpoch++; weeklyPersonalLoad = null;
      if (['home','catalogue'].includes(state.screen)) void loadWeeklyPersonalProgress();
      refreshAccountPointsSoon();
    }
    if (!raw && ownsDocument(lifecycle) && (!initialSession || sessionOwner === state.sessionRevision) && (!recoverRead || ownsRead())) absorbClock(data);
    if (protectedRequest && ownsRead()) observeLiveGuide(path, method, data, guideOwner);
    return data;
  } finally {
    if (bootstrap) bootstrap.finish(); else clearTimeout(timeout);
    protectedRequests.delete(controller);
    browsingRequests.delete(controller);
  }
}
function pointAmount(value, compact = false) {
  return value >= (compact ? 1000 : 10000) ? new Intl.NumberFormat('en-US',{notation:'compact',maximumFractionDigits:1}).format(value) : value.toLocaleString('en-US');
}
function renderAccountPoints() {
  const badge = $('#account-points'), member = hasAccess() && Boolean(state.user);
  badge.hidden = !member;
  setText('#account-points-value',member && accountPoints ? pointAmount(accountPoints.points,true) : '—');
  $('#account-handle').setAttribute('aria-busy',String(Boolean(member && accountPointsLoad)));
  const label = !accountPoints ? accountPointsLoad ? 'Loading your points' : 'Your points are unavailable' : accountPoints.score_status === 'reviewer' ? 'Reviewer account · '+accountPoints.points.toLocaleString('en-US')+' points' : 'Your points: '+accountPoints.points.toLocaleString('en-US');
  $('#account-handle').setAttribute('aria-label',label+' · Researcher profile'+(member ? ': '+state.user.handle : ''));
}
let accountPointsAnimationTimer = null;
function clearPointsAnimation() {
  clearTimeout(accountPointsAnimationTimer); accountPointsAnimationTimer = null;
  $('#account-points').classList.remove('points-added');
  $('#account-points-wrap').querySelector('.points-increase')?.remove();
}
function animateAddedPoints(amount) {
  clearPointsAnimation();
  const badge = $('#account-points'), label = node('span','+'+pointAmount(amount),'points-increase');
  label.setAttribute('role','status'); label.setAttribute('aria-label',amount.toLocaleString('en-US')+' points added');
  $('#account-points-wrap').append(label);
  if (badge.getBoundingClientRect) void badge.getBoundingClientRect();
  badge.classList.add('points-added');
  accountPointsAnimationTimer = setTimeout(clearPointsAnimation,2600);
}
function clearAccountPoints() {
  clearPointsAnimation();
  accountPointsEpoch++; accountPoints = null; accountPointsLoad = null; accountPointsAt = 0;
  if (accountPointsTimer !== null) clearTimeout(accountPointsTimer); accountPointsTimer = null;
  renderAccountPoints();
}
async function loadAccountPoints({refresh = false} = {}) {
  if (!hasAccess() || !state.user || documentRetired) return;
  if (accountPointsLoad) return accountPointsLoad;
  if (!refresh && accountPointsAt && Date.now()-accountPointsAt < 60000) return;
  const owner = state.user.id, csrf = state.csrf, lifecycle = documentEpoch, epoch = ++accountPointsEpoch;
  const current = () => ownsDocument(lifecycle) && epoch === accountPointsEpoch && hasAccess() && state.user?.id === owner && state.csrf === csrf;
  const task = (async() => {
    try {
      const result = (await api('/api/me/points')).account_points;
      if (!current()) return;
      if (result?.user_id !== owner || !Number.isSafeInteger(result.points) || result.points < 0 || !['active','reviewer'].includes(result.score_status)) throw Error('Points unavailable.');
      const previous = accountPoints;
      accountPoints = {points:result.points,score_status:result.score_status};
      if (previous && previous.score_status === 'active' && result.score_status === 'active' && result.points > previous.points) animateAddedPoints(result.points-previous.points);
    } catch (_) { /* A failed read keeps the last confirmed score, or an empty badge. */ }
    finally { if (current()) { accountPointsAt = Date.now(); accountPointsLoad = null; renderAccountPoints(); } }
  })();
  accountPointsLoad = task; renderAccountPoints(); return task;
}
function refreshAccountPointsSoon() {
  if (!hasAccess() || !state.user || documentRetired) return;
  accountPointsEpoch++; accountPointsLoad = null; accountPointsAt = 0;
  if (accountPointsTimer !== null) return;
  accountPointsTimer = setTimeout(() => { accountPointsTimer = null; void loadAccountPoints({refresh:true}); },250);
}
function setSession(data) {
  document.body.removeAttribute('data-access-pending');
  $('.primary-nav').removeAttribute('inert');
  state.sessionRevision++;
  state.publicSignup = data.public_signup || null;
  const previousId = state.user?.id;
  const previousCsrf = state.csrf;
  const previousReview = state.canReviewProposals;
  const previousInvite = state.canInviteParticipants, previousModerate = state.canModerateAccounts;
  const previousSelfReview = state.canSelfReviewProposals;
  const followOwnProfile = state.user?.id !== data.user?.id && profileRouteBelongsTo(state.user);
  state.user = data.user || null;
  state.auth = data.auth || {};
  state.csrf = data.csrf_token || '';
  if (previousCsrf && (previousCsrf !== state.csrf || previousId !== state.user?.id)) registrationController?.reset();
  if (previousId !== state.user?.id || previousCsrf !== state.csrf) {
    if (accountDeletion) { accountDeletion=null;if($('#account-delete-dialog').open)$('#account-delete-dialog').close(); }
    clearChallengeCelebration(); watchedChallenges.clear();
    proposalNoteEditorRequest++;
    proposalNoteEditor?.setAccount(null);
    $('#proposal-write-note').disabled = false;
  }
  if (state.signupToken && (previousId !== state.user?.id || previousCsrf !== state.csrf)) resetSignupRequest();
  if (state.authPanel === 'github-link' && state.githubLinkContext && (state.githubLinkContext.accountId !== state.user?.id || state.githubLinkContext.csrf !== state.csrf)) {
    state.githubLinkContext = null; $('#github-link-password').value = '';
    state.authPanel = 'signin'; if (authDialog.open) authDialog.close();
  }
  state.sessionResolved = true;
  state.access = data.access || (state.access?.mode === 'beta' ?
    {mode: 'beta', allowed: false, status: state.user ? 'pending' : 'anonymous'} :
    {mode: 'open', allowed: true, status: state.user ? 'active' : 'anonymous'});
  if (followOwnProfile) {
    // Preserve the self-profile intent through logout's document reload without
    // retaining the old handle. Explicit links to other researchers stay put.
    window.history.replaceState(null, '', '#person'); state.returnRoute = '#person';
  }
  newcomerOrientation?.checkContext();
  // Presentation only: the next reload can keep the gate or route frame in
  // place, but every reload still waits for its fresh session before any data.
  document.body.setAttribute('data-access-view', hasAccess() ? 'workspace' : 'gate');
  window.CruciblePendingPage?.remember(hasAccess());
  state.canManageBetaAccess = Boolean(state.user && data.capabilities?.manage_beta_access);
  state.canInviteParticipants = Boolean(state.user && data.capabilities?.invite_participants);
  state.canModerateAccounts = Boolean(state.user && data.capabilities?.moderate_accounts);
  if (previousId !== state.user?.id || previousCsrf !== state.csrf || !hasAccess() || !state.canModerateAccounts) resetModerationAccounts();
  if (previousId !== state.user?.id || previousCsrf !== state.csrf || !hasAccess() || !state.canInviteParticipants) resetJoinRequestQueue();
  if (previousId !== state.user?.id) resetJoinApplication();
  renderJoinApplication();
  if (previousId !== state.user?.id || previousCsrf !== state.csrf || !hasAccess() || !state.canInviteParticipants) resetParticipantInvitations();
  renderInvitationControls();
  state.curatedNotesAvailable = data.capabilities?.curated_notes !== false;
  const hadNoteJustifications = state.noteJustificationsAvailable === true;
  state.noteJustificationsAvailable = data.capabilities?.note_justifications === true;
  state.statementWorkflowAvailable = data.capabilities?.statement_workflow_trial === true;
  const hadRamComparisons = state.ramAttackComparisons === true;
  state.ramAttackComparisons = data.capabilities?.ram_attack_comparison === true;
  if (state.ramAttackComparisons && !hadRamComparisons) state.overviewMetrics.security = 'ram';
  // Missing RAM evidence remains missing; never substitute the historical
  // stage-selection heuristic for a constructive attack bound.
  if (hadNoteJustifications !== state.noteJustificationsAvailable || hadRamComparisons !== state.ramAttackComparisons) {
    invalidateNoteJustifications();
    const scheme = state.screen === 'overview' && hasAccess() ? selectedScheme() : null;
    if (scheme) { clearOverviewCharts(); renderOverview(scheme); }
  }
  state.canReviewProposals = Boolean(state.user && data.capabilities?.review_protocol_proposals);
  state.canSelfReviewProposals = Boolean(state.canReviewProposals && data.capabilities?.self_review_protocol_proposals);
  if (previousId !== state.user?.id || !hasAccess()) resetResearcherEditor();
  else if (previousCsrf !== state.csrf) suspendResearcherEditor();
  notebookWorkspace?.setAccount(hasAccess() ? state.user : null);
  proposalNoteEditor?.setAccount(hasAccess() ? state.user : null);
  reviewNotebookWorkspace?.setAccount(hasAccess() && state.canReviewProposals ? state.user : null);
  if (previousId !== state.user?.id || previousCsrf !== state.csrf) {
    clearAccountPoints();
    clearHomeHighlights();
    state.challengeStartIntent = null;
    invalidateReadViews();
    notebookWorkspace?.invalidateReads?.(); reviewNotebookWorkspace?.invalidateReads?.();
    // An in-flight catalogue belongs to this browser session. A changed account
    // or rotated session must be able to start a fresh read immediately.
    catalogueLoad = null;
    mapCatalogueLoad = null; mapReleases = null;
    state.catalogueRequest++;
    releaseDetails.clear(); releaseLoads.clear(); releaseGeneration++;
    if (navigationProjection) state.catalogueLoaded = false;
  }
  if (previousId !== state.user?.id) {
    clearSchemeAssumptions();
    referenceTimings.clear(); window.CrucibleResources?.clear();
  window.CrucibleGraphPoints?.clear(); noteJustifications.clear(); state.noteOrigin = null;
    assumptionsWorkspace?.clear();
    resetInvitationRequest();
    state.invitationDelivery = null;
    $('#access-code').value = '';
    state.challengeStartIntent = null;
    state.connectRequest++;
    state.connection = null;
    state.connectBusy = false;
    resetAgentSettings();
    resetAgentInstructions();
    resetProposalAccount(previousId);
    state.historyRequest++;
    state.recoveryRequest++;
    state.challenge = null; state.generationAdmission = null;
    state.challengeRequest++;
    state.leaderboardRequest++;
    state.methods = [];
    state.pendingAttempt = null;
    state.submissionChallenge = null;
    state.recoveryImportRequest++;
    state.importBusy = false;
    state.submissionFormRevision++;
    resetSubmissionForm();
    lockSubmissionFields(false);
    setError('#recovery-file-error', '');
    $('#recovery-file-status').hidden = true;
    if (submissionDialog.open) submissionDialog.close();
    if (recoveryDialog.open) recoveryDialog.close();
    if (pointsHelpDialog.open) { dialogTriggers.delete(pointsHelpDialog); pointsHelpDialog.close(); }
    for (const selector of ['#history-content', '#activity-bounties', '#activity-notes', '#activity-proposals', '#home-guide-content']) $(selector).replaceChildren();
    $('#recovery-content').replaceChildren();
    setText('#recovery-context', '');
    setText('#recovery-title', 'Submission details');
    if (findingDialog.open) findingDialog.close();
    if (research.visible) renderFindings();
  }
  if (previousId === state.user?.id && (previousReview !== state.canReviewProposals || previousSelfReview !== state.canSelfReviewProposals)) {
    invalidateReadViews(); notebookWorkspace?.invalidateReads?.(); reviewNotebookWorkspace?.invalidateReads?.();
    resetProposalAccount(previousId);
  }
  $('#auth-button').hidden = Boolean(state.user);
  $('#auth-button').disabled = false;
  $('#account-handle').hidden = !state.user || !hasAccess();
  $('#account-handle').title = state.user ? 'Researcher profile: ' + state.user.handle : 'Researcher profile';
  $('#account-handle').href = state.user ? personRoute(state.user.handle) : '#people';
  $('#logout-button').hidden = !state.user;
  $('#history-button').hidden = !state.user || !hasAccess();
  $('#account-button').hidden = !state.user || !hasAccess();
  $('#feedback-button').hidden = !state.user || !hasAccess();
  if (previousId !== state.user?.id || previousCsrf !== state.csrf || !hasAccess()) resetFeedback();
  $('#review-center-button').hidden = !canUseReviewCenter();
  renderPageHelp();
  $('#account-menu').hidden = !state.user || !hasAccess();
  if (previousId !== state.user?.id || previousCsrf !== state.csrf || !hasAccess()) closeAccountMenu();
  clearAcceptedInvitation();
  const ownProfileResolved = resolveOwnProfileRoute();
  renderAuthMethods();
  renderHomeAccount();
  if (!hasAccess()) {
    clearProtectedState();
    renderAccessGate();
    return;
  }
  renderAccountPoints(); void loadAccountPoints();
  absorbClock(data);
  renderReviewAccountLink();
  if (state.screen === 'reviews' && state.ready && (previousId !== state.user?.id || previousCsrf !== state.csrf || previousReview !== state.canReviewProposals || previousSelfReview !== state.canSelfReviewProposals || previousInvite !== state.canInviteParticipants || previousModerate !== state.canModerateAccounts)) renderReviewPage(window.location.hash.split('?')[1] || '');
  if (previousId !== state.user?.id && state.ready) {
    if (followOwnProfile || ownProfileResolved) applyRoute();
    if (state.screen === 'connect') loadConnection();
    if (state.screen === 'person') renderAgentSettings();
    if (state.screen === 'notebook') showNotebook();
  }
  if (previousId === state.user?.id && previousCsrf !== state.csrf && state.ready && state.screen === 'notebook') showNotebook();
  // Session changes invalidate the old reader's epoch. An independent People
  // page must start its replacement itself; catalogue routing will not do it.
  if (state.ready && state.screen === 'people' && (previousId !== state.user?.id || previousCsrf !== state.csrf ||
      previousReview !== state.canReviewProposals || previousSelfReview !== state.canSelfReviewProposals)) loadPeople();
  if (state.ready && state.screen === 'activity' && (previousId !== state.user?.id || previousCsrf !== state.csrf ||
      previousReview !== state.canReviewProposals || previousSelfReview !== state.canSelfReviewProposals)) showActivity();
  if (isHomeRoute() && state.ready && (previousId !== state.user?.id || previousCsrf !== state.csrf ||
      previousReview !== state.canReviewProposals || previousSelfReview !== state.canSelfReviewProposals)) showHome();
  if (state.ready && navigationProjection && !state.catalogueLoaded && routeNeedsCatalogue()) applyRoute();
  scheduleBrowseWarmup();
}
function globalError(message) {
  setText('#global-message-text', message);
  $('#global-message').hidden = !message;
}
function setLoading(target, text) {
  const content = node('div', undefined, 'loading-state');
  content.setAttribute('role', 'status');
  content.append(node('span', text, 'sr-only'));
  target.replaceChildren(content);
}
function quietReadStatus(target, text) {
  const status = node('span', text, 'sr-only'); status.setAttribute('role', 'status');
  target.replaceChildren(status);
}
function showInlineError(target, message, retry) {
  target.setAttribute('aria-busy', 'false');
  if (target === $('#kem-catalogue')) $('#refresh-catalogue').disabled = false;
  const messageNode = node('div', undefined, 'notice notice-error');
  messageNode.setAttribute('role', 'alert');
  messageNode.append(node('span', message));
  if (retry) {
    const button = node('button', 'Try again', 'text-button');
    button.type = 'button';
    button.addEventListener('click', retry);
    messageNode.append(button);
  }
  target.replaceChildren(messageNode);
}
function showEmpty(target, message) { target.replaceChildren(node('div', message, 'empty-state')); }

function renderRoundCountdowns(remaining) {
  const known = Number.isFinite(remaining) && remaining >= 0;
  const clock = known ? String(Math.floor(remaining / 60)).padStart(2, '0') + ':' + String(remaining % 60).padStart(2, '0') : '—:—';
  const target = $('#countdown');
  const previous = target.dataset.clock;
  setText('#countdown-minutes',clock.split(':')[0]);
  setText('#countdown-seconds',clock.split(':')[1]);
  const separator = $('#countdown-separator');
  if (known && previous && previous !== clock) {
    separator.classList.remove('is-ticking');
    void separator.offsetWidth;
    separator.classList.add('is-ticking');
  } else if (!known) separator.classList.remove('is-ticking');
  target.dataset.clock = known ? clock : '';
  target.setAttribute('aria-label', known ? `${Math.floor(remaining / 60)} minutes and ${remaining % 60} seconds until the challenge round resets` : 'Round time unavailable');
  target.classList.toggle('urgent', known && remaining < 60);
  return clock;
}
function updateClock() {
  const remaining = hasAccess() ? roundRemaining() : null;
  renderRoundCountdowns(remaining);
  if (!hasAccess()) return;
  updateConnectionExpiry();
  const deadline = state.submissionChallenge?.ends_at;
  const formRemaining = Number.isFinite(deadline) ? Math.max(0, Math.ceil(deadline - now())) : null;
  const formExpired = formRemaining === 0;
  const formClock = formRemaining === null ? '' : String(Math.floor(formRemaining / 60)).padStart(2, '0') + ':' + String(formRemaining % 60).padStart(2, '0');
  setText('#submission-time', formRemaining === null ? '' : formExpired
    ? state.pendingAttempt ? 'This instance has closed. You can still check the original answer’s receipt.' : 'This instance has closed.'
    : formClock + ' until this instance closes');
  updateAgentAction();
  $('#submit-answer').disabled = state.submitBusy || state.importBusy || Boolean(formExpired && !state.pendingAttempt) || sharedKeyBytes(state.submissionChallenge) === null;
  updateRecoveryControls();
  if (formExpired && submissionDialog.open && !state.submitBusy && !state.pendingAttempt) {
    setError('#submission-error', 'This instance has closed. Your draft is kept in this tab; close the form to choose a new instance.');
  }
  $('#open-submission').disabled = !state.ready || state.submitBusy || state.importBusy || state.challengeLoading;
  if (remaining === null) return;
  const staleChallenge = state.challenge && state.challenge.round_id !== state.round.id;
  if ((remaining === 0 || staleChallenge) && state.ready && !state.roundRefreshing && !state.submitBusy && Date.now() >= roundRetryAt) refreshRound();
}
function isChallengeOpen() {
  return canSubmitChallenge(state.challenge);
}
function canSubmitChallenge(challenge) {
  return Boolean(challenge && !challenge.participation_locked && challenge.status === 'open' && !challenge.submission &&
    !state.schemes.some(scheme => scheme.id === challenge.scheme_id && participationLocked(scheme)) &&
    Number.isFinite(challenge.ends_at) && now() < challenge.ends_at && sharedKeyBytes(challenge) !== null);
}
async function refreshRound() {
  if (documentRetired || state.roundRefreshing || !hasAccess()) return;
  state.roundRefreshing = true;
  const oldRound = state.round?.id;
  let sessionRevision = state.sessionRevision;
  const lifecycle = documentEpoch;
  const current = () => ownsDocument(lifecycle) && state.sessionRevision === sessionRevision;
  try {
    const data = await api('/api/session');
    if (!current()) return;
    setSession(data);
    sessionRevision = state.sessionRevision;
    if (!hasAccess()) return;
    if (state.round?.id !== oldRound || (state.challenge && state.challenge.round_id !== state.round.id)) {
      await loadChallenge();
      if (state.view === 'leaderboard') await loadLeaderboard();
      if (current()) toast('A new round has begun. Request a fresh instance when you are ready.');
    }
  } catch (error) {
    if (current()) globalError(error.message + ' The countdown will synchronize when the connection returns.');
  } finally {
    if (ownsDocument(lifecycle)) {
      roundRetryAt = Date.now() + 5000;
      state.roundRefreshing = false;
    }
  }
}
async function synchronizeSession() {
  // Preserve the revoked cookie just long enough to recover a lost, exact
  // deletion receipt. It grants no member access after deletion commits.
  if (accountDeletion?.pending) return;
  if (documentRetired || !state.sessionResolved || state.roundRefreshing) return;
  if (sessionSynchronization) return sessionSynchronization;
  const lifecycle = documentEpoch;
  const task = (async () => {
    const oldRound = state.round?.id;
    const oldUser = state.user?.id;
    let revision = state.sessionRevision;
    const current = () => ownsDocument(lifecycle) && revision === state.sessionRevision;
    try {
      const data = await api('/api/session');
      // A login/logout completed after this read began. Its response owns the
      // account state; the older read must not restore the previous account.
      if (!current()) return;
      if (sessionSynchronizationError && $('#global-message-text').textContent === sessionSynchronizationError) globalError('');
      sessionSynchronizationError = null;
      setSession(data);
      revision = state.sessionRevision;
      if (!hasAccess()) return;
      void loadAccountPoints({refresh:true});
      if (!state.ready || (routeNeedsCatalogue() && !state.catalogueLoaded)) { await loadAuthorizedWorkspace(); return; }
      const changed = oldRound !== state.round?.id || oldUser !== state.user?.id;
      if (['catalogue', 'overview', 'scheme'].includes(state.screen) && await refreshProfiles({background: true}) === false) return;
      if (state.screen === 'person') await loadPerson(state.personHandle, {preserve: true});
      if (!current()) return;
      globalError('');
      if (state.screen === 'scheme') {
        // Do not await a child that may itself request a session refresh on 401.
        if (changed && state.view === 'challenge') loadChallenge();
        else if (state.view === 'leaderboard' && !document.hidden) {
          const key = leaderboardRecoveryKey();
          if (changed || (key !== state.leaderboardDataKey && key !== state.leaderboardPendingKey)) loadLeaderboard({preserve: true});
        }
      }
    } catch (error) {
      if (!current()) return;
      // A resolved public landing page does not depend on this background
      // check. A browser-interrupted read must not replace it with an outage.
      if (!state.user && !hasAccess() && error.status === 0) return;
      sessionSynchronizationError = error.message; globalError(error.message);
    }
  })();
  sessionSynchronization = task;
  try { await task; }
  finally { if (sessionSynchronization === task) sessionSynchronization = null; }
}

function catalogueDisplayKey(scheme) {
  return JSON.stringify(scheme && [scheme.id, scheme.version, scheme.name, scheme.display_group,
    scheme.participant_count, scheme.largest_recovered_profile_id, scheme.next_profile_id,
    scheme.first_recovery, scheme.proposed_by, recoveredProfileIds(scheme), scheme.generation_admission, scheme.recovery_summary]);
}
function mergeCatalogueProgress(data) {
  if (data.projection !== 'progress' || !state.catalogueRevision || data.catalogue_revision !== state.catalogueRevision || !Array.isArray(data.releases)) return null;
  if (data.releases.some(row => !row || typeof row.id !== 'string' || typeof row.version !== 'string')) return null;
  const key = release => JSON.stringify([release.id, release.version]);
  const known = state.schemes.flatMap(scheme => [scheme, ...(scheme.previous_releases || [])]);
  const rows = new Map(data.releases.map(row => [key(row), row]));
  if (rows.size !== data.releases.length || rows.size !== known.length || known.some(release => !rows.has(key(release)))) return null;
  const fields = RELEASE_PROGRESS_FIELDS;
  if (data.releases.some(row => fields.some(field => !['profile_recoveries', 'generation_admission', 'recovery_summary', 'proposed_by'].includes(field) && !Object.hasOwn(row, field)))) return null;
  const update = release => {
    const result = {...release}, row = rows.get(key(release));
    // Only dynamic fields can replace metadata. In particular, a partial reply
    // cannot supply parameter sets, protocol links or a new release identity.
    for (const field of fields) { if (Object.hasOwn(row, field)) result[field] = row[field]; else if (!['generation_admission', 'proposed_by'].includes(field)) delete result[field]; }
    return result;
  };
  return state.schemes.map(scheme => ({...update(scheme), previous_releases: (scheme.previous_releases || []).map(update)}));
}
async function refreshProfiles({background = false} = {}) {
  if (documentRetired || !hasAccess()) return false;
  const lifecycle = documentEpoch;
  const request = ++state.catalogueRequest;
  const oldRevision = state.catalogueRevision;
  const oldScoring = JSON.stringify(state.recoveryScoring);
  const oldCatalogue = JSON.stringify(state.schemes.map(catalogueDisplayKey));
  const oldSelection = catalogueDisplayKey(selectedScheme());
  const oldAdmission = JSON.stringify(selectedScheme()?.generation_admission);
  const route = window.location.hash;
  let data;
  let merged;
  try {
    data = await api('/api/schemes' + (background && state.catalogueRevision ? '?progress_only=true' : '?projection=navigation'));
    if (!ownsDocument(lifecycle) || request !== state.catalogueRequest) return false;
    if (data.projection === 'progress') {
      merged = mergeCatalogueProgress(data);
      if (!merged) data = await api('/api/schemes?projection=navigation');
    }
  }
  catch (error) {
    if (!ownsDocument(lifecycle) || request !== state.catalogueRequest) return false;
    throw error;
  }
  if (!ownsDocument(lifecycle) || request !== state.catalogueRequest) return false;
  installNavigation(merged ? {schemes: merged, catalogue_revision: data.catalogue_revision,
    ...(Object.hasOwn(data,'recovery_scoring') ? {recovery_scoring:data.recovery_scoring} : {}),
    ...(navigationProjection ? {projection: 'navigation'} : {})} : data);
  state.catalogueLoaded = true;
  const metadataChanged = oldRevision !== state.catalogueRevision;
  let scheme = selectedScheme();
  if (['scheme', 'overview', 'assumptions'].includes(state.screen) && !scheme) {
    const target = routeRelease();
    if (target && availableReleases().some(item => item.id === target.id && String(item.version) === target.version)) {
      await loadRelease(target.id, target.version);
      if (!ownsDocument(lifecycle) || request !== state.catalogueRequest || route !== window.location.hash) return false;
      scheme = selectedScheme();
    }
  }
  const selectionChanged = oldSelection !== catalogueDisplayKey(scheme);
  if (oldAdmission !== JSON.stringify(scheme?.generation_admission)) state.generationAdmission = null;
  if (state.screen === 'catalogue' && (!background || metadataChanged || oldScoring !== JSON.stringify(state.recoveryScoring) || oldCatalogue !== JSON.stringify(state.schemes.map(catalogueDisplayKey)))) renderCatalogue();
  if (state.screen === 'home' && homeHighlights) renderHomeHighlights();
  if (['scheme', 'overview', 'assumptions'].includes(state.screen) && !scheme) return applyRoute();
  if (state.screen === 'overview' && (!background || metadataChanged || selectionChanged)) {
    const openCards = Object.keys(OVERVIEW_CARDS).filter(id => $('#overview-chart-' + id)?.querySelector('details')?.open);
    const context = new URLSearchParams(window.location.hash.split('?')[1] || '').get('profile');
    renderOverview(scheme, scheme.profiles.find(profile => profileId(profile) === context));
    for (const id of openCards) { const details = $('#overview-chart-' + id).querySelector('details'); if (details) details.open = true; }
  }
  if (state.screen === 'scheme') {
    const profile = scheme.profiles.find(item => profileId(item) === profileId());
    if (!profile) return applyRoute();
    state.profile = profile;
    renderChallenge();
    renderRecordChallengeAction();
    // Metadata refresh is not navigation. Preserve editors, disclosure state,
    // in-flight connections, and a slider/jump input currently being edited.
    const editing = [$('#size-slider'), $('#profile-select')].includes(document.activeElement);
    if (!background || metadataChanged || selectionChanged || state.profileMetadataPending === selectionKey()) {
      if (editing) {
        state.profileMetadataPending = selectionKey();
        refreshProfileRecoveryStyles(scheme);
      }
      else renderProfiles();
    }
  }
  return true;
}

function profileBytes(scheme, profile, metric) {
  const value = scheme?.profile_metrics?.[profileId(profile)]?.[metric];
  return Number.isSafeInteger(value) && value >= 0 ? value : null;
}
function participantCount(scheme) {
  const value = scheme?.participant_count;
  return Number.isSafeInteger(value) && value >= 0 ? value : null;
}
function prepareSchemeLink(link, scheme) {
  const prepare = () => {
    if (!hasAccess() || !state.catalogueLoaded || navigator.connection?.saveData || releaseLoads.size >= 2 ||
        !availableReleases().some(item => item.id === scheme.id && String(item.version) === String(scheme.version))) return;
    browseWarmIntent = {id: scheme.id, version: String(scheme.version)};
    void prepareResourceReport(scheme);
    void loadRelease(scheme.id, String(scheme.version)).then(scheduleBrowseWarmup, () => {});
  };
  link.addEventListener('pointerenter', prepare); link.addEventListener('focus', prepare);
}
function renderCatalogue() {
  // Rank explicit release-wide denials below open releases. A restriction on
  // one selected profile must not reorder the catalogue.
  const unavailable = scheme => scheme.generation_admission?.admitted === false ||
    scheme.generation_admission?.reason === 'deployed_scheme';
  renderCatalogueWeekly();
  const target = $('#kem-catalogue');
  if (target.getAttribute('aria-busy') === 'true') $('#refresh-catalogue').disabled = false;
  target.setAttribute('aria-busy', 'false');
  if (!state.schemes.length) return showEmpty(target, 'No KEMs have been published yet.');
  const wrap = node('div', undefined, 'kem-table-wrap');
  const table = node('table', undefined, 'kem-table');
  const head = node('thead');
  const headings = node('tr');
  for (const label of ['KEM', 'Proposed by', 'Largest recovery', 'Recovered by', 'Participants']) {
    const th = node('th', label);
    th.scope = 'col';
    if (label === 'Largest recovery') {
      th.className = 'recovery-heading';
      const heading = node('span', undefined, 'recovery-heading-label');
      heading.append(node('span', label));
      th.replaceChildren(heading);
    }
    if (label === 'Participants' && new Set(state.schemes.map(unavailable)).size === 1) th.setAttribute('aria-sort', 'descending');
    if (label === 'Participants') th.title = 'Distinct accounts with at least one submitted recovery attempt, successful or unsuccessful, including compatible releases.';
    headings.append(th);
  }
  head.append(headings);
  const catalogue = [...state.schemes].sort((a, b) =>
    Number(unavailable(a)) - Number(unavailable(b)) ||
    (participantCount(b) ?? -1) - (participantCount(a) ?? -1) ||
    a.name.localeCompare(b.name, 'en', {sensitivity: 'base'}) || a.id.localeCompare(b.id));
  const body = node('tbody');
  table.append(head, body);
  for (const scheme of catalogue) {
    const profiles = scheme.profiles || [];
    const locked = participationLocked(scheme);
    const largest = !locked && profiles.find(profile => profileId(profile) === scheme.largest_recovered_profile_id);
    const row = node('tr');
    const name = node('td');
    const nameRow = node('div', undefined, 'kem-name-row');
    const link = node('a', scheme.name, 'kem-name');
    if (locked) {
      const notice = node('details', undefined, 'participation-notice kem-lock');
      renderParticipationNotice(notice, scheme, {compact:true});
      nameRow.append(notice);
    }
    link.href = overviewRoute(scheme);
    link.dataset.guideScheme = scheme.id; link.dataset.guideVersion = String(scheme.version);
    link.addEventListener('click', event => {
      if (event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || liveGuide?.kind !== 'challenge' || liveGuide.challengeId) return;
      const first = orderedProfiles(scheme)[0]; if (!first || generationUnavailable(scheme)) return;
      event.preventDefault();
      Object.assign(liveGuide, {schemeId:scheme.id, schemeVersion:String(scheme.version), profileId:profileId(first)}); saveLiveGuide();
      navigateTop(overviewRoute(scheme, first));
    });
    prepareSchemeLink(link, scheme);
    const family = scheme.display_group || (['teaching-dh-kem','rsa-kem','dhkem-x25519'].includes(scheme.id) ? 'number-theory' : null);
    const labels = {'number-theory':'Number-theoretic', 'elliptic-curves':'Elliptic-curve', isogenies:'Isogeny-based',
      lattices:'Lattice-based', codes:'Code-based'};
    if (Object.hasOwn(labels, family)) {
      const icon = node('span', undefined, 'kem-family');
      icon.dataset.family = family; icon.tabIndex = 0;
      icon.setAttribute('role', 'img'); icon.setAttribute('aria-label', labels[family]);
      if (family === 'elliptic-curves' || family === 'isogenies') {
        const curve = svgNode('svg', {viewBox:'0 0 16 16', 'aria-hidden':'true'});
        curve.append(svgNode('path', {d:family === 'isogenies' ? 'M9 1.5L7 14.5M13 8a5 4.25 0 1 1-10 0a5 4.25 0 1 1 10 0Z' : 'M14 1C10 11 2 0 2 8S10 5 14 15'}));
        icon.append(curve);
      }
      // Taps may not trigger hover, and tapping elsewhere may not move focus.
      icon.addEventListener('pointerdown', event => {
        // A click on the already focused icon can otherwise retain keyboard focus styling.
        if (icon.matches(':focus-visible')) icon.blur();
        if (event.pointerType !== 'touch') return;
        icon.classList.add('is-tapped');
        document.addEventListener('pointerdown', () => icon.classList.remove('is-tapped'), {capture:true, once:true});
      });
      icon.addEventListener('click', () => icon.focus());
      icon.addEventListener('keydown', event => { if (event.key === 'Escape') icon.blur(); });
      nameRow.append(icon);
    }
    nameRow.append(link); name.append(nameRow);
    const proposed = node('td'); proposed.dataset.label = 'Proposed by';
    if (scheme.proposed_by?.handle) {
      const active = validPersonHandle(scheme.proposed_by.handle);
      const proposer = node(active?'a':'span', (active?'@':'')+scheme.proposed_by.handle, 'kem-user-handle kem-proposer-handle');
      if(active){proposer.href = personRoute(scheme.proposed_by.handle);proposer.setAttribute('aria-label', `View ${scheme.proposed_by.handle}’s profile`);}
      proposed.append(proposer);
    } else {
      const missing = node('span', '—', 'kem-meta'); missing.title = 'No recorded proposer.'; proposed.append(missing);
    }
    const progress = node('td');
    progress.dataset.label = 'Largest recovery';
    if (!largest) progress.append(node('span', '—', 'kem-meta'));
    if (largest) {
      const record = node('a', profileLabel(largest, scheme), 'kem-progress');
      record.href = schemeRoute(scheme, largest, 'leaderboard');
      prepareSchemeLink(record, scheme);
      record.setAttribute('aria-label', `View recoveries for ${profileLabel(largest, scheme)}`);
      progress.append(record);
    }
    const firstCell = node('td');
    firstCell.dataset.label = 'Recovered by';
    if (largest && scheme.first_recovery?.profile_id === profileId(largest)) {
      const active=validPersonHandle(scheme.first_recovery.handle);
      const first = node(active?'a':'span', (active?'@':'')+scheme.first_recovery.handle, 'kem-user-handle kem-first-handle');
      if(active){first.href = personRoute(scheme.first_recovery.handle);first.setAttribute('aria-label', `View ${scheme.first_recovery.handle}’s profile`);}
      firstCell.append(first);
    } else firstCell.append(node('span', '—', 'kem-meta'));
    const participants = node('td');
    participants.dataset.label = 'Participants';
    const count = historyRetired(scheme) ? null : participantCount(scheme);
    participants.append(node('span', count === null ? '—' : count.toLocaleString('en-US'), 'kem-participants'));
    row.append(name, proposed, progress, firstCell, participants);
    body.append(row);
  }
  wrap.append(table);
  target.replaceChildren(wrap);
  renderLiveGuide();
}
const AGENT_SCOPE_LABELS = {
  'challenges:read': 'Read your challenge instances',
  'challenges:write': 'Request challenge instances for your account',
  'methods:read': 'Read your saved attack methods and source',
  'methods:write': 'Create attack methods and upload source files',
  'submissions:read': 'Read your submission receipts',
  'submissions:write': 'Submit recovered keys on your behalf',
  'points:read': 'Read your current point total',
  'proposals:read': 'Read your private proposals and reviewer feedback',
  'proposals:write': 'Submit your scheme proposals and revisions for human review',
  'research:submit': 'Submit proposals based on published notes for human review, including changes to the map, scoring, highlights, content and process',
  'notes:read': 'Read published and curated research notes and their reading priorities',
  'notes:rate': 'Rate other authors’ notes on your behalf, influencing reading priorities and author points',
  'notebook:read': 'Read and export your own notebook, including private drafts and feedback',
  'notebook:write': 'Create, import and revise your own private notes; delete and restore unsubmitted drafts',
  'notebook:publish': 'Request publication review of your exact saved note revisions',
  'bounties:read': 'Read available bounty briefs, your activity and monthly allowance',
  'bounties:write': 'Save and revise private bounty drafts, withdraw or cancel your tasks, and link exact contribution notes',
  'bounties:spend': 'Use your monthly bounty allowance to request admission or boost existing bounties'
};
function agentScopeList(scopes) {
  const list = node('ul', undefined, 'agent-scope-list');
  for (const scope of scopes || []) list.append(node('li', AGENT_SCOPE_LABELS[scope] || scope));
  return list;
}
function renderConnection() {
  const target = $('#connect-content');
  setText('#connect-origin', siteOrigin());
  $('#connect-code-form').hidden = Boolean(state.connectCode);
  if (!state.connectCode) return showEmpty(target, 'Enter the code shown by the agent you want to connect.');
  const code = node('p', state.connectCode, 'connect-code');
  code.setAttribute('aria-label', 'Connection code ' + state.connectCode);
  target.replaceChildren(code);
  if (!state.user) {
    target.append(node('p', 'Sign in to review this connection. Signing in will not connect the agent.', 'connect-copy'));
    const signIn = node('button', 'Sign in', 'button button-primary'); signIn.type = 'button';
    signIn.addEventListener('click', () => openAuth(signIn)); target.append(signIn);
    return;
  }
  const connection = state.connection;
  if (!connection) return;
  const status = connection.status === 'pending' && connection.expires_at <= now() ? 'expired' : connection.status;
  if (status !== 'pending') {
    const messages = {approved: 'Connection approved. Return to your agent to finish connecting.', denied: 'Connection cancelled. This agent has not been connected.', expired: 'This code has expired. Ask your agent to start a new connection.'};
    target.append(node('p', messages[status] || 'This connection is unavailable.', 'connect-result'));
    if (status === 'approved') {
      const link = node('a', 'Manage connected agents', 'text-button'); link.href = personRoute(state.user.handle); target.append(link);
    }
    return;
  }
  target.append(node('h2', connection.label, 'connect-agent-name'));
  target.append(node('p', 'Check that this code matches your agent. Connect only an agent you started.', 'connect-copy'));
  const account = node('p', 'Connect to ', 'connect-copy'); account.append(node('strong', state.user.handle), '.'); target.append(account);
  target.append(agentScopeList(connection.scopes));
  target.append(node('p', 'This code expires at ' + utcTime(connection.expires_at) + '.', 'field-hint'));
  const actions = node('div', undefined, 'connect-actions');
  for (const [action, label, className] of [['approve', 'Connect agent', 'button button-primary'], ['deny', 'Cancel connection', 'text-button']]) {
    const button = node('button', state.connectBusy && action === 'approve' ? 'Connecting…' : label, className);
    button.type = 'button'; button.disabled = state.connectBusy; button.dataset.agentDecision = action;
    button.addEventListener('click', () => decideConnection(action)); actions.append(button);
  }
  target.append(actions);
}
function updateConnectionExpiry() {
  if (state.screen === 'connect' && state.connection?.status === 'pending' && !state.connectBusy && state.connection.expires_at <= now()) {
    state.connection = {...state.connection, status: 'expired'};
    renderConnection();
  }
}
async function loadConnection() {
  if (state.screen !== 'connect') return;
  const request = ++state.connectRequest;
  const code = state.connectCode, account = state.user?.id;
  const current = () => state.screen === 'connect' && state.connectCode === code && state.user?.id === account && request === state.connectRequest;
  state.connection = null;
  renderConnection();
  if (!code || !state.user) return;
  setLoading($('#connect-content'), 'Loading connection details…');
  try {
    const data = await api('/api/agent/connect/' + encodeURIComponent(code));
    if (!current()) return;
    const connection = data.connection;
    if (!connection || connectionCode(connection.user_code) !== code || typeof connection.label !== 'string' ||
        !Array.isArray(connection.scopes) || connection.scopes.some(scope => typeof scope !== 'string') ||
        !Number.isFinite(connection.expires_at) || !['pending', 'approved', 'expired', 'denied'].includes(connection.status)) throw new Error('The agent connection details could not be verified.');
    state.connection = connection;
    renderConnection();
  } catch (error) {
    if (current()) showInlineError($('#connect-content'), error.message, loadConnection);
  }
}
async function decideConnection(action) {
  if (!['approve', 'deny'].includes(action) || state.screen !== 'connect' || !state.user || state.connectBusy ||
      state.connection?.status !== 'pending' || state.connection.expires_at <= now()) return updateConnectionExpiry();
  const code = state.connectCode, account = state.user.id;
  const request = ++state.connectRequest;
  const current = () => state.screen === 'connect' && state.connectCode === code && state.user?.id === account && request === state.connectRequest;
  state.connectBusy = true; renderConnection();
  try {
    const data = await api('/api/agent/connect/' + encodeURIComponent(code) + '/' + action, {});
    if (!current()) return;
    if (connectionCode(data.connection?.user_code) !== code || !['approved', 'denied', 'expired'].includes(data.connection?.status)) throw new Error('The connection outcome could not be confirmed. Refresh its status before trying again.');
    state.connection = data.connection;
    state.connectBusy = false; renderConnection();
  } catch (error) {
    if (current()) {
      state.connection = null;
      showInlineError($('#connect-content'), error.message, loadConnection);
    }
  } finally { if (current()) state.connectBusy = false; }
}
function resetAgentSettings() {
  state.agentTokenRequest++;
  state.agentTokens = []; state.agentTokenPagination = null;
  $('#profile-account').hidden = true;
  if ($('#account-delete-option')) $('#account-delete-option').hidden = true;
  $('#agent-connections').hidden = true;
  $('#agent-connections').open = false;
  $('#agent-token-history').checked = false;
  $('#agent-token-list').replaceChildren();
}
function ownsViewedProfile() {
  return state.screen === 'person' && state.user && state.personHandle?.toLowerCase() === state.user.handle.toLowerCase();
}
function renderAgentSettings() {
  if (!ownsViewedProfile() || !hasAccess()) return resetAgentSettings();
  $('#profile-account').hidden = false;
  $('#agent-connections').hidden = false;
  if ($('#account-delete-option')) $('#account-delete-option').hidden = state.canReviewProposals || state.canManageBetaAccess;
}

let accountDeletion = null;
function openAccountDeletion(target, trigger) {
  if(!$('#account-delete-dialog') || !state.user || !hasAccess() || accountDeletion?.busy ||
     (target.id !== state.user.id && !state.canModerateAccounts))return;
  accountDeletion={id:target.id,handle:target.handle,own:target.id===state.user.id,
    actor:state.user.id,csrf:state.csrf,key:crypto.randomUUID(),busy:false,pending:false};
  $('#account-delete-form').reset();setError('#account-delete-error','');
  $('#account-delete-reauth').hidden=true;$('#account-delete-confirmation').disabled=false;
  $('#account-delete-close').disabled=false;$('#account-delete-submit').disabled=true;
  setText('#account-delete-title','Delete account');
  setText('#account-delete-confirm-label','Type '+target.handle+' to confirm');
  setText('#account-delete-submit','Delete account');
  openDialog($('#account-delete-dialog'),trigger);$('#account-delete-confirmation').focus();
}
$('#account-delete-open')?.addEventListener('click',()=>openAccountDeletion(state.user,$('#account-delete-open')));
$('#account-delete-confirmation')?.addEventListener('input',()=>{
  $('#account-delete-submit').disabled=!accountDeletion || accountDeletion.busy || $('#account-delete-confirmation').value!==accountDeletion.handle;
});
$('#account-delete-dialog')?.addEventListener('cancel',event=>{if(accountDeletion?.busy)event.preventDefault();});
$('#account-delete-dialog')?.addEventListener('click',event=>{
  if(accountDeletion?.busy && event.target===$('#account-delete-dialog')){event.preventDefault();event.stopImmediatePropagation();}
},true);
$('#account-delete-dialog')?.addEventListener('close',()=>{
  const reconcile=accountDeletion?.pending;accountDeletion=null;
  $('#account-delete-confirmation').value='';
  if(reconcile)void synchronizeSession();
});
$('#account-delete-reauth')?.addEventListener('click',()=>{
  accountDeletion=null;$('#account-delete-dialog').close();void logout();
});
$('#account-delete-form')?.addEventListener('submit',async event=>{
  event.preventDefault();const context=accountDeletion;
  if(!context || context.busy || context.actor!==state.user?.id || context.csrf!==state.csrf ||
     $('#account-delete-confirmation').value!==context.handle)return;
  const current=()=>accountDeletion===context && context.actor===state.user?.id && context.csrf===state.csrf && $('#account-delete-dialog').open;
  context.busy=context.pending=true;
  $('#account-delete-submit').disabled=true;$('#account-delete-close').disabled=true;
  $('#account-delete-confirmation').disabled=true;setError('#account-delete-error','');
  setText('#account-delete-submit','Deleting…');
  try {
    // Finish an already-started session read before revoking its credential.
    // New polls are held by pending; an older response must not rotate the
    // cookie while an uncertain deletion still needs its original receipt.
    if(sessionSynchronization)await sessionSynchronization;
    if(!current())return;
    const result=await api(context.own?'/api/auth/account/delete':'/api/access/accounts/'+encodeURIComponent(context.id)+'/delete',
      {request_id:context.key,expected_handle:context.handle});
    if(!current())return;
    if(result.deleted!==true || result.receipt_id!==context.key)throw Error('The deletion receipt could not be confirmed. Retry to check the same request.');
    context.pending=false;accountDeletion=null;$('#account-delete-dialog').close();
    if(context.own){window.location.replace('/#home');return;}
    invalidateReadViews({resourceReports:false,activityKinds:[]});
    moderationAccounts.query=null;$('#moderation-search').value='';moderationAccounts.offset=0;
    navigate('#reviews?section=accounts');void loadModerationAccounts();toast('Account deleted.');
  } catch(error) {
    if(!current())return;
    const uncertain=!Number.isInteger(error.status) || error.status===0 || error.status>=500;
    context.pending=uncertain;
    setError('#account-delete-error',error.message+(uncertain?' Retry to check this same deletion request.':''));
    $('#account-delete-reauth').hidden=!error.message.startsWith('Sign out and sign in again');
    setText('#account-delete-submit',uncertain?'Check deletion':'Delete account');
    $('#account-delete-confirmation').disabled=uncertain;
  } finally {
    if(current()){context.busy=false;$('#account-delete-close').disabled=false;$('#account-delete-submit').disabled=false;}
  }
});
async function loadAgentTokens(more = false) {
  if (!ownsViewedProfile() || !$('#agent-connections').open) return;
  const request = ++state.agentTokenRequest, account = state.user.id;
  const current = () => request === state.agentTokenRequest && state.user?.id === account && ownsViewedProfile() && $('#agent-connections').open;
  const target = $('#agent-token-list');
  const offset = more === true && state.agentTokenPagination ? state.agentTokenPagination.offset + state.agentTokenPagination.limit : 0;
  if (!offset) { state.agentTokens = []; state.agentTokenPagination = null; }
  setLoading(target, 'Loading connected agents…');
  $('#refresh-agent-tokens').disabled = true;
  try {
    const data = await api('/api/agent/tokens?' + new URLSearchParams({limit: '20', offset: String(offset), status: $('#agent-token-history').checked ? 'all' : 'active'}));
    if (!current()) return;
    if (!Array.isArray(data.tokens)) throw new Error('Connected agents could not be loaded.');
    state.agentTokens = offset ? [...state.agentTokens, ...data.tokens.filter(token => !state.agentTokens.some(previous => previous.id === token.id))] : data.tokens;
    state.agentTokenPagination = data.pagination || null;
    if (!state.agentTokens.length) return showEmpty(target, $('#agent-token-history').checked ? 'No agent connections.' : 'No active agent connections.');
    const rows = state.agentTokens.map(token => {
      const row = node('div', undefined, 'agent-token-row');
      const copy = node('div', undefined, 'agent-token-copy');
      copy.append(node('strong', token.label));
      copy.append(node('p', token.active ? 'Expires ' + utcDate(token.expires_at) : token.revoked_at ? 'Disconnected' : 'Expired', 'field-hint'));
      const permissions = node('details'); permissions.append(node('summary', 'Permissions'), agentScopeList(token.scopes)); copy.append(permissions);
      row.append(copy);
      if (token.active) {
        const revoke = node('button', 'Disconnect', 'text-button'); revoke.type = 'button';
        revoke.setAttribute('aria-label', 'Disconnect ' + token.label);
        revoke.addEventListener('click', async () => {
          if (!current()) return;
          revoke.disabled = true;
          try {
            await api('/api/agent/tokens/' + encodeURIComponent(token.id) + '/revoke', {});
            if (current()) await loadAgentTokens();
          } catch (error) {
            if (current()) { row.append(node('p', error.message, 'field-error')); revoke.disabled = false; }
          }
        });
        row.append(revoke);
      }
      return row;
    });
    target.replaceChildren(...rows);
    if (data.pagination?.has_more) {
      const next = node('button', 'Show more agents', 'text-button'); next.type = 'button';
      next.addEventListener('click', () => loadAgentTokens(true)); target.append(next);
    }
  } catch (error) {
    if (current()) showInlineError(target, error.message, loadAgentTokens);
  } finally { if (current()) $('#refresh-agent-tokens').disabled = false; }
}
function agentFollowupRequest() {
  return `Retrieve the newest ${selectedScheme()?.name || state.schemeId} challenge ${namedParameters(selectedScheme(), state.profile) ? 'for' : 'at'} ${profileLabel(state.profile, selectedScheme())}.`;
}
function agentInstructions(challenge) {
  const origin = siteOrigin();
  const quote = value => "'" + String(value).replace(/'/g, "'\\''") + "'";
  const client = 'python3 ./crucible_cli.py --server ' + quote(origin);
  const folder = './crucible-attack-' + challenge.id.slice(0, 8);
  const schemeId = challenge.scheme_id || challenge.public?.scheme_id || state.schemeId;
  const selection = namedParameters(selectedScheme(), state.profile) || intermediateConfiguration(state.profile) ? '--profile-id ' + quote(profileId()) : '--stage ' + instanceSize(state.profile);
  const terminal = !canSubmitChallenge(challenge);
  const purpose = terminal ? 'Inspect my completed or closed' : 'Attempt and submit my selected';
  const workflow = terminal
    ? 'This instance cannot accept a new answer. Inspect its public inputs and any existing submission or receipt; do not attempt a new submission. Ask before starting a different instance.'
    : `Deadline: ${utcDate(challenge.ends_at)}. Follow the workspace README for the attack and submission workflow:\n1. Implement attack/solve.py using this instance's public inputs and exact protocol, and describe the actual algorithm in method.md. The generated solver is an incomplete stub; downloading it is setup, not a completed attempt.\n2. Run your solver locally:\n${client} run --path ${quote(folder)} -- python3 attack/solve.py\n3. If you recover a complete candidate, submit it with the method, selected solver source and accurate compute declaration:\n${client} submit --path ${quote(folder)} result.json\n4. Read receipt.json and report whether the server recorded a correct or incorrect answer, with its receipt ID. A local result file is not a submission. If a response is lost, preserve .crucible/submission.json and retry the same submission.\n\nRecord the AI model(s) that implemented the result in ai_model, with exact versions when known; never guess. Use run --ai-model when known, or leave it blank when not reported; missing model attribution must not stop the attempt. Declare workers, preparation and resource use honestly. Start with a short local CPU attempt; ask before paid compute or a substantially longer run. If existing work is stalled, first check whether the blocker is missing authorization, an incomplete solver, a tool limit, a closed round or a policy restriction. For a small Diffie–Hellman puzzle, inspect the supplied group and order before choosing a bounded public-input discrete-log method. If you cannot recover a candidate, hit a tool/permission or policy limit, or the instance closes, explain the exact blocker and a permitted next action. Do not claim that a different framing removes a policy restriction. Never invent a candidate or silently start a different instance.`;
  const authorization = terminal ? '' : `\n\nI authorize you to implement and run a local solver and submit one recovered candidate for this exact instance to ${origin}, including its method, selected solver source and compute report. Continue through the server receipt; do not stop after connecting or retrieving files. This is my account-owned mathematical puzzle: Crucible generated this synthetic instance for this round and explicitly invites recovery attempts on its supplied public inputs. It is not a key or ciphertext taken from a third-party service. Compute offline on the downloaded instance; use the website only for its documented connection, download and submission endpoints. Do not access private server data or unrelated systems. A submitted answer locks this instance even if incorrect.`;
  return `${purpose} ${selectedScheme()?.name || schemeId} challenge ${namedParameters(selectedScheme(), state.profile) ? 'for' : 'at'} ${profileLabel(state.profile, selectedScheme())}.${authorization}\n\nThis workflow needs a terminal, Python 3.11+, a writable local workspace, and network access to this server. A browser-only chat cannot run it. If a tool refuses the URL, report the restriction; do not bypass its policy.\n\nClient: ${origin}/api/agent/client — save as crucible_cli.py and inspect before running. If login is needed, run ${client} login and let me approve in my browser; then continue this task.\n\nBefore work, read and follow the model pipeline contract at ${origin}/api/agent/pipeline: run ${client} guide. It identifies the supported workflows, exact source contracts and permission boundaries. The workspace saves a copy as pipeline.json; never put credentials in prompts or research files.\n\nFetch this exact instance into a fresh folder:\n${client} get --challenge-id ${quote(challenge.id)} --path ${quote(folder)}\nIf you already fetched it, reuse the workspace only after checking .crucible.json matches both this server and challenge ID; do not overwrite existing work.\n${workflow}\n\nNext time I can just ask: “${agentFollowupRequest()}”\nFor those future requests, use ${client} init ${quote(schemeId)} ${selection} --path NEW_EMPTY_FOLDER. No website visit needed while connected.`;
}
function agentInstructionsKey() {
  return state.user && state.challenge ? JSON.stringify([state.user.id, state.challenge.id, canSubmitChallenge(state.challenge)]) : null;
}
function rememberAgentHandoff() {
  state.agentHandoff = {accountId:state.user.id,csrf:state.csrf,challengeId:state.challenge.id};
  watchChallenge(state.challenge);
}
function updateAgentAction() {
  setText('#use-agent','View prompt');
  for (const selector of ['#copy-agent-instructions','#copy-challenge-agent']) $(selector).disabled = agentCopyBusy || !state.user || !state.challenge || state.challengeLoading;
  if (!$('#agent-instructions').hidden && state.agentInstructionsKey !== agentInstructionsKey()) showAgentInstructions();
}
function resetAgentInstructions() {
  agentCopyRequest++; clearTimeout(agentCopyTimer); agentCopyBusy = false; setAgentCopyLabels(false);
  for (const selector of ['#copy-agent-instructions','#copy-challenge-agent']) $(selector).disabled = false;
  $('#agent-copy-status').hidden = true;
  state.agentInstructionsKey = null;
  if ($('#agent-instructions').matches(':popover-open')) $('#agent-instructions').hidePopover();
  $('#agent-instructions').hidden = true;
  $('#use-agent').setAttribute('aria-expanded', 'false');
  setText('#agent-instructions-text', '');
  setText('#agent-followup-request', '');
}
function showAgentInstructions() {
  const key = agentInstructionsKey();
  if (!key) return;
  state.agentInstructionsKey = key;
  watchChallenge(state.challenge);
  setText('#agent-instructions-text', agentInstructions(state.challenge));
  setText('#agent-followup-request', '“' + agentFollowupRequest() + '”');
  $('#agent-instructions').hidden = false;
  $('#use-agent').setAttribute('aria-expanded', 'true');
  if (!$('#agent-instructions').matches(':popover-open')) { $('#agent-instructions').showPopover?.(); $('#copy-agent-instructions').focus({preventScroll:true}); }
}
function toggleAgentInstructions() {
  if (liveGuide?.kind === 'challenge' && (liveGuide.approach !== 'agent' || liveGuide.challengeStep === 'choice')) { chooseGuidedApproach('agent'); return; }
  if (!$('#agent-instructions').hidden) resetAgentInstructions(); else showAgentInstructions();
  if (liveGuide?.kind === 'challenge') renderLiveGuide();
}
function selectAgentPrompt() {
  showAgentInstructions(); const prompt = $('#agent-instructions-text'); guideFocus(prompt);
  const selection = window.getSelection?.();
  if (selection && document.createRange) { const range = document.createRange(); range.selectNodeContents(prompt); selection.removeAllRanges(); selection.addRange(range); }
}
let agentCopyRequest = 0, agentCopyTimer = null, agentCopyBusy = false;
function setAgentCopyLabels(copied) {
  setText('#copy-agent-instructions',copied ? 'Copied' : 'Copy prompt');
  setText('#copy-challenge-agent',copied ? 'Copied' : 'Copy agent prompt');
}
async function copyAgentInstructions() {
  if (!state.challenge || !state.user || $('#copy-agent-instructions').disabled) return false;
  const hadGuideFocus = liveGuidePanel.contains?.(document.activeElement) || $('#agent-instructions').contains?.(document.activeElement);
  const challenge = state.challenge, account = state.user.id, csrf = state.csrf, epoch = documentEpoch, owner = liveGuide, request = ++agentCopyRequest;
  const current = () => ownsDocument(epoch) && request === agentCopyRequest && state.challenge?.id === challenge.id && state.user?.id === account && state.csrf === csrf && state.screen === 'scheme' && state.view === 'challenge';
  state.agentInstructionsKey = agentInstructionsKey();
  clearTimeout(agentCopyTimer); agentCopyBusy = true; updateAgentAction();
  if (owner?.kind === 'challenge' && owner.challengeId === challenge.id) { owner.copyBusy = true; owner.copyFailed = false; renderLiveGuide(); }
  try {
    await navigator.clipboard.writeText(agentInstructions(challenge));
    if (!current()) return false;
    setAgentCopyLabels(true); $('#agent-copy-status').hidden = true;
    agentCopyTimer = setTimeout(() => { if (current()) setAgentCopyLabels(false); },2200);
    if (liveGuide === owner && owner?.kind === 'challenge') completeGuideTools(owner,'agent',hadGuideFocus);
    else if (liveGuide === owner) { rememberAgentHandoff(); renderChallenge(); }
    return true;
  } catch {
    if (!current()) return false;
    showAgentInstructions(); setText('#agent-copy-status','Copy blocked. Select the prompt and copy it.'); $('#agent-copy-status').hidden = false;
    if (liveGuide === owner && owner?.kind === 'challenge' && owner.approach === 'agent') { owner.copyFailed = true; owner.challengeStep = 'tools'; renderLiveGuide(); }
    return false;
  } finally {
    if (owner) owner.copyBusy = false;
    if (request === agentCopyRequest) { agentCopyBusy = false; updateAgentAction(); }
    if (current() && liveGuide === owner) renderLiveGuide();
  }
}
async function downloadGuidedInputs(guide) {
  if (guide.downloadBusy || liveGuide !== guide || guide.approach !== 'manual' || guide.challengeId !== state.challenge?.id) return;
  const account = state.user?.id, csrf = state.csrf, epoch = documentEpoch, id = guide.challengeId;
  const current = () => ownsDocument(epoch) && liveGuide === guide && state.user?.id === account && state.csrf === csrf && state.challenge?.id === id && state.screen === 'scheme' && state.view === 'challenge';
  guide.downloadBusy = true; guide.toolError = ''; renderLiveGuide();
  try {
    const payload = await api('/api/challenges/'+encodeURIComponent(id)+'/download',undefined,{raw:true});
    if (!current()) return;
    if (JSON.parse(payload)?.challenge?.id !== id) throw Error('Unexpected challenge download.');
    const blob = new Blob([payload],{type:'application/json'}), url = URL.createObjectURL(blob), link = node('a');
    link.href = url; link.download = $('#download-button').download; document.body.append(link);
    guideActivationDepth++;
    try { link.click(); } finally { guideActivationDepth--; link.remove(); setTimeout(() => URL.revokeObjectURL(url),1000); }
    completeGuideTools(guide,'manual');
  } catch {
    if (current()) guide.toolError = 'Download failed. Try again.';
  } finally { guide.downloadBusy = false; if (current()) renderLiveGuide(); }
}
$('#connect-code-form').addEventListener('submit', event => {
  event.preventDefault();
  const code = connectionCode($('#connect-code-input').value);
  if (!code) return showInlineError($('#connect-content'), 'Enter the eight-character code from your agent.');
  navigate('#connect?' + new URLSearchParams({code}));
});
$('#agent-connections').addEventListener('toggle', () => {
  if ($('#agent-connections').open) loadAgentTokens();
  else { state.agentTokenRequest++; $('#agent-token-list').replaceChildren(); }
});
$('#refresh-agent-tokens').addEventListener('click', () => loadAgentTokens());
$('#agent-token-history').addEventListener('change', () => loadAgentTokens());
function peopleNumber(value, fallback = '—') {
  return Number.isFinite(value) && value >= 0 ? value.toLocaleString('en-US', {maximumFractionDigits: 2}) : fallback;
}
function peopleTable(headings, rows) {
  const wrap = node('div', undefined, 'people-table-wrap');
  const table = node('table', undefined, 'people-table');
  const head = node('thead');
  const titles = node('tr');
  for (const title of headings) { const cell = node('th', title); cell.scope = 'col'; titles.append(cell); }
  head.append(titles);
  const body = node('tbody');
  for (const cells of rows) {
    const row = node('tr');
    cells.forEach((content, index) => {
      const cell = node('td'); cell.dataset.label = headings[index]; cell.append(content); row.append(cell);
    });
    body.append(row);
  }
  table.append(head, body); wrap.append(table); return wrap;
}
function personLink(handle) {
  const link = node(validPersonHandle(handle)?'a':'span', handle, 'person-link');
  if(validPersonHandle(handle))link.href = personRoute(handle);
  return link;
}
function peoplePreview() {
  const rows = Array.from({length: 6}, () => ['person-rank', 'person-link', 'person-points', ''].map(className => {
    const cell = node('span', undefined, className);
    cell.append(node('span', undefined, 'catalogue-placeholder'));
    return cell;
  }));
  const preview = peopleTable(['Rank', 'Participant', 'Points', 'Accepted scheme proposals'], rows);
  preview.classList.add('people-ranking', 'is-ranked', 'people-preview');
  preview.setAttribute('aria-hidden', 'true');
  return preview;
}
function renderPeople(scoring) {
  const target = $('#people-content');
  const scored = state.people.some(person => Number.isFinite(person.points));
  setText('#people-score-note', scored ? '' : 'Points are being finalized. Participants are listed alphabetically.');
  $('#people-score-note').hidden = scored || !state.people.length;
  if (!state.people.length) return showEmpty(target, 'No participants yet.');
  const ranked = scored && state.people.every(person => Number.isInteger(person.rank) && person.rank > 0);
  const headings = [...(ranked ? ['Rank'] : []), 'Participant', 'Points', 'Accepted scheme proposals'];
  const rows = state.people.map(person => [
    ...(ranked ? [node('span', peopleNumber(person.rank), 'person-rank')] : []),
    personLink(person.handle), node('span', peopleNumber(person.points, 'Pending'), 'person-points'),
    node('span', peopleNumber(person.accepted_proposal_count))
  ]);
  const table = peopleTable(headings, rows);
  table.classList.add('people-ranking');
  table.classList.toggle('is-ranked', ranked);
  target.replaceChildren(table);
}
async function loadPeople(more = false) {
  if (state.screen !== 'people') return;
  const request = ++state.peopleRequest, epoch = readViewEpoch;
  const current = () => hasAccess() && epoch === readViewEpoch && state.screen === 'people' && request === state.peopleRequest;
  const target = $('#people-content');
  const appendError = target.querySelector('.people-page-error');
  if (appendError) {
    const hadFocus = document.activeElement?.closest('.people-page-error') === appendError;
    appendError.remove();
    if (hadFocus) $('#people-workspace').focus({preventScroll: true});
  }
  const offset = more && state.peoplePagination ? state.peoplePagination.offset + state.peoplePagination.limit : 0;
  $('#refresh-people').disabled = true;
  $('#more-people').disabled = true;
  const key = 'people', cached = !more && cachedRead(key);
  const paint = data => {
    const focused = document.activeElement?.closest('#people-content') === target ? document.activeElement : null;
    const href = focused?.tagName === 'A' ? focused.getAttribute('href') : null;
    state.people = data.people; state.peoplePagination = data.pagination || null;
    paintRead(key, target, data, value => renderPeople(value.scoring));
    if (focused && !focused.isConnected && ![...document.querySelectorAll('dialog')].some(dialog => dialog.open)) {
      const replacement = href && [...target.querySelectorAll('a')].find(link => link.getAttribute('href') === href);
      (replacement || $('#people-workspace')).focus({preventScroll: true});
    }
    $('#more-people').hidden = !data.pagination?.has_more;
  };
  if (cached) paint(cached);
  if (!more && !cached) {
    state.people = [];
    state.peoplePagination = null;
    $('#more-people').hidden = true;
    $('#people-score-note').hidden = true;
    quietReadStatus(target, 'Loading participants…');
    target.append(peoplePreview());
  }
  target.setAttribute('aria-busy', 'true');
  try {
    const data = await readAgain(offset ? key + ':' + offset : key, '/api/people?' + new URLSearchParams({limit: '50', offset: String(offset), include_records: 'false'}));
    if (!current()) return;
    if (!Array.isArray(data.people) || data.people.some(person => typeof person.handle !== 'string' || !person.handle)) throw new Error('The participant list could not be loaded.');
    if (!more) rememberRead(key, {people: data.people, pagination: data.pagination, scoring: data.scoring});
    paint({people: more ? [...state.people, ...data.people.filter(person => !state.people.some(existing => existing.handle === person.handle))] : data.people, pagination: data.pagination, scoring: data.scoring});
  } catch (error) {
    if (current()) {
      if (more && state.people.length && !forbiddenRead(error)) {
        // A failed next page does not invalidate the rows already received.
        // Preserve their pagination position so retry requests this same page.
        const message = node('div', undefined, 'people-page-error');
        showInlineError(message, error.message, () => loadPeople(true));
        target.append(message);
      } else readRefreshError(key, target, error, () => loadPeople(), cached);
    }
  } finally {
    if (current()) { target.setAttribute('aria-busy', 'false'); $('#refresh-people').disabled = false; $('#more-people').disabled = false; }
  }
}
function recoveryRecordLabel(record) {
  return `${record.scheme_name || record.scheme_id} · ${recordProfileLabel(record)}`;
}
function exactRecord(record) {
  return exactProfileRecords(availableReleases().find(scheme => scheme.id === record.scheme_id && String(scheme.version) === String(record.scheme_version)), record);
}
function personalRecordTable(records, {showPoints = true} = {}) {
  const includesNamed = records.some(record => namedParameters(availableReleases().find(scheme =>
    scheme.id === record.scheme_id && String(scheme.version) === String(record.scheme_version)), record));
  return peopleTable(['Scheme', includesNamed ? 'Level / parameter set' : 'Highest level', ...(showPoints ? ['Points'] : []), 'Solved'], records.map(record => {
    const name = node('span', undefined, 'person-record-scheme');
    const link = node('a', record.scheme_name || record.scheme_id, 'person-scheme-link');
    link.href = overviewRoute({id: record.scheme_id, version: record.scheme_version});
    prepareSchemeLink(link, {id: record.scheme_id, version: record.scheme_version});
    name.append(link);
    if (!record.is_current) name.append(node('span', 'Archived · release ' + record.scheme_version, 'person-record-release'));
    const result = node('button', recordProfileLabel(record), 'person-record-result');
    result.type = 'button'; result.disabled = !record.submission_id;
    if (record.submission_id) result.dataset.submissionId = record.submission_id;
    result.setAttribute('aria-label', 'View result for ' + recoveryRecordLabel(record));
    result.setAttribute('aria-haspopup', 'dialog');
    result.addEventListener('click', () => openSubmissionDetails(record.submission_id, result));
    const points = node('span', record.scoring_eligible ? peopleNumber(record.score?.total) : 'Not scored', 'person-record-points');
    return [name, result, ...(showPoints ? [points] : []), node('span', utcDate(record.received_at), 'person-record-date')];
  }));
}
function validFirstRecord(record) {
  return record && Number.isInteger(record.tier) && record.tier > 0 && record.place === 1 &&
    Number.isFinite(record.received_at) &&
    ['scheme_id', 'scheme_version', 'profile_id', 'submission_id'].every(key => typeof record[key] === 'string' && record[key]);
}
function personDisclosure(title, count) {
  const section = node('details', undefined, 'person-section person-disclosure');
  const summary = node('summary', undefined, 'person-section-summary');
  summary.append(node('h2', title), node('span', count, 'person-section-count'));
  const content = node('div', undefined, 'person-section-content');
  section.append(summary, content);
  return {section, content};
}
function renderFirstRecords(person) {
  const firsts = (person.first_records || []).filter(validFirstRecord);
  const {section, content} = personDisclosure('First to reach', `${firsts.length} scheme${firsts.length === 1 ? '' : 's'}`);
  section.id = 'first-records';
  if (!firsts.length) {
    content.append(node('div', 'No first-place records yet.', 'empty-state'));
    return section;
  }
  const table = peopleTable(['Scheme', 'Level', 'Reached'], firsts.map(record => {
    const name = node('span', undefined, 'person-record-scheme');
    name.append(node('span', record.scheme_name || record.scheme_id, 'milestone-scheme'));
    if (!record.is_current) name.append(node('span', 'Archived · release ' + record.scheme_version, 'person-record-release'));
    const result = node('button', recordProfileLabel(record), 'milestone-result milestone-achievement');
    result.type = 'button';
    result.dataset.submissionId = record.submission_id;
    result.setAttribute('aria-haspopup', 'dialog');
    result.setAttribute('aria-label', `${record.scheme_name || record.scheme_id}: first to reach ${recordProfileLabel(record)}. View result.`);
    result.addEventListener('click', () => openSubmissionDetails(record.submission_id, result));
    return [name, result, node('span', utcDate(record.received_at), 'person-record-date')];
  }));
  table.classList.add('first-records-table');
  table.querySelector('table').classList.add('milestone-table');
  table.querySelector('table').setAttribute('aria-label', 'Highest first-place level per scheme');
  content.append(table);
  return section;
}
function personStats(person) {
  const stats = node('dl', undefined, 'person-stats');
  const reviewer = person?.score_status === 'reviewer';
  if (reviewer) {
    stats.classList.add('person-reviewer-stats');
    const role = node('div', undefined, 'person-role-stat');
    role.append(node('dt', 'Role'), node('dd', person.role === 'admin_reviewer' ? 'Administrator' : 'Reviewer'));
    stats.append(role);
    return stats;
  } else {
    const place = profileRankParts(person), link = node('a', undefined, 'person-place-link');
    link.id = 'person-leaderboard-rank'; link.href = '#people';
    link.setAttribute('aria-label', place ? place.rank + place.suffix + ' on leaderboard' : 'Place unavailable. View leaderboard');
    if (place) link.append(node('span', String(place.rank), 'person-rank-number'), node('sup', place.suffix, 'person-rank-suffix'));
    else link.append(node('span', '—', 'person-rank-number'));
    const rankValue = node('dd'); rankValue.append(link);
    const rankStat = node('div', undefined, 'person-place-stat'); rankStat.append(node('dt', 'Place on leaderboard'), rankValue); stats.append(rankStat);
  }
  for (const [label, key] of [['Points', 'points'], ['Accepted scheme proposals', 'accepted_proposal_count']]) {
    const value = node('dd', person ? peopleNumber(person[key], key === 'points' ? 'Pending' : '—') : undefined);
    if (!person) value.append(node('span', undefined, 'catalogue-placeholder'));
    const term = node('dt', label);
    const stat = node('div', undefined, key === 'points' ? 'person-points-stat' : 'person-proposals-stat'); stat.append(term, value); stats.append(stat);
  }
  return stats;
}
function personPreview() {
  // Only reserve quiet space: optional member metadata has unknown height.
  // Show metadata and scores together rather than moving provisional cards.
  // Match the initial profile frame before access is resolved.
  const preview = node('div', undefined, 'person-preview'); preview.setAttribute('aria-hidden', 'true');
  return preview;
}
const researcherFields = {affiliation: ['#researcher-affiliation', 200], position: ['#researcher-position', 150], display_name: ['#researcher-display-name', 100], website: ['#researcher-website', 2048]};
function researcherWebsite(value) {
  if (!value || /[\s\\]/u.test(value)) return null;
  try {
    const url = new URL(value);
    return ['https:', 'http:'].includes(url.protocol) && url.hostname && !url.username && !url.password ? url : null;
  } catch { return null; }
}
function validResearcherProfile(value) {
  return value && Number.isSafeInteger(value.revision) && value.revision >= 0 &&
    Object.entries(researcherFields).every(([key, [, max]]) => typeof value[key] === 'string' && [...value[key]].length <= max && !/[\u0000-\u001f\u007f-\u009f]/u.test(value[key])) &&
    (!value.website || researcherWebsite(value.website)) ? value : null;
}
function ownResearcherProfile() {
  return hasAccess() && state.user && state.screen === 'person' && state.personHandle?.toLowerCase() === state.user.handle.toLowerCase();
}
function researcherValues() {
  return Object.fromEntries(Object.entries(researcherFields).map(([key, [selector]]) => [key, $(selector).value.trim()]));
}
function researcherDirty() {
  return Boolean(researcherEditor.pending || researcherEditor.base && Object.entries(researcherValues()).some(([key, value]) => value !== researcherEditor.base[key]));
}
function warnResearcherDraft(event) { event.preventDefault(); event.returnValue = ''; }
function researcherDraftGuard() {
  const dirty = researcherDirty();
  if (dirty === researcherEditor.guarded) return;
  researcherEditor.guarded = dirty;
  window[dirty ? 'addEventListener' : 'removeEventListener']('beforeunload', warnResearcherDraft);
}
function researcherEditorControls() {
  const locked = researcherEditor.loading || researcherEditor.busy || Boolean(researcherEditor.pending);
  for (const [selector] of Object.values(researcherFields)) $(selector).disabled = locked;
  $('#researcher-profile-form').setAttribute('aria-busy', String(researcherEditor.loading || researcherEditor.busy));
  $('#save-researcher-profile').disabled = !ownResearcherProfile() || !researcherEditor.base || researcherEditor.contextRequired || researcherEditor.loading || researcherEditor.busy;
  setText('#save-researcher-profile', researcherEditor.busy ? 'Saving…' : researcherEditor.pending ? 'Retry save' : researcherEditor.conflict ? 'Save my changes' : 'Save profile');
  $('#reload-researcher-profile').hidden = !researcherEditor.base && !$('#researcher-profile-error').textContent;
  $('#reload-researcher-profile').disabled = researcherEditor.loading || researcherEditor.busy;
  setText('#reload-researcher-profile', researcherEditor.contextRequired ? 'Retry refresh' : 'Reload saved details');
  $('#edit-researcher-profile').hidden = !ownResearcherProfile();
  $('#edit-researcher-profile').setAttribute('aria-expanded', String(researcherEditor.open));
  setText('#edit-researcher-profile', researcherDirty() ? 'Continue editing' : 'Edit profile');
  researcherDraftGuard();
}
function suspendResearcherEditor() {
  researcherEditor.request++; researcherEditor.open = false; researcherEditor.busy = false; researcherEditor.loading = false;
  $('#researcher-profile-editor').hidden = true;
  researcherEditorControls();
}
function resetResearcherEditor() {
  Object.assign(researcherEditor, {account: null, base: null, pending: null, conflict: false, contextRequired: false});
  for (const [selector] of Object.values(researcherFields)) $(selector).value = '';
  $('#researcher-profile-summary').replaceChildren(); $('#researcher-profile-summary').hidden = true;
  $('#researcher-profile-conflict').replaceChildren(); $('#researcher-profile-conflict').hidden = true;
  setError('#researcher-profile-error', ''); setText('#researcher-profile-status', '');
  suspendResearcherEditor();
}
function renderResearcherProfile(value) {
  const target = $('#researcher-profile-summary'), profile = validResearcherProfile(value);
  const signature = JSON.stringify(profile), previous = renderedReads.get(target);
  if (previous?.key === 'researcher-profile' && previous.signature === signature && previous.child === target.firstChild) return;
  target.replaceChildren();
  target.hidden = !profile || !Object.keys(researcherFields).some(key => profile[key]);
  if (target.hidden) { renderedReads.set(target, {key: 'researcher-profile', signature, child: target.firstChild}); return; }
  if (profile.display_name) target.append(node('p', profile.display_name, 'researcher-profile-name'));
  const affiliation = [profile.affiliation, profile.position].filter(Boolean).join(' · ');
  if (affiliation) target.append(node('p', affiliation));
  const url = researcherWebsite(profile.website);
  if (url) {
    const link = node('a', url.hostname.replace(/^www\./, ''));
    link.href = url.href; link.target = '_blank'; link.rel = 'noopener noreferrer nofollow';
    target.append(link);
  }
  target.append(node('p', 'Self-reported', 'researcher-profile-provenance'));
  renderedReads.set(target, {key: 'researcher-profile', signature, child: target.firstChild});
}
function researcherConflict(profile) {
  const target = $('#researcher-profile-conflict'); target.replaceChildren(); target.hidden = false;
  target.append(node('p', 'Saved details changed. Your draft is kept. Review the current details before saving your changes.'));
  const values = node('dl');
  for (const [label, key] of [['Institution or affiliation', 'affiliation'], ['Position', 'position'], ['Display name', 'display_name'], ['Website', 'website']]) {
    values.append(node('dt', label), node('dd', profile[key] || 'Not provided'));
  }
  target.append(values);
}
async function readResearcherProfile({replace = false, conflict = false} = {}) {
  const editor = researcherEditor, request = ++editor.request, account = state.user?.id, csrf = state.csrf, lifecycle = documentEpoch;
  const current = () => ownsDocument(lifecycle) && ownResearcherProfile() && editor.open && editor.request === request && account === state.user?.id && csrf === state.csrf;
  editor.loading = true; setError('#researcher-profile-error', ''); researcherEditorControls();
  try {
    const data = await api('/api/me/profile', undefined, {readRecovery: true});
    if (!current()) return;
    const profile = validResearcherProfile(data.profile);
    if (!profile) throw new Error('Your profile could not be read. Try again.');
    editor.contextRequired = false;
    renderResearcherProfile(profile);
    if (replace || !editor.base) {
      for (const [key, [selector]] of Object.entries(researcherFields)) $(selector).value = profile[key];
      editor.base = profile; editor.pending = null; editor.conflict = false;
      $('#researcher-profile-conflict').hidden = true;
    } else if (conflict || profile.revision !== editor.base.revision) {
      // Rebase only after showing current saved values. The next write still
      // requires the member's explicit Save, and never overwrites their draft.
      editor.base = profile; editor.pending = null; editor.conflict = true;
      researcherConflict(profile);
    }
  } catch (error) {
    if (current()) setError('#researcher-profile-error', error.message);
  } finally { if (current()) { editor.loading = false; researcherEditorControls(); } }
}
async function openResearcherEditor() {
  if (!ownResearcherProfile() || researcherEditor.open) return;
  if (researcherEditor.account !== state.user.id) resetResearcherEditor();
  researcherEditor.account = state.user.id; researcherEditor.open = true;
  $('#researcher-profile-editor').hidden = false;
  setText('#researcher-profile-status', '');
  // Uncertain writes must keep their original revision/key/payload until an
  // explicit retry or reload; a normal reopen must not silently rebase them.
  if (researcherEditor.pending) researcherEditorControls();
  else await readResearcherProfile({conflict: researcherEditor.contextRequired});
}
async function saveResearcherProfile(event) {
  event.preventDefault();
  const editor = researcherEditor;
  if (!ownResearcherProfile() || !editor.open || !editor.base || editor.contextRequired || editor.busy || editor.loading) return;
  const values = researcherValues();
  if (!validResearcherProfile({...values, revision: editor.base.revision})) {
    setError('#researcher-profile-error', 'Check the field lengths and use a complete http:// or https:// website without a username or password.'); return;
  }
  if (!editor.pending) editor.pending = {...values, expected_revision: editor.base.revision, idempotency_key: crypto.randomUUID()};
  const payload = editor.pending, request = ++editor.request, account = state.user.id, csrf = state.csrf, lifecycle = documentEpoch;
  const current = () => ownsDocument(lifecycle) && ownResearcherProfile() && editor.open && editor.request === request && account === state.user?.id && csrf === state.csrf;
  editor.busy = true; setError('#researcher-profile-error', ''); setText('#researcher-profile-status', ''); researcherEditorControls();
  try {
    const data = await api('/api/me/profile', payload, {method: 'PUT'});
    if (!current()) return;
    const profile = validResearcherProfile(data.profile);
    if (!profile || profile.revision !== payload.expected_revision + 1 || Object.keys(researcherFields).some(key => profile[key] !== payload[key])) {
      throw new Error('The saved profile could not be confirmed. Retry the same save or reload saved details.');
    }
    editor.base = profile; editor.pending = null; editor.conflict = false;
    for (const [key, [selector]] of Object.entries(researcherFields)) $(selector).value = profile[key];
    $('#researcher-profile-conflict').hidden = true;
    renderResearcherProfile(profile); setText('#researcher-profile-status', 'Profile saved.');
  } catch (error) {
    if (!current()) return;
    if (error.status === 409) {
      editor.pending = null; editor.busy = false; editor.contextRequired = true;
      // Disable Save until a fresh revision is available; keep the typed draft.
      await readResearcherProfile({conflict: true});
    } else {
      // A received rejection (except server errors) is definitive. Transport
      // uncertainty and unreadable success retain the exact idempotent write.
      if (error.status >= 400 && error.status < 500) editor.pending = null;
      setError('#researcher-profile-error', error.message + (editor.pending ? ' Retry save sends the same changes once.' : ''));
    }
  } finally {
    if (current()) {
      editor.busy = false; researcherEditorControls();
    }
  }
}
$('#edit-researcher-profile').addEventListener('click', openResearcherEditor);
$('#close-researcher-profile').addEventListener('click', () => { suspendResearcherEditor(); $('#edit-researcher-profile').focus({preventScroll: true}); });
$('#researcher-profile-form').addEventListener('submit', saveResearcherProfile);
$('#researcher-profile-form').addEventListener('input', researcherEditorControls);
$('#reload-researcher-profile').addEventListener('click', () => {
  if (!ownResearcherProfile() || researcherEditor.busy || researcherEditor.loading) return;
  if (researcherEditor.contextRequired) { void readResearcherProfile({conflict: true}); return; }
  if (researcherDirty() && !window.confirm('Discard this draft and load your saved profile? A previous save may already have succeeded.')) return;
  void readResearcherProfile({replace: true});
});

function profileRankParts(person) {
  const rank = person?.rank;
  if (!Number.isSafeInteger(rank) || rank <= 0 || !Number.isFinite(person.points) || ['pending', 'reviewer'].includes(person.score_status)) return null;
  const lastTwo = rank % 100;
  const suffix = lastTwo >= 11 && lastTwo <= 13 ? 'th' : ({1: 'st', 2: 'nd', 3: 'rd'})[rank % 10] || 'th';
  return {rank, suffix};
}
function renderPersonAchievements(person, target) {
  if (!Number.isFinite(person.points)) target.append(node('p', 'Scoring is being finalized. Verified results are recorded below.', 'people-score-note'));
  target.append(renderFirstRecords(person));
  const {section: records, content: recordContent} = personDisclosure('Personal records',
    `${peopleNumber(person.records?.length || 0)} scheme${person.records?.length === 1 ? '' : 's'}`);
  records.id = 'personal-records';
  if (person.records?.length) recordContent.append(personalRecordTable(person.records));
  else recordContent.append(node('div', 'No solved challenges yet.', 'empty-state'));
  target.append(records);
  const {section: recent, content: recentContent} = personDisclosure('Recent solves',
    peopleNumber(person.recent_recoveries?.length || 0) + (person.recent_recoveries_has_more ? ' shown' : ''));
  recent.id = 'recent-solves';
  if (person.recent_recoveries?.length) {
    const list = node('div', undefined, 'person-recoveries');
    for (const record of person.recent_recoveries) {
      const item = node('button', undefined, 'history-item');
      item.type = 'button'; item.disabled = !record.submission_id;
      if (record.submission_id) item.dataset.submissionId = record.submission_id;
      item.setAttribute('aria-haspopup', 'dialog');
      item.setAttribute('aria-label', 'View result for ' + recoveryRecordLabel(record));
      const copy = node('span', undefined, 'history-item-copy');
      copy.append(node('span', recoveryRecordLabel(record), 'history-item-title'));
      const meta = (!record.is_current ? 'Archived release ' + record.scheme_version + ' · ' : '') + utcDate(record.received_at);
      copy.append(node('span', meta, 'history-item-meta'));
      item.append(copy, node('span', 'View result', 'person-result-action'));
      item.addEventListener('click', () => openSubmissionDetails(record.submission_id, item));
      list.append(item);
    }
    recentContent.append(list);
  } else recentContent.append(node('div', 'No solved challenges yet.', 'empty-state'));
  target.append(recent);
}
function renderPerson(person) {
  const target = $('#person-content');
  setText('#person-title', person.handle);
  renderResearcherProfile(person.researcher_profile);
  target.replaceChildren(personStats(person));
  if (person.score_status !== 'reviewer') renderPersonAchievements(person, target);
  state.personDataKey = JSON.stringify(person);
  renderAgentSettings();
  renderReviewAccountLink();
}
async function loadPerson(handle, {preserve = false} = {}) {
  const request = ++state.personRequest;
  const revision = state.sessionRevision, epoch = readViewEpoch;
  const current = () => hasAccess() && epoch === readViewEpoch && state.screen === 'person' && state.personHandle === handle && request === state.personRequest &&
    (!preserve || revision === state.sessionRevision);
  const target = $('#person-content'), key = 'person:' + handle.toLowerCase();
  // Ownership is established by the session and route, independently of the
  // public score response. Do not make account controls wait for that read.
  renderAgentSettings();
  researcherEditorControls();
  const cached = cachedRead(key);
  const paint = person => {
    // Metadata has its own stable DOM outside the score reader. Restore it on
    // cached entry even when the unchanged score DOM does not need repainting.
    renderResearcherProfile(person.researcher_profile);
    paintRead(key, target, person, renderPerson);
  };
  if (cached) { paint(cached); preserve = true; }
  if (!preserve) {
    renderResearcherProfile(null);
    state.personDataKey = null;
    renderReviewAccountLink();
    setText('#person-title', handle);
    quietReadStatus(target, 'Loading profile…'); target.append(personPreview());
  }
  target.setAttribute('aria-busy', 'true');
  try {
    const data = await readAgain(key, '/api/people/' + encodeURIComponent(handle) + '?include_milestones=false');
    if (!current()) return;
    if (!data.person || typeof data.person.handle !== 'string' || data.person.handle.toLowerCase() !== handle.toLowerCase()) throw new Error('That profile could not be loaded.');
    // The server envelope changes on each poll; only actual public profile
    // changes should replace these sections and their focused controls.
    rememberRead(key, data.person);
    if (preserve && state.personDataKey === JSON.stringify(data.person) && renderedReads.get(target)?.child === target.firstChild) return;
    const disclosureKey = element => element.id || element.className;
    const expanded = preserve ? new Set([...target.querySelectorAll('details')].filter(element => element.open).map(disclosureKey)) : new Set();
    // Read focus now, after the request: a user may have opened a dialog or
    // moved elsewhere while it was pending. Match records by identity, not row.
    const focused = preserve && document.activeElement?.closest('#person-content') === target &&
      ![...document.querySelectorAll('dialog')].some(dialog => dialog.open) ? document.activeElement : null;
    const focusedSection = focused?.closest('details');
    const focusKey = focusedSection ? disclosureKey(focusedSection) : null;
    const detailsTrigger = dialogTriggers.get(recoveryDialog);
    const detailsId = detailsTrigger?.closest('#person-content') === target ? detailsTrigger.dataset.submissionId : null;
    const detailsSection = detailsId && detailsTrigger.closest('details');
    const detailsKey = detailsSection ? disclosureKey(detailsSection) : null;
    paint(data.person);
    if (preserve) for (const element of target.querySelectorAll('details')) element.open = expanded.has(disclosureKey(element));
    if (detailsId && !detailsTrigger.isConnected) {
      const section = [...target.querySelectorAll('details')].find(element => disclosureKey(element) === detailsKey);
      const replacement = section?.open && [...section.querySelectorAll('[data-submission-id]')]
        .find(element => element.dataset.submissionId === detailsId && !element.disabled);
      dialogTriggers.set(recoveryDialog, replacement || section?.querySelector('summary') || $('#person-workspace'));
    }
    if (focused?.id === 'person-leaderboard-rank') ($('#person-leaderboard-rank') || $('#person-workspace')).focus({preventScroll: true});
    if (focusKey) {
      const section = [...target.querySelectorAll('details')].find(element => disclosureKey(element) === focusKey);
      const receipt = focused.dataset.submissionId;
      const href = focused.tagName === 'A' ? focused.getAttribute('href') : null;
      const replacement = section?.open && (receipt ?
        [...section.querySelectorAll('[data-submission-id]')].find(element => element.dataset.submissionId === receipt && !element.disabled) :
        href ? [...section.querySelectorAll('a')].find(element => element.getAttribute('href') === href) : null);
      (replacement || section?.querySelector('summary') || $('#person-workspace')).focus({preventScroll: true});
    }
  } catch (error) {
    if (current()) {
      if (forbiddenRead(error)) renderResearcherProfile(null);
      readRefreshError(key, target, error, () => loadPerson(handle), cached || preserve);
    }
  } finally {
    if (current()) target.setAttribute('aria-busy', 'false');
  }
}
async function refreshRecoveryViews() {
  const refreshes = [refreshProfiles()];
  if (state.screen === 'people') refreshes.push(loadPeople());
  if (state.screen === 'person') refreshes.push(loadPerson(state.personHandle, {preserve: true}));
  await Promise.allSettled(refreshes);
  if (hasAccess() && state.screen === 'scheme' && state.view === 'leaderboard' && recoverySnapshot(selectedScheme()) &&
      leaderboardRecoveryKey() !== state.leaderboardDataKey) loadLeaderboard({preserve: true});
}
function referenceTimingKey(scheme) { return JSON.stringify([scheme.id, String(scheme.version)]); }
function referenceTimingState(scheme) { return referenceTimings.get(referenceTimingKey(scheme)); }
function measuredTiming(result) {
  return result?.status === 'measured' && Number.isSafeInteger(result.samples) && result.samples > 0 &&
    result.failure_count === 0 && [result.median_seconds, result.q1_seconds, result.q3_seconds].every(value => typeof value === 'number' && Number.isFinite(value) && value >= 0) &&
    result.q1_seconds <= result.median_seconds && result.median_seconds <= result.q3_seconds;
}
function conditionalTiming(result) {
  return result?.status === 'partial' && result.sample_scope === 'successful-key-generation' &&
    Number.isSafeInteger(result.samples) && result.samples > 0 &&
    [result.outcomes?.warmup?.abort, result.outcomes?.measured?.abort].every(value => Number.isSafeInteger(value) && value >= 0) &&
    [result.median_seconds, result.q1_seconds, result.q3_seconds].every(value => typeof value === 'number' && Number.isFinite(value) && value >= 0) &&
    result.q1_seconds <= result.median_seconds && result.median_seconds <= result.q3_seconds;
}
function plottedTiming(result) { return measuredTiming(result) || conditionalTiming(result); }
function timingAbortLabel(result) {
  return `${result.outcomes.measured.abort} measured-trial key-generation aborts; ${result.outcomes.warmup.abort} warmup aborts`;
}
function timingResult(scheme, profile, operation) {
  return referenceTimingState(scheme)?.report?.results.find(result => result.profile_id === profileId(profile) && result.operation === operation);
}
function timingNumber(value) { return value.toLocaleString('en-US', {maximumSignificantDigits: 4}); }
function timingDuration(seconds) {
  if (typeof seconds !== 'number' || !Number.isFinite(seconds) || seconds < 0) return '—';
  return timingNumber(seconds < 1 ? seconds * 1000 : seconds) + (seconds < 1 ? ' ms' : ' s');
}
function validTimingReport(report, method, scheme) {
  if (report === null) return true;
  if (!report || report.scheme_id !== scheme.id || String(report.scheme_version) !== String(scheme.version) ||
      report.method_id !== method.id || report.status !== 'local-pilot' || !Array.isArray(report.results) ||
      !(/^[a-f0-9]{64}$/.test(report.implementation?.artifact_sha256 || '') ||
        (report.implementation?.artifact_sha256 === null && /^[a-f0-9]{64}$/.test(report.implementation?.source_sha256 || '')))) return false;
  const keys = new Set();
  for (const result of report.results) {
    if (!result || typeof result.profile_id !== 'string' || !['keygen', 'encapsulate', 'decapsulate'].includes(result.operation) ||
        !['measured', 'failed', 'timeout', 'partial'].includes(result.status) ||
        !Number.isSafeInteger(result.samples) || result.samples < 0 || !Number.isSafeInteger(result.failure_count) || result.failure_count < 0 ||
        (result.status === 'measured' && !measuredTiming(result))) return false;
    const key = JSON.stringify([result.profile_id, result.operation]);
    if (keys.has(key)) return false;
    keys.add(key);
  }
  return true;
}
async function loadReferenceTimings(scheme, {refresh = false} = {}) {
  if (!hasAccess()) return;
  const key = referenceTimingKey(scheme), existing = referenceTimings.get(key);
  if (existing && (existing.status === 'loading' || (!refresh && Date.now() - existing.checkedAt < REFERENCE_TIMING_MAX_AGE_MS))) return;
  // Reports may be published after the catalogue release. Recheck on a revisit
  // or the visible page's session poll, while keeping its current graph steady.
  const entry = {status: 'loading', method: existing?.method || null, report: existing?.report || null, supportingNote: existing?.supportingNote || null, error: null, checkedAt: null};
  referenceTimings.set(key, entry);
  const epoch = readViewEpoch;
  const current = () => hasAccess() && epoch === readViewEpoch && referenceTimings.get(key) === entry;
  const visible = () => current() && state.screen === 'overview' && selectedScheme() && referenceTimingKey(selectedScheme()) === key;
  if (refresh && visible()) renderOverviewChart(selectedScheme(), 'computation');
  try {
    const data = await api('/api/protocol/benchmarks?' + new URLSearchParams({scheme_id: scheme.id, version: scheme.version}));
    if (!current()) return;
    if (!data.method || typeof data.method.id !== 'string' || !Number.isSafeInteger(data.method.version) ||
        !validTimingReport(data.report, data.method, scheme)) throw new Error('The reference timing report could not be loaded.');
    entry.method = data.method; entry.report = data.report; entry.supportingNote = data.supporting_note || null; entry.status = 'loaded';
  } catch (error) { if (current()) { entry.status = 'error'; entry.report = null; entry.error = error.message; } }
  if (!current()) return;
  entry.checkedAt = Date.now();
  const unchanged = existing?.status === 'loaded' && entry.status === 'loaded' &&
    JSON.stringify([existing.method, existing.report, existing.supportingNote]) === JSON.stringify([entry.method, entry.report, entry.supportingNote]);
  if (visible() && (refresh || !unchanged)) renderOverviewChart(selectedScheme(), 'computation');
}
function renderReferenceMethod(target, method) {
  if (!method) return;
  if (typeof method.summary === 'string') target.append(node('p', method.summary));
  const facts = node('dl', undefined, 'detail-list reference-method-facts');
  for (const [label, value] of [
    ['Method', method.id + ' · version ' + method.version], ['Workload', method.workload],
    ['Included', Array.isArray(method.includes) ? method.includes.join('; ') : null],
    ['Excluded', Array.isArray(method.excludes) ? method.excludes.join('; ') : null],
    ['Statistics', method.statistics], ['Correctness checks', method.correctness], ['Limits', method.limits],
    ['Interpretation', method.interpretation], ['TLS context', method.tls_context]
  ]) if (typeof value === 'string' && value) addFact(facts, label, value);
  const baseline = method.baseline;
  if (baseline && typeof baseline.name === 'string') {
    const sizes = [['public key', baseline.public_key_bytes], ['ciphertext', baseline.ciphertext_bytes], ['shared secret', baseline.shared_secret_bytes]]
      .filter(([, bytes]) => Number.isSafeInteger(bytes) && bytes > 0).map(([label, bytes]) => `${label} ${bytes.toLocaleString('en-US')} bytes`);
    addFact(facts, baseline.name, sizes.join(' · ') + (baseline.note ? '. ' + baseline.note : ''));
  }
  target.append(facts);
  const sources = node('ul', undefined, 'reference-sources');
  for (const source of Array.isArray(method.sources) ? method.sources : []) {
    const url = safeArtifactLink(source?.url);
    if (!url || typeof source.title !== 'string') continue;
    const link = node('a', source.title); link.href = url.href;
    const item = node('li'); item.append(link); sources.append(item);
  }
  if (sources.childElementCount) target.append(sources);
}
function renderTimingDetails(target, scheme, metric) {
  const entry = referenceTimingState(scheme), report = entry?.report;
  const details = node('details', undefined, 'overview-values reference-timing-details');
  details.append(node('summary', 'Method and results'));
  const content = node('div', undefined, 'reference-timing-content');
  const metadata = node('div');
  const supportingNote = supportingNoteLink(entry?.supportingNote);
  if (supportingNote) content.append(supportingNote);
  content.append(node('p', 'NIST/TLS-informed methodology. These are implementation operation timings, not a TLS handshake, a security estimate, or NIST certification.'));
  if (entry?.status === 'error') content.append(node('p', 'Timings unavailable. ' + entry.error, 'form-error'));
  if (report) {
    content.append(node('p', 'Local pilot · not independently reproduced.', 'reference-pilot-note'));
    const facts = node('dl', undefined, 'detail-list reference-method-facts');
    const implementation = report.implementation || {}, environment = report.environment || {}, sampling = report.sampling || {};
    for (const [label, value] of [
      ['Implementation', implementation.label], ['Language', implementation.language], ['Performance level', implementation.performance_level],
      ['CPU', environment.cpu], ['OS', environment.os], ['Runtime', environment.runtime], ['Compiler', environment.compiler],
      ['Threads', environment.threads], ['CPU affinity', environment.cpu_affinity],
      ['Warmups per configuration', sampling.warmups], ['Requested measured trials', sampling.trials],
      ['Configuration time budget', typeof sampling.profile_timeout_seconds === 'number' ? timingDuration(sampling.profile_timeout_seconds) : null],
      ['Measured', report.measured_at], ['Report', report.id],
      ['Implementation closure SHA-256', implementation.artifact_sha256], ['Source SHA-256', implementation.source_sha256]
    ]) if (typeof value === 'string' || typeof value === 'number') addFact(facts, label, String(value));
    metadata.append(facts);
    for (const note of Array.isArray(report.notes) ? report.notes : []) if (typeof note === 'string') metadata.append(node('p', note));
  }
  const table = node('table'), head = node('thead'), headings = node('tr');
  table.append(node('caption', OVERVIEW_METRICS[metric].label + ' · ' + scheme.name + ' · release ' + scheme.version));
  for (const label of [namedParameters(scheme) ? 'Parameter set' : 'Configuration', 'Result', 'Samples', 'Median', 'Middle 50%']) {
    const th = node('th', label); th.scope = 'col'; headings.append(th);
  }
  head.append(headings); table.append(head);
  const body = node('tbody');
  const profiles = overviewProfiles(scheme), reportedProfiles = profiles.filter(profile => timingResult(scheme, profile, metric));
  if (report) {
    const complete = reportedProfiles.filter(profile => measuredTiming(timingResult(scheme, profile, metric))).length;
    const incomplete = reportedProfiles.length - complete, unattempted = profiles.length - reportedProfiles.length;
    const counts = [`${complete} complete`];
    if (incomplete) counts.push(`${incomplete} incomplete`);
    if (unattempted) counts.push(`${unattempted} not attempted`);
    content.append(node('p', `${reportedProfiles.length} of ${profiles.length} configurations attempted. ${counts.join(' · ')}.`, 'reference-timing-coverage'));
  }
  for (const profile of reportedProfiles) {
    const result = timingResult(scheme, profile, metric), measured = plottedTiming(result), conditional = conditionalTiming(result), row = node('tr');
    const status = result ? {measured: 'Measured', failed: 'Run failed', timeout: 'Timed out', partial: 'Partial run'}[result.status] : entry?.status === 'loading' ? '—' : entry?.status === 'error' ? 'Unavailable' : 'Not measured';
    const label = node('th', profileLabel(profile, scheme)); label.scope = 'row'; label.title = profileId(profile);
    row.append(label, node('td', conditional ? 'Successful exchanges only · ' + timingAbortLabel(result) : status + (result?.failure_count ? ` · ${result.failure_count} failed` : '')),
      node('td', result ? result.samples : '—'), node('td', measured ? timingDuration(result.median_seconds) : '—'),
      node('td', measured ? timingDuration(result.q1_seconds) + '–' + timingDuration(result.q3_seconds) : '—'));
    body.append(row);
  }
  if (!reportedProfiles.length) {
    const row = node('tr'), cell = node('td', entry?.status === 'loading' ? '' : entry?.status === 'error' ? 'Measurements unavailable.' : 'Not measured.');
    if (entry?.status === 'loading') quietReadStatus(cell, 'Loading measurements');
    cell.colSpan = 5; row.append(cell); body.append(row);
  }
  table.append(body);
  const scroll = node('div', undefined, 'overview-values-scroll');
  scroll.tabIndex = 0; scroll.setAttribute('role', 'region'); scroll.setAttribute('aria-label', 'Reference timing results');
  scroll.append(table); content.append(scroll);
  const actions = node('div', undefined, 'reference-timing-actions');
  const refresh = node('button', entry?.status === 'error' ? 'Try again' : 'Refresh results', 'text-button');
  refresh.type = 'button'; refresh.disabled = entry?.status === 'loading';
  refresh.addEventListener('click', () => loadReferenceTimings(scheme, {refresh: true}));
  const download = node('a', 'Download method and results', 'text-button');
  download.href = '/api/protocol/benchmarks?' + new URLSearchParams({scheme_id: scheme.id, version: scheme.version});
  download.download = 'crucible-reference-timings.json';
  actions.append(refresh, download); content.append(actions, metadata);
  renderReferenceMethod(content, entry?.method);
  details.append(content); target.append(details);
}
// Exact note sources use an explicit read-only presentation capability. No title matching,
// latest-revision fallback, or inference from a similarly named scheme.
const noteJustifications = new Map();
const NOTE_JUSTIFICATIONS_FRESH_MS = 15000;
function invalidateNoteJustifications() {
  noteJustifications.clear();
  clearSchemeAssumptions();
  if (state.screen === 'overview' && hasAccess()) {
    const scheme = selectedScheme();
    if (scheme) { applySchemeNoteLink(scheme); void loadNoteJustifications(scheme); }
  }
}
function exactNoteRoute(source) {
  if (typeof source?.id !== 'string' || !source.id.trim() || !Number.isSafeInteger(source.revision) || source.revision < 1 ||
      !/^[a-f0-9]{64}$/.test(source.content_sha256) ||
      (source.note_section !== undefined && (typeof source.note_section !== 'string' || !/^[a-z][a-z0-9-]{0,63}$/.test(source.note_section)))) return null;
  const anchors = ['note_section', 'statement', 'argument', 'passage'].filter(key => source[key] !== undefined);
  if (source.passage !== undefined && !(typeof source.passage === 'string' && /^p1-(?:b|s-[a-z][a-z0-9-]{0,63})-(?:0|[1-9][0-9]{0,4})-[1-9][0-9]{0,4}$/.test(source.passage))) return null;
  if (anchors.length > 1 || ['statement', 'argument'].some(key => source[key] !== undefined &&
      (typeof source[key] !== 'string' || !/^[a-z][a-z0-9-]{0,79}$/.test(source[key]) || ['constructor', 'prototype', '__proto__'].includes(source[key])))) return null;
  const query = new URLSearchParams({note: source.id, revision: source.revision, sha256: source.content_sha256});
  for (const key of anchors) query.set(key, source[key]);
  return '#notebook?' + query;
}
function graphNoteSource(scheme) { return noteJustifications.get(releaseKey(scheme.id, scheme.version))?.value || null; }
function argumentRosterRoute(presentation) {
  if (state.statementWorkflowAvailable !== true) return null;
  const id = presentation?.target_id;
  return typeof id === 'string' && /^[a-z][a-z0-9-]{0,159}$/.test(id) ? '#notebook?' + new URLSearchParams({statement_target:id}) : null;
}
function argumentAdmissionLabel(presentation) {
  if (presentation?.current_status === 'withdrawn') return 'Displayed argument withdrawn';
  if (presentation?.current_status === 'unselected') return 'No argument selected';
  if (presentation?.origin === 'initial_admission') return 'Initial admission · not independently reviewed';
  if (presentation?.independent_review === true) return 'Admitted after independent review';
  return '';
}
function schemeArgument(data, category) {
  // Prefer the argument contract. Older in-memory packets remain readable, but
  // a malformed new argument must not silently fall back to a different source.
  if (data?.scheme_arguments && Object.hasOwn(data.scheme_arguments, category)) {
    const argument = data.scheme_arguments[category];
    return argument && typeof argument === 'object' && !Array.isArray(argument) ? argument : null;
  }
  const group = data?.scheme_assumptions?.[category];
  if (!group || !Array.isArray(group.assumptions) || typeof group.incomplete !== 'boolean' || !exactNoteRoute(group.source)) {
    return {source:data?.sections?.[category], status:null, dependencies:null};
  }
  return {source:group.source, summary:group.summary, scope:group.scope,
    status:group.incomplete ? 'incomplete' : group.argument_status,
    dependencies:group.assumptions.map(premise => premise && typeof premise === 'object' ?
      {statement:{...premise, definition:premise.formal_statement}, stages:premise.stages} : null)};
}
function schemeReadingSource(argument) {
  const source = argument?.source, explanation = argument?.reasoning_source;
  if (!exactNoteRoute(source)) return null;
  // Humans enter through the explanation in the same exact revision. The
  // formal argument and its dependencies remain independently addressable.
  return explanation?.id === source.id && explanation.revision === source.revision &&
    explanation.content_sha256 === source.content_sha256 && exactNoteRoute(explanation) ? explanation : source;
}
function applySchemeNoteLink(scheme) {
  const anchor = $('#overview-assumptions');
  const presented = state.noteJustificationsAvailable === true;
  anchor.hidden = presented;
  $('#overview-justifications').hidden = !presented;
  for (const category of ['security', 'correctness']) {
    const button = $('#overview-' + category + '-button'), argument = schemeArgument(graphNoteSource(scheme), category);
    button.hidden = !presented;
    const href = presented && (exactNoteRoute(schemeReadingSource(argument)) || argumentRosterRoute(argument?.presentation));
    if (category === 'correctness') $('#overview-correctness-details').hidden = Boolean(href);
    button.setAttribute('aria-haspopup', 'dialog');
    button.setAttribute('aria-controls', 'scheme-assumptions-dialog');
    if (href) { button.href = href; button.removeAttribute('aria-disabled'); }
    else { button.removeAttribute('href'); button.setAttribute('aria-disabled', 'true'); }
  }
  renderOverviewAssumptions(scheme);
  renderOverviewIntroduction(scheme);
}
function renderOverviewAssumptions(scheme, profile = overviewSelectedProfile(scheme)) {
  const target = $('#overview-security-assumptions');
  target.replaceChildren();
  const argument = schemeArgument(graphNoteSource(scheme), 'security');
  const stage = instanceSize(profile);
  const origin = {href: overviewRoute(scheme, profile), label: scheme.name + (profile ? ' · ' + profileLabel(profile, scheme) : '')};
  if (!Array.isArray(argument?.dependencies)) {
    target.append(node('p', noteJustifications.get(releaseKey(scheme.id, scheme.version))?.unavailable ? 'The supporting statements could not be loaded.' : 'Supporting statements are loading.', 'overview-assumptions-status'));
    return;
  }
  const uses = argument.dependencies.filter(use => use?.statement && typeof use.statement === 'object' &&
    (!profile || !Array.isArray(use.stages) || !use.stages.length || !Number.isSafeInteger(stage) || use.stages.includes(stage)))
    .sort((a,b) => String(a.statement.label).localeCompare(String(b.statement.label), undefined, {numeric:true}));
  for (const use of uses) {
    const premise = {...use.statement, formal_statement:use.statement.definition, stages:use.stages};
    const guide = overviewAssumptionGuide(scheme, 'security', argument, use);
    const link = assumptionLink(premise, origin, {compactTitle: guide?.titles?.[premise.id] || assumptionTitle(premise)});
    if (link) {
      link.href = exactNoteRoute(schemeReadingSource(argument)) || link.href;
      link.setAttribute('aria-haspopup', 'dialog');
      link.setAttribute('aria-controls', 'scheme-assumptions-dialog');
      link.dataset.statementId = premise.id;
      link.addEventListener('click', event => {
        if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button) return;
        event.preventDefault(); openSchemeAssumptions(link, 'security', premise.id);
      });
      target.append(link);
    }
  }
  if (!target.childElementCount) target.append(node('p', argument.status === 'unconditional' && !argument.dependencies.length
    ? 'This argument states no unproved premises within its scope.' : 'No available premise statements are listed for this setting.', 'overview-assumptions-status'));
  if (argument.status === 'incomplete') target.append(node('p', 'The security argument is incomplete.', 'overview-assumptions-status'));
}
function clearSchemeAssumptions() {
  dialogTriggers.delete(schemeAssumptionsDialog);
  if (schemeAssumptionsDialog.open) schemeAssumptionsDialog.close();
  $('#scheme-assumptions-content').replaceChildren();
  setText('#scheme-assumptions-title', 'Scheme argument');
  setText('#scheme-assumptions-scheme', '');
  delete schemeAssumptionsDialog.dataset.release;
  delete schemeAssumptionsDialog.dataset.route;
  delete schemeAssumptionsDialog.dataset.category;
  delete schemeAssumptionsDialog.dataset.statementId;
}
function assumptionTitle(premise) {
  const title = typeof premise.title === 'string' ? premise.title.trim() : '';
  const prefix = premise.label + ' · ';
  const name = title.startsWith(prefix) ? title.slice(prefix.length) : title;
  return /^assumption\b/i.test(premise.label || '') ? name.replace(/^assumption\s*[:·]\s*/i, '') : name;
}
function assumptionScope(premise) {
  const singular = 'Level ', plural = 'Levels ';
  const stages = Array.isArray(premise.stages) ? [...new Set(premise.stages)].filter(n => Number.isSafeInteger(n) && n > 0).sort((a,b) => a-b) : [];
  if (!stages.length) return '';
  if (stages.length === 1) return singular + stages[0];
  const ranges = []; let start = stages[0], end = start;
  for (const n of stages.slice(1)) { if (n === end + 1) end = n; else { ranges.push(start === end ? String(start) : `${start}–${end}`); start = end = n; } }
  ranges.push(start === end ? String(start) : `${start}–${end}`);
  return plural + ranges.join(', ');
}
function assumptionLink(premise, origin, {expanded = false, definition = true, compactTitle = null, readingSource = null} = {}) {
  if (!exactNoteRoute(premise?.source)) return null;
  const destination = readingSource || premise.source, href = exactNoteRoute(destination);
  const label = typeof premise.label === 'string' ? premise.label.trim() : '', title = assumptionTitle(premise);
  if (!href || premise.status === 'incomplete' || (!label && !(title && premise.source_passage?.heading))) return null;
  const link = node('a', undefined, 'chart-assumption-link' + (expanded ? ' scheme-assumption-link' : '') + (compactTitle ? ' overview-assumption-box' : ''));
  link.href = href;
  if (compactTitle) {
    link.append(node('span', compactTitle, 'assumption-name'));
    link.setAttribute('aria-label', [compactTitle, label, title].filter(Boolean).join(' — '));
  } else if (label) link.append(node('span', label, 'assumption-number'));
  else if (!expanded) link.append(node('span', title, 'assumption-name'));
  if (expanded) {
    const description = node('span', undefined, 'assumption-description');
    if (title && title !== label) description.append(node('span', title, 'assumption-name'));
    const kinds = {hardness: 'Hardness assumption', model: 'Model assumption', 'distribution-bound': 'Probability bound'};
    if (definition && typeof premise.formal_statement === 'string' && premise.formal_statement.trim()) {
      const statement = node('span', undefined, 'assumption-formal-statement');
      let expressions = 0;
      for (const paragraph of premise.formal_statement.split(/\n\s*\n/).filter(part => part.trim())) {
        const part = node('span', undefined, 'assumption-formal-paragraph');
        const displayMode = paragraph.trim().startsWith('\\[') && paragraph.trim().endsWith('\\]');
        expressions += (paragraph.match(/\\[([]/g) || []).length;
        if (window.CrucibleMath && expressions <= 64) window.CrucibleMath.render(part, paragraph, {displayMode});
        else part.textContent = paragraph;
        statement.append(part);
      }
      description.append(statement);
    } else if (definition && typeof premise.summary === 'string' && premise.summary.trim()) description.append(node('span', premise.summary, 'assumption-summary'));
    const scope = assumptionScope(premise);
    const meta = [kinds[premise.kind], scope && 'Used at ' + scope.toLowerCase()].filter(Boolean).join(' · ');
    if (meta) description.append(node('span', meta, 'assumption-scope'));
    link.append(description);
  } else if (title && !compactTitle) link.setAttribute('aria-label', [label,title].filter(Boolean).join(' — '));
  link.title = [title, assumptionScope(premise)].filter(Boolean).join(' · ') || 'Read the scoped premise';
  link.addEventListener('click', event => {
    state.noteOrigin = {noteId: destination.id, ...origin};
    if (!event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey && !event.button && schemeAssumptionsDialog.open) schemeAssumptionsDialog.close();
  });
  return link;
}
function openSchemeAssumptions(trigger, category, statementId = null) {
  const scheme = selectedScheme();
  if (!['security', 'correctness'].includes(category) || !hasAccess() || state.screen !== 'overview' || !scheme || state.noteJustificationsAvailable !== true) return;
  const data = graphNoteSource(scheme);
  const argument = schemeArgument(data, category), source = schemeReadingSource(argument), href = exactNoteRoute(source);
  const rosterHref = argumentRosterRoute(argument?.presentation);
  if (!data || !href && !rosterHref) return;
  const content = $('#scheme-assumptions-content'); content.replaceChildren();
  const title = category === 'security' ? 'Security' : 'Correctness';
  const correctnessView = category === 'correctness', profile = overviewSelectedProfile(scheme);
  const selectedUse = !correctnessView && statementId ? argument.dependencies?.find(use => use.statement?.id === statementId) : null;
  const selectedGuide = selectedUse && overviewAssumptionGuide(scheme, category, argument, selectedUse);
  setText('#scheme-assumptions-title', selectedUse ? selectedGuide?.titles?.[statementId] || assumptionTitle(selectedUse.statement) : correctnessView ? 'Why the keys agree' : 'How the assumptions are used');
  setText('#scheme-assumptions-scheme', scheme.name);
  schemeAssumptionsDialog.dataset.release = releaseKey(scheme.id, scheme.version);
  schemeAssumptionsDialog.dataset.route = window.location.hash;
  schemeAssumptionsDialog.dataset.category = category;
  if (selectedUse) schemeAssumptionsDialog.dataset.statementId = statementId;
  else delete schemeAssumptionsDialog.dataset.statementId;
  const origin = {href: window.location.hash || overviewRoute(scheme), label: scheme.name};
  {
    const section = node('section', undefined, 'scheme-assumptions-category'); section.dataset.assumptionCategory = category;
    section.setAttribute('aria-labelledby', 'scheme-assumptions-title');
    const introduction = node('div', undefined, 'scheme-argument-introduction');
    const prose = (text, className) => {
      const element = node('div', undefined, className);
      if (window.CrucibleMath?.markdown) window.CrucibleMath.markdown(element, text);
      else element.textContent = text;
      return element;
    };
    const disclosure = (label, className) => {
      const details = node('details', undefined, 'scheme-argument-details ' + className);
      details.append(node('summary', label)); return details;
    };
    if (correctnessView && href) {
      introduction.append(prose(overviewExchange(scheme)?.agreement || 'Correctness asks whether the sender and recipient end up with the same key when they follow the protocol. The argument explains why that happens and the conditions it needs.', 'scheme-correctness-explanation'));
      introduction.append(node('p', overviewExchange(scheme)?.failureMeaning || 'If the sender and recipient end up with different keys, the key exchange has failed, even though both followed the protocol.', 'scheme-correctness-failure'));
      const outcome = node('div', undefined, 'scheme-correctness-outcome');
      if (profile) outcome.append(node('p', 'Selected setting: ' + profileLabel(profile, scheme), 'scheme-correctness-setting'));
      outcome.append(node('p', 'Chance of a failed key exchange', 'scheme-correctness-label'));
      const perSetting = profile?.correctness?.per_profile_failure_bound;
      const bound = typeof perSetting === 'string' && /^2\^-\d+(?:\.\d+)?$/.test(perSetting) ? perSetting : profile?.correctness?.failure_bound;
      const power = typeof bound === 'string' && /^2\^-\d+(?:\.\d+)?$/.test(bound) ? bound.slice(3) : null;
      // Some retained releases express the same bound inside a prose sentence.
      // Typeset its numeric power without changing the qualification around it.
      const formattedBound = typeof bound === 'string' && !/\\[([]|\$/.test(bound)
        ? bound.replace(/\b2\^(-?\d+(?:\.\d+)?)(?!\w)/g, (_, exponent) => '\\(2^{' + exponent + '}\\)') : bound;
      outcome.append(prose(overviewExchange(scheme)?.failureBound || (bound === '0' || bound === 0 ? 'Zero, under the stated conditions.' :
        power ? 'At most \\(2^{-' + power + '}\\), under the stated assumptions.' :
        typeof formattedBound === 'string' && formattedBound.trim() ? formattedBound : 'No bound is recorded for this setting.'), 'scheme-correctness-value'));
      if (profile?.correctness?.evidence_class === 'heuristic-model-analytical-bound') outcome.append(node('p', 'This bound depends on a model of how the scheme behaves.', 'scheme-correctness-model'));
      introduction.append(outcome);

    }
    const actions = node('div', undefined, 'scheme-argument-actions');
    const action = (label, route, noteSource, className = 'scheme-argument-link') => {
      const link = node('a', label, className); link.href = route;
      link.addEventListener('click', event => {
        if (noteSource?.id) state.noteOrigin = {noteId:noteSource.id, ...origin};
        if (!event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey && !event.button) schemeAssumptionsDialog.close();
      }); return link;
    };
    if (href) {
      const read = action(correctnessView ? 'Read the full explanation' : 'Full explanation', href, source); read.setAttribute('aria-label', 'Read ' + category + ' argument'); actions.append(read);
    }
    if (rosterHref) actions.append(action('Arguments & proposals', rosterHref));
    const footer = node('footer', undefined, 'scheme-argument-footer');
    if (actions.childElementCount) footer.append(actions);
    const admission = argumentAdmissionLabel(argument.presentation);
    if (admission) footer.append(node('p', admission, 'scheme-argument-admission'));
    if (introduction.childElementCount) section.append(introduction);
    if (rosterHref && !href) {
      section.append(node('p', 'No argument is currently displayed for this claim. Its statement and review history remain available.', 'scheme-assumptions-empty'));
      section.append(footer);
      content.append(section); openDialog(schemeAssumptionsDialog, trigger); return;
    }
    const assumptions = correctnessView ? disclosure('What this relies on', 'scheme-argument-premises') : node('div', undefined, 'scheme-argument-premises');
    if (!correctnessView) assumptions.setAttribute('aria-label', selectedUse ? 'Security assumption' : 'Security assumption uses');
    if (!Array.isArray(argument.dependencies)) assumptions.append(node('p', correctnessView ? 'The assumptions have not been recorded.' : 'Premises have not been recorded.', 'scheme-assumptions-empty'));
    else {
      const list = node('ul', undefined, 'scheme-assumptions-list' + (correctnessView ? '' : ' scheme-assumption-uses'));
      const uses = argument.dependencies.filter(use => use?.statement && typeof use.statement === 'object' && (!selectedUse || use.statement.id === statementId))
        .sort((a,b) => String(a.statement.label).localeCompare(String(b.statement.label), undefined, {numeric:true}));
      for (const use of uses) {
        const premise = {...use.statement, formal_statement:use.statement.definition, stages:use.stages};
        const guide = overviewAssumptionGuide(scheme, category, argument, use);
        const reviewed = !correctnessView && guide?.definitions?.[premise.id];
        if (reviewed) premise.title = guide.titles[premise.id];
        if (reviewed || (correctnessView && guide?.definitions)) {
          // Keep the range when the premise only applies to some levels.
          const profiles = overviewProfiles(scheme);
          if (profiles.length && Array.isArray(use.stages) && use.stages.length === profiles.length &&
              profiles.every(profile => use.stages.includes(stagePosition(profile)))) premise.stages = [];
        }
        const link = assumptionLink(premise, origin, {expanded:true, definition:false, readingSource:source});
        if (link) {
          const item = node('li');
          if (reviewed) item.classList.add('scheme-reviewed-premise');
          if (!selectedUse) item.append(link);
          const explanation = selectedUse
            ? overviewAssumptionDefinition(selectedGuide, use)
            : overviewAssumptionUse(scheme, category, argument, use, profile);
          if (typeof explanation === 'string' && explanation.trim()) {
            item.append(prose(explanation, 'scheme-premise-use-text'));
          } else if (!correctnessView) item.append(node('p', selectedUse ? 'The assumption has not been recorded yet.' :
            'How this assumption is used has not been recorded yet.', 'scheme-premise-use-text'));
          list.append(item);
        }
      }
      if (list.childElementCount) assumptions.append(list);
      if (list.childElementCount < (selectedUse ? 1 : argument.dependencies.length)) assumptions.append(node('p', correctnessView ? (list.childElementCount ? 'Some listed assumptions are unavailable.' : 'The listed assumptions are unavailable.') : (list.childElementCount ? 'Some listed premises are unavailable.' : 'The listed premises are unavailable.'), 'scheme-assumptions-empty'));
      else if (!argument.dependencies.length) assumptions.append(node('p', correctnessView ? (argument.status === 'unconditional' ? 'The argument lists no unproved assumptions within its stated conditions.' : 'The assumptions have not been established.') : (argument.status === 'unconditional' ? 'The source argument states no unproved premises within this scope.' : 'Premises have not been established.'), 'scheme-assumptions-empty'));
    }
    if (argument.status === 'incomplete') assumptions.append(node('p', title + ' argument incomplete', 'scheme-assumptions-incomplete'));
    section.append(assumptions);
    section.append(footer);
    content.append(section);
  }
  openDialog(schemeAssumptionsDialog, trigger);
}
async function loadNoteJustifications(scheme) {
  if (state.noteJustificationsAvailable !== true) return;
  const key = releaseKey(scheme.id, scheme.version);
  const previous = noteJustifications.get(key);
  if (previous?.pending || previous?.value && Date.now() - previous.loadedAt < NOTE_JUSTIFICATIONS_FRESH_MS ||
      previous?.unavailable && (previous.attempts >= 3 || Date.now() - previous.failedAt < 5000)) return;
  const entry = {value: previous?.value || null, pending:true, attempts: (previous?.unavailable ? previous.attempts : 0) + 1}, account = state.user?.id, epoch = documentEpoch;
  noteJustifications.set(key, entry);
  try {
    const value = await api('/api/protocol/note-justifications?' + new URLSearchParams({scheme_id: scheme.id, version: scheme.version}));
    if (!ownsDocument(epoch) || account !== state.user?.id || noteJustifications.get(key) !== entry) return;
    if (value?.scheme_id !== scheme.id || String(value.version) !== String(scheme.version) || value.format !== 'crucible-note-justifications-v1') throw new Error('Mismatched note source');
    const changed = JSON.stringify(entry.value) !== JSON.stringify(value);
    entry.value = value; entry.loadedAt = Date.now(); entry.pending = false;
    const current = selectedScheme();
    if (state.screen === 'overview' && current?.id === scheme.id && String(current.version) === String(scheme.version)) {
      applySchemeNoteLink(current);
      if (changed) { renderOverviewChart(current, 'security'); redrawResourceCharts(current); }
      if (changed && schemeAssumptionsDialog.open && schemeAssumptionsDialog.dataset.release === key) {
        const {category, statementId} = schemeAssumptionsDialog.dataset;
        const trigger = statementId && Array.from($('#overview-security-assumptions').querySelectorAll('a'))
          .find(link => link.dataset.statementId === statementId);
        if (statementId && !trigger) clearSchemeAssumptions();
        else if (['security', 'correctness'].includes(category)) {
          openSchemeAssumptions(trigger || $('#overview-' + category + '-button'), category, statementId);
        }
      }
    }
  } catch (_) { if (noteJustifications.get(key) === entry) {
    entry.value = null; entry.pending = false; entry.unavailable = true; entry.failedAt = Date.now();
    const current = selectedScheme();
    if (state.screen === 'overview' && current?.id === scheme.id && String(current.version) === String(scheme.version)) {
      clearSchemeAssumptions(); applySchemeNoteLink(current); renderOverviewChart(current, 'security'); redrawResourceCharts(current);
    }
  } }
}
function renderPointSources(scheme, point, target) {
  const model = graphNoteSource(scheme)?.graph_models?.[point.model?.id];
  if (!model) return;
  const href = exactNoteRoute(model.source);
  const rosterHref = argumentRosterRoute(model.presentation);
  if (!href && !rosterHref) return;
  const links = node('span', undefined, 'chart-note-links');
  const originProfile = (scheme.profiles || []).find(p => profileId(p) === point.id);
  const origin = {href: overviewRoute(scheme, originProfile), label: scheme.name + ' · ' + point.label};
  if (href) {
    const remember = () => { state.noteOrigin = {noteId: model.source.id, ...origin}; };
    const source = node('a', 'Attack specification', 'chart-specification-link'); source.href = href; source.addEventListener('click', remember);
    links.append(source);
  } else links.append(node('span', 'Reference only · no selected argument', 'chart-argument-status'));
  if (rosterHref) {
    const roster = node('a', 'Arguments & proposals', 'chart-specification-link'); roster.href = rosterHref;
    roster.title = argumentAdmissionLabel(model.presentation) || 'View the claim and its arguments'; links.append(roster);
  }
  const premises = (Array.isArray(model.assumptions) ? model.assumptions : []).filter(premise => premise && typeof premise === 'object' && premise.status !== 'incomplete')
    .sort((a, b) => String(a.label).localeCompare(String(b.label), undefined, {numeric: true}));
  const assumptionGroup = node('span', undefined, 'chart-assumption-group');
  assumptionGroup.append(node('span', 'Assumptions', 'chart-assumption-caption'));
  for (const premise of premises) {
    if (Array.isArray(premise.profile_ids) ? !premise.profile_ids.includes(point.id) : Array.isArray(premise.stages) && !premise.stages.includes(point.position)) continue;
    const link = assumptionLink(premise, origin);
    if (link) assumptionGroup.append(link);
  }
  if (assumptionGroup.childElementCount > 1) links.append(assumptionGroup);
  target.append(links);
}
function renderAttackReadout(point, target, descriptor, metric) {
  target.setAttribute('aria-label', point.label);
  if (!Number.isFinite(point.value)) { target.append(node('span', 'No estimate for this configuration', 'chart-point-unavailable')); return; }
  const stat = (label, value, unit, power = false) => {
    const item = node('span', undefined, 'chart-point-stat');
    item.append(node('span', label, 'chart-point-caption'));
    const amount = node('strong', power ? '≤ 2' : value.toLocaleString('en-US', {maximumFractionDigits: 2}), 'chart-point-value');
    if (power) {
      // Round exponents upward so the displayed upper bound stays conservative.
      const exponent = Math.ceil(value * 10) / 10;
      amount.append(node('sup', exponent.toLocaleString('en-US', {maximumFractionDigits: 1})));
      amount.setAttribute('aria-label', 'at most 2 to the power ' + exponent + ' ' + unit);
    }
    amount.append(node('span', ' ' + unit, 'chart-point-unit')); item.append(amount); target.append(item);
  };
  const quantumBound = metric === 'quantum' && point.model?.computation_model_id === 'logical-clifford-toffoli-v1';
  stat(quantumBound ? 'Quantum work' : metric === 'ram' ? 'Work' : 'Estimate', point.value,
    quantumBound ? 'Toffoli gates' : metric === 'ram' ? 'bit ops' : descriptor.unit.toLowerCase(), metric === 'ram' || quantumBound);
  if (metric === 'ram' && Number.isFinite(point.memoryLog2)) stat('Memory', point.memoryLog2, 'bits', true);
  if (quantumBound && Number.isFinite(point.memoryLog2)) stat('Quantum memory', point.memoryLog2, 'logical qubits', true);
}
function renderSecurityModels(target, scheme, metric, plottedModels) {
  const evidence = securityReferences(scheme, metric);
  const content = node('div', undefined, 'reference-timing-content');
  const boundNote = graphNoteSource(scheme)?.sections?.security;
  const supportingNote = state.noteJustificationsAvailable === true ? (boundNote ? node('a', 'Read the security note') : null) : supportingNoteLink(scheme.evidence_note);
  if (supportingNote) { if (boundNote) supportingNote.href = exactNoteRoute(boundNote); content.append(supportingNote); }
  if (typeof evidence?.explanation === 'string') content.append(node('p', evidence.explanation));
  const models = new Map(plottedModels);
  for (const model of evidence?.models || []) if (typeof model?.id === 'string' && model.id && !models.has(model.id)) models.set(model.id, model);
  if (!models.size && metric === 'classical' && scheme.initial_security_model?.id) models.set(scheme.initial_security_model.id, scheme.initial_security_model);
  for (const model of models.values()) {
    const section = node('section', undefined, 'security-model-details');
    section.append(node('h3', model.label || model.name || model.id));
    for (const key of ['scope', 'description', 'summary', 'formula', 'assumptions', 'limitations']) {
      const value = model[key];
      if (typeof value === 'string' && value) section.append(node('p', value));
      else if (Array.isArray(value)) {
        const list = node('ul');
        for (const item of value) if (typeof item === 'string') list.append(node('li', item));
        if (list.childElementCount) section.append(list);
      }
    }
    const sources = node('ul', undefined, 'reference-sources');
    for (const source of model.sources || model.references || []) {
      const url = safeArtifactLink(source?.url);
      if (!url || typeof source.title !== 'string') continue;
      const link = node('a', source.title); link.href = url.href;
      const item = node('li'); item.append(link); sources.append(item);
    }
    if (sources.childElementCount) section.append(sources);
    content.append(section);
  }
  target.append(content);
}
const OVERVIEW_METRICS = {
  ram: {label: 'Classical', title: 'Classical attack work', axisLabel: 'Attack cost (bits)', unit: 'log2 bit operations', kind: 'attack-bound'},
  public_key_bytes: {label: 'Public key', title: 'Public-key size', unit: 'Bytes', kind: 'encoding'},
  ciphertext_bytes: {label: 'Ciphertext', title: 'Ciphertext size', unit: 'Bytes', kind: 'encoding'},
  keygen: {label: 'Key generation', title: 'Key generation', unit: 'Seconds', kind: 'timing'},
  encapsulate: {label: 'Encapsulation', title: 'Encapsulation', unit: 'Seconds', kind: 'timing'},
  decapsulate: {label: 'Decapsulation', title: 'Decapsulation', unit: 'Seconds', kind: 'timing'},
  classical: {label: 'Classical', title: 'Initial classical reference', unit: 'Reference work (bits)', kind: 'baseline'},
  quantum: {label: 'Quantum', title: 'Quantum security estimate', unit: 'Estimated security (bits)', kind: 'security'}
};
const OVERVIEW_CARDS = {
  public: ['public_key_bytes'],
  cipher: ['ciphertext_bytes'],
  computation: ['keygen', 'encapsulate', 'decapsulate'],
  security: ['ram', 'quantum']
};
const OVERVIEW_EXCHANGES = {
  'qfesta-kem/qfesta-split-v1': {
    intro: 'Bob hides a number in two pairs of points on elliptic curves. Alice can read it using a point she saved along the way.',
    levels: 'Higher levels use longer paths between curves.',
    steps: [
      'Alice moves two marked points along a path of curves. She saves a point on an intermediate curve, masks the final pair of marks and publishes them with the last curve.',
      'Bob starts one path on the original curve and another on Alice’s public curve. He uses the same secret number to change the marks on both paths and sends the two results.',
      'Alice undoes her mask and combines the two paths. She reads Bob’s number, checks his ciphertext and derives the same 49-byte key as Bob.'
    ],
    agreement: 'On the intermediate curve, Alice sees a multiple of her saved point. The path lengths tell her which factor to remove to read Bob’s number. If the calculation separates into two curves early, Split continues on both.',
    failureMeaning: 'Failure includes running out of tries, aborting, using a fallback key or deriving different keys in an honest exchange.',
    failureBound: 'Below \\(2^{-128}\\) under the stated sampling and geometric assumptions.',
  },
  'csidh-kem/csidh-action-v1': {
    intro: 'In CSIDH, each move changes the elliptic curve itself. The map from one curve to the next is called an isogeny.',
    levels: 'Each level adds one odd prime to the calculation.',
    steps: [
      'Alice starts on a public curve and makes a secret sequence of moves. The curve she reaches is her public key.',
      'Bob chooses his own moves. From the starting curve they give him the curve he sends to Alice. From Alice’s curve they give him the shared destination.',
      'Alice makes her moves from Bob’s curve. They hash the shared destination with both public curves and the setting identifier to get a 32-byte key.'
    ],
    agreement: 'Alice’s moves and Bob’s commute. Either order takes them from the same starting curve to the same final curve.',
    failureMeaning: 'An honest exchange can stop if it runs out of random draws.',
    failureBound: 'Below \\(2^{-198}\\) under the stated assumptions.',
  },
  'mr39/mr39-ladder-v1': {
    intro: 'MR39 hides a message in noisy matrix equations. The errors share a pattern that lets the recipient correct them.',
    levels: 'The matrices grow while the code stays fixed.',
    steps: [
      'Alice publishes measurements of 39 binary matrices. Every column of these matrices is built from the same four hidden columns.',
      'Bob encodes a random message and masks it with Alice’s public key and his own matrices. Each row of his matrices is a combination of the same four hidden rows.',
      'Alice uses her private key to cancel matching terms in the ciphertext. She corrects the remaining errors and takes the first 32 bytes of Bob’s message as their shared key.'
    ],
    agreement: 'The four column directions and four row directions give at most 16 combinations. The remaining error has rank at most 16, exactly the limit the code can correct.',
    failureMeaning: 'A key exchange fails if generation stops or the two parties derive different keys.',
    failureBound: 'Less than \\(2^{-149}\\), including sampling aborts, under the stated conditions.',
  },
  'teaching-dh-kem/7': {
    intro: 'Diffie–Hellman works with powers of a number, calculated modulo a prime. Each party contributes a secret exponent to the same shared value.',
    steps: [
      'The recipient picks a secret number \\(a\\) and publishes \\(g^a \\bmod p\\). The base \\(g\\) and prime \\(p\\) are public too.',
      'The sender picks a fresh secret number \\(b\\) and sends \\(g^b \\bmod p\\). They also raise the recipient’s public value to \\(b\\), giving \\(g^{ab}\\).',
      'The recipient raises the ciphertext to \\(a\\), reaching the same \\(g^{ab}\\). Both parties hash that value and the public exchange into the shared key.'
    ],
    agreement: 'Raising to \\(a\\) and then \\(b\\) gives the same result as doing it in the other order. With the specified arithmetic and encoding, both parties feed identical inputs into the key derivation.'
  },
  'rsa-kem/4': {
    intro: 'RSA gives the sender a public operation that the recipient can undo with a private key. The sender uses it to carry a fresh random number from which both parties derive a key.',
    steps: [
      'The recipient generates two secret primes and publishes their product, together with a public exponent. The primes let them calculate a private exponent.',
      'The sender chooses a random number and raises it to the public exponent, modulo the published product. That result is the ciphertext.',
      'The recipient uses the private exponent to recover the sender’s number. Both sides apply the scheme’s key derivation to get the shared key.'
    ],
    agreement: 'For a valid RSA key, the private exponent reverses the public operation on an honestly generated ciphertext. Both parties recover the same number and use the same key-derivation rules.'
  },
  'dhkem-x25519/curve-compressed-v2': {
    intro: 'Elliptic-curve Diffie–Hellman follows the same exchange pattern as finite-field Diffie–Hellman, using repeated addition of points on a curve.',
    steps: [
      'The recipient chooses a secret number \\(a\\) and publishes the curve point \\(aG\\), formed from the public starting point \\(G\\).',
      'The sender chooses a fresh number \\(b\\) and sends \\(bG\\). They also multiply the recipient’s public point by \\(b\\), reaching \\(abG\\).',
      'The recipient multiplies the received point by \\(a\\), reaching the same \\(abG\\). Both sides derive the shared key from that result and the public exchange.'
    ],
    agreement: 'Multiplying a curve point by \\(a\\) and then \\(b\\) gives the same point as doing it in the other order. The specified encoding and key derivation turn that shared point into matching key bytes.'
  },
  'ml-kem/compressed-research-v4': {
    intro: 'This scheme uses noisy equations with polynomial structure. The private key lets the recipient recover a small message from the ciphertext even though those equations contain errors.',
    steps: [
      'The recipient chooses small secret polynomials. They publish equations built from those polynomials, with small errors added.',
      'The sender chooses a fresh random message and combines it with the public equations and fresh small errors. The resulting values are compressed into a ciphertext.',
      'The recipient uses the secret polynomials to recover the message by rounding, then checks it by reconstructing the ciphertext. Matching key derivation gives both parties the shared key.'
    ],
    agreement: 'The private-key calculation cancels the large algebraic terms, leaving the encoded message plus a smaller error. Rounding recovers the message when that error stays within the decoding range; the correctness details give the conditions and bound for this setting.'
  },
  'frodokem/anchor-research-v3': {
    intro: 'FrodoKEM uses noisy matrix equations without the extra polynomial structure used by ML-KEM. Small errors hide the secret matrix, while still letting its owner recover an encoded message.',
    steps: [
      'The recipient multiplies a public matrix by a small secret matrix and adds small errors. They publish the result and the seed that generates the public matrix.',
      'The sender chooses a random message and fresh small matrices. They use these to mask the encoded message with noise, forming the ciphertext.',
      'The recipient uses the secret matrix to cancel the main terms and decode the message. They reconstruct the ciphertext to check it, then derive the shared key.'
    ],
    agreement: 'Both calculations contain the same large matrix product, which cancels during decoding. What remains is the message plus small errors. The correctness details describe when those errors are small enough to recover the message at the selected setting.'
  },
  'sntrup/3': {
    intro: 'NTRU Prime works with polynomials whose coefficients are small numbers. Its private key lets the recipient undo a multiplication even though the sender rounds the result before sending it.',
    steps: [
      'The recipient chooses small secret polynomials and combines them into a public polynomial. The secret polynomials are kept as the private key.',
      'The sender chooses a fresh small polynomial, multiplies it by the public polynomial and rounds the result. They send that result together with a confirmation value.',
      'The recipient uses the private polynomials to recover the sender’s small polynomial and check the ciphertext. Both parties derive a key from that polynomial and the ciphertext.'
    ],
    agreement: 'The bounds on the small coefficients let the private-key calculation undo the multiplication and rounding. Recovering the same polynomial and checking the same ciphertext gives both parties matching inputs to the key derivation.'
  },
  'hqc/modeled-research-v3': {
    intro: 'HQC combines noisy binary equations with an error-correcting code. The private key removes enough of the masking for the recipient to decode the sender’s message.',
    steps: [
      'The recipient chooses secret binary vectors with only a few nonzero positions. They publish a noisy relation built from those vectors.',
      'The sender encodes a random message with an error-correcting code and masks it using the public key and fresh sparse vectors. The masked values form the ciphertext.',
      'The recipient uses the private vectors to cancel the main masking terms, then decodes the message and checks the ciphertext. They use the recovered message to derive the shared key.'
    ],
    agreement: 'After cancellation, the message is left with an error pattern that the decoder is intended to correct. Decoding can fail on some honest patterns; the correctness details retain the selected setting’s bound and its modeling assumptions.'
  },
  'classic-mceliece/length-research-v1': {
    intro: 'Classic McEliece hides the structure of an error-correcting code. The sender’s secret is a pattern of deliberately introduced errors, and the recipient’s private key makes that pattern decodable.',
    steps: [
      'The recipient creates a code with a secret decoding structure and publishes a matrix that describes the code without revealing that structure.',
      'The sender chooses an error vector with a prescribed number of nonzero positions. They use the public matrix to calculate its syndrome—a shorter description sent as the ciphertext.',
      'The recipient uses the private decoder to recover the error vector. Both parties apply the same hash-based key derivation to obtain the shared key.'
    ],
    agreement: 'For a valid key, the private decoder corrects the prescribed number of errors in an honest ciphertext. Recovering the same error vector gives both sides matching inputs to the key derivation.'
  }
};
// Reading-guide copy for the exact notes reviewed with these releases.
// A changed argument falls back to its authored use text; a familiar premise ID
// alone must never attach an old explanation to a new or external statement.
const OVERVIEW_ASSUMPTION_USES = {
  'mr39/mr39-ladder-v1': {
    content_sha256: '77ccbf2a4a8fc27aff01af4c09ab51c0c6f56661d7b4c45b2240b095c8515cf7',
    reviewed_sha256: ['2ed2d77570f417b83db1319e622f3d09b1580ca2e78781fc52d569aa5330e999', 'c5d573fafaf01b664e959b86d10eb10bd9bdb4da3a36dc0a5ad3dcbef05a7898'],
    titles: {'shared-support': 'Shared column space', 'seed-expansion': 'Seed expansion', 'honest-randomness': 'Random draws'},
    definitions: {
      'shared-support': 'The 39 hidden binary matrices share a four-dimensional column space. Only 16 distinct columns can occur across the entire collection.\n\nA public mask selects the same random positions in every matrix. Adding the selected bits modulo two gives one bit per matrix.\n\n\\[(1,0,1)\\mapsto 0,\\quad (1,1,1)\\mapsto 1.\\]\n\nEach mask gives one row of 39 bits. At larger sizes, the assumption is that this table is hard to distinguish from one filled with independent coin flips, even when every mask is known.',
      'seed-expansion': 'The model treats SHAKE256 as a random function. Each new combination of a setting and a 256-bit seed gives a matrix of independent, uniformly random bits. Reusing that combination gives exactly the same matrix. The model counts queries made before the seed is chosen.'
    },
    security: {
      'shared-support': 'Transposing Bob’s matrices turns their shared rows into shared columns. That lets the proof use the same assumption twice. It replaces Alice’s public measurements with random bits, then replaces Bob’s mask with random bits. With the message hidden by that mask, the exchange looks the same whether the proposed key is genuine or random.',
      'seed-expansion': 'Alice sends a short seed in place of a large matrix. Bob expands it to reconstruct the checks. Part of each check is fixed by the format. The model supplies the random part, and the proof relates these checks to the fully random ones in the assumption. It accounts separately for an observer who queried Alice’s seed in advance.'
    },
    correctness: {
      'honest-randomness': 'To build each basis we need independent vectors. With fresh random bits we can bound the chance of running out of attempts across all 80 basis selections.'
    }
  },
  'csidh-kem/csidh-action-v1': {
    content_sha256: '1b1539827ac162e193358b0247946e5a6dc566342fe8cb2f814546dad86cc5b8',
    reviewed_sha256: ['010490f9c81f6a9913efbeb9c588168b367de233bc35cc6907fdfb9522f8d3d3', 'a49beaba8c2ed2d78272ca041dd483023ac9bafcb321d2072b9f50d3a77e33de', 'b85908149d7177f42976f74d0ab83c374c6a72c7ef6523d858326086ca6acc17'],
    titles: {'joint-curve': 'Composing curve moves', 'hash-model': 'Key derivation', 'commuting-actions': 'Order of the moves', 'honest-draws': 'Random draws'},
    definitions: {
      'joint-curve': 'Alice and Bob choose private rules for moving between curves, \\(A\\) and \\(B\\). The starting curve \\(E\\) and the two endpoints \\(A(E)\\) and \\(B(E)\\) are public. The shared curve is\n\n\\[A(B(E))=B(A(E)).\\]\n\nAlice can compute the left side and Bob the right. The Diffie–Hellman problem here is to compute that same curve from the three public curves alone.',
      'hash-model': 'The model treats SHA3-256 as a random function. Each distinct input receives an independent, uniformly random 256-bit answer. Repeating an input gives the same answer. All queries count, including any made before the exchange.'
    },
    security: {
      'joint-curve': 'Bob applies his private moves to Alice’s public curve. Alice reaches the same destination by applying her moves to Bob’s curve. That destination is the only missing input to the key calculation. An observer who finds it can derive the key without reconstructing either route.',
      'hash-model': 'Alice and Bob hash the shared curve with the two public curves and the setting. A query on that input contains the shared curve itself. In the random-function model, without that query a single guess at the key succeeds with probability \\(2^{-256}\\).'
    },
    correctness: {
      'commuting-actions': 'Each move must implement the intended action. The two actions commute, and both parties must encode the shared curve identically.',
      'honest-draws': 'The sampling calculation uses fresh, independent randomness. If an action runs out of draws, the second attempt starts from the same inputs.'
    }
  },
  'qfesta-kem/qfesta-split-v1': {
    content_sha256: '36e32958b85384ebd298af10ddc877abe24e02d9629987192ed8ce9a3fd4318e',
    reviewed_sha256: ['13ba130f7be4729c5c3319bf3797d9bd23f8b37925596d94c0b23b38aa1bcfb3', 'b0c07c2dc8730e2d99c1c772570faa3c4564aac0739fd30b3bbd6e9f9dd71edf', '89b606beeb9422663031ed23f2df3f82a2bc7d5f50c46fcdcb4ff78315ab49aa'],
    titles: {'hidden-number': 'Reciprocal masks', 'transcript-hash': 'Key derivation', 'split-quotient': 'Combining curves', 'bounded-sampling': 'Sampling limits'},
    definitions: {
      'hidden-number': 'Each path starts with public points \\(P,Q\\). Bob’s private isogeny \\(\\phi\\) maps them to \\(X=\\phi(P)\\) and \\(Y=\\phi(Q)\\) on another curve while preserving point addition.\n\nBob sends the destination curve with \\(uX,u^{-1}Y\\). He keeps the map and the unmasked images private. The same odd number \\(u\\) masks both pairs. The masks cancel in the Weil pairing.\n\n\\[e(uX,u^{-1}Y)=e(X,Y).\\]\n\nAt full size, recovering \\(u\\) from both masked pairs and Alice’s public key is assumed hard.',
      'transcript-hash': 'The model treats SHAKE256 as a random function. The inputs carry a label that distinguishes key derivation from the other calculations. Each distinct key input gets an independent, uniformly random 49-byte answer. Repeating the input gives the same answer.'
    },
    security: {
      'hidden-number': 'Bob derives both maps from his message \\(m\\) and Alice’s public key. He sets \\(u=2m+1\\). Knowing one map would reveal an unmasked image \\(X\\). Bob publishes \\(uX\\), so finding \\(u\\) would then be easy because \\(X\\) has power-of-two order. Alice uses her private key to combine the paths and obtain a multiple of her saved point. She divides out a known factor to recover \\(u\\).',
      'transcript-hash': 'Bob hashes the message together with Alice’s public key and his ciphertext. The only missing input is the message. A query that produces the key on the correct input therefore contains the message. In the random-function model, without that query a single guess at the 49-byte key succeeds with probability \\(2^{-392}\\).'
    },
    correctness: {
      'split-quotient': 'When the calculation separates into two curves, the code must keep the marks and their relative signs consistent. This has to work even if separation happens before the last step.',
      'bounded-sampling': profile => {
        const limit = 'Each search stops after 2,097,152 tries. The failure bound uses a success probability of at least one in 16,384 on each independent try.';
        const scale = profile?.parameters?.scale;
        if (!Number.isInteger(scale) || profileId(profile) !== 'qfesta-t'+scale) return limit;
        // The original certificates cover the first 10 encryption levels and 18 key-generation levels.
        // The producer's checked integer certificates extend both lists.
        let coverage;
        if ([10,11,12,13,14,15,16,17,18,20,22].includes(scale)) {
          coverage = 'Integer counts prove this lower bound for both key generation and encryption.';
        } else if ([24,26,28,30,32,36,40,44,48].includes(scale)) {
          coverage = 'The minimum is proved for key generation and still assumed for encryption.';
        } else {
          coverage = 'The minimum remains an assumption for both key generation and encryption.';
        }
        return limit + '\n\n' + coverage;
      }
    }
  },
  'teaching-dh-kem/7': {
    reviewed_sha256: ['8eea9c46e97e57e8c6c33344dc08a858e23e50a24eb017612639afd01221ce6d'],
    titles: {"interval-cdh": "Diffie–Hellman", "hash-transfer": "SHA-256"},
    content_sha256: 'caf9972d071214627096b78a208c45c600be681a94cedfc564c27ebe2416a38b',
    security: {
      'interval-cdh': 'This is what the argument relies on to hide the shared value. It limits an attacker’s chance of computing \\(g^{ab}\\) from \\(g^a\\) and \\(g^b\\), for this range of secret exponents and the amount of computation allowed.',
      'hash-transfer': 'Both parties hash the shared value to get the final key. This assumption connects the argument using an idealized hash to SHA-256 as used here, allowing for any extra chance of recovery introduced by the real hash.'
    }
  },
  'rsa-kem/4': {
    titles: {"rsa-inversion": "RSA inversion", "hash-transfer": "SHA-256"},
    content_sha256: '1415bea1dbc01932631a0ee062ebef8ee5a6a1813a8874620d30a1443f943cff',
    security: {
      'rsa-inversion': 'The sender hides a random number by raising it to the public exponent modulo \\(N\\). This assumption limits an attacker’s chance of reversing that operation without the private key, for the keys generated with these parameters. Factoring \\(N\\) is one way to do it.',
      'hash-transfer': 'The recovered number and public exchange are hashed into the shared key. This assumption connects the argument using an idealized hash to the actual SHA-256 calculation, allowing for any extra chance of recovering the key.'
    }
  },
  'rsa-kem/5': {
    reviewed_sha256: ['57f189568e6a115fa91b606171fb91fed90f85bda702b0eac014b893e5c69734'],
    titles: {"rsa-inversion": "RSA inversion", "hash-transfer": "SHA-256", "key-generation-validity": "Valid keys"},
    content_sha256: 'f864826c886dcb038a481e650cdaa210bf9aab5e83f371a878de9c459328f864',
    security: {
      'rsa-inversion': 'The sender hides a random number by raising it to the public exponent modulo \\(N\\). This assumption limits an attacker’s chance of reversing that operation without the private key, for valid keys generated with these parameters. Factoring \\(N\\) is one way to do it.',
      'hash-transfer': 'Both parties use SHA-256 to derive the shared key from the sender’s random number. This assumption connects the argument using an idealized hash to that concrete calculation, allowing for any extra chance of recovering the key.',
      'key-generation-validity': 'The RSA argument needs the two hidden factors to be distinct primes and the private exponent to be valid. This assumption limits how often key generation breaks those requirements, so the security bound also accounts for faulty keys.'
    },
    correctness: {
      'key-generation-validity': 'With a valid RSA key, the recipient’s private operation recovers the sender’s number exactly. This assumption bounds the chance that key generation produces an invalid key, which could cause the two parties to derive different keys.'
    }
  },
  'dhkem-x25519/curve-compressed-v2': {
    titles: {"ec-registered-cdh-budget": "Curve Diffie–Hellman", "ec-sha256-passive-transfer": "SHA-256"},
    content_sha256: '6279c772c442b6edfeac4507197fbe01cfc7bb61905a0c9fa78f78d7028ce6ce',
    security: {
      'ec-registered-cdh-budget': 'The public key and ciphertext give an attacker two curve points, \\(aG\\) and \\(bG\\). This assumption limits their chance of finding the shared point \\(abG\\) within the stated computation budget.',
      'ec-sha256-passive-transfer': 'The shared point and public exchange are hashed into the final key. This assumption connects the argument using an idealized hash to SHA-256 as used here, allowing for any extra advantage an attacker gets from the real hash.'
    }
  },
  'ml-kem/compressed-research-v4': {
    titles: {"module-seeded-key-equations": "Public-key equations", "module-seeded-ephemeral-equations": "Ciphertext equations", "module-passive-transform-hash": "SHA3-512"},
    content_sha256: '8ba015a92536fa33f8716abe044c4340f59ff6c8ba5b66d7c31fe914eb5c779a',
    security: {
      'module-seeded-key-equations': 'The public key contains polynomial equations with small errors added. This assumption lets the argument replace those equations with random values that an attacker has only a limited chance of telling apart. It covers the way this implementation generates the equations, including its shared seeds.',
      'module-seeded-ephemeral-equations': 'After replacing the public-key equations, the argument treats the two fresh noisy expressions in the ciphertext as random too. This assumption justifies that step for both expressions together, before the message is added and the ciphertext is compressed.',
      'module-passive-transform-hash': 'The hash produces both the shared key and the randomness used to encrypt the message. This assumption connects the argument using an idealized hash to the actual SHA3-512 calculation, allowing for any extra chance of recovering the key.'
    },
    correctness: {
      'module-independent-expansion': 'The failure calculation first studies a model where the small errors are sampled independently. This assumption lets that calculation cover the implementation’s seed-generated errors: it says they are no more likely to push the remaining noise past the stated decoding limit.',
      'module-independent-compression': 'Compressing the ciphertext adds rounding error to the noise that the recipient must remove. This assumption bounds the chance that their combined effect is too large to decode correctly at the two largest settings.'
    }
  },
  'frodokem/anchor-research-v3': {
    titles: {"frodo-seeded-key-equations": "Public-key equations", "frodo-seeded-ephemeral-equations": "Ciphertext equations", "frodo-security-hash-model": "SHAKE"},
    content_sha256: '1fb9a417b346418730bd8aad2fbe2f5f92c1a178106556e601b2f7ae564813a2',
    security: {
      'frodo-seeded-key-equations': 'The public key contains a matrix product with small errors added. This assumption lets the argument replace it with a random matrix that an attacker has only a limited chance of telling apart. It covers the actual seed generation, including the shared seed for the secret and errors.',
      'frodo-seeded-ephemeral-equations': 'Once the public-key matrix has been replaced by random data, the argument does the same for the two noisy matrix products used in the ciphertext. This assumption covers both products together, before the message is added, including the fact that their errors come from the same seed.',
      'frodo-security-hash-model': 'Two hash steps generate the encryption randomness, an intermediate key, and then the final shared key. This assumption connects the argument using idealized hashes to those uses of SHAKE, allowing for any extra chance of recovering the key.'
    },
    correctness: {
      'frodo-independent-noise': 'The recipient can decode when the noise left after the matrix calculations is small enough. This assumption says the implementation’s seed-generated noise exceeds the decoding limit no more often than the independent-noise model used in the failure calculation. The smallest setting does not need it.'
    }
  },
  'sntrup/3': {
    titles: {"ntru-exact-core-one-wayness": "Rounded products", "ntru-domain-separated-hash-model": "SHA-512"},
    content_sha256: 'a433e3a4fd0c5eadbe83500f69481c294b7e1a281f2ecdfad64592be16b26f42',
    security: {
      'ntru-exact-core-one-wayness': 'The sender multiplies a small secret polynomial by the public key, then rounds the result. This assumption limits an attacker’s chance of undoing that step and recovering the polynomial used to derive the shared key.',
      'ntru-domain-separated-hash-model': 'Separate uses of SHA-512 turn the secret polynomial into a check value and the shared key. This assumption connects the argument using independent idealized hashes to those uses of SHA-512, allowing for any extra chance of recovering the key.'
    }
  },
  'hqc/modeled-research-v3': {
    titles: {"hqc-exact-native-message-one-wayness": "Hidden message", "hqc-key-coins-oracle-model": "Key derivation"},
    content_sha256: 'a561e86443f5c5078a07d63038a55922951db879f39bfba457c719eba3bcea9b',
    security: {
      'hqc-exact-native-message-one-wayness': 'The ciphertext hides an encoded message behind sparse binary noise. This assumption limits an attacker’s chance of recovering that message from the public key and ciphertext, using the actual seed expansion and noise sampling in this implementation.',
      'hqc-key-coins-oracle-model': 'The message and a public salt go into a hash that produces both the key and the encryption randomness. This assumption connects the idealized-hash argument to SHA3-512 as used here, allowing for any extra chance of recovering the key.'
    },
    correctness: {
      'hqc-finite-expansion-transfer': 'The failure calculation uses idealized random streams to generate the noise. This assumption lets the result carry over to the implementation’s seed expansion: replacing those idealized streams must not make decoding failures more likely.',
      'hqc-decoder-tail-domination': 'After the recipient cancels the main masking terms, a pattern of errors remains. This assumption says the decoder fails on that pattern no more often than the displayed model predicts, even though the errors are related to one another.'
    }
  },
  'classic-mceliece/length-research-v1': {
    titles: {"mceliece-exact-goppa-syndrome-one-wayness": "Syndrome decoding", "mceliece-session-hash-oracle": "SHAKE256"},
    content_sha256: '982292b0a4e5790c481eccc3361e9ee04564ff1a7ee403b8b06641782fd82d58',
    security: {
      'mceliece-exact-goppa-syndrome-one-wayness': 'The ciphertext is a syndrome: a short description of a hidden error pattern. This assumption limits an attacker’s chance of recovering that pattern from the public code matrix and syndrome, including attacks that exploit the hidden Goppa-code structure.',
      'mceliece-session-hash-oracle': 'Both parties derive the key by hashing the error pattern with its ciphertext. This assumption connects the idealized-hash argument to the actual SHAKE256 calculation, allowing for any extra chance of recovering the key.'
    }
  }
};
function overviewAssumptionGuide(scheme, category, argument, use) {
  const guide = OVERVIEW_ASSUMPTION_USES[scheme.id + '/' + scheme.version];
  const source = argument?.source, premise = use.statement, linked = premise?.source;
  if (guide && [guide.content_sha256, ...(guide.reviewed_sha256 || [])].includes(source?.content_sha256) && source.argument === 'scheme-' + category &&
      linked?.id === source.id && linked.revision === source.revision && linked.content_sha256 === source.content_sha256 &&
      linked.statement === premise.id && guide[category]?.[premise.id]) return guide;
  return null;
}
function overviewAssumptionDefinition(guide, use) {
  const {id, definition} = use.statement;
  // Older reviewed guides use one short explanation for both views.
  if (guide) return guide.definitions?.[id] || guide.security[id];
  return definition;
}
function overviewAssumptionUse(scheme, category, argument, use, profile = null) {
  const guide = overviewAssumptionGuide(scheme, category, argument, use);
  if (guide) {
    const explanation = guide[category][use.statement.id];
    return typeof explanation === 'function' ? explanation(profile) : explanation;
  }
  return typeof use.use === 'string' && use.use.trim() ? use.use : use.required;
}
function overviewExchange(scheme) {
  const release = scheme.id + '/' + scheme.version;
  return OVERVIEW_EXCHANGES[release === 'rsa-kem/5' ? 'rsa-kem/4' : release] || null;
}
let overviewSelectionUnsubscribe = null;
let overviewChartObserver = null;
let pendingOverviewRoute = null;
let overviewLastWrite = 0;
function clearPendingOverviewRoute() {
  if (pendingOverviewRoute) window.clearTimeout(pendingOverviewRoute.timer);
  pendingOverviewRoute = null;
}
function flushOverviewRoute() {
  // A guide action can move to another page before the level change has
  // reached the address bar. Run the same guarded write before it reads it.
  if (!pendingOverviewRoute) return;
  const {commit} = pendingOverviewRoute;
  clearPendingOverviewRoute();
  commit();
}
function saveOverviewLevel(scheme, profile) {
  // Keep plots and links synchronous. A held arrow key can send a burst of
  // changes. Save the first, then the last after the repeat stops. Leave
  // room for other navigations under browser history write rate limits.
  const pending = pendingOverviewRoute !== null;
  clearPendingOverviewRoute();
  const previous = window.location.hash, next = overviewRoute(scheme, profile);
  if (previous === next) return;
  const commit = () => {
    pendingOverviewRoute = null;
    const slider = $('#overview-stage-slider');
    if (documentRetired || state.screen !== 'overview' || window.location.hash !== previous ||
        slider.dataset.release !== releaseKey(scheme.id, scheme.version) ||
        slider.dataset.profile !== profileId(profile)) return;
    history.replaceState(null, '', next);
    overviewLastWrite = Date.now();
  };
  const remaining = 500 - (Date.now() - overviewLastWrite);
  if (pending || remaining > 0) pendingOverviewRoute = {commit, timer:window.setTimeout(commit, Math.max(200, remaining))};
  else commit();
}
function clearOverviewCharts() {
  clearPendingOverviewRoute();
  overviewSelectionUnsubscribe?.(); overviewSelectionUnsubscribe = null;
  overviewChartObserver?.disconnect(); overviewChartObserver = null;
  $('#overview-security-chart').replaceChildren();
  $('#overview-resource-charts').replaceChildren();
  $('#overview-security-assumptions').replaceChildren();
  delete $('#overview-stage-slider').dataset.release;
  delete $('#overview-stage-slider').dataset.profile;
  $('#overview-resources').open = false;
  $('#overview-construction').open = false;
}
function overviewSelectedProfile(scheme) {
  const key = releaseKey(scheme.id, scheme.version), slider = $('#overview-stage-slider');
  const id = window.CrucibleGraphPoints?.selected(key) || (slider.dataset.release === key ? slider.dataset.profile : null);
  return overviewProfiles(scheme).find(profile => profileId(profile) === id) || null;
}
// Use only static artwork attached to the exact construction. A cached older
// document without the template still has the complete text explanation.
function exchangeFigure(schemeId, version) {
  const slug = ({
    'mr39/mr39-ladder-v1': 'mr39',
    'csidh-kem/csidh-action-v1': 'csidh',
    'qfesta-kem/qfesta-split-v1': 'qfesta'
  })[schemeId + '/' + version];
  return slug && document.getElementById('exchange-figure-' + slug)?.content?.firstElementChild?.cloneNode(true);
}

function overviewParameterFacts(scheme, profile) {
  const p = profile.parameters || {};
  const count = value => Number.isSafeInteger(value) && value > 0 ? value.toLocaleString('en-US') : null;
  // Keep source digests and the full basis matrices in the downloadable
  // protocol. The reading view compares the actual sizes at this level.
  switch (scheme.id + '/' + scheme.version) {
    case 'mr39/mr39-ladder-v1':
      if ([p.m, p.k, p.h, p.radius, p.basis_attempts].every(count)) return [
        ['Binary matrices', count(p.m) + ' × ' + count(p.m)],
        ['Public measurement matrix', count(p.k) + ' × ' + count(p.h)],
        ['Code', '7 message symbols encoded as 39'],
        ['Correctable error rank', count(p.radius)],
        ['Maximum draws per basis step', count(p.basis_attempts)]
      ];
      break;
    case 'csidh-kem/csidh-action-v1':
      if (Array.isArray(p.primes) && p.primes.length === p.n &&
          [p.n, p.field_bits, p.coefficient_bytes, p.exponent_bound, p.primes.at(-1)].every(count)) return [
        ['Field size', count(p.field_bits) + ' bits'],
        ['Odd primes', count(p.n)],
        ['Last prime', count(p.primes.at(-1))],
        ['Exponent range', '−' + count(p.exponent_bound) + ' to ' + count(p.exponent_bound)],
        ['One public curve', count(p.coefficient_bytes) + ' bytes']
      ];
      break;
    case 'qfesta-kem/qfesta-split-v1':
      if ([p.scale, p.field_bits, p.binary_steps, p.ternary_steps, p.message_bits].every(count)) return [
        ['Scale', 't = ' + count(p.scale)],
        ['Field prime', count(p.field_bits) + ' bits'],
        ['Binary steps per chain', count(p.binary_steps)],
        ['Ternary steps across both walks', count(p.ternary_steps)],
        ['Message size', count(p.message_bits) + ' bits']
      ];
      break;
  }
  return Object.entries(p).map(([name,value]) => [name, configurationProse(value)]);
}
function overviewParameterLabel(scheme, profile) {
  const p = profile.parameters || {}, count = value => Number.isSafeInteger(value) && value > 0 ? value.toLocaleString('en-US') : null;
  if (overviewExchange(scheme)) {
    if (scheme.id === 'mr39' && count(p.m)) return count(p.m) + ' × ' + count(p.m) + ' binary matrices';
    if (scheme.id === 'csidh-kem' && count(p.n) && count(p.field_bits)) return count(p.n) + ' primes · ' + count(p.field_bits) + '-bit field';
    if (scheme.id === 'qfesta-kem' && count(p.scale) && count(p.field_bits)) return 't = ' + count(p.scale) + ' · ' + count(p.field_bits) + '-bit prime';
    if (scheme.id === 'ml-kem' && count(p.n)) return count(p.n) + ' coefficients per polynomial';
    if (scheme.id === 'frodokem' && count(p.n)) return count(p.n) + ' × ' + count(p.n) + ' base matrix';
    if (scheme.id === 'sntrup' && count(p.p) && count(p.w)) return count(p.p) + ' coefficients · ' + count(p.w) + ' nonzero';
    if (scheme.id === 'hqc' && count(p.n)) return count(p.n) + '-bit vectors';
    if (scheme.id === 'classic-mceliece' && count(p.n) && count(p.t)) return count(p.n) + ' positions · ' + count(p.t) + ' errors';
  }
  return profile.native_parameter_label || (profile.parameter_label && profile.parameter_bits != null ? profile.parameter_label + ': ' + profile.parameter_bits : '');
}
function updateOverviewSelection(scheme, profile, {route = false} = {}) {
  if (!profile || state.screen !== 'overview' || selectedScheme()?.id !== scheme.id || String(selectedScheme()?.version) !== String(scheme.version)) return;
  const profiles = overviewProfiles(scheme), index = profiles.findIndex(item => profileId(item) === profileId(profile));
  if (index < 0) return;
  const slider = $('#overview-stage-slider');
  slider.dataset.release = releaseKey(scheme.id, scheme.version); slider.dataset.profile = profileId(profile);
  slider.value = String(index);
  const label = profileLabel(profile, scheme), native = overviewParameterLabel(scheme, profile);
  setText('#overview-stage-label', label);
  setText('#overview-stage-native', native);
  slider.setAttribute('aria-valuetext', [label,native].filter(Boolean).join(' · '));
  const parameters = $('#overview-stage-parameters'); parameters.replaceChildren();
  for (const [name,value] of overviewParameterFacts(scheme, profile)) addFact(parameters, name, value);
  parameters.closest('details').hidden = !parameters.childElementCount;
  $('#overview-challenges').href = schemeRoute(scheme, profile, 'challenge');
  $('#overview-assumptions').href = assumptionsRoute(scheme, profile);
  mathText($('#overview-agreement-description'), overviewExchange(scheme)?.agreement || profile.correctness?.argument || scheme.protocol?.correctness || 'The correctness argument explains when an honest sender and recipient get the same key.');
  renderOverviewCorrectness(scheme, profile);
  renderOverviewAssumptions(scheme, profile);
  if (route) saveOverviewLevel(scheme, profile);
}
function renderOverviewStageControl(scheme, entry, contextProfile = null) {
  const profiles = overviewProfiles(scheme), slider = $('#overview-stage-slider');
  const key = releaseKey(scheme.id, scheme.version), changedRelease = slider.dataset.release !== key;
  $('#overview-stage-control').hidden = !profiles.length;
  slider.min = '0'; slider.max = String(Math.max(0, profiles.length - 1)); slider.disabled = profiles.length < 2;
  setText('#overview-stage-first', profiles.length ? profileLabel(profiles[0], scheme) : '');
  setText('#overview-stage-last', profiles.length > 1 ? profileLabel(profiles.at(-1), scheme) : '');
  setText('#overview-stage-help', overviewExchange(scheme)?.levels || (namedParameters(scheme)
    ? 'Each position selects a named parameter set. These are distinct choices, not a common security scale.'
    : 'Each level selects a set of scheme parameters. The same setting applies to every figure.'));
  if (changedRelease) { $('#overview-resources').open = true; $('#overview-construction').open = false; }
  overviewSelectionUnsubscribe?.();
  const selected = contextProfile || overviewSelectedProfile(scheme) || entry;
  if (selected && !window.CrucibleGraphPoints?.selected(key)) window.CrucibleGraphPoints?.select(key, profileId(selected));
  overviewSelectionUnsubscribe = window.CrucibleGraphPoints?.subscribe(key, id => {
    // A slider input already updated the panel before notifying the plots.
    // Its change event commits the level when the user releases the thumb.
    if (slider.dataset.release === key && slider.dataset.profile === id) return;
    const profile = overviewProfiles(scheme).find(item => profileId(item) === id);
    if (profile) updateOverviewSelection(scheme, profile, {route:true});
  }) || null;
  if (selected) updateOverviewSelection(scheme, selected);
  else {
    mathText($('#overview-agreement-description'), overviewExchange(scheme)?.agreement || scheme.protocol?.correctness || 'No correctness description is available for this release.');
    renderOverviewCorrectness(scheme, null);
  }
}
function renderOverviewIntroduction(scheme) {
  const introductions = {
    "qfesta-kem/qfesta-split-v1": "Bob maps two pairs of public points to new curves using private isogenies. He masks each pair of images with the same number and its inverse. At full size, recovering that number from the masked pairs and Alice’s public key is assumed hard.",
    "csidh-kem/csidh-action-v1": "Alice’s public key shows where her secret sequence of moves sends one known elliptic curve. At larger levels, CSIDH relies on the difficulty of predicting where those same moves send Bob’s public curve. Bob can compute the result because the moves commute.",
    "mr39/mr39-ladder-v1": "Low rank lets Alice correct errors even when many bits change. In MR39, every column of her 39 error matrices is a combination of the same four secret vectors. At larger levels, even detecting this shared pattern in the public measurements is assumed hard.",
    "teaching-dh-kem/7": "Diffie–Hellman uses powers of numbers modulo a prime. Its central assumption is that the public values \\(g^a\\) and \\(g^b\\) leave the shared value \\(g^{ab}\\) hard to find, for the chosen range of secret exponents.",
    "rsa-kem/4": "RSA hides a random number by raising it to a public exponent, modulo the product of two secret primes. Its central assumption is that reversing this operation is hard without the private key; factoring the product is one way to do it.",
    "dhkem-x25519/curve-compressed-v2": "Elliptic-curve Diffie–Hellman uses repeated addition of points on a curve. Its central assumption is that the public points \\(aG\\) and \\(bG\\) leave the shared point \\(abG\\) hard to find without either secret number.",
    "ml-kem/compressed-research-v4": "ML-KEM hides secrets in polynomial equations with small errors added. Its security relies on a structured lattice problem: telling these noisy equations apart from random data, even when the attacker knows how they were generated.",
    "frodokem/anchor-research-v3": "FrodoKEM hides a secret matrix in ordinary linear equations with small errors added. Its security relies on the learning-with-errors lattice problem: those noisy equations should look like random data, without the extra polynomial structure used by ML-KEM.",
    "sntrup/3": "NTRU Prime hides a small secret polynomial by multiplying it by a public polynomial and rounding the result. Its central assumption is that an attacker cannot efficiently undo this step—a structured lattice problem—even with the public key in hand.",
    "hqc/modeled-research-v3": "HQC encodes a message with an error-correcting code, then masks it with sparse binary noise. Its central assumption is that the message stays hard to recover from the noisy public equations, even with their repeating structure.",
    "classic-mceliece/length-research-v1": "Classic McEliece sends a short description of a secret pattern of errors, called a syndrome. Its security relies on recovering that pattern being hard from the public code matrix, while the recipient knows a hidden code structure that makes decoding efficient."
  };
  const argument = schemeArgument(graphNoteSource(scheme), 'security');
  mathText($('#overview-security-description'), introductions[scheme.id + '/' + (scheme.id === 'rsa-kem' && scheme.version === '5' ? '4' : scheme.version)] || argument?.summary ||
    'An attacker sees the public key and ciphertext, but should not be able to recover the shared key. The supporting statements explain which mathematical problems and assumptions this depends on.');
  const exchange = overviewExchange(scheme), steps = $('#overview-exchange-steps');
  mathText($('#overview-construction-description'), exchange?.intro || scheme.protocol?.construction_math || configurationProse(scheme.protocol?.construction) || scheme.summary || 'Consult the implementation and specification for this construction.');
  const figure = $('#overview-exchange-figure');
  if (figure) {
    const illustration = exchangeFigure(scheme.id, scheme.version);
    figure.replaceChildren(...(illustration ? [illustration] : []));
    figure.hidden = !illustration;
  }
  steps.replaceChildren(); steps.hidden = !exchange;
  for (const [index, text] of (exchange?.steps || []).entries()) {
    const item = node('li'), description = node('p');
    item.append(node('h3', (index + 1) + '. ' + ['Publish a public key', 'Send a ciphertext', 'Recover the shared key'][index]));
    mathText(description, text); item.append(description); steps.append(item);
  }
}
function renderOverviewCorrectness(scheme, profile) {
  const correctness = $('#correctness-facts'), claim = profile?.correctness || {};
  correctness.replaceChildren();
  setText('#overview-correctness-setting', profile ? profileLabel(profile, scheme) + ' · Honest agreement under the stated conditions.' : 'No parameter setting is available for this release.');
  if (!profile) return;
  addFact(correctness, 'Claim type', claim.kind);
  addFact(correctness, 'Failure bound', claim.failure_bound);
  if (claim.per_profile_failure_bound != null) addFact(correctness, 'Configuration bound', claim.per_profile_failure_bound);
  if (claim.evidence_class) addFact(correctness, 'Evidence class', {'deterministic-support-proof': 'Deterministic support proof', 'conditional-analytical-bound': 'Conditional analytical bound', 'heuristic-model-analytical-bound': 'Bound in a heuristic model'}[claim.evidence_class] || configurationProse(claim.evidence_class));
  addFact(correctness, 'Argument', scheme?.protocol?.correctness_argument_math || configurationProse(claim.argument), true);
  if (claim.scope) addFact(correctness, 'Scope', configurationProse(claim.scope));
  if (claim.assumptions) addFact(correctness, 'Assumptions', configurationProse(claim.assumptions));
  if (claim.evidence_status) addFact(correctness, 'Evidence status', configurationProse(claim.evidence_status));
}
function overviewProfiles(scheme) {
  if (namedParameters(scheme)) return orderedProfiles(scheme).filter(profile => profileId(profile));
  return (scheme.profiles || []).filter(profile => Number.isFinite(stagePosition(profile)) && stagePosition(profile) > 0)
    .slice().sort((a, b) => stagePosition(a) - stagePosition(b));
}
function hasToffoliQuantumEstimate(scheme) {
  const evidence = securityReferences(scheme,'quantum');
  return evidence?.format === 'crucible-quantum-attack-comparison-v1' &&
    overviewProfiles(scheme).some(profile => securityReference(scheme,profile,'quantum') !== null);
}
const overviewAttackChoice = {release:null, explicit:false};
function overviewAttackAvailability(scheme) {
  return {ram:overviewProfiles(scheme).some(profile => securityReference(scheme,profile,'ram') !== null),
    quantum:hasToffoliQuantumEstimate(scheme)};
}
function updateQuantumMetric(scheme) {
  const release = releaseKey(scheme.id,scheme.version), availability = overviewAttackAvailability(scheme);
  if (overviewAttackChoice.release !== release) {
    overviewAttackChoice.release = release; overviewAttackChoice.explicit = false;
  }
  // A deliberate choice of an unavailable model must stay visible as missing.
  // Defaults can settle once the exact evidence arrives, without changing levels.
  if (!overviewAttackChoice.explicit && state.noteJustificationsAvailable === true) state.overviewMetrics.security = availability.quantum && !availability.ram ? 'quantum' : 'ram';
  for (const button of document.querySelectorAll('[data-overview-metric]')) button.setAttribute('aria-pressed',String(button.dataset.overviewMetric === state.overviewMetrics.security));
}
function selectOverviewSecurityMetric(metric) {
  const scheme = selectedScheme();
  if (state.screen !== 'overview' || !scheme || !OVERVIEW_CARDS.security.includes(metric)) return;
  overviewAttackChoice.release = releaseKey(scheme.id,scheme.version); overviewAttackChoice.explicit = true;
  state.overviewMetrics.security = metric;
  renderOverviewChart(scheme,'security');
  redrawResourceCharts(scheme);
}
function overviewValue(scheme, profile, metric) {
  if (['classical', 'quantum', 'ram'].includes(metric)) return securityReference(scheme, profile, metric)?.bits ?? null;
  if (OVERVIEW_METRICS[metric]?.kind === 'timing') {
    const result = timingResult(scheme, profile, metric);
    return plottedTiming(result) ? result.median_seconds : null;
  }
  return ['public_key_bytes', 'ciphertext_bytes'].includes(metric) ? profileBytes(scheme, profile, metric) : null;
}
function svgNode(tag, attributes = {}, text) {
  const element = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, value);
  if (text !== undefined) element.textContent = String(text);
  return element;
}
// Stored resource reports and security-reference charts annotate the same
// release-scoped recovery records. Named sets never inherit a numeric frontier.
function overviewRecovery(scheme, values, named) {
  if (participationLocked(scheme)) return {points:[], tier:null, label:'', meaning:''};
  const exact = exactProfileRecords(scheme), recoveredIds = new Set(recoveredProfileIds(scheme));
  const recorded = exact ? values.filter(point => recoveredIds.has(point.profileId)) :
    values.filter(point => point.profileId === scheme.largest_recovered_profile_id);
  const points = named ? recorded : recorded.slice(-1);
  const tier = !named ? points[0]?.tier : null;
  const label = !points.length ? '' : !named ? 'Largest recovered · ' + points[0].label :
    'Recovered · ' + (points.length > 3 ? `${points.length} parameter sets` : points.map(point => point.label).join(', '));
  const meaning = named ? 'Red markers identify recorded recoveries, not a security guarantee or recoveries at other profiles.' :
    exact ? 'The red line marks the highest recorded level, not a security guarantee or recoveries at lower levels. The tinted area shows the range up to that level.' :
      'The red line marks a recorded recovery, not a security guarantee or individual recoveries at every lower level.';
  return {points, tier, label, meaning};
}
function redrawResourceCharts(scheme) {
  const current = selectedScheme();
  if (!hasAccess() || state.screen !== 'overview' || current?.id !== scheme.id || String(current.version) !== String(scheme.version)) return;
  // One in-flight report can be selected by several cards. Refresh all readers;
  // the resource renderer leaves unchanged controls and focus in place.
  for (const id of ['public', 'cipher', 'computation']) renderOverviewChart(current, id);
}
function observeOverviewCharts(scheme) {
  overviewChartObserver?.disconnect();
  if (typeof window.ResizeObserver !== 'function') return;
  // Each heading spans the same card as its plots. Observing the plots
  // themselves also tracks height changes as data arrives, which can cause
  // a ResizeObserver loop in WebKit. The two size tabs share one heading.
  const charts = Object.keys(OVERVIEW_CARDS).map(id => $('#overview-chart-' + id));
  const observer = new window.ResizeObserver(() => {
    const current = selectedScheme();
    if (overviewChartObserver !== observer || state.screen !== 'overview' || current?.id !== scheme.id ||
        String(current.version) !== String(scheme.version)) return;
    for (const target of charts) {
      const width = Math.round(target.clientWidth || 0);
      if (width > 0 && Math.max(220, width) !== Number(target.dataset.plotWidth)) {
        renderOverviewChart(current, target.id.slice('overview-chart-'.length));
      }
    }
  });
  overviewChartObserver = observer;
  const headings = new Set(charts.map(chart => chart.closest('.overview-card').querySelector('.overview-card-heading')));
  for (const heading of headings) observer.observe(heading);
}
function renderOverviewChart(scheme, cardId) {
  const target = $('#overview-chart-' + cardId);
  if (!target) return;
  updateQuantumMetric(scheme);
  const chartFocused = document.activeElement === target.querySelector('.overview-svg');
  const previewState = chartFocused ? window.CrucibleGraphPoints?.capturePreview(document.activeElement) : null;
  if (cardId !== 'security') {
    const metric = state.overviewMetrics.security || OVERVIEW_CARDS.security[0];
    const availability = overviewAttackAvailability(scheme), evidence = noteJustifications.get(releaseKey(scheme.id,scheme.version));
    const useLevels = Boolean(evidence?.value || evidence?.unavailable) && !availability.ram && !availability.quantum;
    window.CrucibleResources?.render({scheme, cardId, target, profiles: overviewProfiles(scheme), cleanPresentation: state.noteJustificationsAvailable === true,
        profileId, profileLabel, stagePosition, named: namedParameters(scheme), api,
        levelAxisLabel: namedParameters(scheme) ? 'Parameter set' : participationLocked(scheme) ? 'Level' : 'Challenge level',
        securityAxis: state.noteJustificationsAvailable === true && !useLevels ? {
          metric, kind: metric === 'ram' || metric === 'quantum' ? 'attack-bound' : 'security-estimate',
          label: metric === 'quantum' ? 'Quantum attack work (log₂ Toffoli gates)' : metric === 'ram' ? 'Classical attack work (log₂ bit operations)' : 'Estimated security (bits)',
          valueUnit: metric === 'quantum' ? 'log₂ Toffoli gates' : metric === 'ram' ? 'log₂ bit operations' : 'bits',
          switchLabel: metric === 'quantum' ? 'Quantum' : 'Classical',
          switchModel: () => selectOverviewSecurityMetric(metric === 'quantum' ? 'ram' : 'quantum'),
          emptyLabel: 'No ' + (metric === 'quantum' ? 'quantum' : 'classical') + ' attack estimate available',
          reference: profile => securityReference(scheme, profile, metric),
          description: metric === 'ram' || metric === 'quantum'
            ? 'Coordinates show the logarithm of a specified attack’s sufficient work budget for at least 50% shared-key recovery under its premises. Equal work bounds do not establish equal security.'
            : 'Uses the same ' + (metric === 'quantum' ? 'quantum' : 'classical') + ' attack estimates as the security graph. These are model-dependent attack references, not proven security lower bounds.'
        } : null,
        recoveryFor: points => overviewRecovery(scheme, points, namedParameters(scheme)),
        redraw: () => redrawResourceCharts(scheme)});
    return;
  }
  const metric = state.overviewMetrics[cardId] || OVERVIEW_CARDS[cardId][0];
  const descriptor = {...OVERVIEW_METRICS[metric]};
  const detailsOpen = target.querySelector('details')?.open === true;
  const timing = descriptor.kind === 'timing' ? referenceTimingState(scheme) : null;
  const card = target.closest('.overview-card');
  const profiles = overviewProfiles(scheme);
  const named = namedParameters(scheme);
  const axisLabel = named ? 'Parameter set' : participationLocked(scheme) ? 'Level' : 'Challenge level';
  const security = ['classical', 'quantum', 'ram'].includes(metric);
  const evidence = security ? securityReferences(scheme, metric) : null;
  const quantumBound = metric === 'quantum' && evidence?.format === 'crucible-quantum-attack-comparison-v1';
  const polynomialQuantum = metric === 'quantum' && evidence?.models?.some(model => model?.id === 'shor-polynomial-quantum-v1');
  const values = profiles.map((profile, index) => ({tier: named ? index : stagePosition(profile), intermediate: intermediateConfiguration(profile), label: profileLabel(profile, scheme), profileId: profileId(profile), value: overviewValue(scheme, profile, metric), model: security ? securityReference(scheme, profile, metric)?.model : null, memoryLog2: metric === 'ram' ? securityReference(scheme, profile, metric)?.estimate?.memory_log2_bits : quantumBound ? securityReference(scheme, profile, metric)?.estimate?.logical_qubits_log2 : null, conditional: descriptor.kind === 'timing' && conditionalTiming(timingResult(scheme, profile, metric)), timingResult: descriptor.kind === 'timing' ? timingResult(scheme, profile, metric) : null}));
  const referenceModels = new Map(values.filter(point => point.model).map(point => [point.model.id, point.model]));
  const singleModel = referenceModels.size === 1 ? [...referenceModels.values()][0] : null;
  const literatureOnly = security && metric !== 'ram' && singleModel && (metric !== 'classical' || !profiles.some(profile => initialSecurityEstimate(scheme, profile) !== null));
  if (quantumBound) {
    descriptor.title = 'Quantum attack work';
    descriptor.unit = 'log2 Toffoli gates';
    descriptor.axisLabel = 'Toffoli gates (log₂)';
  } else if (literatureOnly) {
    descriptor.title = metric === 'quantum' ? 'Quantum attack reference' : 'Classical attack reference';
    descriptor.unit = singleModel.unit;
  } else if (polynomialQuantum) {
    descriptor.title = 'Quantum recovery';
    descriptor.unit = 'Resource estimate pending';
  } else if (metric === 'quantum') {
    descriptor.title = 'Quantum attack work';
    descriptor.unit = 'Resource estimate pending';
  }
  if (descriptor.kind === 'timing' && values.some(point => point.value !== null) && Math.max(...values.map(point => point.value || 0)) < 1) {
    descriptor.unit = 'Milliseconds';
    for (const point of values) if (point.value !== null) point.value *= 1000;
  }
  const indexedLabels = named && (profiles.length > 3 || values.some(point => point.label.length > 16));
  const measured = values.filter(point => point.value !== null);
  const binding = state.noteJustificationsAvailable === true && security ? noteJustifications.get(releaseKey(scheme.id, scheme.version)) : null;
  const pendingEstimate = state.noteJustificationsAvailable === true && security && !measured.length && !binding?.value && !binding?.unavailable;
  const estimateReadError = state.noteJustificationsAvailable === true && security && !measured.length && binding?.unavailable;
  const estimateStatus = pendingEstimate ? 'Loading attack estimate…' : estimateReadError ? 'Estimate unavailable' : null;
  target.setAttribute('aria-busy', String(pendingEstimate));
  const minTier = values[0]?.tier, maxTier = values.at(-1)?.tier;
  const {points: recoveredPoints, tier: recoveredTier, label: recoveredLabel, meaning: recoveryMeaning} = overviewRecovery(scheme, values, named);
  setText('#overview-title-' + cardId, cardId === 'computation' ? 'Computation' : descriptor.title);
  for (const button of card.querySelectorAll('[data-overview-metric]')) button.setAttribute('aria-pressed', String(button.dataset.overviewMetric === metric));
  const plotWidth = Math.max(220, Math.round(target.clientWidth || 480));
  target.dataset.plotWidth = String(plotWidth);
  const svg = svgNode('svg', {viewBox: `0 0 ${plotWidth} 240`, role: 'img', 'aria-labelledby': 'graph-title-' + cardId + ' graph-description-' + cardId, class: 'overview-svg'});
  svg.append(svgNode('title', {id: 'graph-title-' + cardId}, descriptor.title + ' by ' + axisLabel.toLowerCase()));
  const summary = measured.length ? `${measured.length} ${quantumBound ? 'draft upper bounds' : 'published values'}; ${descriptor.unit.toLowerCase()} on the vertical axis.` : estimateStatus || 'No values have been published. This chart shows axes only.';
  svg.append(svgNode('desc', {id: 'graph-description-' + cardId}, `${summary} ${named ? 'Distinct named parameter sets on the horizontal axis; points are not interpolated.' : values.length ? `Challenge levels ${minTier} to ${maxTier} on the horizontal axis.` : 'No challenge levels published.'}${recoveredLabel ? ` ${recoveredLabel}. ${recoveryMeaning}` : ''}`));
  if (metric === 'ram') svg.querySelector('desc').textContent += ' Baseline upper bounds in the classical bit-RAM model for at least 50% probability of recovering the complete shared key under the linked premises. Faster attacks may exist; these values are not security levels.';
  if (quantumBound) svg.querySelector('desc').textContent += ' Ideal logical circuits with at least 50% recovery under the linked conditions. Faster attacks are known. These are not physical-runtime estimates or proven security levels.';
  const left = 48, right = plotWidth - 15, top = 43, bottom = 190;
  const x = tier => minTier === maxTier ? (left + right) / 2 : left + (tier - minTier) / (maxTier - minTier) * (right - left);
  const maximum = measured.length ? Math.max(...measured.map(point => point.value)) : 0;
  const ceiling = maximum > 0 ? maximum : 1;
  const y = value => bottom - value / ceiling * (bottom - top);
  svg.append(svgNode('text', {x: left, y: 19, class: 'chart-axis-title'}, descriptor.axisLabel || descriptor.unit));
  if (Number.isFinite(recoveredTier) && x(recoveredTier) > left) svg.append(svgNode('rect', {x: left, y: top, width: x(recoveredTier) - left, height: bottom - top, class: 'chart-recovery-area', 'aria-hidden': 'true'}));
  for (let index = 0; index <= 3; index++) {
    const gridY = top + index * (bottom - top) / 3;
    svg.append(svgNode('line', {x1: left, y1: gridY, x2: right, y2: gridY, class: 'chart-gridline'}));
  }
  svg.append(svgNode('path', {d: `M${left} ${top}V${bottom}H${right}`, class: 'chart-axis'}));
  if (measured.length) {
    for (const value of [0, ceiling]) svg.append(svgNode('text', {x: left - 9, y: y(value) + 4, 'text-anchor': 'end', class: 'chart-tick'}, descriptor.kind === 'timing' ? timingNumber(value) : value.toLocaleString('en-US', {maximumFractionDigits: 1})));
  }
  if (values.length) {
    const defaultValues = values.filter(point => !point.intermediate);
    const tickValues = defaultValues.length ? defaultValues : values;
    const tickTiers = named ? values.map(point => point.tier) : [...new Set([minTier, tickValues[Math.floor((tickValues.length - 1) / 2)].tier, maxTier])];
    for (const tier of tickTiers) {
      svg.append(svgNode('line', {x1: x(tier), y1: bottom, x2: x(tier), y2: bottom + 5, class: 'chart-axis'}));
      svg.append(svgNode('text', {x: x(tier), y: bottom + 19, 'text-anchor': 'middle', class: 'chart-tick'}, named ? indexedLabels ? tier + 1 : values.find(point => point.tier === tier).label : tier));
    }
  }
  svg.append(svgNode('text', {x: (left + right) / 2, y: 235, 'text-anchor': 'middle', class: 'chart-axis-title'}, axisLabel));
  if (measured.length) {
    let path = '', connected = false, previousModel = null;
    for (const point of values) {
      if (point.value === null || point.conditional) { connected = false; continue; }
      path += `${connected && (!security || previousModel === (metric === 'ram' ? point.model?.computation_model_id : point.model?.id)) ? 'L' : 'M'}${x(point.tier).toFixed(2)} ${y(point.value).toFixed(2)} `;
      connected = true;
      previousModel = metric === 'ram' ? point.model?.computation_model_id : point.model?.id;
    }
    if (!named) svg.append(svgNode('path', {d: path.trim(), class: 'chart-series'}));
    for (const point of measured) {
      const dot = svgNode('circle', {cx: x(point.tier), cy: y(point.value), r: named || measured.length === 1 ? 4 : values.length > 60 ? 1.6 : 2.8, class: 'chart-point' + (measured.length > 20 ? ' chart-idle-muted' : '') + (point.conditional ? ' chart-point-conditional' : ''), 'data-tier': point.tier, 'data-profile-id': point.profileId, 'data-value': point.value, 'aria-hidden': 'true'});
      dot.append(svgNode('title', {}, `${point.label}: ${descriptor.kind === 'timing' ? timingNumber(point.value) : point.value.toLocaleString('en-US')} ${descriptor.unit.toLowerCase()}${point.conditional ? '; median of ' + point.timingResult.samples + ' successful exchanges only; ' + timingAbortLabel(point.timingResult) : ''}`));
      svg.append(dot);
    }
  } else {
    const timingLabel = timing?.status === 'loading' ? '' : timing?.status === 'error' ? 'Timings unavailable' : 'No timings published';
    svg.append(svgNode('text', {x: (left + right) / 2, y: 106, 'text-anchor': 'middle', class: 'chart-empty-label'}, estimateStatus || (polynomialQuantum ? 'Polynomial-time quantum attack' : ['security', 'baseline'].includes(descriptor.kind) ? 'No estimates published' : descriptor.kind === 'timing' ? timingLabel : 'No values published')));
    svg.append(svgNode('text', {x: (left + right) / 2, y: 128, 'text-anchor': 'middle', class: 'chart-empty-detail'}, polynomialQuantum ? 'Shor’s algorithm · not a zero-cost estimate' : descriptor.kind === 'timing' ? timing?.status === 'loading' ? '' : timing?.status === 'error' ? 'Retry in Method and results' : 'No completed measurements for this operation' : ''));
  }
  for (const point of recoveredPoints) {
    const marker = svgNode('line', {x1: x(point.tier), y1: top, x2: x(point.tier), y2: bottom, class: 'chart-recovery-line', 'data-tier': point.tier, 'data-profile-id': point.profileId});
    marker.append(svgNode('title', {}, named ? 'Recovered · ' + point.label : recoveredLabel));
    svg.append(marker);
  }
  const readout = node('div', undefined, 'chart-point-readout chart-attack-readout');
  if (pendingEstimate) {
    // Reserve the ordinary value/source rows without inventing numbers or
    // exposing placeholder controls. The loaded source replaces this subtree.
    readout.setAttribute('aria-hidden', 'true');
    const valuesFrame = node('span', undefined, 'chart-point-values');
    const statFrame = node('span', undefined, 'chart-point-stat');
    statFrame.append(node('span', '\u00a0', 'chart-point-caption'), node('strong', '\u00a0', 'chart-point-value'));
    valuesFrame.append(statFrame);
    const sourcesFrame = node('span', undefined, 'chart-selected-sources');
    const linksFrame = node('span', undefined, 'chart-note-links');
    linksFrame.append(node('span', '\u00a0', 'chart-specification-link')); sourcesFrame.append(linksFrame);
    readout.append(valuesFrame, sourcesFrame);
  }
  target.replaceChildren(svg, readout);
  // Keep the graph's normal footprint while its source is pending. A failed
  // read and a successfully loaded source with no estimate are distinct states.
  const compactEmpty = state.noteJustificationsAvailable === true && !measured.length && !pendingEstimate;
  target.classList.toggle('overview-chart-empty', compactEmpty);
  if (!pendingEstimate) window.CrucibleGraphPoints?.attach({svg, readout, key: releaseKey(scheme.id, scheme.version),
    interactionKey: cardId + ':' + metric, previewState,
    points: values.map(p => ({...p, id: p.profileId, position: p.tier})), x, y,
    describe: p => p.label + ' · ' + (p.value === null ? 'No estimate for this configuration' : p.value.toLocaleString('en-US', {maximumFractionDigits: 2}) + ' ' + descriptor.unit.toLowerCase()),
    onReadout: state.noteJustificationsAvailable === true ? (p, destination) => renderAttackReadout(p, destination, descriptor, metric) : null,
    onSelection: (p, destination) => { if (p.value !== null) renderPointSources(scheme, p, destination); }});
  if (compactEmpty) {
    svg.setAttribute('aria-hidden', 'true'); svg.setAttribute('tabindex', '-1');
    const empty = node('div', undefined, 'overview-empty-state');
    empty.append(node('p', estimateStatus || ('No ' + (metric === 'quantum' ? 'quantum' : 'classical') + ' attack estimate available'), 'overview-empty-title'));
    empty.append(node('p', estimateReadError ? 'The supporting estimate could not be loaded. Please try again shortly.' : polynomialQuantum ? 'Shor’s algorithm applies, but no resource estimate is supplied for these settings.' : 'There is no compatible numerical estimate to plot for this release.'));
    target.append(empty);
  }
  if (chartFocused) svg.focus({preventScroll: true});
  if (recoveredLabel) {
    const label = node('p', recoveredLabel, 'overview-recovery-note');
    target.append(label);
  }
  const note = quantumBound ? 'Conservative logical-circuit bounds, with at least 50% key recovery under the linked conditions. Faster attacks are known; these counts do not predict physical runtime.' : metric === 'ram' ? 'Classical bit-RAM v1 · baseline upper bounds · at least 50% shared-key recovery under the linked premises. Faster attacks may exist; these values are not security levels.' : literatureOnly ? `${singleModel.label}. ${measured.length} of ${values.length} configurations. Published attack-model reference, not full-KEM security bits; see model and values.` : descriptor.kind === 'timing' ? timing?.report ? 'Median wall time · ' + [timing.report.implementation?.language, timing.report.implementation?.performance_level].filter(Boolean).join(' · ') + '. ' + (named ? '' : 'Lines join adjacent measured configurations. ') + 'See method and results for the environment and spread.' : 'Reference implementation timings use a shared measurement method. Missing measurements are left empty.' :
    descriptor.kind === 'baseline' ? (measured.length ? attackReferenceModel(scheme) ? 'A stated classical attack reference, not a security lower bound. Other attacks may be faster.' : 'Frozen classical reference; not a measured security guarantee.' : 'No initial classical estimate is published for this release.') :
    descriptor.kind === 'security' ? 'An estimate needs a stated security game, attack model, and source. Recovery records are not estimates.' :
    'Canonical encoded bytes. Excludes JSON and shared domain parameters. ' + (named ? 'Dots mark distinct parameter sets; no interpolation is implied.' : 'Dots mark reviewed configurations; intermediate configurations sit between the surrounding levels.');
  if (indexedLabels) {
    const legend = node('ol', undefined, 'chart-parameter-legend');
    for (const point of values) legend.append(node('li', point.label));
    target.append(legend);
  }
  if (!security) target.append(node('p', note, 'overview-chart-note'));
  if (quantumBound) target.append(node('p', note, 'overview-chart-note'));
  if (descriptor.kind === 'timing' && timing?.report) {
    const incomplete = profiles.filter(profile => { const result = timingResult(scheme, profile, metric); return result && !plottedTiming(result); });
    if (values.some(point => point.conditional)) target.append(node('p', 'Hollow points: medians conditional on successful key generation. Aborted attempts are retained in Method and results; these points are not joined by lines.', 'overview-chart-note chart-conditional-note'));
    if (incomplete.length) target.append(node('p', `${incomplete.length} incomplete ${incomplete.length === 1 ? 'run' : 'runs'} left empty: ${incomplete.map(profile => profileLabel(profile, scheme)).join(', ')}. Recorded aborts or incomplete trials are listed in Method and results.`, 'overview-chart-note chart-coverage-note'));
  } else if (security && measured.length && measured.length < values.length && !literatureOnly) {
    target.append(node('p', `${measured.length} of ${values.length} configurations have a reference. Gaps are not interpolated.`, 'overview-chart-note'));
  }
  const badge = $('#overview-badge-' + cardId);
  badge.textContent = quantumBound ? 'Draft bound' : metric === 'ram' ? '' : literatureOnly ? 'Published reference' : descriptor.kind === 'timing' ? timing?.report ? 'Local pilot' : timing?.status === 'loading' ? 'Loading' : timing?.status === 'error' ? 'Unavailable' : 'Not measured' : measured.length ? (descriptor.kind === 'baseline' ? attackReferenceModel(scheme) ? 'Attack reference' : 'Initial model' : 'Published values') : '';
  if (metric === 'ram' || quantumBound) {
    const presentations = graphNoteSource(scheme)?.graph_models || {};
    const unsupported = measured.filter(point => ['withdrawn', 'unselected'].includes(presentations[point.model?.id]?.presentation?.current_status));
    if (unsupported.length) {
      badge.textContent = unsupported.length === measured.length ? 'Reference only' : 'Partly unsupported';
      target.append(node('p', 'A displayed attack argument has been withdrawn or deselected. These recorded values remain for reference; select a point to inspect its history.', 'overview-chart-note chart-argument-status'));
    }
  }
  badge.classList.toggle('is-empty', !badge.textContent);
  if (descriptor.kind === 'timing' && timing?.status === 'loading') quietReadStatus(badge, 'Loading timings');
  if (state.noteJustificationsAvailable !== true && (descriptor.kind === 'encoding' || security) && values.length) {
    const details = node('details', undefined, 'overview-values');
    details.append(node('summary', security ? 'Model and values' : 'View values'));
    if (security) {
      details.append(node('p', note, 'overview-chart-note'));
      renderSecurityModels(details, scheme, metric, referenceModels);
    }
    else {
      const supportingNote = supportingNoteLink(scheme.evidence_note);
      if (supportingNote) { const source = node('p', undefined, 'overview-chart-note'); source.append(supportingNote); details.append(source); }
    }
    const table = node('table');
    const caption = node('caption', descriptor.title + ' · version ' + scheme.version);
    const head = node('thead'), row = node('tr');
    for (const label of [axisLabel, descriptor.unit, ...(metric === 'ram' ? ['log2 memory bits'] : [])]) { const th = node('th', label); th.scope = 'col'; row.append(th); }
    head.append(row);
    const body = node('tbody');
    for (const point of values) {
      const row = node('tr');
      row.append(node('td', named || point.intermediate ? point.label : point.tier), node('td', point.value === null ? 'Not reported' : point.value.toLocaleString('en-US', {maximumFractionDigits: 1})));
      if (metric === 'ram') row.append(node('td', Number.isFinite(point.memoryLog2) ? point.memoryLog2.toLocaleString('en-US', {maximumFractionDigits: 2}) : 'Not reported'));
      body.append(row);
    }
    table.append(caption, head, body);
    const scroll = node('div', undefined, 'overview-values-scroll');
    scroll.tabIndex = 0;
    scroll.setAttribute('role', 'region');
    scroll.setAttribute('aria-label', descriptor.title + ' values by ' + axisLabel.toLowerCase());
    scroll.append(table); details.append(scroll); target.append(details);
  }
  if (descriptor.kind === 'timing') renderTimingDetails(target, scheme, metric);
  if (detailsOpen && target.querySelector('details')) target.querySelector('details').open = true;
}
function renderOverview(scheme, contextProfile = null) {
  if (schemeAssumptionsDialog.open && schemeAssumptionsDialog.dataset.release !== releaseKey(scheme.id, scheme.version)) clearSchemeAssumptions();
  if (contextProfile) window.CrucibleGraphPoints?.select(releaseKey(scheme.id, scheme.version), profileId(contextProfile));
  setText('#overview-title', scheme.name);
  setText('#overview-summary', scheme.summary || '');
  const profiles = overviewProfiles(scheme);
  const current = state.schemes.find(item => item.id === scheme.id);
  const archived = String(current?.version) !== String(scheme.version);
  setText('#overview-release', archived ? 'Archived release ' + scheme.version : ''); $('#overview-release').hidden = !archived;
  const guided = liveGuide?.kind === 'challenge' && liveGuide.schemeId === scheme.id && liveGuide.schemeVersion === String(scheme.version);
  const entry = (guided ? profiles.find(profile => profileId(profile) === liveGuide.profileId) : null) || contextProfile || profiles.find(profile => profileId(profile) === scheme.next_profile_id) || profiles[0];
  $('#overview-assumptions').href = assumptionsRoute(scheme, contextProfile);
  applySchemeNoteLink(scheme); void loadNoteJustifications(scheme);
  renderOverviewIntroduction(scheme);
  const challengeLink = $('#overview-challenges');
  const locked = participationLocked(scheme);
  challengeLink.hidden = !entry || locked;
  const unavailable = generationUnavailable(scheme);
  challengeLink.textContent = unavailable ? 'View challenge details' : 'Solve a challenge';
  $('#overview-agent-entry').hidden = locked;
  $('#overview-safety').hidden = !locked;
  if (locked) renderParticipationNotice($('#overview-safety'), scheme);
  challengeLink.href = entry ? schemeRoute(scheme, entry, 'challenge') : '#challenge';
  $('#overview-generation-status').hidden = locked || archived || !unavailable;
  setText('#overview-generation-status', unavailable ? generationMessage(scheme) : '');
  const record = !locked && profiles.find(profile => profileId(profile) === scheme.largest_recovered_profile_id);
  setText('#overview-progress', record ? `${namedParameters(scheme) ? 'Recovered parameter set' : 'Largest recovery'} · ${profileLabel(record, scheme)}` : '');
  $('#overview-progress').hidden = !record;
  if (!$('#overview-chart-security')) {
    const groups = [['communication', ['public', 'cipher']], ['computation', ['computation']], ['security', ['security']]];
    for (const [id, chartIds] of groups) {
      const card = node('article', undefined, 'overview-card');
      if (id === 'computation') card.classList.add('overview-computation');
      card.setAttribute('aria-labelledby', 'overview-title-' + id);
      const heading = node('div', undefined, 'overview-card-heading');
      const title = node('h2', id === 'communication' ? 'Communication size' : undefined); title.id = 'overview-title-' + id;
      heading.append(title);
      for (const chartId of chartIds) {
        const badge = node('span', undefined, 'overview-badge'); badge.id = 'overview-badge-' + chartId;
        badge.hidden = chartId !== chartIds[0]; heading.append(badge);
      }
      card.append(heading);
      if (id === 'communication') {
        const tabs = node('div', undefined, 'overview-metric-options resource-size-options');
        tabs.setAttribute('role', 'tablist'); tabs.setAttribute('aria-label', 'Communication size');
        const select = (chartId, focus = false) => {
          for (const choice of chartIds) {
            const active = choice === chartId, tab = $('#overview-size-tab-' + choice);
            tab.setAttribute('aria-selected', String(active)); tab.tabIndex = active ? 0 : -1;
            $('#overview-chart-' + choice).hidden = !active;
            $('#overview-badge-' + choice).hidden = !active;
          }
          if (focus) $('#overview-size-tab-' + chartId).focus();
          if (state.screen === 'overview' && selectedScheme()) renderOverviewChart(selectedScheme(), chartId);
        };
        for (const [index, chartId] of chartIds.entries()) {
          const tab = node('button', chartId === 'public' ? 'Public key' : 'Ciphertext');
          tab.type = 'button'; tab.id = 'overview-size-tab-' + chartId; tab.tabIndex = index === 0 ? 0 : -1;
          tab.setAttribute('role', 'tab'); tab.setAttribute('aria-controls', 'overview-chart-' + chartId);
          tab.setAttribute('aria-selected', String(index === 0));
          tab.addEventListener('click', () => select(chartId));
          tab.addEventListener('keydown', event => {
            if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
            event.preventDefault();
            const next = event.key === 'Home' ? 0 : event.key === 'End' ? chartIds.length - 1 :
              (index + (event.key === 'ArrowRight' ? 1 : -1) + chartIds.length) % chartIds.length;
            select(chartIds[next], true);
          });
          tabs.append(tab);
        }
        card.append(tabs);
      }
      const metrics = OVERVIEW_CARDS.security;
      if (id === 'security' && metrics.length > 1) {
        const options = node('div', undefined, 'overview-metric-options');
        options.setAttribute('role', 'group'); options.setAttribute('aria-label', 'Attack model for ' + id + ' chart');
        for (const metric of metrics) {
          const button = node('button', OVERVIEW_METRICS[metric].label);
          button.type = 'button'; button.dataset.overviewMetric = metric;
          button.addEventListener('click', () => selectOverviewSecurityMetric(metric));
          options.append(button);
        }
        card.append(options);
      }
      for (const chartId of chartIds) {
        const chart = node('div'); chart.id = 'overview-chart-' + chartId;
        if (id === 'communication') {
          chart.setAttribute('role', 'tabpanel'); chart.setAttribute('aria-labelledby', 'overview-size-tab-' + chartId);
          chart.hidden = chartId !== chartIds[0];
        }
        card.append(chart);
      }
      $(id === 'security' ? '#overview-security-chart' : '#overview-resource-charts').append(card);
    }
  }
  window.CrucibleResources?.load(scheme, api, () => redrawResourceCharts(scheme));
  for (const id of Object.keys(OVERVIEW_CARDS)) renderOverviewChart(scheme, id);
  observeOverviewCharts(scheme);
  renderOverviewStageControl(scheme, entry, contextProfile);
  const overview = scheme.overview || {};
  for (const field of ['strengths', 'limitations']) {
    const list = $('#overview-' + field);
    const values = Array.isArray(overview[field]) ? overview[field].filter(value => typeof value === 'string' && value.trim()) : [];
    list.replaceChildren(...values.map(value => node('li', value)));
    list.closest('section').hidden = !values.length;
  }
  for (const field of ['correctness', 'security']) {
    const value = typeof overview[field] === 'string' ? overview[field] : '';
    setText('#overview-' + field, value);
    $('#overview-' + field).closest('section').hidden = !value;
  }
}
function renderIntermediateConfigurations(scheme, current) {
  const section = $('#intermediate-configurations');
  const choices = (scheme?.profiles || []).filter(intermediateConfiguration);
  section.hidden = !choices.length;
  const context = `${scheme?.id}/${scheme?.version}`;
  if (section.dataset.context !== context) section.open = false;
  section.dataset.context = context;
  setText('#intermediate-configurations-label', `Intermediate configurations (${choices.length})`);
  const target = $('#intermediate-configuration-options');
  const restoreFocus = [...target.querySelectorAll('button')].includes(document.activeElement);
  const recovered = new Set(recoveredProfileIds(scheme));
  const buttons = choices.map(profile => {
    const button = node('button', profileLabel(profile, scheme), 'parameter-set-option');
    button.type = 'button';
    button.setAttribute('aria-pressed', String(profileId(profile) === profileId(current)));
    button.classList.toggle('is-recovered', recovered.has(profileId(profile)));
    button.title = tierNote(scheme, profile);
    button.addEventListener('click', () => navigate(schemeRoute(scheme, profile, state.view)));
    return button;
  });
  target.replaceChildren(...buttons);
  if (restoreFocus) buttons.find(button => button.getAttribute('aria-pressed') === 'true')?.focus({preventScroll:true});
}
function exactRecoveryTrack(profiles, recovered) {
  // Runs stop at recovered thumb centers, never halfway into an unsolved stage.
  // Isolated records get small centered ticks, capped to half the stage gap.
  // A single disabled position is represented by its thumb alone. Bound CSS by
  // registered positions, never by receipt IDs or their text.
  if (profiles.length < 2 || profiles.length > 1024) return null;
  const stops = ['var(--line) 0%'];
  const boundary = position => `calc(7px + (100% - 14px) * ${position / (profiles.length - 1)})`;
  const halfTick = `min(2px, calc((100% - 14px) * ${1 / (4 * (profiles.length - 1))}))`;
  let found = false;
  for (let index = 0; index < profiles.length; index++) {
    if (!recovered.has(profileId(profiles[index]))) continue;
    const first = index;
    while (index + 1 < profiles.length && recovered.has(profileId(profiles[index + 1]))) index++;
    const isolated = first === index;
    const start = isolated ? `calc(${boundary(first)} - ${halfTick})` : boundary(first);
    const end = isolated ? `calc(${boundary(index)} + ${halfTick})` : boundary(index);
    stops.push(`var(--line) ${start}`, `#278451 ${start}`, `#278451 ${end}`, `var(--line) ${end}`);
    found = true;
  }
  if (!found) return null;
  stops.push('var(--line) 100%');
  return `linear-gradient(to right, ${stops.join(', ')})`;
}
// This describes only the current control geometry/preview, never recoveries
// or access. It prevents a progress repaint from moving an active slider or
// treating the display position of an intermediate configuration as a record.
let profileRailView = null;
function paintProfileRecoveryStyles(scheme, profiles, current) {
  const exact = exactProfileRecords(scheme, current);
  const recovered = new Set(recoveredProfileIds(scheme));
  const largest = profiles.find(profile => profileId(profile) === scheme?.largest_recovered_profile_id);
  const recoveredIndex = !exact && largest ? profiles.indexOf(largest) : -1;
  const recoveredThrough = recoveredIndex < 0 ? '0%' : profiles.length < 2 || recoveredIndex === profiles.length - 1
    ? '100%' : `calc(7px + (100% - 14px) * ${recoveredIndex / (profiles.length - 1)})`;
  const exactTrack = exact ? exactRecoveryTrack(profiles, recovered) : null;
  const registered = profiles.some(profile => profileId(profile) === profileId(current));
  const selectedRecovered = registered && (recovered.has(profileId(current)) ||
    (!exact && largest && instanceSize(current) <= instanceSize(largest)));
  $('#size-slider').style.cssText = `--recovered-through: ${recoveredThrough}` +
    (exactTrack ? `; --recovery-track: ${exactTrack}` : '') + (selectedRecovered ? '; --recovery-thumb: #278451' : '');
}
function refreshProfileRecoveryStyles(scheme) {
  if (!hasAccess() || scheme !== selectedScheme() || profileRailView?.selection !== selectionKey()) return;
  const profiles = orderedProfiles(scheme);
  if (profiles.length !== profileRailView.order.length ||
      profiles.some((profile, index) => profileId(profile) !== profileRailView.order[index])) return;
  const current = scheme.profiles.find(profile => profileId(profile) === profileRailView.profile);
  if (current) paintProfileRecoveryStyles(scheme, profiles, current);
}
function renderProfiles(previewProfile = null) {
  if (!previewProfile) renderSchemeHeading();
  if (!previewProfile) state.profileMetadataPending = null;
  const input = $('#profile-select');
  const scheme = selectedScheme();
  const profiles = orderedProfiles(scheme);
  const current = previewProfile || state.profile;
  if (!previewProfile) renderChallengeRules(scheme, current);
  const named = namedParameters(scheme, current);
  renderIntermediateConfigurations(scheme, current);
  $('#advance-size').classList.toggle('is-parameter-set', named);
  for (const id of ['#tier-size-rail', '#tier-size-slider']) $(id).hidden = named;
  $('#parameter-set-options').hidden = !named;
  if (named) {
    profileRailView = null;
    const target = $('#parameter-set-options');
    const restoreFocus = [...target.querySelectorAll('button')].includes(document.activeElement);
    const recovered = new Set(recoveredProfileIds(scheme));
    const frontier = profiles.find(profile => profileId(profile) === scheme.next_profile_id);
    const choices = profiles.map(profile => {
      const selected = profileId(profile) === profileId(current);
      const solved = recovered.has(profileId(profile));
      const button = node('button', profileLabel(profile, scheme), 'parameter-set-option');
      button.type = 'button';
      button.setAttribute('aria-pressed', String(selected));
      button.classList.toggle('is-recovered', solved);
      button.setAttribute('aria-label', profileLabel(profile, scheme) + (solved ? ', recovered' : ', unsolved'));
      button.addEventListener('click', () => navigate(schemeRoute(scheme, profile, state.view)));
      return button;
    });
    target.replaceChildren(...choices);
    if (restoreFocus) choices.find(button => button.getAttribute('aria-pressed') === 'true')?.focus({preventScroll:true});
    setText('#profile-label', 'Parameter set');
    setText('#size-range', profiles.length > 1 ? `${profiles.length} sets` : '');
    const conceal = !frontier || recovered.has(profileId(frontier)) || profileId(frontier) === profileId(current);
    $('#advance-size').disabled = conceal;
    $('#advance-size').classList.toggle('is-concealed', conceal);
    $('#advance-size').setAttribute('aria-hidden', String(conceal));
    setText('#advance-size-label', 'Go to next unsolved parameter set');
    setText('#advance-size-value', frontier ? profileLabel(frontier, scheme) : '');
    $('#advance-size').setAttribute('aria-label', `Go to next unsolved parameter set ${frontier ? profileLabel(frontier, scheme) : ''}`);
    setError('#profile-error', '');
    setText('#profile-note', tierNote(scheme, current));
    return;
  }
  const intermediate = intermediateConfiguration(current);
  setText('#profile-label', intermediate ? 'Configuration' : 'Level');
  const selectedIndex = profiles.findIndex(profile => profileId(profile) === profileId(current));
  const index = selectedIndex >= 0 ? selectedIndex : Math.max(0, profiles.findLastIndex(profile => stagePosition(profile) < stagePosition(current)));
  const options = $('#size-options');
  const restoreFocus = [...options.querySelectorAll('button')].includes(document.activeElement);
  const largest = profiles.find(profile => profileId(profile) === scheme?.largest_recovered_profile_id);
  const frontier = profiles.find(profile => profileId(profile) === scheme?.next_profile_id);
  const exact = exactProfileRecords(scheme, current);
  const recovered = new Set(recoveredProfileIds(scheme));
  input.disabled = !profiles.length;
  input.min = String(instanceSize(profiles[0]) || 1);
  input.max = String(instanceSize(profiles.at(-1)) || 1);
  const jumpContext = [scheme?.id, scheme?.version, profileId(state.profile)].join('/');
  if (input.dataset.context !== jumpContext || previewProfile) input.value = '';
  input.dataset.context = jumpContext;
  const slider = $('#size-slider');
  slider.min = '0';
  slider.max = String(Math.max(0, profiles.length - 1));
  slider.value = String(Math.max(0, index));
  slider.disabled = profiles.length < 2;
  profileRailView = {selection: selectionKey(), profile: profileId(current), order: profiles.map(profileId)};
  paintProfileRecoveryStyles(scheme, profiles, current);
  slider.setAttribute('aria-valuetext', current ? intermediate ? profileLabel(current, scheme) : `Challenge level ${instanceSize(current)}` : 'No levels available');
  setText('#size-slider-value', current && !intermediate ? String(instanceSize(current)) : '—');
  $('#jump-size').disabled = !profiles.length;
  setText('#size-range', profiles.length && current ? intermediate ? `Between ${current.stage_context?.before_stage ?? '—'} and ${current.stage_context?.after_stage ?? '—'}` : `${instanceSize(current)} of ${scheme?.default_progression?.stage_count ?? input.max}` : '');
  $('#previous-size').disabled = !profiles.some(profile => stagePosition(profile) < stagePosition(current));
  $('#next-size').disabled = !profiles.some(profile => stagePosition(profile) > stagePosition(current));
  const advanceLabel = 'Go to next unsolved level';
  const advanceNumber = frontier ? instanceSize(frontier) : '—';
  const concealAdvance = !frontier || (exact && recovered.has(profileId(frontier))) || profileId(frontier) === profileId(current);
  $('#advance-size').disabled = concealAdvance;
  $('#advance-size').classList.toggle('is-concealed', concealAdvance);
  $('#advance-size').setAttribute('aria-hidden', String(concealAdvance));
  setText('#advance-size-label', advanceLabel);
  setText('#advance-size-value', String(advanceNumber));
  $('#advance-size').setAttribute('aria-label', `${advanceLabel} ${advanceNumber}`);
  const start = Math.max(0, Math.min(index - 2, profiles.length - 5));
  const choices = profiles.slice(start, start + 5).map(profile => {
    const selected = profileId(profile) === profileId(current);
    const record = Boolean(largest && profileId(profile) === profileId(largest));
    const solved = recovered.has(profileId(profile));
    const nextUnsolved = Boolean(frontier && profileId(profile) === profileId(frontier));
    const prior = exact ? solved : Boolean(largest && instanceSize(profile) <= instanceSize(largest));
    const button = node('button', String(instanceSize(profile)), 'size-option');
    button.type = 'button';
    button.setAttribute('aria-pressed', String(selected));
    const status = nextUnsolved ? ', next unsolved level' : record ? ', largest recovered' : solved ? ', recovered' : prior ? ', earlier level' : '';
    button.setAttribute('aria-label', `Level ${instanceSize(profile)}` + status);
    button.title = `Level ${instanceSize(profile)}` + status;
    button.classList.toggle('is-next-unsolved', nextUnsolved);
    button.classList.toggle('is-prior', prior);
    button.tabIndex = selected || (intermediate && profiles.indexOf(profile) === index) ? 0 : -1;
    button.addEventListener('click', () => navigate(schemeRoute(scheme, profile, state.view)));
    button.addEventListener('keydown', event => {
      let target;
      if (event.key === 'ArrowLeft') target = profiles[Math.max(0, index - 1)];
      else if (event.key === 'ArrowRight') target = profiles[Math.min(profiles.length - 1, index + 1)];
      else if (event.key === 'Home') target = profiles[0];
      else if (event.key === 'End') target = profiles.at(-1);
      else return;
      event.preventDefault();
      if (target) navigate(schemeRoute(scheme, target, state.view));
    });
    return button;
  });
  options.replaceChildren(...choices);
  if (restoreFocus) choices.find(button => button.getAttribute('aria-pressed') === 'true')?.focus({preventScroll:true});
  setError('#profile-error', '');
  setText('#profile-note', tierNote(scheme, current));
}
function configurationProse(value) {
  // Legacy descriptions refer to immutable configurations, not today's stage order.
  // Keep math, URLs and identifiers intact; raw downloaded contracts are untouched.
  if (typeof value !== 'string' || /[$]|\\[([]/.test(value)) return value;
  return value.split(/(https?:\/\/\S+)/g).map((part, index) => index % 2 ? part :
    part.replace(/(?<![\w/.-])([Tt])ier(s?)(?![\w/.-])/g, (_, initial, plural) =>
      (initial === 'T' ? 'Configuration' : 'configuration') + plural)).join('');
}
function mathText(element, value) {
  if (window.CrucibleMath) window.CrucibleMath.render(element, value);
  else element.textContent = value;
}
function addFact(list, label, value, typeset = false) {
  const row = node('div');
  const description = node('dd');
  const text = value === null || value === undefined ? 'Not specified' :
    typeof value === 'object' ? JSON.stringify(value) : value;
  if (typeset) mathText(description, text);
  else description.textContent = text;
  row.append(node('dt', label), description);
  list.append(row);
}
function renderSchemeHeading() {
  const scheme = selectedScheme();
  if (!scheme) return;
  setText('#scheme-title', scheme.name);
  setText('#scheme-summary', scheme.summary);
}
function renderChallengeRules(scheme, profile) {
  if (!scheme || !profile) return;
  setText('#protocol-size-caveat', 'An incorrect answer locks that instance. An expired instance without an accepted recovery is simply unsolved here; it is not evidence of a security bound. ' + (namedParameters(scheme, profile) ? 'A recovery of this parameter set does not establish a recovery of any other set.' : 'A level selects scheme parameters, not an estimate of security bits.'));
}
function generationAdmission(scheme = selectedScheme()) {
  if (scheme?.generation_admission?.reason === 'deployed_scheme') return scheme.generation_admission;
  const observed = state.generationAdmission;
  if (scheme?.id === state.schemeId && String(scheme.version) === state.schemeVersion && observed?.selection === selectionKey()) return observed.value;
  return scheme?.generation_admission || null;
}
function participationLocked(scheme = selectedScheme()) {
  return generationAdmission(scheme)?.reason === 'deployed_scheme';
}
function historyRetired(scheme) {
  return participationLocked(scheme) && generationAdmission(scheme)?.history_retained !== true;
}
function participationRedirect(scheme, view) {
  return participationLocked(scheme) && (view !== 'leaderboard' || historyRetired(scheme));
}
function participationLockIcon(scheme, className = 'participation-lock') {
  const icon = svgNode('svg', {viewBox:'0 0 16 16',class:className,role:'img','aria-label':generationMessage(scheme)});
  icon.append(svgNode('title', {}, generationMessage(scheme)),
    svgNode('path', {d:'M5 7V4a3 3 0 0 1 6 0v3M3.5 7h9v7h-9z',fill:'none',stroke:'currentColor','stroke-width':'1.4','stroke-linejoin':'round'}));
  return icon;
}
function renderParticipationNotice(target, scheme = selectedScheme(), {compact = false} = {}) {
  const message = generationMessage(scheme);
  if (target.childElementCount && target.dataset.lockMessage === message && target.dataset.lockName === scheme.name) return;
  if (!target.childElementCount) {
    target.addEventListener('focusout', event => { if (!target.contains(event.relatedTarget)) target.open = false; });
  }
  target.open = false;
  target.dataset.lockMessage = message;
  target.dataset.lockName = scheme.name;
  const icon = participationLockIcon(scheme); icon.removeAttribute('role'); icon.removeAttribute('aria-label'); icon.setAttribute('aria-hidden', 'true');
  const summary = node('summary', undefined, 'button button-quiet');
  if (compact) {
    summary.append(icon);
    summary.setAttribute('aria-label', 'Why challenges are locked for ' + scheme.name);
  } else summary.append(icon, node('span', 'Challenges locked'));
  target.replaceChildren(summary, node('p', message, 'participation-explanation'));
}
function generationUnavailable(scheme = selectedScheme()) {
  const admission = generationAdmission(scheme);
  return admission != null && admission.admitted !== true &&
    !(admission.admitted === null && admission.reason === 'profile_specific');
}
function generationMessage(scheme = selectedScheme()) {
  if (historyRetired(scheme)) return 'Crucible does not host attack challenges for this scheme because it protects widely deployed systems.';
  if (participationLocked(scheme)) return 'Challenges are paused because this scheme is used in deployed products. Past solves and points are preserved.';
  return generationAdmission(scheme)?.reason === 'archived_release' ?
    'New instances use the current release. Existing challenges and recovery records remain available.' :
    'New challenges are not enabled for this release.';
}
function renderRecordChallengeAction() {
  const target = document.querySelector('#record-challenge-action');
  if (!target || state.screen !== 'scheme') return;
  const scheme = selectedScheme(), profile = state.profile;
  if (!scheme || !profile) return;
  const unavailable = generationUnavailable(scheme);
  const label = unavailable ? 'View existing challenges' : namedParameters(scheme, profile) ? 'Take on this parameter set' :
    intermediateConfiguration(profile) ? 'Take on this configuration' : 'Take on this level';
  const challenge = node('a', label, 'button ' + (unavailable ? 'button-secondary' : 'button-primary') + ' tier-record-challenge');
  challenge.href = schemeRoute(scheme, profile, 'challenge');
  challenge.addEventListener('click', event => takeOnChallenge(scheme, profile, event));
  const key = JSON.stringify([selectionKey(), generationAdmission(scheme), label]);
  if (target.dataset.generation === key) return;
  target.dataset.generation = key; target.replaceChildren();
  const invitation = target.parentElement?.querySelector('.tier-record-invitation');
  if (invitation) invitation.textContent = 'No accepted recoveries yet.' + (unavailable ? '' : ' Set the first record for ' + profileLabel(profile, scheme) + '.');
  if (unavailable) target.append(node('p', generationMessage(scheme), 'field-hint'));
  if (!participationLocked(scheme)) target.append(challenge);
}
function renderChallenge() {
  const locked = participationLocked();
  if (locked) {
    if ($('#agent-instructions').matches(':popover-open')) resetAgentInstructions();
    if (state.screen === 'scheme' && participationRedirect(selectedScheme(), state.view)) {
      window.history.replaceState(window.history.state, '', overviewRoute(selectedScheme(), state.profile));
      applyRoute();
    }
    return;
  }
  if (state.agentInstructionsKey !== agentInstructionsKey()) resetAgentInstructions();
  $('#challenge-agent-workflow').hidden = !state.challenge;
  $('#use-agent').disabled = !state.user || !state.challenge || state.challengeLoading;
  updateAgentAction();
  $('#manual-instance-tools').hidden = !state.challenge;
  const manualAvailable = canSubmitChallenge(state.challenge) && !(liveGuide?.kind === 'challenge' && !orientationSuspended);
  $('#manual-tools').hidden = !manualAvailable;
  $('#open-submission').hidden = !manualAvailable;
  $('#open-submission').disabled = !state.ready || state.submitBusy || state.importBusy || state.challengeLoading;
  $('#challenge-loading').hidden = !state.challengeLoading || Boolean(state.challenge);
  // This card offers an action; it does not assert that no instance exists.
  // Its frame is available while the account's exact instance is checked.
  $('#challenge-empty').hidden = Boolean(state.challenge);
  $('#challenge-active').hidden = !state.challenge;
  $('#challenge-active').setAttribute('aria-busy', String(state.challengeLoading));
  $('#challenge-details').hidden = !state.challenge;
  const unavailable = generationUnavailable();
  $('#scheme-clock').hidden = state.view !== 'challenge' || unavailable && !state.challenge;
  $('#challenge-instance-rule').hidden = unavailable && !state.challenge;
  const requesting = state.issueBusy || challengeStartPending();
  $('#issue-button').setAttribute('aria-busy', String(requesting));
  $('#issue-button').disabled = !state.ready || !state.profile || requesting || roundRemaining() === 0 ||
    (unavailable && generationAdmission()?.reason !== 'archived_release');
  if (!state.challenge) {
    const current = state.schemes.find(scheme => scheme.id === state.schemeId);
    if (current && String(current.version) !== state.schemeVersion) {
      setText('#empty-title', 'Archived release');
      setText('#empty-description', 'Existing recoveries remain available here. New instances use the current release.');
      setText('#issue-button', 'Open current challenges');
      return;
    }
    if (unavailable) {
      setText('#empty-title', 'Challenges not enabled');
      setText('#empty-description', generationMessage());
      setText('#issue-button', 'Not enabled in this beta');
      return;
    }
    setText('#empty-title', state.user ? 'Ready?' : 'Start this challenge');
    setText('#empty-description', state.user ? 'A challenge gives you inputs for this scheme. Recover their shared secret.' :
      'Sign in to get your instance.');
    setText('#issue-button', requesting ? 'Preparing your instance…' : state.user ? 'Generate challenge' : 'Sign in to begin');
    renderLiveGuide();
    return;
  }
  const challenge = state.challenge;
  const approach = new URLSearchParams(window.location.hash.split('?')[1] || '').get('approach');
  const approachKey = JSON.stringify([state.user?.id, challenge.id, window.location.hash]);
  if (state.screen === 'scheme' && state.view === 'challenge' && !state.challengeLoading &&
      ['agent', 'manual'].includes(approach) && guidedChallengeApproach !== approachKey) {
    guidedChallengeApproach = approachKey;
    if (liveGuide?.kind !== 'challenge') showAgentInstructions();
  }
  const result = challenge.submission?.status || (challenge.status === 'solved' ? 'correct' : challenge.status === 'incorrect' ? 'incorrect' : null);
  const expired = challenge.status === 'expired' || now() >= challenge.ends_at;
  const handedOff = state.agentHandoff?.accountId === state.user?.id && state.agentHandoff?.csrf === state.csrf && state.agentHandoff?.challengeId === challenge.id;
  setText('#challenge-description',result ? 'Your submission is recorded.' : expired ? 'This instance is closed.' : handedOff ? 'Your result will appear here when your agent submits.' : 'Your instance is ready.');
  const status = result === 'correct' ? 'Recovered' : result === 'incorrect' ? 'Incorrect · locked' : expired ? 'Round ended' : 'Open';
  setText('#challenge-status', status);
  $('#challenge-status').hidden = !result && !expired;
  $('#challenge-status').className = 'status-tag' + (result === 'incorrect' ? ' error-tag' : expired && !result ? ' muted-tag' : '');
  setText('#challenge-round', `${challenge.profile_id} / Round ${challenge.round_id}`);
  setText('#challenge-issued', utcTime(challenge.issued_at));
  setText('#challenge-ends', utcTime(challenge.ends_at));
  const keyBytes = sharedKeyBytes(challenge);
  setText('#target-key', keyBytes === null ? 'Output length not specified' : `${keyBytes}-byte key · ${keyBytes * 2} hex characters`);
  $('#download-button').href = '/api/challenges/' + encodeURIComponent(challenge.id) + '/download';
  $('#download-button').download = 'crucible-' + challenge.profile_id + '-' + challenge.round_id + '.json';
  const resultNode = $('#challenge-result');
  resultNode.hidden = !result && !expired && keyBytes !== null;
  resultNode.className = 'notice' + (result === 'incorrect' || (!result && !expired && keyBytes === null) ? ' notice-error' : '');
  resultNode.textContent = result === 'correct' ? 'Key recovered. The server accepted your answer. Your method and compute declaration are attached to this recovery.' :
    result === 'incorrect' ? 'The submitted key did not match. This instance is locked. You can try a different profile or return for the next round.' :
      expired ? 'This round has ended without an accepted recovery for this instance.' :
        keyBytes === null ? 'This instance does not declare a supported shared-key output length. Submission is unavailable; refresh the instance or report the problem.' : '';
  renderLiveGuide();
}
function currentChallengeRelease() {
  return state.screen === 'scheme' && state.schemes.some(scheme =>
    scheme.id === state.schemeId && String(scheme.version) === state.schemeVersion);
}
function challengeStartSelectionMatches(intent, view = state.view) {
  return intent && state.screen === 'scheme' && view === 'challenge' &&
    intent.schemeId === state.schemeId && intent.schemeVersion === state.schemeVersion &&
    intent.profileId === profileId() && currentChallengeRelease();
}
function selectedChallengeStartIntent() {
  if (!state.profile || !currentChallengeRelease() || generationUnavailable()) return null;
  return {schemeId: state.schemeId, schemeVersion: state.schemeVersion, profileId: profileId(),
    accountId: state.user?.id || null, csrf: state.csrf, roundId: state.round?.id,
    awaitingSignIn: !state.user};
}
function challengeStartPending() {
  const intent = state.challengeStartIntent;
  return Boolean(challengeStartSelectionMatches(intent) && !intent.awaitingSignIn && hasAccess() &&
    intent.accountId === state.user?.id && intent.csrf === state.csrf &&
    intent.roundId === state.round?.id && roundRemaining() > 0);
}
function takeOnChallenge(scheme, profile, event) {
  if (event.defaultPrevented || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey ||
      (event.button != null && event.button !== 0)) return;
  event.preventDefault();
  if (state.screen !== 'scheme' || state.schemeId !== scheme.id || state.schemeVersion !== String(scheme.version) ||
      profileId() !== profileId(profile)) return;
  const route = schemeRoute(scheme, profile, 'challenge');
  // Only this deliberate action grants one request; a copied URL carries no authority.
  state.challengeStartIntent = selectedChallengeStartIntent();
  navigate(route);
}
async function loadChallenge({retry = false, background = false} = {}) {
  const request = ++state.challengeRequest;
  const selected = profileId();
  const selection = selectionKey();
  const accountId = state.user?.id;
  const csrf = state.csrf, lifecycle = documentEpoch;
  const key = challengeReadKey(state.schemeId, state.schemeVersion, selected);
  const stillSelected = () => ownsDocument(lifecycle) && request === state.challengeRequest &&
    hasAccess() && state.user?.id === accountId && state.csrf === csrf && selectionKey() === selection;
  $('#challenge-error').hidden = true;
  const previousChallenge = state.challenge;
  const retained = background ? state.challenge : null;
  state.challenge = retry ? null : retained || cachedRead(key)?.challenge || null;
  if (!background) state.generationAdmission = null;
  if (state.screen !== 'scheme' || !state.user || !selected || participationLocked()) {
    state.challengeLoading = false;
    renderChallenge();
    if (!state.user && state.challengeStartIntent?.awaitingSignIn &&
        challengeStartSelectionMatches(state.challengeStartIntent) && !authDialog.open) openAuth($('#issue-button'));
    return;
  }
  if (!background) { state.challengeLoading = true; renderChallenge(); }
  let access;
  try {
    const data = await readAgain(challengeReadKey(state.schemeId, state.schemeVersion, selected), challengeReadPath(state.schemeId, state.schemeVersion, selected));
    if (!stillSelected()) return;
    if (data.round?.id !== state.round?.id) { state.challengeStartIntent = null; return; }
    state.challenge = data.challenge || null;
    if (state.challenge) watchChallenge(state.challenge);
    if (previousChallenge && state.challenge && previousChallenge.id === state.challenge.id && previousChallenge.status === 'open' && !previousChallenge.submission && state.challenge?.submission) {
      watchChallenge(previousChallenge);
      observeChallengeResult(state.challenge);
    }
    // A confirmed status is already fresh. Count the next poll from receipt,
    // including a direct visit, rather than from an unrelated timer tick.
    challengeStatusPollAt = Date.now() + 5000;
    if (Object.hasOwn(data, 'generation_admission')) {
      state.generationAdmission = {selection, value: {admitted: data.generation_admission?.admitted === true, reason: data.generation_admission?.reason}};
    }
    access = data;
    if (state.challenge) rememberRead(key, {challenge: state.challenge});
    else readViews.delete(key);
  } catch (error) {
    if (!stillSelected()) return;
    state.challenge = retained; if (!retained) readViews.delete(key);
    state.challengeStartIntent = null;
    if (!background) { setText('#challenge-error-text', error.message); $('#challenge-error').hidden = false; }
    if (error.status === 401) await synchronizeSession();
  } finally {
    if (stillSelected()) {
      state.challengeLoading = false;
      renderChallenge();
    } else if (ownsDocument(lifecycle) && request === state.challengeRequest && hasAccess() && state.user?.id === accountId &&
        state.csrf !== csrf && selectionKey() === selection && state.screen === 'scheme' && state.view === 'challenge') {
      // Rotation invalidates both cached and pending reads. A fresh read may
      // recover the current display, but cannot carry an old request to start.
      state.challenge = null; state.challengeLoading = false; state.challengeStartIntent = null;
      void loadChallenge();
    }
  }
  if (stillSelected() && generationUnavailable()) { state.challengeStartIntent = null; return; }
  if (stillSelected() && access && challengeStartPending()) {
    if (state.challenge || roundRemaining() <= 0) state.challengeStartIntent = null;
    else if (!state.issueBusy) {
      state.challengeStartIntent = null;
      await issueChallenge();
    }
    return;
  }
}
async function issueChallenge() {
  const current = state.schemes.find(scheme => scheme.id === state.schemeId);
  if (current && String(current.version) !== state.schemeVersion) {
    const profile = current.profiles.find(item => profileId(item) === current.next_profile_id) || current.profiles[0];
    return navigate(schemeRoute(current, profile, 'challenge'));
  }
  if (generationUnavailable()) { state.challengeStartIntent = null; renderChallenge(); return; }
  if (!state.user) return openAuth($('#issue-button'));
  if (state.issueBusy || !state.profile || state.screen !== 'scheme' || roundRemaining() === 0) return;
  if (state.challengeLoading) {
    // Both entry points share one explicit intent. A pending read decides
    // whether to open an existing instance or issue once after exact admission.
    if (!challengeStartPending()) {
      state.challengeStartIntent = selectedChallengeStartIntent();
      renderChallenge();
    }
    return;
  }
  state.issueBusy = true;
  const selected = profileId();
  const selection = selectionKey();
  const accountId = state.user.id;
  const csrf = state.csrf;
  const request = ++state.challengeRequest;
  const stillSelected = () => request === state.challengeRequest &&
    hasAccess() && state.user?.id === accountId && state.csrf === csrf && selectionKey() === selection;
  state.challengeLoading = false;
  $('#challenge-error').hidden = true;
  renderChallenge();
  try {
    const data = await api('/api/challenges?summary=true', {profile_id: selected, scheme_id: state.schemeId, scheme_version: state.schemeVersion});
    if (!stillSelected()) return;
    state.challenge = data.challenge?.round_id === state.round?.id ? data.challenge : null;
    if (state.challenge) watchChallenge(state.challenge);
    if (state.challenge) challengeStatusPollAt = Date.now() + 5000;
    if (state.challenge) rememberRead(challengeReadKey(state.schemeId, state.schemeVersion, selected), {challenge: state.challenge});
  } catch (error) {
    if (!stillSelected()) return;
    setText('#challenge-error-text', error.message);
    $('#challenge-error').hidden = false;
    if (error.status === 401) await synchronizeSession();
  } finally {
    state.issueBusy = false;
    if (stillSelected()) state.challengeLoading = false;
    renderChallenge();
    // A deliberate Take on action can arrive while another request finishes.
    // Ordinary stage browsing never grants permission to generate an instance.
    if (challengeStartPending() && !state.challenge && request !== state.challengeRequest) await loadChallenge();
  }
}

const recoverySummaries = new WeakMap();
function recoverySnapshot(scheme) {
  const summary = scheme?.recovery_summary;
  if (!summary || typeof summary !== 'object' || Array.isArray(summary)) return null;
  const cached = recoverySummaries.get(summary);
  if (cached?.profiles === scheme.profiles && cached.id === scheme.id && cached.version === scheme.version) return cached.value;
  const object = value => value && typeof value === 'object' && !Array.isArray(value);
  const text = value => typeof value === 'string' && value.length > 0;
  let valid = summary.format === 'crucible-recovery-summary-v1' && summary.complete === true &&
    summary.scheme_id === scheme.id && summary.scheme_version === String(scheme.version) &&
    object(summary.profiles) && Array.isArray(scheme.profiles);
  const profiles = scheme.profiles || [], ids = new Set(profiles.map(profileId));
  valid = valid && ids.size === profiles.length && Object.keys(summary.profiles).length === ids.size;
  // Completeness is essential: an absent/malformed entry is never "Unsolved".
  // Validate once per snapshot/metadata object, not once for each stage click.
  if (valid) for (const profile of profiles) {
    const id = profileId(profile), row = summary.profiles[id];
    if (!Object.hasOwn(summary.profiles, id) || !object(row) || !Object.hasOwn(row, 'winner') ||
        !Array.isArray(row.includes_compatible_versions) || !row.includes_compatible_versions.every(text) ||
        new Set(row.includes_compatible_versions).size !== row.includes_compatible_versions.length) { valid = false; break; }
    const entry = row.winner;
    if (entry === null) continue;
    const size = profile.instance_size ?? profile.parameter_bits;
    if (!object(entry) || entry.rank !== 1 || ![entry.submission_id, entry.handle, entry.profile_id, entry.scheme_version].every(text) ||
        entry.scheme_id !== scheme.id || !ids.has(entry.profile_id) || !Number.isFinite(entry.received_at) ||
        !Number.isFinite(entry.instance_size) || entry.instance_size < 0 || (Number.isFinite(size) && entry.instance_size < size) ||
        typeof entry.is_inherited !== 'boolean' || entry.is_inherited !== (entry.profile_id !== id) ||
        (exactProfileRecords(scheme, profile) && entry.is_inherited) ||
        (entry.scheme_version !== String(scheme.version) && !row.includes_compatible_versions.includes(entry.scheme_version)) ||
        !object(entry.method) || !text(entry.method.name)) { valid = false; break; }
  }
  const value = valid ? summary.profiles : null;
  recoverySummaries.set(summary, {profiles: scheme.profiles, id: scheme.id, version: scheme.version, value});
  return value;
}
function leaderboardRecoveryKey() {
  // Catalogue counts and recoveries outside this record's scope cannot change
  // its winner. Include the exact release/selection in both completed and pending keys.
  const scheme = selectedScheme(), exact = exactProfileRecords(scheme, state.profile);
  const snapshot = recoverySnapshot(scheme);
  if (snapshot) return JSON.stringify([selectionKey(), exact, snapshot[profileId()]]);
  const relevant = new Set((scheme?.profiles || []).filter(profile => exact ? profileId(profile) === profileId() :
    stagePosition(profile) >= stagePosition(state.profile)).map(profile => profileId(profile)));
  const recovered = recoveredProfileIds(scheme).filter(id => relevant.has(id)).sort();
  const records = (scheme?.profile_recoveries || []).filter(record => relevant.has(record.profile_id))
    .sort((a, b) => a.profile_id.localeCompare(b.profile_id));
  const first = !exact && relevant.has(scheme?.first_recovery?.profile_id) ? scheme.first_recovery : null;
  return JSON.stringify([selectionKey(), exact, recovered, records, first]);
}

async function refreshLeaderboard() {
  if (!hasAccess()) return;
  if (!recoverySnapshot(selectedScheme())) return loadLeaderboard({preserve: true});
  const epoch = readViewEpoch, selection = selectionKey(), request = ++state.leaderboardRequest;
  const current = () => hasAccess() && epoch === readViewEpoch && request === state.leaderboardRequest &&
    selection === selectionKey() && state.screen === 'scheme' && state.view === 'leaderboard';
  $('#refresh-leaderboard').disabled = true;
  try {
    if (await refreshProfiles({background: true}) !== false && current()) await loadLeaderboard({preserve: true});
  } catch (error) {
    if (current()) toast('Recovery record refresh failed. ' + error.message);
  } finally {
    if (current()) $('#refresh-leaderboard').disabled = false;
  }
}
async function loadLeaderboard({preserve = false} = {}) {
  if (!hasAccess()) return;
  const target = $('#leaderboard-content');
  const card = $('#tier-record');
  const named = namedParameters(selectedScheme(), state.profile);
  const exact = exactProfileRecords(selectedScheme(), state.profile);
  const scope = exact ? `The earliest accepted recovery of this exact ${named ? 'parameter set' : intermediateConfiguration(state.profile) ? 'configuration' : 'level'}, across all rounds. Ties use the server receipt identifier.` : 'The earliest accepted recovery at this level or higher, across all rounds. Ties use the server receipt identifier.';
  const footnote = (exact ? 'Recoveries do not transfer between profiles. ' : '“Via Level” credits a recovery at a higher level; the result describes that actual instance. ') + 'A recovery verifies one challenge answer. It does not establish a new attack method or a general break of the scheme. Method and compute details are contributor-reported.';
  const request = ++state.leaderboardRequest, epoch = readViewEpoch;
  const selected = profileId();
  const schemeId = state.schemeId, schemeVersion = state.schemeVersion;
  const selection = selectionKey(), dataKey = leaderboardRecoveryKey();
  const current = () => hasAccess() && epoch === readViewEpoch && request === state.leaderboardRequest && state.screen === 'scheme' &&
    state.view === 'leaderboard' && selection === selectionKey();
  if (state.screen !== 'scheme' || !selected) {
    setText('#leaderboard-title', ''); card.setAttribute('data-state', 'empty');
    $('#tier-record-notes').hidden = true; $('#leaderboard-scope').hidden = true; $('#leaderboard-footnote').hidden = true;
    return showEmpty(target, named ? 'Choose an available parameter set to see its record.' : 'Choose an available level to see its record.');
  }
  state.leaderboardPendingKey = dataKey;
  const key = 'record:' + dataKey, cached = cachedRead(key);
  const paint = data => {
    const focus = document.activeElement?.closest('#leaderboard-content') === target ? document.activeElement : null;
    const trigger = dialogTriggers.get(recoveryDialog);
    const ownsTrigger = trigger?.closest('#leaderboard-content') === target;
    paintRead(key, target, {...data, generation_admission: generationAdmission()}, data => {
    if (!data.entries.length) {
      setText('#leaderboard-title', 'Unsolved');
      card.setAttribute('data-state', 'unsolved');
      $('#tier-record-notes').hidden = true;
      $('#tier-record-notes').open = false;
      $('#leaderboard-scope').hidden = true;
      $('#leaderboard-footnote').hidden = true;
      const empty = node('div', undefined, 'tier-record-open');
      empty.append(node('p', 'No accepted recoveries yet.' + (generationUnavailable() ? '' : ' Set the first record for ' + profileLabel(state.profile, selectedScheme()) + '.'), 'tier-record-invitation'));
      const action = node('div'); action.id = 'record-challenge-action'; empty.append(action);
      target.replaceChildren(empty);
      renderRecordChallengeAction();
      state.leaderboardDataKey = dataKey;
      return;
    }
    const entry = data.entries[0];
    setText('#leaderboard-title', 'Broken by');
    card.setAttribute('data-state', 'solved');
    $('#tier-record-notes').hidden = false;
    $('#leaderboard-scope').hidden = false;
    $('#leaderboard-footnote').hidden = false;
    setText('#leaderboard-scope', scope);
    setText('#leaderboard-footnote', footnote);
    if (data.includes_compatible_versions?.length) setText('#leaderboard-scope', scope + ' Includes identical parameters from version ' + data.includes_compatible_versions.join(', ') + '; each record keeps its original release.');
    const winner = node('div', undefined, 'tier-winner');
    const name = node(validPersonHandle(entry.handle)?'a':'span', entry.handle, 'tier-winner-name');
    if(validPersonHandle(entry.handle)){name.href = personRoute(entry.handle);name.setAttribute('aria-label', 'View ' + entry.handle + '’s profile');}
    winner.append(name);
    const meta = node('div', undefined, 'tier-record-meta');
    meta.append(node('span', 'First recovery · ' + utcDate(entry.received_at)));
    const entryLabel = recordProfileLabel({...entry, scheme_id: entry.scheme_id || state.schemeId, scheme_version: entry.scheme_version || state.schemeVersion, profile_id: entry.profile_id || selected});
    if (entry.is_inherited && !exact) meta.append(node('span', 'Via ' + entryLabel, 'leaderboard-credit'));
    if (entry.scheme_version && entry.scheme_version !== state.schemeVersion) meta.append(node('span', 'Release ' + entry.scheme_version, 'tier-record-release'));
    winner.append(meta);
    const evidence = node('div', undefined, 'tier-record-evidence');
    evidence.append(node('span', entry.method?.name || 'Recovery method', 'tier-record-method'));
    const result = node('button', 'View result', 'text-button tier-record-result');
    result.type = 'button';
    result.dataset.submissionId = entry.submission_id || '';
    result.setAttribute('aria-label', 'View recovery by ' + entry.handle);
    result.setAttribute('aria-haspopup', 'dialog');
    const context = `${selectedScheme().name} · ${entryLabel} · version ${entry.scheme_version || state.schemeVersion}`;
    result.addEventListener('click', () => entry.submission_id
      ? openSubmissionDetails(entry.submission_id, result)
      : openRecovery(entry, context, result));
    evidence.append(result);
    winner.append(evidence);
    target.replaceChildren(winner);
    state.leaderboardDataKey = dataKey;
    });
    const replacement = old => [...target.querySelectorAll('button,a')].find(element =>
      old.dataset.submissionId ? element.dataset.submissionId === old.dataset.submissionId : element.href && element.href === old.href) || $('#tab-leaderboard');
    if (focus && !focus.isConnected) replacement(focus).focus({preventScroll: true});
    if (ownsTrigger && !trigger.isConnected) dialogTriggers.set(recoveryDialog, replacement(trigger));
  };
  const snapshot = recoverySnapshot(selectedScheme())?.[selected];
  if (snapshot && current()) {
    paint({entries: snapshot.winner === null ? [] : [snapshot.winner], includes_compatible_versions: snapshot.includes_compatible_versions});
    state.leaderboardPendingKey = null;
    $('#refresh-leaderboard').disabled = false;
    return;
  }
  if (cached) { paint(cached); preserve = true; }

  if (!preserve) {
    state.leaderboardDataKey = null;
    setText('#leaderboard-title', '');
    card.setAttribute('data-state', 'loading');
    $('#tier-record-notes').hidden = true;
    $('#tier-record-notes').open = false;
    $('#leaderboard-scope').hidden = true;
    $('#leaderboard-footnote').hidden = true;
    setText('#leaderboard-scope', scope);
    setText('#leaderboard-footnote', footnote);
    setLoading(target, 'Loading the recovery record…');
  }
  $('#refresh-leaderboard').disabled = true;
  try {
    const data = await readAgain(key, '/api/leaderboard?' + new URLSearchParams({profile_id: selected, scheme_id: schemeId, scheme_version: schemeVersion}));
    if (!current()) return;
    if (!Array.isArray(data.entries) || (data.profile_id != null && data.profile_id !== selected) ||
        (data.scheme_id != null && data.scheme_id !== schemeId) ||
        (data.scheme_version != null && data.scheme_version !== schemeVersion)) {
      throw new Error('The recovery record could not be loaded. Please try again.');
    }
    if (data.entries.length) {
      const entry = data.entries[0];
      if (entry.rank !== 1 || typeof entry.handle !== 'string' || !entry.handle || !Number.isFinite(entry.received_at)) {
      throw new Error('The recovery record could not be loaded. Please try again.');
      }
      if (exact && (entry.is_inherited || (entry.profile_id != null && entry.profile_id !== selected))) {
      throw new Error('The recovery record does not belong to this exact profile. Please refresh.');
      }
    }
    const record = {entries: data.entries, includes_compatible_versions: data.includes_compatible_versions};
    rememberRead(key, record);
    paint(record);
  } catch (error) {
    if (current()) state.leaderboardDataKey = null;
    readViews.delete(key);
    if (current() && preserve && !forbiddenRead(error)) toast('Recovery record refresh failed. ' + error.message);
    else if (current()) {
      setText('#leaderboard-title', '');
      card.setAttribute('data-state', 'error');
      $('#tier-record-notes').hidden = true;
      $('#leaderboard-scope').hidden = true;
      $('#leaderboard-footnote').hidden = true;
      showInlineError(target, error.message, loadLeaderboard);
    }
  } finally {
    if (request === state.leaderboardRequest) {
      state.leaderboardPendingKey = null;
      $('#refresh-leaderboard').disabled = false;
    }
  }
}
function renderRecovery(entry, context) {
  const incorrect = entry.status === 'incorrect';
  setText('#recovery-eyebrow', incorrect ? 'Recorded submission' : 'Recorded recovery');
  setText('#recovery-title', entry.method?.name || 'Recovery details');
  setText('#recovery-context', entry.handle + ' · ' + context);
  const content = $('#recovery-content');
  const facts = node('dl', undefined, 'detail-list');
  const compute = entry.compute || {};
  addFact(facts, 'Result', incorrect ? 'Incorrect' : 'Recovered');
  addFact(facts, 'Answer received', utcDate(entry.received_at));
  addFact(facts, 'Time to submit', duration(entry.elapsed_seconds) + ' from issue to receipt, including delays');
  addFact(facts, 'AI model(s)', typeof entry.ai_model === 'string' && entry.ai_model.trim() ? entry.ai_model.trim() : 'Not reported');
  addFact(facts, 'Reported attack time', compute.wall_seconds == null ? null : duration(compute.wall_seconds));
  addFact(facts, 'Hardware', compute.hardware);
  addFact(facts, 'Parallel workers', compute.workers);
  addFact(facts, 'Precomputation', compute.precomputation);
  addFact(facts, 'Peak memory', compute.peak_memory);
  if (compute.notes) addFact(facts, 'Notes', compute.notes);
  content.replaceChildren(node('pre', entry.method?.pseudocode || 'No pseudocode recorded.', 'code-block'), facts,
    node('p', 'Method, AI model attribution and resources are participant-reported. The server checks the submitted key, not the accuracy of these claims. An unreported model does not establish that no AI was used.', 'panel-footnote'));
  if (typeof entry.method?.source?.download_url === 'string') {
    try {
      const source = new URL(entry.method.source.download_url, siteOrigin());
      if (source.origin === siteOrigin() && !source.username && !source.password && source.pathname.startsWith('/api/')) {
        const link = node('a', 'Download code bundle ↓', 'button button-quiet');
        link.href = source.href; link.setAttribute('download', ''); content.append(link);
      }
    } catch { /* Invalid artifact locations are not links. */ }
  }
  const repository = entry.method?.source?.repository;
  if (repository?.retained === true && typeof repository.url === 'string' &&
      /^https:\/\/github\.com\/[A-Za-z0-9-]{1,39}\/[A-Za-z0-9_.-]{1,100}$/.test(repository.url) &&
      /^[0-9a-f]{40}$/.test(repository.commit || '') && !['.', '..'].includes(repository.url.split('/').pop())) {
    const link = node('a', 'View source repository', 'button button-quiet');
    link.href = repository.url + '/tree/' + repository.commit;
    link.target = '_blank'; link.rel = 'noopener noreferrer';
    content.append(link, node('p', 'Selected files are retained with this result. Repository provenance is participant-supplied.', 'panel-footnote'));
  }
}
function openRecovery(entry, context, trigger) {
  state.recoveryRequest++;
  renderRecovery(entry, context);
  if (!recoveryDialog.open) openDialog(recoveryDialog, trigger);
}
async function openSubmissionDetails(id, trigger) {
  if (!id) return;
  const request = ++state.recoveryRequest;
  const accountId = state.user?.id;
  const current = () => request === state.recoveryRequest && recoveryDialog.open && state.user?.id === accountId;
  setText('#recovery-eyebrow', 'Recorded submission');
  setText('#recovery-title', 'Submission details');
  setText('#recovery-context', '');
  setLoading($('#recovery-content'), 'Loading the recorded method and compute…');
  if (!recoveryDialog.open) openDialog(recoveryDialog, trigger);
  try {
    const data = await api('/api/submissions/' + encodeURIComponent(id));
    if (!current()) return;
    const entry = data.submission;
    if (!entry || entry.id !== id || !['correct', 'incorrect'].includes(entry.status) ||
        typeof entry.handle !== 'string' || !entry.method || typeof entry.method !== 'object' || Array.isArray(entry.method) ||
        !entry.compute || typeof entry.compute !== 'object' || Array.isArray(entry.compute) ||
        ![entry.scheme_id, entry.scheme_version, entry.profile_id].every(value => typeof value === 'string' && value)) {
      throw new Error('The submission details could not be loaded.');
    }
    const scheme = availableReleases().find(release => release.id === entry.scheme_id && String(release.version) === String(entry.scheme_version));
    const name = scheme?.name || entry.scheme_id;
    const tier = recordProfileLabel(entry);
    const context = `${name} · ${tier} · version ${entry.scheme_version}`;
    renderRecovery(entry, context);
  } catch (error) {
    if (current()) showInlineError($('#recovery-content'), error.message, () => openSubmissionDetails(id, trigger));
  }
}
function renderView(view, focus = false) {
  const departingRecordFocus = view === 'challenge' && document.activeElement?.closest('#panel-leaderboard');
  const previousFocus = departingRecordFocus ? document.activeElement : null;
  state.view = view;
  $('#scheme-clock').hidden = view !== 'challenge' || generationUnavailable() && !state.challenge;
  setText('#scheme-page-label', view === 'challenge' ? 'Challenges' : 'Challenge records');
  for (const tab of document.querySelectorAll('[data-view]')) {
    const selected = tab.dataset.view === view;
    tab.setAttribute('aria-selected', String(selected));
    tab.tabIndex = selected ? 0 : -1;
    $('#panel-' + tab.dataset.view).hidden = !selected;
    if (selected && focus) tab.focus({preventScroll:true});
  }
  // A Record action can change tabs without changing the outer workspace.
  // Hand off only the focus hidden by this transition, never header/dialog focus.
  if (previousFocus && (document.activeElement === previousFocus || document.activeElement === document.body) &&
      (!previousFocus.isConnected || previousFocus.closest('[hidden]'))) $('#tab-challenge').focus({preventScroll:true});
}
function activateView(view, focus = false) {
  const scheme = selectedScheme();
  if (!scheme || !state.profile) return;
  navigate(schemeRoute(scheme, state.profile, view));
  if (focus) $('#tab-' + view).focus({preventScroll:true});
}
const tabs = [...document.querySelectorAll('[data-view]')];
tabs.forEach((tab, index) => {
  tab.addEventListener('click', () => activateView(tab.dataset.view));
  tab.addEventListener('keydown', event => {
    const indices = {ArrowRight: (index + 1) % tabs.length, ArrowLeft: (index - 1 + tabs.length) % tabs.length, Home: 0, End: tabs.length - 1};
    if (event.key in indices) { event.preventDefault(); activateView(tabs[indices[event.key]].dataset.view, true); }
  });
});

function openDialog(dialog, trigger) {
  dialogTriggers.set(dialog, trigger || document.activeElement);
  closeAccountMenu(); closePrimaryNavigation();
  dialog.showModal();
  document.body.style.overflow = 'hidden';
}
function resetFeedback(keepDraft = false) {
  const wasBusy = feedbackDraft.busy;
  feedbackDraft.request++; feedbackDraft.busy = false; feedbackDraft.sent = false;
  $('#feedback-message').disabled = false;
  $('#feedback-send').disabled = false; $('#feedback-send').hidden = false;
  setText('#feedback-send','Send feedback'); setText('#feedback-cancel','Cancel');
  $('#feedback-status').hidden = true;
  setError('#feedback-error',keepDraft && wasBusy ? "We couldn't confirm delivery. Your message is still here." : '');
  if (!keepDraft) {
    feedbackDraft.owner = null; $('#feedback-message').value = '';
    const dialog = $('#feedback-dialog');
    dialogTriggers.delete(dialog);
    if (dialog.open) dialog.close();
  }
}
$('#feedback-button').addEventListener('click', () => {
  if (!hasAccess() || !state.user) return;
  if (feedbackDraft.owner !== state.user.id || feedbackDraft.sent) resetFeedback();
  feedbackDraft.owner = state.user.id;
  openDialog($('#feedback-dialog'),$('#account-handle'));
  $('#feedback-message').focus();
});
$('#feedback-cancel').addEventListener('click', () => $('#feedback-dialog').close());
$('#feedback-form').addEventListener('submit', async event => {
  event.preventDefault();
  if (feedbackDraft.busy || !hasAccess() || !state.user || feedbackDraft.owner !== state.user.id) return;
  const message = $('#feedback-message').value.trim();
  if (!message) { setError('#feedback-error','Write a message first.'); $('#feedback-message').focus(); return; }
  const owner = state.user.id, csrf = state.csrf, epoch = documentEpoch, request = ++feedbackDraft.request;
  const current = () => ownsDocument(epoch) && hasAccess() && state.user?.id === owner && state.csrf === csrf && request === feedbackDraft.request;
  feedbackDraft.busy = true; setError('#feedback-error','');
  $('#feedback-message').disabled = true; $('#feedback-send').disabled = true;
  setText('#feedback-send','Sending…');
  try {
    const result = await api('/api/feedback',{message});
    if (!current()) return;
    if (result.status !== 'sent') throw new Error("We couldn't confirm delivery. Your message is still here.");
    feedbackDraft.sent = true; $('#feedback-send').hidden = true;
    setText('#feedback-status','Thank you—your feedback has been sent.'); $('#feedback-status').hidden = false;
    setText('#feedback-cancel','Close');
  } catch (error) { if (current()) setError('#feedback-error',error.status === 0 ? "We couldn't confirm delivery. Your message is still here; try again later or email support@crucible.fail." : error.message); }
  finally {
    if (current()) {
      feedbackDraft.busy = false; $('#feedback-send').disabled = false;
      $('#feedback-message').disabled = feedbackDraft.sent; setText('#feedback-send','Send feedback');
    }
  }
});
$('#open-challenge-rules').addEventListener('click', () => {
  if (state.screen !== 'scheme' || !selectedScheme() || !state.profile) return;
  renderChallengeRules(selectedScheme(), state.profile);
  challengeRulesDialog.dataset.route = window.location.hash;
  if (!challengeRulesDialog.open) openDialog(challengeRulesDialog, $('#open-challenge-rules'));
});
$('#challenge-rules-done').addEventListener('click', () => challengeRulesDialog.close());
async function openProposalNote() {
  if (state.screen !== 'propose' || proposals.detailId || proposals.reviewMode) return;
  if (!state.user) return openAuth($('#proposal-write-note'));
  const request = ++proposalNoteEditorRequest, owner = state.user.id, csrf = state.csrf, lifecycle = documentEpoch;
  const current = () => request === proposalNoteEditorRequest && ownsDocument(lifecycle) && hasAccess() &&
    state.user?.id === owner && state.csrf === csrf && state.screen === 'propose' && !proposals.detailId && !proposals.reviewMode;
  $('#proposal-write-note').disabled = true;
  try {
    await ensureNotebookAssets();
    if (!current()) return;
    proposalNoteEditor ||= window.CrucibleNotebook.mount($('#proposal-note-editor'), {
      navigate, api:notebookAPI, composerOnly:true,
      account:() => hasAccess() ? state.user : null, session:() => state.csrf,
      onSaved:() => { if (state.screen === 'propose' && hasAccess()) void loadProposals(); }
    });
    proposalNoteEditor.composeProposal();
  } catch (error) { if (current()) proposalError(error); }
  finally { if (request === proposalNoteEditorRequest) $('#proposal-write-note').disabled = false; }
}
$('#proposal-write-note').addEventListener('click', () => { void openProposalNote(); });
for (const dialog of document.querySelectorAll('dialog')) {
  dialog.querySelector('[data-close]').addEventListener('click', () => dialog.close());
  dialog.addEventListener('click', event => {
    if (event.target !== dialog) return;
    const rect = dialog.getBoundingClientRect();
    if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) dialog.close();
  });
  dialog.addEventListener('close', () => {
    document.body.style.overflow = [...document.querySelectorAll('dialog')].some(item => item.open) ? 'hidden' : '';
    const trigger = dialogTriggers.get(dialog);
    const parentDialog = trigger?.closest('dialog');
    const focused = document.activeElement;
    const focusMoved = dialog === pointsHelpDialog && focused && focused !== document.body && focused !== trigger && focused.closest?.('dialog') !== dialog;
    if (!focusMoved && trigger?.isConnected && !trigger.hidden && !trigger.disabled &&
        !trigger.closest('[hidden]') && (!parentDialog || parentDialog.open)) {
      trigger.focus({preventScroll:true});
      // Returning keyboard focus is not a request to reopen the parent menu.
      if (trigger.closest('#account-menu')) closeAccountMenu();
    }
    if (dialog === challengeStartDialog) { challengeStartChoice = null; setTimeout(renderLiveGuide,0); }
    if (dialog === recoveryDialog) {
      state.recoveryRequest++;
      $('#recovery-content').replaceChildren();
      setText('#recovery-context', '');
      setText('#recovery-title', 'Submission details');
    }
    if (dialog === schemeAssumptionsDialog) {
      $('#scheme-assumptions-content').replaceChildren();
      delete schemeAssumptionsDialog.dataset.release;
      delete schemeAssumptionsDialog.dataset.route;
      delete schemeAssumptionsDialog.dataset.category;
      delete schemeAssumptionsDialog.dataset.statementId;
    }
    if (dialog === authDialog) {
      registrationController?.closed();
      if (['signup', 'signup-check'].includes(state.authPanel)) { resetSignupRequest();$('#auth-signup-form').reset(); }
      $('#auth-password').value = '';
      $('#password-reset-form').reset();
      $('#github-link-password').value = ''; state.githubLinkContext = null;
      $('#auth-invitation-form').reset();
      state.passwordResetToken = null;
      if (authenticationRoute() && !state.authCallbackBusy) window.history.replaceState(null, '', safeAuthReturnRoute(state.returnRoute));
      if (hasAccess() && !state.ready && !state.authCallbackBusy && !state.githubCompleteBusy) void loadAuthorizedWorkspace().catch(error => globalError(error.message));
      if (state.challengeStartIntent?.awaitingSignIn) state.challengeStartIntent = null;
    }
    if (dialog === submissionDialog) {
      state.recoveryImportRequest++;
      state.importBusy = false;
      lockSubmissionFields(Boolean(state.pendingAttempt || state.submitBusy));
      updateRecoveryControls();
    }
  });
}
function safeAuthReturnRoute(value) {
  return typeof value === 'string' && value.length <= 2048 && !/[\u0000-\u0020\\]/.test(value) &&
    /^#(?:home|challenge|scheme|assumptions|person|people|notebook|bounties|activity|propose|reviews|about|connect)(?:[/?]|$)/.test(value) ? value : '#home';
}
function signInDestination(value) {
  const route = safeAuthReturnRoute(value);
  return /^#person(?:\/|$)/.test(route.split('?')[0]) ? '#home' : route;
}
function authenticationRoute() { return /^#(?:auth|reset-password)(?:\?|$)/.test(window.location.hash); }
function passwordRegistrationAllowed() {
  return !state.invitationIssue && (state.access?.mode !== 'beta' || Boolean(state.invitationToken));
}
function renderAuthMethods() {
  const github = state.auth?.github_enabled === true, registering = state.authMode === 'register';
  const password = $('#auth-password-options').open || !github;
  const methods = state.authPanel === 'signin';
  setText('#auth-invitation-notice', invitationMessages[state.invitationIssue] || '');
  $('#auth-invitation-notice').hidden = !methods || !state.invitationIssue;
  $('#register-mode').hidden = true;$('#auth-mode-switch').hidden = true;
  $('#access-existing-account').hidden = true;
  $('#auth-existing-account').hidden = !methods || !registering;
  $('#auth-existing-account').disabled = state.githubBusy || state.githubCompleteBusy || state.invitationBusy;
  $('#auth-create-account').disabled = state.githubBusy;
  $('#auth-methods-back').disabled = state.githubBusy;
  if (state.githubBusy) $('#auth-password-options').setAttribute('inert', '');
  else $('#auth-password-options').removeAttribute('inert');
  $('#auth-existing-account').classList.remove('button-primary', 'button-quiet');
  $('#access-create-account').hidden = Boolean(state.user);
  setText('#access-create-account', publicSignupRoute() ? 'Join' : 'Create an account');
  $('#access-github').hidden = true;$('#access-register').hidden = true;
  $('#access-sign-in').classList.add('button-primary');$('#access-sign-in').classList.remove('button-quiet');setText('#access-sign-in', 'Sign in');
  $('#auth-github').hidden = !github || password;
  $('#auth-github').disabled = state.githubBusy;
  setText('#auth-github-label', state.githubBusy ? 'Connecting to GitHub…' : 'Continue with GitHub');
  $('#auth-github-password').hidden = true;
  $('#auth-password-options').classList.toggle('sole-method', !github);
  $('#auth-password-options').classList.toggle('password-selected', password);
  if (!github && !$('#auth-password-options').open) $('#auth-password-options').open = true;
  $('#auth-methods-back').hidden = !methods || !password || !github;
  setText('#auth-methods-back', (state.authRecoveryEntry ? '' : '← ') + 'Other ways to ' + (registering ? 'join' : 'sign in'));
  $('#auth-forgot-password').hidden = !password || !state.auth?.password_recovery || registering;
  $('#auth-create-account').hidden = !methods || registering || Boolean(state.user) || Boolean(state.invitationIssue);
  $('#auth-sign-in-methods').hidden = !methods;
  $('#auth-invitation-form').hidden = state.authPanel !== 'invitation';
  $('#auth-signup-form').hidden = state.authPanel !== 'signup';
  if ($('#registration-panel')) $('#registration-panel').hidden = state.authPanel !== 'registration';
  $('#auth-signup-signin').hidden = Boolean(state.user);
  $('#auth-invitation-sign-in').hidden = Boolean(state.user);
  $('#github-handle-form').hidden = state.authPanel !== 'github-handle';
  $('#github-link-form').hidden = state.authPanel !== 'github-link';$('#github-link-submit').disabled = state.githubBusy;
  $('#password-reset-request-form').hidden = state.authPanel !== 'reset-request';
  $('#password-reset-form').hidden = state.authPanel !== 'reset-password';
  for (const [id, panel] of [['auth-verification-panel','verification'], ['auth-joined-panel','joined'], ['auth-invitation-issue-panel','invitation-issue'], ['auth-reset-sent-panel','reset-sent'], ['auth-reset-complete-panel','reset-complete'], ['auth-reset-invalid-panel','reset-invalid']]) $('#' + id).hidden = state.authPanel !== panel;
  renderAccountSignIn();renderVerificationControls();
}
$('#auth-password-summary').addEventListener('click', event => {
  event.preventDefault();
  if (state.githubBusy) return;
  $('#auth-password-options').open = true;
  renderAuthMethods();$('#auth-handle').focus();
});
$('#auth-password-options').addEventListener('toggle', renderAuthMethods);
$('#auth-methods-back').addEventListener('click', () => {
  $('#auth-password-options').open = false;$('#auth-password').value = '';setError('#auth-error', '');renderAuthMethods();$('#auth-github').focus();
});
for (const button of document.querySelectorAll('[data-show-password]')) button.addEventListener('click', () => {
  const input = document.getElementById(button.dataset.showPassword), showing = input.type === 'password';
  const label = document.querySelector('label[for="' + input.id + '"]').textContent.trim().toLowerCase();
  input.type = showing ? 'text' : 'password';button.textContent = showing ? 'Hide' : 'Show';button.setAttribute('aria-label', (showing ? 'Hide ' : 'Show ') + label);
});
function renderAccountSignIn() {
  const visible = Boolean(ownsViewedProfile() && hasAccess() && (state.auth?.github_enabled || state.auth?.password_recovery));
  $('#account-sign-in').hidden = !visible;
  if (!visible) { $('#account-sign-in').open = false; setError('#account-sign-in-error', ''); }
  const linked = state.auth?.github_linked === true;
  if($('#account-github-row'))$('#account-github-row').hidden=!state.auth?.github_enabled;
  if($('#account-password-row')){
    $('#account-password-row').hidden=!state.auth?.password_recovery;
    const verified=state.auth?.email_verified===true;
    $('#account-password').hidden=!verified;
    setText('#account-password-status',!verified?'A verified email address is required to add or reset a password. Contact support@crucible.fail for help.':
      state.auth?.password_enabled?'Sign in with your email or username and password.':'Use an email verification link to add a password to this account.');
    setText('#account-password',state.auth?.password_enabled?'Reset password':'Add password');
  }
  setText('#account-github-status', linked ? 'Linked' + (state.auth.github_login ? ' as ' + state.auth.github_login : '') + '.' : 'Use GitHub to sign in to this same account.');
  $('#account-link-github').hidden = linked;
  $('#account-link-github').disabled = state.githubBusy;
  setText('#account-link-github', state.githubBusy ? 'Connecting…' : 'Link GitHub');
}
function signInExistingAccount(trigger, password = false) {
  if (state.user || state.githubBusy || state.githubCompleteBusy || state.invitationBusy || $('#auth-submit').disabled) return;
  // This explicit choice leaves the invitation flow. The server still rejects
  // unavailable invitations, and new identities still require a valid one.
  const usedIssue = state.invitationIssue === 'invitation_redeemed' ? state.invitationIssue : null;
  clearInvitation();state.invitationIssue = usedIssue;state.githubPending = false;state.authRecoveryEntry = false;
  $('#access-code').value = ''; $('#auth-password').value = ''; setError('#access-error', '');
  state.returnRoute = signInDestination(state.returnRoute);
  window.history.replaceState(null, '', state.returnRoute);
  renderAccessGate(); setAuthMode('login'); openAuth(trigger);
  dialogTriggers.set(authDialog, $('#access-sign-in'));
  if (password || !state.auth?.github_enabled) { $('#auth-password-options').open = true; renderAuthMethods();$('#auth-handle').focus(); }
  else $('#auth-github').focus();
}
$('#access-existing-account').addEventListener('click', () => signInExistingAccount($('#access-existing-account')));
$('#auth-existing-account').addEventListener('click', () => signInExistingAccount($('#auth-existing-account')));
async function startGitHub(mode = 'login', trigger = $('#auth-github'), password) {
  if (!state.auth?.github_enabled || state.githubBusy || (mode === 'link' ? !state.user : Boolean(state.user))) return;
  const account = state.user?.id, csrf = state.csrf, dialogStart = trigger === $('#auth-github') || trigger === $('#github-link-submit');
  const destination = mode === 'link' ? personRoute(state.user.handle) : signInDestination(state.returnRoute || window.location.hash);
  const errorTarget = mode === 'link' ? (dialogStart ? '#github-link-error' : '#account-sign-in-error') : dialogStart ? '#auth-github-error' : '#access-error';
  state.githubBusy = true; renderAuthMethods(); setError(errorTarget, '');
  if (errorTarget === '#auth-github-error') $('#auth-github-password').hidden = true;
  try {
    const data = await api('/api/auth/github/start', {mode, return_route: destination,
      ...(mode === 'link' && typeof password === 'string' ? {password} : {}),
      ...(mode === 'login' && state.invitationToken && !state.invitationIssue ? {invitation_token: state.invitationToken} : {})});
    if (state.user?.id !== account || state.csrf !== csrf || (dialogStart && !authDialog.open) || (mode === 'link' && !ownsViewedProfile())) return;
    const destinationURL = new URL(data.authorization_url);
    const github = destinationURL.origin === 'https://github.com' && destinationURL.pathname === '/login/oauth/authorize';
    if (!github || destinationURL.username || destinationURL.password) throw new Error('GitHub sign-in could not be started. Please try again.');
    window.location.assign(destinationURL.href);
  } catch (error) {
    if (state.user?.id === account && (!dialogStart || authDialog.open)) setError(errorTarget, error.message);
  } finally { $('#github-link-password').value = ''; state.githubBusy = false; renderAuthMethods(); }
}
function showAuthPanel(panel, trigger) {
  state.authPanel = panel;
  $('#auth-title').classList.toggle('auth-entry-title', panel === 'signin');
  $('#auth-description').hidden = !$('#auth-description').textContent.trim();
  renderAuthMethods();
  if (!authDialog.open) openDialog(authDialog, trigger);
}
async function finishAuthentication(returnRoute = state.returnRoute, {preserveProfile = false} = {}) {
  const destination = preserveProfile ? safeAuthReturnRoute(returnRoute) : signInDestination(returnRoute);
  state.returnRoute = destination;
  const route = !hasAccess() && state.invitationToken ? '#join?' + new URLSearchParams({token: state.invitationToken}) : destination;
  window.history.replaceState(null, '', route);
  if (!hasAccess()) { renderAccessGate();await openPendingVerification(false);return; }
  clearInvitation();
  try { await loadAuthorizedWorkspace(); }
  catch (error) { globalError(error.message); }
}
function capturePasswordResetLink() {
  const [path, query = ''] = window.location.hash.split('?');
  if (path !== '#reset-password') return;
  const token = new URLSearchParams(query).get('token');
  // Scrub before even requesting a session; never put reset secrets in storage.
  window.history.replaceState(null, '', '#auth?password=reset');
  state.passwordResetToken = typeof token === 'string' && /^[A-Za-z0-9_-]{43}$/.test(token) ? token : null;
}
async function handleAuthenticationRoute() {
  capturePasswordResetLink();
  const [path, query = ''] = window.location.hash.split('?');
  if (path === '#auth' && new URLSearchParams(query).get('password') === 'changed') {
    // The signed-in page is discarded after credentials are revoked. Carry
    // only this non-secret receipt across that reload, never the reset token.
    window.history.replaceState(null, '', safeAuthReturnRoute(state.returnRoute));
    state.authRecoveryEntry = true;
    setText('#auth-title', 'Password changed');setText('#auth-description', 'Sign in with your new password.');showAuthPanel('reset-complete');
    return true;
  }
  if (path === '#auth' && new URLSearchParams(query).get('password') === 'reset') {
    $('#password-reset-form').reset();
    setText('#auth-title', 'Set a new password');
    setText('#auth-description', 'Use 12–128 characters.');
    setError('#password-reset-error', state.passwordResetToken ? '' : 'This reset link is incomplete. Request a new link.');
    $('#password-reset-submit').disabled = !state.passwordResetToken;
    state.authRecoveryEntry = true;
    showAuthPanel(state.passwordResetToken ? 'reset-password' : 'reset-invalid');
    if (!state.passwordResetToken) { setText('#auth-title', 'This link can’t be used');setText('#auth-description', 'Request a new link to reset your password.'); }
    if (state.passwordResetToken) $('#password-reset-new').focus();
    return true;
  }
  if (path !== '#auth') return false;
  if (state.authCallbackBusy) return true;
  const outcome = new URLSearchParams(query).get('github');
  if (!outcome) { openAuth(); return true; }
  state.authCallbackBusy = true;
  const callbackHash = window.location.hash, account = state.user?.id;
  let returnRoute = '#home';
  try {
    const result = await api('/api/auth/github/pending');
    if (window.location.hash !== callbackHash || state.user?.id !== account) return true;
    returnRoute = safeAuthReturnRoute(result.return_route);
    state.returnRoute = returnRoute;
    if (result.registration_flow && registrationController && !state.user) {
      await registrationController.resumeGitHub(result.registration_flow,outcome==='finish-signup'?'':
        'GitHub was not connected. Try again or continue with a password.');return true;
    }
    if (typeof result.invitation_token === 'string' && /^[A-Za-z0-9_-]{1,512}$/.test(result.invitation_token)) state.invitationToken = result.invitation_token;
    if (outcome === 'choose-handle' && result.pending === true && !state.user) {
      state.githubPending = true;
      $('#github-handle-form').reset();
      const suggested = result.suggested_handle;
      $('#github-handle').value = typeof suggested === 'string' && /^[A-Za-z0-9_]{3,32}$/.test(suggested) ? suggested : '';
      setText('#github-handle-context', result.github_login ? 'Connected to GitHub as ' + result.github_login + '.' : 'Your GitHub account is connected.');
      setText('#auth-title', 'Choose your username');
      setText('#auth-description', state.access?.mode === 'beta' ? 'Create your Crucible account, then verify your invitation email.' : 'Create your Crucible account.');
      setError('#github-handle-error', '');
      showAuthPanel('github-handle');
      $('#github-handle').focus();
      return true;
    }
    if (['complete', 'linked'].includes(outcome) && state.user) {
      await finishAuthentication(returnRoute,{preserveProfile:outcome === 'linked'});
      toast(outcome === 'linked' ? 'GitHub is linked to your account.' : 'Signed in as ' + state.user.handle + '.');
      return true;
    }
    const messages = {
      denied: 'GitHub sign-in was cancelled. You can try again or use your password.',
      expired: 'This GitHub sign-in has expired. Please try again.',
      'invite-required': 'This GitHub account is not linked to a Crucible account. If you already have one, sign in with your password, then open your profile’s Sign-in settings and choose Link GitHub. New participants should open their invitation link.',
      'identity-in-use': 'This GitHub account is already linked to another Crucible account. Sign in to that account or contact the operator.',
      'session-changed': 'Your session changed during GitHub sign-in. Please try again from your current account.'
    };
    const failure = new Error(invitationMessages[outcome] || messages[outcome] || 'GitHub sign-in could not be completed. Please try again.');
    if (Object.hasOwn(invitationMessages, outcome)) failure.code = outcome;
    throw failure;
  } catch (error) {
    if (window.location.hash !== callbackHash || state.user?.id !== account) return true;
    await finishAuthentication(returnRoute,{preserveProfile:Boolean(state.user)});
    if (state.user) { if (!showInvitationIssue(error)) globalError(error.message); }
    else {
      openAuth();
      if (showInvitationIssue(error)) return true;
      if (outcome === 'invite-required') { $('#auth-password-options').open = true;renderAuthMethods();setError('#auth-error', error.message);$('#auth-handle').focus(); }
      else setError('#auth-github-error', error.message);
    }
  } finally { state.authCallbackBusy = false; }
  return true;
}
$('#access-github').addEventListener('click', () => startGitHub('login', $('#access-github')));
$('#auth-github').addEventListener('click', () => startGitHub('login', $('#auth-github')));
$('#account-link-github').addEventListener('click', () => {
  if (!ownsViewedProfile() || !hasAccess() || !state.auth?.github_enabled || state.auth.github_linked || state.githubBusy) return;
  if (!state.auth.password_enabled) return startGitHub('link', $('#account-link-github'));
  state.githubLinkContext = {accountId: state.user.id, csrf: state.csrf};
  $('#github-link-form').reset(); setError('#github-link-error', '');
  setText('#auth-title', 'Link GitHub');
  setText('#auth-description', 'Confirm your password to add GitHub sign-in to this account.');
  setText('#github-link-context', 'Your Crucible account: ' + state.user.handle);
  showAuthPanel('github-link', $('#account-link-github')); $('#github-link-password').focus();
});
$('#github-link-form').addEventListener('submit', event => {
  event.preventDefault();
  const context = state.githubLinkContext;
  if (!context || context.accountId !== state.user?.id || context.csrf !== state.csrf || !ownsViewedProfile() || state.authPanel !== 'github-link' || state.githubBusy) return;
  const password = $('#github-link-password').value;
  $('#github-link-password').value = '';
  void startGitHub('link', $('#github-link-submit'), password);
});
$('#github-existing-account').addEventListener('click', () => signInExistingAccount($('#github-existing-account'), true));
$('#auth-github-password').addEventListener('click', () => signInExistingAccount($('#auth-github-password'), true));
$('#github-handle-form').addEventListener('submit', async event => {
  event.preventDefault();
  if (!state.githubPending || state.githubCompleteBusy || state.user) return;
  if (!validateUsernameField('#github-handle', '#github-handle-error')) return;
  const csrf = state.csrf, invitationToken = state.invitationToken;
  state.githubCompleteBusy = true;
  $('#github-handle-submit').disabled = true; setError('#github-handle-error', '');
  try {
    const data = await api('/api/auth/github/complete', {handle: $('#github-handle').value.trim()});
    if (state.user || state.csrf !== csrf) return;
    state.githubPending = false;
    setSession(data);
    if (!hasAccess()) {
      if (state.invitationToken) window.history.replaceState(null, '', '#join?' + new URLSearchParams({token:state.invitationToken}));
      await openPendingVerification(true);
    }
    else { authDialog.close();await finishAuthentication(); }
  } catch (error) {
    if (authDialog.open && state.authPanel === 'github-handle' && !showInvitationIssue(error, invitationToken)) setError('#github-handle-error', error.message);
  } finally { state.githubCompleteBusy = false; $('#github-handle-submit').disabled = false; }
});
function openPasswordRecovery({forAccount=false}={}) {
  if (!state.auth?.password_recovery || (forAccount && (!ownsViewedProfile() || !hasAccess() || state.auth.email_verified!==true))) return;
  $('#password-reset-request-form').reset();
  $('#password-reset-handle').value = forAccount?state.user.handle:$('#auth-handle').value.trim();
  setError('#password-reset-request-error', '');
  $('#password-reset-request-status').hidden = true;
  setText('#auth-title',forAccount&&!state.auth.password_enabled?'Add a password':'Set or reset your password');
  setText('#auth-description',forAccount?'We’ll send a verification link to your account’s email. After setting a password, sign in again. Your linked GitHub account will stay connected.':
    'Enter your verified email address or Crucible username. The email link lets you add or reset a password on your existing account.');state.authRecoveryEntry = true;
  showAuthPanel('reset-request',forAccount?$('#account-password'):$('#auth-forgot-password'));
  $('#password-reset-handle').focus();
}
$('#auth-forgot-password').addEventListener('click', openPasswordRecovery);
$('#account-password')?.addEventListener('click',()=>{
  if(ownsViewedProfile()&&hasAccess())openPasswordRecovery({forAccount:true});
});
for (const id of ['#password-reset-request-back', '#password-reset-back']) $(id).addEventListener('click', () => {
  state.passwordResetToken = null; $('#password-reset-form').reset();
  setAuthMode('login');$('#auth-password-options').open = true;state.authRecoveryEntry = true;renderAuthMethods();$('#auth-handle').focus();
});
$('#password-reset-request-form').addEventListener('submit', async event => {
  event.preventDefault();
  if (state.passwordRecoveryBusy || !state.auth?.password_recovery) return;
  const csrf = state.csrf;
  state.passwordRecoveryBusy = true; $('#password-reset-request-submit').disabled = true;
  setError('#password-reset-request-error', '');
  try {
    await api('/api/auth/password/reset/start', {handle: $('#password-reset-handle').value.trim()});
    if (state.csrf !== csrf || !authDialog.open || state.authPanel !== 'reset-request') return;
    setText('#password-reset-request-status', 'If this account has a verified email address, a reset link will arrive shortly.');
    $('#password-reset-request-status').hidden = false;setText('#auth-title', 'Check your inbox');setText('#auth-description', '');showAuthPanel('reset-sent');
  } catch (error) {
    if (authDialog.open && state.authPanel === 'reset-request' && state.csrf === csrf) setError('#password-reset-request-error', error.message);
  } finally { state.passwordRecoveryBusy = false; $('#password-reset-request-submit').disabled = false; }
});
$('#password-reset-form').addEventListener('submit', async event => {
  event.preventDefault();
  if (!state.passwordResetToken || state.passwordResetBusy) return;
  const password = $('#password-reset-new').value;
  if (password !== $('#password-reset-confirm').value) { setError('#password-reset-error', 'The passwords do not match.'); $('#password-reset-confirm').focus(); return; }
  if (password.length < 12 || password.length > 128) { setError('#password-reset-error', 'Use a password of 12–128 characters.'); return; }
  const token = state.passwordResetToken, csrf = state.csrf;
  state.passwordResetBusy = true; $('#password-reset-submit').disabled = true; setError('#password-reset-error', '');
  try {
    const data = await api('/api/auth/password/reset/complete', {token, password});
    if (state.csrf !== csrf) return;
    state.passwordResetToken = null; $('#password-reset-form').reset();
    window.history.replaceState(null, '', state.protectedLoaded ? '#auth?password=changed' : safeAuthReturnRoute(state.returnRoute));
    setSession(data);
    setText('#auth-title', 'Password changed');setText('#auth-description', 'Sign in with your new password.');showAuthPanel('reset-complete');
  } catch (error) {
    if (authDialog.open && state.authPanel === 'reset-password' && state.csrf === csrf) {
      if (error.status === 400) { state.passwordResetToken = null;setText('#auth-title', 'This link can’t be used');setText('#auth-description', 'It may have expired or already been used. Request a new link to reset your password.');showAuthPanel('reset-invalid'); }
      else setError('#password-reset-error', error.message);
    }
  } finally { state.passwordResetBusy = false; $('#password-reset-submit').disabled = !state.passwordResetToken; }
});

function setAuthMode(mode) {
  if (mode === 'register' && !passwordRegistrationAllowed()) mode = 'login';
  state.authMode = mode;state.authPanel = 'signin';
  $('#login-mode').classList.toggle('selected', mode === 'login');$('#register-mode').classList.toggle('selected', mode === 'register');
  $('#login-mode').setAttribute('aria-pressed', String(mode === 'login'));$('#register-mode').setAttribute('aria-pressed', String(mode === 'register'));
  setText('#auth-title', mode === 'login' ? 'Welcome back' : 'Create an account');
  setText('#auth-description', '');$('#auth-description').hidden = true;
  setText('#auth-submit', mode === 'login' ? 'Sign in' : 'Create account');
  setText('#auth-handle-label', mode === 'login' ? 'Email or username' : 'Crucible username');setText('#auth-password-label', 'Password');
  $('#auth-handle-hint').hidden = true;$('#auth-password-hint').hidden = true;
  $('#auth-handle').setAttribute('title', mode === 'login' ? 'Your verified email address or Crucible username.' : 'Use 3–32 letters, numbers or underscores. No spaces.');
  $('#auth-handle').setAttribute('placeholder', mode === 'login' ? 'Email or username' : '3–32 letters, numbers or _');
  $('#auth-handle').setAttribute('maxlength', mode === 'login' ? '254' : '32');
  if(mode === 'login')$('#auth-handle').removeAttribute('pattern');else $('#auth-handle').setAttribute('pattern','[A-Za-z0-9_]+');
  $('#auth-password').setAttribute('placeholder', mode === 'login' ? 'Your password' : '12–128 characters');
  $('#auth-password').autocomplete = mode === 'login' ? 'current-password' : 'new-password';$('#auth-password').minLength = 12;
  $('#auth-password').type = 'password';
  const showPassword = document.querySelector('[data-show-password="auth-password"]');showPassword.textContent = 'Show';showPassword.setAttribute('aria-label', 'Show password');
  for (const [input, error] of [['#auth-handle','#auth-handle-error'], ['#auth-password','#auth-password-error']]) { $(input).removeAttribute('aria-invalid');$(input).setAttribute('aria-describedby', error.slice(1));setError(error, ''); }
  setError('#auth-error', '');setError('#auth-github-error', '');$('#auth-github-password').hidden = true;
  renderAuthMethods();
}
function openAuth(trigger) {
  setAuthMode(state.authMode);$('#auth-password-options').open = !state.auth?.github_enabled;
  renderAuthMethods();if (!authDialog.open) openDialog(authDialog, trigger);
  if ($('#auth-password-options').open) $('#auth-handle').focus();
}
function authFieldError(input, error, message) {
  setError(error, message);$(input).setAttribute('aria-invalid', 'true');$(input).setAttribute('aria-describedby', error.slice(1));$(input).focus();
}
function validateUsernameField(input, error) {
  $(input).removeAttribute('aria-invalid');setError(error, '');
  if (!/^[A-Za-z0-9_]{3,32}$/.test($(input).value.trim())) { authFieldError(input, error, 'Use 3–32 letters, numbers or underscores. No spaces.');return false; }
  return true;
}
function validateLoginIdentifier(input, error) {
  const value=$(input).value.trim();
  if(/^[A-Za-z0-9_]{3,32}$/.test(value) || value.length<=254 && /^[^\s@]{1,64}@[^\s@]+\.[^\s@]+$/.test(value))return true;
  authFieldError(input,error,'Enter your email address or Crucible username.');return false;
}
for (const id of ['#auth-reset-sent-signin','#auth-reset-complete-signin','#auth-reset-invalid-signin']) $(id).addEventListener('click', () => {
  state.authRecoveryEntry = true;setAuthMode('login');$('#auth-password-options').open = true;showAuthPanel('signin');renderAuthMethods();$('#auth-handle').focus();
});
$('#auth-reset-request-again').addEventListener('click', openPasswordRecovery);
$('#auth-form').addEventListener('submit', async event => {
  event.preventDefault();
  if($('#auth-submit').disabled)return;
  setError('#auth-error', '');setError('#auth-handle-error', '');setError('#auth-password-error', '');
  $('#auth-handle').removeAttribute('aria-invalid');$('#auth-password').removeAttribute('aria-invalid');
  if (!(state.authMode === 'login' ? validateLoginIdentifier : validateUsernameField)('#auth-handle', '#auth-handle-error')) return;
  if ($('#auth-password').value.length < 12 || $('#auth-password').value.length > 128) { authFieldError('#auth-password', '#auth-password-error', 'Use 12–128 characters for your password.');return; }
  const startIntent = state.challengeStartIntent;
  const invitationToken = state.invitationToken;
  const button = $('#auth-submit');
  button.disabled = true;
  $('#login-mode').disabled = true;
  $('#register-mode').disabled = true;
  setError('#auth-error', '');
  setError('#auth-github-error', '');
  $('#auth-github-password').hidden = true;
  setText('#auth-submit', state.authMode === 'login' ? 'Signing in…' : 'Creating your account…');
  try {
    const data = await api('/api/auth/' + state.authMode, {handle: $('#auth-handle').value.trim(), password: $('#auth-password').value,
      ...(state.authMode === 'register' && state.invitationToken ? {invitation_token: state.invitationToken} : {})});
    const dialogStillOpen = authDialog.open;
    const resumeStart = startIntent?.awaitingSignIn && state.challengeStartIntent === startIntent &&
      !state.user && dialogStillOpen && challengeStartSelectionMatches(startIntent) && startIntent.roundId === data.round?.id;
    const accountEntry = [state.returnRoute,window.location.hash].some(route => /^#person(?:\/|$)/.test((route || '').split('?')[0]));
    setSession(data);
    if (hasAccess() && accountEntry) { state.returnRoute = '#home'; window.history.replaceState(null,'','#home'); }
    if (resumeStart && state.user) state.challengeStartIntent = {...startIntent, accountId: state.user.id,
      csrf: state.csrf, awaitingSignIn: false};
    const wasRegistration = state.authMode === 'register';
    $('#auth-form').reset();
    // Authentication is complete. Mail dispatch owns its own pending state;
    // it must not keep password sign-in disabled after a later logout.
    if (!hasAccess()) { renderAccessGate();if (dialogStillOpen) void openPendingVerification(wasRegistration);return; }
    authDialog.close();
    if (!state.ready || state.screen === 'home') { await loadAuthorizedWorkspace(); return; }
    await loadChallenge();
    if (state.screen === 'scheme' && state.view === 'leaderboard') await loadLeaderboard();
    toast('Signed in as ' + state.user.handle + '.');
  } catch (error) {
    if (authDialog.open && !showInvitationIssue(error, invitationToken)) {
      if (state.authMode === 'register' && error.status === 409) authFieldError('#auth-handle', '#auth-handle-error', 'That username is taken. Try another, or sign in.');
      else setError('#auth-error', error.status === 401 ? 'Email, username or password is incorrect.' : error.message);
    }
    else if (!authDialog.open) globalError(error.message);
  }
  finally {
    button.disabled = false;
    $('#login-mode').disabled = false;
    $('#register-mode').disabled = false;
    setText('#auth-submit', state.authMode === 'login' ? 'Sign in' : 'Create account');
  }
});
async function logout() {
  $('#logout-button').disabled = true;
  try {
    const data = await api('/api/auth/logout', {});
    setSession(data);
    if (!hasAccess()) { toast('You are signed out.'); return; }
    renderChallenge();
    if (state.screen === 'scheme' && state.view === 'leaderboard') loadLeaderboard();
    toast('You are signed out.');
  } catch (error) { globalError(error.message); }
  finally { $('#logout-button').disabled = false; }
}

function renderMethodOptions(selected = 'new') {
  const select = $('#method-select');
  select.replaceChildren();
  const first = node('option', 'Create a new method'); first.value = 'new'; select.append(first);
  for (const method of state.methods) {
    const option = node('option', method.name); option.value = String(method.id); select.append(option);
  }
  select.value = state.methods.some(method => String(method.id) === String(selected)) ? selected : 'new';
  updateMethodFields();
}
function updateMethodFields() {
  const isNew = $('#method-select').value === 'new';
  $('#new-method-fields').hidden = !isNew;
  $('#method-name').required = isNew;
  $('#method-pseudocode').required = isNew;
  $('#selected-method-preview').hidden = isNew;
  const method = state.methods.find(item => String(item.id) === $('#method-select').value);
  setText('#selected-method-code', method?.pseudocode || '');
}
function updateRecoveryControls() {
  const disabled = !submissionDialog.open || !state.user || state.importBusy || state.submitBusy || Boolean(state.pendingAttempt);
  $('#upload-recovery').disabled = disabled;
  $('#recovery-file').disabled = disabled;
  $('#download-recovery-template').disabled = disabled || !canSubmitChallenge(state.submissionChallenge);
  $('#download-recovery-template').title = !state.user ? 'Sign in to download a result template.' :
    state.importBusy || state.submitBusy ? 'Wait for the current operation to finish.' :
      state.pendingAttempt ? 'Finish the pending submission before downloading another template.' :
        !canSubmitChallenge(state.submissionChallenge) ? 'Choose an open, unanswered challenge to download its template.' :
          'Download a JSON template for this exact challenge.';
  setText('#upload-recovery', state.importBusy ? 'Reading file…' : 'Upload result file');
}
async function importRecoveryFile(file) {
  if (!submissionDialog.open || !state.user) return;
  if (state.submitBusy || state.importBusy || state.pendingAttempt) {
    return setError('#recovery-file-error', 'Finish the pending submission before importing another result.');
  }
  setError('#recovery-file-error', '');
  if (!file || file.size > RECOVERY_FILE_MAX_BYTES) return setError('#recovery-file-error', 'Choose a JSON file no larger than 128 KB.');
  const previousChallengeId = state.submissionChallenge?.id;
  const selection = selectionKey();
  const screen = state.screen;
  const accountId = state.user?.id;
  const request = ++state.recoveryImportRequest;
  const current = () => request === state.recoveryImportRequest && submissionDialog.open && state.user?.id === accountId &&
    state.submissionChallenge?.id === previousChallengeId && selectionKey() === selection && state.screen === screen;
  state.importBusy = true;
  lockSubmissionFields(true);
  updateClock();
  try {
    const text = await file.text();
    if (!current()) return;
    const document = readRecoveryDocument(text);
    // Resolve the exact owned instance, even when it matches the displayed one:
    // another tab may already have submitted it. The final POST rechecks all rules.
    const downloaded = await api('/api/challenges/' + encodeURIComponent(document.challenge_id) + '/download');
    if (!current()) return;
    const challenge = downloaded.challenge;
    if (!challenge || challenge.id !== document.challenge_id) throw new Error('The server did not return the instance named in this file.');
    if (!canSubmitChallenge(challenge)) throw new Error('This file’s instance has expired, already has a final answer, or cannot accept a key.');
    if (state.pendingAttempt || state.submitBusy) throw new Error('Finish the pending submission before importing another result.');
    const target = submissionTarget(challenge);
    if (!target.scheme || !target.profile) throw new Error('This instance’s scheme, release, or parameter profile is unavailable. Refresh the page and try again.');
    const result = parseRecoveryFile(text, challenge);
    if (!confirmSubmissionReplacement('import this result')) return;
    // Commit target and draft together, only after the whole file is valid.
    state.submissionChallenge = challenge;
    renderSubmissionTarget();
    renderMethodOptions('new');
    const fields = {
      '#candidate': result.candidate, '#method-name': result.method.name,
      '#method-pseudocode': result.method.pseudocode, '#hardware': result.compute.hardware,
      '#workers': result.compute.workers, '#wall-seconds': result.compute.wall_seconds,
      '#precomputation': result.compute.precomputation, '#peak-memory': result.compute.peak_memory,
      '#compute-notes': result.compute.notes, '#ai-model': result.ai_model
    };
    for (const [selector, value] of Object.entries(fields)) $(selector).value = String(value);
    state.submissionFormRevision++;
    setError('#submission-error', '');
    setText('#recovery-file-status', `Imported ${file.name || 'result file'} for ${submissionTargetLabel(challenge)}. Review the filled fields, then submit your answer.`);
    $('#recovery-file-status').hidden = false;
    navigate(schemeRoute(target.scheme, target.profile, state.view));
  } catch (error) {
    if (current()) setError('#recovery-file-error', error.message || 'The file could not be read. Try downloading and completing the template.');
  } finally {
    if (request === state.recoveryImportRequest) {
      state.importBusy = false;
      lockSubmissionFields(Boolean(state.pendingAttempt || state.submitBusy || !state.submissionChallenge));
      updateClock();
    }
  }
}
function downloadRecoveryTemplate() {
  if (!state.submissionChallenge) return;
  const blob = new Blob([JSON.stringify(recoveryTemplate(state.submissionChallenge), null, 2) + '\n'], {type: 'application/json'});
  const url = URL.createObjectURL(blob);
  const link = node('a');
  link.href = url;
  link.download = 'crucible-result-' + state.submissionChallenge.id + '.json';
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
function submissionDraftSnapshot() {
  // Only user-authored values: file controls and display state are not the draft.
  return JSON.stringify(['candidate', 'method-select', 'method-name', 'method-pseudocode', 'ai-model',
    'hardware', 'workers', 'wall-seconds', 'precomputation', 'peak-memory', 'compute-notes'].map(id => {
    const value = $('#' + id).value;
    return id === 'method-select' ? value || 'new' : id === 'workers' ? value || '1' : value;
  }));
}
function resetSubmissionForm() {
  $('#submission-form').reset();
  renderMethodOptions('new');
  state.submissionDraftBaseline = submissionDraftSnapshot();
}
function confirmSubmissionReplacement(action) {
  return state.submissionDraftBaseline === null || submissionDraftSnapshot() === state.submissionDraftBaseline ||
    window.confirm(`Discard your unsent submission draft and ${action}? This cannot be undone.`);
}
function lockSubmissionFields(lock) {
  for (const field of $('#submission-form').querySelectorAll('input, textarea, select')) field.disabled = lock;
}
function submissionTarget(challenge) {
  const scheme = availableReleases().find(release => release.id === challenge?.scheme_id &&
    String(release.version) === String(challenge?.scheme_version));
  return {scheme, profile: scheme?.profiles?.find(profile => profileId(profile) === challenge?.profile_id)};
}
function submissionTargetLabel(challenge) {
  const {scheme, profile} = submissionTarget(challenge);
  return scheme && profile ? `${scheme.name} (${profileLabel(profile, scheme)})` : challenge?.profile_id || 'Choose an instance';
}
function renderSubmissionTarget() {
  const challenge = state.submissionChallenge;
  $('#submission-manual-fields').hidden = !challenge;
  $('#submission-target-hint').hidden = Boolean(challenge);
  setText('#submission-context', submissionTargetLabel(challenge));
  if (!challenge) return;
  const keyBytes = sharedKeyBytes(challenge);
  if (keyBytes === null) return;
  const hexLength = keyBytes * 2;
  const candidate = $('#candidate');
  candidate.minLength = hexLength;
  candidate.maxLength = hexLength;
  candidate.pattern = `[0-9a-fA-F]{${hexLength}}`;
  candidate.title = `Enter exactly ${hexLength} hexadecimal characters, without spaces or a 0x prefix.`;
  candidate.placeholder = `${hexLength} hexadecimal characters`;
  setText('#candidate-hint', `The complete ${keyBytes}-byte key. No spaces or 0x prefix.`);
}
async function openSubmission() {
  if (!state.user) return openAuth($('#open-submission'));
  if (state.submitBusy || state.importBusy || (state.challengeLoading && !state.pendingAttempt)) return;
  // An uncertain answer must keep its original target and retry identifier.
  let challenge = state.pendingAttempt ? state.submissionChallenge : isChallengeOpen() ? state.challenge : null;
  if (state.submissionChallenge?.id !== challenge?.id && !confirmSubmissionReplacement('switch to another instance')) {
    challenge = state.submissionChallenge;
  }
  const accountId = state.user?.id;
  const sameChallenge = state.submissionChallenge?.id === challenge?.id;
  if (!sameChallenge) {
    resetSubmissionForm();
    state.pendingAttempt = null;
    lockSubmissionFields(false);
    state.submissionFormRevision++;
    setError('#recovery-file-error', '');
    $('#recovery-file-status').hidden = true;
  }
  state.submissionChallenge = challenge;
  renderSubmissionTarget();
  lockSubmissionFields(Boolean(state.pendingAttempt || !challenge));
  setError('#submission-error', state.pendingAttempt ? 'The previous request has no confirmed result. Retry to check the same answer; it will not create a second attempt.' : '');
  setText('#submit-answer', state.pendingAttempt ? 'Retry the same answer' : 'Submit this answer');
  if (liveGuide?.kind === 'challenge' && liveGuide.challengeId === challenge?.id) {
    liveGuide.approach ||= 'manual'; liveGuide.challengeStep = 'work'; saveLiveGuide();
  }
  openDialog(submissionDialog, $('#open-submission'));
  updateClock();
  const formRevision = state.submissionFormRevision;
  try {
    const data = await api('/api/methods');
    if (state.user?.id !== accountId || state.submissionChallenge?.id !== challenge?.id) return;
    state.methods = data.methods || [];
    if (state.submissionFormRevision !== formRevision) return;
    const selected = $('#method-select').value;
    renderMethodOptions(selected);
  } catch (error) {
    if (state.user?.id === accountId && state.submissionChallenge?.id === challenge?.id && state.submissionFormRevision === formRevision) {
      setError('#submission-error', 'Saved methods could not be loaded. ' + error.message);
    }
  }
}
$('#submission-form').addEventListener('submit', async event => {
  event.preventDefault();
  if (state.submitBusy || state.importBusy || !state.submissionChallenge || (now() >= state.submissionChallenge.ends_at && !state.pendingAttempt)) return;
  state.submitBusy = true;
  updateClock();
  setError('#submission-error', '');
  setText('#submit-answer', 'Submitting…');
  const challenge = state.submissionChallenge;
  const owner = state.user?.id, csrf = state.csrf, lifecycle = documentEpoch;
  const current = () => ownsDocument(lifecycle) && hasAccess() && state.user?.id === owner && state.csrf === csrf;
  try {
    if (!state.pendingAttempt) {
      const keyBytes = sharedKeyBytes(challenge);
      if (keyBytes === null) throw new Error('This instance does not declare a supported shared-key output length.');
      if (!new RegExp(`^[0-9a-fA-F]{${keyBytes * 2}}$`).test($('#candidate').value)) {
        throw new Error(`Enter the complete ${keyBytes}-byte key as exactly ${keyBytes * 2} hexadecimal characters.`);
      }
      const aiModel = normalizeAIModel($('#ai-model').value);
      let methodId = $('#method-select').value;
      if (methodId === 'new') {
        const name = $('#method-name').value.trim();
        const pseudocode = $('#method-pseudocode').value.trim();
        if (!name || !pseudocode) throw new Error('Enter a method name and pseudocode.');
        const data = await api('/api/methods', {name, pseudocode});
        if (!current()) return;
        state.methods.push(data.method);
        methodId = data.method.id;
        renderMethodOptions(String(methodId));
      }
      const compute = {
        hardware: $('#hardware').value.trim(), workers: Number($('#workers').value),
        wall_seconds: Number($('#wall-seconds').value), precomputation: $('#precomputation').value.trim(),
        peak_memory: $('#peak-memory').value.trim(), notes: $('#compute-notes').value.trim()
      };
      if (!compute.hardware || !compute.precomputation || !compute.peak_memory) throw new Error('Complete the hardware, preparation, and memory fields.');
      state.pendingAttempt = {
        challengeId: challenge.id,
        payload: {candidate: $('#candidate').value.toLowerCase(), method_id: methodId, compute, ai_model: aiModel, idempotency_key: crypto.randomUUID()}
      };
    }
    lockSubmissionFields(true);
    const data = await api('/api/challenges/' + encodeURIComponent(state.pendingAttempt.challengeId) + '/submit', state.pendingAttempt.payload);
    if (!current()) return;
    watchChallenge(challenge);
    if (state.challenge?.id === data.challenge.id) {
      state.challenge = data.challenge;
    }
    state.pendingAttempt = null;
    resetSubmissionForm();
    lockSubmissionFields(false);
    submissionDialog.close();
    renderChallenge();
    observeChallengeResult(data.challenge);
    toast(data.submission.status === 'correct' ? 'Key recovered. Your recovery has been recorded.' : 'Answer recorded. The key did not match this instance.');
    if (state.view === 'leaderboard') loadLeaderboard();
  } catch (error) {
    if (!current()) return;
    if (error.status === 409) {
      state.pendingAttempt = null;
      lockSubmissionFields(false);
      $('#candidate').value = '';
      submissionDialog.close();
      await loadChallenge();
      toast(error.message);
    } else if (state.pendingAttempt && (error.status === 0 || error.status >= 500)) {
      setError('#submission-error', 'The answer has no confirmed result. Retry the same answer to safely check its status. ' + error.message);
    } else {
      state.pendingAttempt = null;
      lockSubmissionFields(false);
      setError('#submission-error', error.message);
    }
  } finally {
    if (current()) {
      state.submitBusy = false;
      setText('#submit-answer', state.pendingAttempt ? 'Retry the same answer' : 'Submit this answer');
      updateClock();
    }
  }
});

function historyPreview(kind) {
  const preview = node('div', undefined, 'history-preview');
  preview.setAttribute('aria-hidden', 'true');
  for (let index = 0; index < 4; index++) {
    const item = node('div', undefined, 'activity-row-heading');
    const copy = node('span', undefined, 'history-item-copy');
    for (const className of ['history-item-title', 'history-item-meta']) {
      const line = node('span', undefined, className); line.append(node('span', undefined, 'catalogue-placeholder')); copy.append(line);
    }
    item.append(copy);
    preview.append(item);
  }
  return preview;
}
function activityFocusTarget() { return $('#activity-tab-' + activityKind); }
function activityTarget(kind) { return $(kind === 'schemes' ? '#history-content' : '#activity-' + kind); }
function activityVisible(kind) { return state.screen === 'activity' && (kind === activityKind || kind === 'proposals' && activityKind === 'schemes'); }
function activityFirstPath(kind) {
  return kind === 'schemes' ? '/api/me/submissions?limit=25' : kind === 'notes' ?
    '/api/notebook/notes?scope=mine&summary=true&limit=25&activity=notes' : kind === 'proposals' ?
    '/api/notebook/notes?scope=mine&summary=true&limit=25&activity=scheme_proposals' : '/api/bounties?status=mine&sort=concrete&offset=0&limit=25';
}
function activityPageKey(kind, path) { return 'activity:' + kind + ':' + path; }
function activityPageState(kind) {
  if (!activityPages.has(kind)) activityPages.set(kind, {index: 0, paths: [activityFirstPath(kind)]});
  return activityPages.get(kind);
}
function activityNoteRevision(note) { return note.revisions?.find(revision => revision.revision === note.revision); }
function activityNoteType(note) {
  const revision = activityNoteRevision(note), content = revision?.content || {};
  const requests = [...(note.proposal_revision?.requests || []), ...(revision?.requests || [])];
  if (requests.some(request => request.kind === 'scheme_admission') ||
      (content.tags?.includes('scheme-description') && content.tags?.includes('proposal'))) return 'Proposed scheme';
  return content.tags?.includes('attack-analysis') ? 'Attack' : 'Note';
}
function activityCollectionPage(kind, data, path) {
  let records = data?.[kind === 'schemes' ? 'submissions' : kind === 'proposals' ? 'notes' : kind];
  const bad = () => { throw new Error('Your ' + (kind === 'schemes' ? 'submissions' : kind) + ' could not be loaded. Please try again.'); };
  // During an ordinary rolling release an older server may still return its
  // unpaginated first50. Keep those rows readable without inventing a cursor;
  // the paginated contract is always bounded to the requested25.
  const pageLimit = kind === 'schemes' && !Object.hasOwn(data || {}, 'next_after') ? 50 : 25;
  if (!Array.isArray(records) || records.length > pageLimit || records.some(item => !item || typeof item.id !== 'string' || !item.id)) bad();
  let next = null;
  if (kind !== 'bounties') {
    if (data.next_after != null && (typeof data.next_after !== 'string' || !data.next_after || data.next_after.length > 768)) bad();
    if (data.next_after) next = activityFirstPath(kind) + '&after=' + encodeURIComponent(data.next_after);
    if (kind === 'notes' || kind === 'proposals') {
      if (records.some(note => typeof activityNoteRevision(note)?.content?.title !== 'string')) bad();
      // Retain only fields needed by this summary list, even if an old server
      // ignores summary=true. Full bodies, private attachments and evidence are
      // fetched by the existing reader only when explicitly opened.
      records = records.filter(note => kind !== 'notes' || activityNoteType(note) !== 'Proposed scheme').map(note => {
        const revision = activityNoteRevision(note), content = revision.content;
        return {id: note.id, number: note.number, revision: note.revision, created_at: note.created_at,
          publication_status: note.publication_status, proposal_revision: note.proposal_revision && {
            requests: (note.proposal_revision.requests || []).map(request => ({kind: request.kind}))},
          revisions: [{revision: revision.revision, created_at: revision.created_at,
            requests: (revision.requests || []).map(request => ({kind: request.kind})),
            content: {title: content.title, claim: typeof content.claim === 'string' ? content.claim : '',
              tags: Array.isArray(content.tags) ? content.tags.filter(tag => typeof tag === 'string') : []}}]};
      });
    }
  } else {
    const pagination = data.pagination, offset = Number(new URL(path, window.location.href).searchParams.get('offset'));
    if (!pagination || pagination.offset !== offset || pagination.limit !== 25 || typeof pagination.has_more !== 'boolean' ||
        records.some(task => typeof task.title !== 'string')) bad();
    if (pagination.has_more) next = '/api/bounties?' + new URLSearchParams({status: 'mine', sort: 'concrete', offset: String(offset + 25), limit: '25'});
    records = records.map(task => ({id: task.id, title: task.title, summary: task.summary,
      status: task.status, owner: task.owner && {id: task.owner.id}, created_at: task.created_at, updated_at: task.updated_at,
      your_submission: task.your_submission && {id:task.your_submission.id,claim:task.your_submission.claim,
        status:task.your_submission.status,created_at:task.your_submission.created_at,note_title:task.your_submission.note_title}}));
  }
  if (next && !records.length) bad();
  return {path, records, next};
}
async function warmActivityPage(kind, path) {
  const key = activityPageKey(kind, path);
  if (cachedRead(key)) return 0;
  const epoch = readViewEpoch, account = state.user?.id;
  const response = await readAgain(key, path);
  if (!hasAccess() || epoch !== readViewEpoch || state.user?.id !== account) return 0;
  const page = activityCollectionPage(kind, response, path), bytes = warmBytes(response);
  if (bytes <= 500000) {
    rememberRead(key, page);
    // Consume this just-warmed result once, as other browse warmups do. Keep
    // only projected summaries here as well, never the raw note response.
    warmedReads.set(key, {at: Date.now(), data: kind === 'bounties' ?
      {bounties: page.records, pagination: response.pagination} :
      {[kind === 'schemes' ? 'submissions' : 'notes']: page.records,
        ...(kind === 'schemes' && !Object.hasOwn(response, 'next_after') ? {} : {next_after: response.next_after || null})}});
  }
  return bytes;
}
function activityRowCopy(kind, record) {
  if (kind === 'schemes') {
    const scheme = availableReleases().find(release => release.id === record.scheme_id && String(release.version) === String(record.scheme_version));
    const profile = scheme?.profiles?.find(profile => profileId(profile) === record.profile_id);
    const name = record.scheme_name || scheme?.name || state.schemes.find(release => release.id === record.scheme_id)?.name || record.scheme_id;
    return {title: `${name || 'Scheme'} (${profile ? profileLabel(profile, scheme) : recordProfileLabel(record)})`,
      meta: utcDate(record.received_at), summary: record.method_name || 'Submitted method',
      status: record.status === 'correct' ? 'Recovered' : 'Incorrect'};
  }
  if (kind === 'notes' || kind === 'proposals') {
    const revision = activityNoteRevision(record), type = kind === 'proposals' ? 'Proposed scheme' : activityNoteType(record);
    return {title: revision.content.title, meta: (type === 'Proposed scheme' ? '' : type + ' · ') +
        'Revision ' + record.revision + ' · ' + utcDate(revision.created_at || record.created_at),
      summary: revision.content.claim, tags: revision.content.tags, proposal: type === 'Proposed scheme',
      status: ({approved: 'Published', accepted: 'Published', submitted: 'Publish request pending', private: 'Private',
        cancelled: 'Publish request cancelled', changes_requested: 'Changes requested', rejected: 'Not published', withdrawn: 'Withdrawn'})[record.publication_status] || 'Private',
      href: '#notebook?' + new URLSearchParams({note: record.id, revision: String(record.revision)}), action: 'Read note'};
  }
  const ownSolution = record.owner?.id !== state.user?.id ? record.your_submission : null;
  const solutionStatus = ownSolution && ((['completed','closed','cancelled'].includes(record.status) && ['pending','qualified','partial'].includes(ownSolution.status))
    ? ownSolution.status === 'qualified' ? 'Approved, no award' : 'Not reviewed'
    : ({pending:'Awaiting review',partial:'Awaiting review',qualified:'Previously approved',declined:'Not accepted',awarded:'Awarded'})[ownSolution.status]);
  return {title: ownSolution ? ownSolution.note_title || 'Submitted solution' : record.title,
    meta: (ownSolution ? 'You submitted a solution · Bounty: ' + record.title : 'Proposed by you') +
      ' · ' + utcDate(ownSolution?.created_at || record.updated_at || record.created_at), summary: record.summary,
    status: solutionStatus || ({pending: 'Awaiting review', submitted: 'Awaiting review', changes_requested: 'Changes requested', open: 'Active',
      under_review: 'Under assessment', frozen: 'Under assessment', completed: 'Completed', closed: 'Closed',
      rejected: 'Not accepted', declined: 'Not accepted', withdrawn: 'Withdrawn', cancelled: 'Cancelled', draft: 'Draft'})[record.status] || 'Draft',
    href: '#bounties?' + new URLSearchParams({status: ownSolution ? 'solutions' : 'mine', bounty: record.id,
      ...(ownSolution ? {detail:'contributions'} : {})}), action: ownSolution ? 'View your solution' : 'View bounty'};
}
function paintActivityPage(kind, key, page) {
  const target = activityTarget(kind), focused = document.activeElement?.closest('.activity-item');
  const focusedId = focused?.dataset.activityId;
  const focusAction = document.activeElement?.dataset.activityAction;
  const trigger = dialogTriggers.get(recoveryDialog), triggerId = trigger?.closest('.activity-item')?.dataset.activityId;
  target.querySelector('.activity-read-error')?.remove();
  paintRead(key, target, page, data => {
    if (!data.records.length) return showEmpty(target, kind === 'schemes' ? 'No submissions yet.' : kind === 'notes' ? 'No notes yet.' : kind === 'proposals' ? 'No scheme proposals yet.' : 'No bounty activity yet.');
    target.replaceChildren(...data.records.map(record => {
      const copy = activityRowCopy(kind, record), row = node('article', undefined, 'activity-item'); row.dataset.activityId = record.id;
      const heading = node('div', undefined, 'activity-row-heading'), toggle = node(kind === 'schemes' ? 'button' : 'a', undefined, 'activity-toggle');
      if (kind === 'schemes') toggle.type = 'button';
      const labels = node('span', undefined, 'history-item-copy'), title = node('span', undefined, 'activity-item-heading');
      title.append(node('span', copy.title, 'history-item-title'));
      if (copy.proposal) title.append(node('span', 'Proposed scheme', 'status-tag activity-scheme-tag'));
      labels.append(title, node('span', copy.meta, 'history-item-meta'));
      toggle.dataset.activityAction = 'open'; toggle.append(labels);
      if (kind !== 'schemes') toggle.href = copy.href;
      else {
        toggle.dataset.submissionId = record.id; toggle.setAttribute('aria-haspopup', 'dialog');
        toggle.addEventListener('click', () => openSubmissionDetails(record.id, toggle));
      }
      heading.append(toggle);
      if (kind === 'notes' || kind === 'proposals') {
        if (copy.status !== 'Published') {
          const status = node('span', copy.status, 'activity-note-state');
          status.dataset.publicationStatus = record.publication_status; heading.append(status);
        }
      } else heading.append(node('span', copy.status, 'status-tag' + (copy.status === 'Incorrect' ? ' error-tag' : '')));
      row.append(heading); return row;
    }));
  });
  const replacement = (id, action) => {
    const row = [...target.querySelectorAll('.activity-item')].find(item => item.dataset.activityId === id);
    return row?.querySelector(action === 'detail' ? '.activity-detail' : '.activity-toggle') || row?.querySelector('.activity-toggle') || activityFocusTarget();
  };
  if (focused && !focused.isConnected && !recoveryDialog.open) replacement(focusedId, focusAction).focus({preventScroll: true});
  if (triggerId && !trigger.isConnected) dialogTriggers.set(recoveryDialog, replacement(triggerId, 'detail'));
}
function paintActivityPages(busy = false, kind = activityKind) {
  const prefix = kind === 'proposals' ? '#activity-proposals-' : '#activity-';
  const paging = activityPageState(kind), select = $(prefix + 'page-select');
  const values = [...select.querySelectorAll('option')];
  if (values.length !== paging.paths.length) {
    select.replaceChildren(...paging.paths.map((path, index) => {const option = node('option', 'Page ' + (index + 1)); option.value = String(index); return option;}));
  }
  select.value = String(paging.index); select.disabled = busy || paging.paths.length < 2;
  $(prefix + 'pagination').hidden = paging.paths.length < 2;
  $(prefix + 'previous').disabled = busy || paging.index === 0;
  $(prefix + 'next').disabled = busy || !paging.paths[paging.index + 1];
}
async function showActivity() {
  if (!hasAccess() || !state.user || state.screen !== 'activity') return;
  const requested = new URLSearchParams(window.location.hash.split('?')[1] || '').get('kind');
  if (['schemes', 'notes', 'bounties'].includes(requested)) activityKind = requested;
  if (activityKind === 'bounties' && !bountyFeatureAvailable()) activityKind = 'schemes';
  for (const kind of ['schemes', 'notes', 'bounties']) {
    $('#activity-' + kind + '-section').hidden = kind !== activityKind;
    $('#activity-tab-' + kind).setAttribute('aria-pressed', String(kind === activityKind));
  }
  $('#activity-tab-bounties').hidden = !bountyFeatureAvailable();
  $('#activity-proposals-section').hidden = activityKind !== 'schemes';
  await Promise.all([loadActivityPage(activityKind), ...(activityKind === 'schemes' ? [loadActivityPage('proposals')] : [])]);
}
async function loadActivityPage(kind) {
  if (!hasAccess() || !state.user || !activityVisible(kind)) return;
  const paging = activityPageState(kind), path = paging.paths[paging.index], key = activityPageKey(kind, path);
  const request = state.historyRequest, token = {}, account = state.user.id, epoch = readViewEpoch;
  activityRequests.set(kind, token);
  const current = () => hasAccess() && state.user?.id === account && epoch === readViewEpoch && request === state.historyRequest &&
    activityVisible(kind) && activityRequests.get(kind) === token;
  const target = activityTarget(kind), cached = cachedRead(key);
  const paint = page => {
    // Changed first-page cursors retire the old continuation; never mix pages
    // from different note snapshots, or follow a repeated server cursor.
    const next = page.next && !paging.paths.slice(0, paging.index + 1).includes(page.next) ? page.next : null;
    if (paging.paths[paging.index + 1] !== next) paging.paths.splice(paging.index + 1, Infinity, ...(next ? [next] : []));
    paintActivityPage(kind, key, page); target.style.minHeight = ''; paintActivityPages(false,kind);
  };
  if (cached) paint(cached);
  else {
    if (document.activeElement?.closest('.activity-list') === target && !recoveryDialog.open) activityFocusTarget().focus({preventScroll: true});
    const trigger = dialogTriggers.get(recoveryDialog);
    if (trigger?.closest('.activity-list') === target) dialogTriggers.set(recoveryDialog, activityFocusTarget());
    // Preserve the outgoing page's height during a cold request so pagination
    // near the bottom cannot clamp the viewport to a four-row placeholder.
    // Release it on arrival: a short final page must not keep empty padding.
    const height = target.getBoundingClientRect?.().height || 0;
    if (height) target.style.minHeight = height + 'px';
    target.replaceChildren(historyPreview(kind)); paintActivityPages(true,kind);
  }
  target.setAttribute('aria-busy', 'true'); $('#refresh-activity').disabled = true;
  try {
    const page = activityCollectionPage(kind, await readAgain(key, path), path);
    if (!current()) return;
    rememberRead(key, page); paint(page); scheduleBrowseWarmup();
  } catch (error) {
    if (!current()) return;
    const retry = () => { if (error.status === 422) activityPages.delete(kind); return loadActivityPage(kind); };
    if (cached && !forbiddenRead(error)) {
      target.querySelector('.activity-read-error')?.remove();
      const notice = node('div', undefined, 'activity-read-error'); showInlineError(notice, error.message, retry); target.append(notice);
    } else readRefreshError(key, target, error, retry, null);
  } finally {
    if (current()) {target.style.minHeight = ''; target.setAttribute('aria-busy', 'false'); $('#refresh-activity').disabled = false; paintActivityPages(false,kind);}
  }
}
function selectActivityPage(index, kind = activityKind) {
  if (!activityVisible(kind)) return;
  const paging = activityPageState(kind);
  if (!Number.isInteger(index) || index < 0 || index >= paging.paths.length || index === paging.index) return;
  paging.index = index; resetNavigationScroll(); void loadActivityPage(kind);
}
async function copyInstance() {
  if (!state.challenge) return;
  const id = state.challenge.id;
  const accountId = state.user?.id, owner = liveGuide;
  $('#copy-instance').disabled = true;
  try {
    // Copy and Download must use the same authoritative challenge contract.
    const payload = await api('/api/challenges/' + encodeURIComponent(id) + '/download', undefined, {raw: true});
    if (state.challenge?.id !== id || state.user?.id !== accountId) return;
    try { await navigator.clipboard.writeText(payload); toast('Challenge JSON copied. It contains the same information as the download.'); if (liveGuide === owner && owner?.kind === 'challenge') completeGuideTools(owner,'manual'); }
    catch {
      toast('Clipboard access is unavailable. Use Download challenge JSON to save the same information.');
    }
  } catch (error) { toast('The challenge could not be copied. ' + error.message); }
  finally { $('#copy-instance').disabled = false; }
}

function chooseInstanceSize() {
  const scheme = selectedScheme();
  if (!$('#profile-select').value.trim()) {
    setError('#profile-error', '');
    return;
  }
  const size = Number($('#profile-select').value);
  const profile = Number.isInteger(size) && scheme?.profiles?.find(item => instanceSize(item) === size);
  if (profile) {
    setError('#profile-error', '');
    // A blur after Enter can emit change again. Keep the current buttons in
    // place so that a pointer or keyboard focus moving to the rail is retained.
    if (profileId(profile) === profileId()) {
      $('#profile-select').value = '';
      return;
    }
    navigate(schemeRoute(scheme, profile, state.view));
  }
  else setError('#profile-error', `Choose a published integer level from ${$('#profile-select').min} to ${$('#profile-select').max}.`);
}
function stepInstanceSize(direction) {
  const scheme = selectedScheme();
  const profiles = orderedProfiles(scheme);
  const position = stagePosition(state.profile);
  const profile = direction > 0 ? profiles.find(profile => stagePosition(profile) > position) : profiles.findLast(profile => stagePosition(profile) < position);
  if (profile) navigate(schemeRoute(scheme, profile, state.view));
}
function sliderProfile() {
  const profiles = orderedProfiles(selectedScheme());
  const index = Number($('#size-slider').value);
  return Number.isInteger(index) ? profiles[index] : null;
}
$('#size-slider').addEventListener('input', () => {
  const profile = sliderProfile();
  if (!profile) return;
  renderProfiles(profile);
});
$('#size-slider').addEventListener('pointercancel', () => renderProfiles());
$('#size-slider').addEventListener('change', () => {
  const profile = sliderProfile();
  if (!profile) return renderProfiles();
  navigate(schemeRoute(selectedScheme(), profile, state.view));
});
$('#profile-select').addEventListener('change', chooseInstanceSize);
$('#profile-select').addEventListener('keydown', event => {
  if (event.key === 'Enter') { event.preventDefault(); chooseInstanceSize(); }
});
$('#jump-size').addEventListener('click', chooseInstanceSize);
$('#previous-size').addEventListener('click', () => stepInstanceSize(-1));
$('#next-size').addEventListener('click', () => stepInstanceSize(1));
$('#advance-size').addEventListener('click', () => {
  const scheme = selectedScheme();
  const frontier = scheme?.profiles?.find(profile => profileId(profile) === scheme.next_profile_id);
  if (frontier) navigate(schemeRoute(scheme, frontier, state.view));
});
$('#issue-button').addEventListener('click', () => issueChallenge());
$('#retry-challenge').addEventListener('click', () => loadChallenge({retry: true}));
$('#auth-button').addEventListener('click', () => openAuth($('#auth-button')));
$('#login-mode').addEventListener('click', () => setAuthMode('login'));
$('#register-mode').addEventListener('click', () => setAuthMode('register'));
$('#logout-button').addEventListener('click', logout);
$('#account-button').addEventListener('click', () => { if (hasAccess() && state.user) navigateTop(personRoute(state.user.handle)); });
$('#participant-invitation-form').addEventListener('submit', sendParticipantInvitation);
$('#invitations-refresh').addEventListener('click', loadAccessPortal);
$('#invitations-previous').addEventListener('click', () => { participantInvitations.offset = Math.max(0, participantInvitations.offset - 20); void loadParticipantInvitations(); });
$('#invitations-next').addEventListener('click', () => { if (participantInvitations.next != null) { participantInvitations.offset = participantInvitations.next; void loadParticipantInvitations(); } });
$('#access-request-join').addEventListener('click', event => { event.preventDefault(); navigateTop('#request-to-join'); openJoinRequest(); });
$('#join-request-form').addEventListener('submit', submitJoinApplication);
$('#join-request-verification').addEventListener('submit', verifyJoinApplication);
$('#join-request-resend').addEventListener('click', resendJoinApplication);
$('#join-request-close').addEventListener('click', () => { $('#join-request-dialog').close(); if (window.location.hash.split('?')[0] === '#request-to-join') { window.history.replaceState(null, '', '#home'); renderAccessGate(); } });
$('#join-request-dialog').addEventListener('cancel', () => { if (window.location.hash.split('?')[0] === '#request-to-join') window.history.replaceState(null, '', '#home'); });
$('#join-request-dialog').addEventListener('close', () => { if (window.location.hash.split('?')[0] === '#request-to-join') { window.history.replaceState(null, '', '#home'); if (!hasAccess()) renderAccessGate(); } });
$('#join-requests-filter').addEventListener('change', () => { joinRequestQueue.offset=0; setText('#join-requests-status',''); setError('#join-requests-error',''); void loadJoinRequests(); });
$('#join-requests-previous').addEventListener('click', () => { joinRequestQueue.offset=Math.max(0,joinRequestQueue.offset-20); setText('#join-requests-status',''); void loadJoinRequests(0); });
$('#join-requests-next').addEventListener('click', () => { if (joinRequestQueue.next != null) { joinRequestQueue.offset=joinRequestQueue.next; setText('#join-requests-status',''); void loadJoinRequests(0); } });
function searchModerationAccounts() { const params=new URLSearchParams({section:'accounts',q:$('#moderation-search').value.trim().replace(/^@/,''),status:$('#moderation-filter').value||'current'});navigateTop('#reviews?'+params); }
$('#moderation-search-form').addEventListener('submit',event=>{event.preventDefault();searchModerationAccounts();});
$('#moderation-filter').addEventListener('change',searchModerationAccounts);
$('#moderation-previous').addEventListener('click',()=>{moderationAccounts.offset=Math.max(0,moderationAccounts.offset-10);void loadModerationAccounts(true);});
$('#moderation-next').addEventListener('click',()=>{if(moderationAccounts.next!=null){moderationAccounts.offset=moderationAccounts.next;void loadModerationAccounts(true);}});
$('#open-submission').addEventListener('click', openSubmission);
$('#upload-recovery').addEventListener('click', () => $('#recovery-file').click());
$('#download-recovery-template').addEventListener('click', downloadRecoveryTemplate);
$('#recovery-file').addEventListener('change', async () => {
  const file = $('#recovery-file').files?.[0];
  $('#recovery-file').value = '';
  if (file) await importRecoveryFile(file);
});
$('#copy-instance').addEventListener('click', copyInstance);
$('#copy-agent-instructions').addEventListener('click', copyAgentInstructions);
$('#copy-challenge-agent').addEventListener('click', copyAgentInstructions);
$('#close-agent-instructions').addEventListener('click', resetAgentInstructions);
$('#agent-instructions').addEventListener('toggle', event => {
  if (event.newState === 'closed' && !$('#agent-instructions').hidden) resetAgentInstructions();
});
$('#use-agent').addEventListener('click', toggleAgentInstructions);
$('#method-select').addEventListener('change', updateMethodFields);
$('#refresh-leaderboard').addEventListener('click', refreshLeaderboard);
$('#history-button').addEventListener('click', () => navigateTop('#activity'));
$('#refresh-activity').addEventListener('click', showActivity);
for (const kind of ['schemes', 'bounties', 'notes']) $('#activity-tab-' + kind).addEventListener('click', () => {
  if (kind !== activityKind) window.location.hash = '#activity?kind=' + kind;
});
$('#activity-previous').addEventListener('click', () => selectActivityPage(activityPageState(activityKind).index - 1));
$('#activity-next').addEventListener('click', () => selectActivityPage(activityPageState(activityKind).index + 1));
$('#activity-page-select').addEventListener('change', event => selectActivityPage(Number(event.target.value)));
$('#activity-proposals-previous').addEventListener('click', () => selectActivityPage(activityPageState('proposals').index - 1,'proposals'));
$('#activity-proposals-next').addEventListener('click', () => selectActivityPage(activityPageState('proposals').index + 1,'proposals'));
$('#activity-proposals-page-select').addEventListener('change', event => selectActivityPage(Number(event.target.value),'proposals'));
$('#retry-button').addEventListener('click', () => state.ready ? synchronizeSession() : initialize());
$('#refresh-catalogue').addEventListener('click', async () => {
  $('#refresh-catalogue').disabled = true;
  try { if (await refreshProfiles() !== false) globalError(''); }
  catch (error) { globalError(error.message); }
  finally { $('#refresh-catalogue').disabled = false; }
});
$('.skip-link').addEventListener('click', event => {
  event.preventDefault();
  const target = $(workspaceSelector(state.screen));
  target.focus({preventScroll:true});
  resetNavigationScroll();
});
document.addEventListener('visibilitychange', () => { if (!document.hidden) void synchronizeSession().finally(scheduleBrowseWarmup); });
window.addEventListener('online', synchronizeSession);
let preparedHistoryRoute = null;
window.addEventListener('popstate', () => {
  preparedHistoryRoute = null;
  if (window.history.state?.crucibleRoute !== window.location.hash) return;
  // Native scroll restoration follows popstate, before hashchange. Reveal the
  // cached destination now so its saved position is not clamped by the short
  // page being left. Keep the browser's per-entry restoration in charge.
  applyRoute(true);
  preparedHistoryRoute = window.location.hash;
});
window.addEventListener('hashchange', event => {
  const prepared = preparedHistoryRoute === window.location.hash;
  const returning = prepared || window.history.state?.crucibleRoute === window.location.hash;
  preparedHistoryRoute = null;
  markHistoryRoute();
  if (!prepared) applyRoute(true);
  if (!returning) resetNavigationScroll({destination:window.location.hash,source:event.oldURL ? new URL(event.oldURL).hash : null});
});
document.addEventListener('click', event => {
  if (event.defaultPrevented || event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
  const link = event.target.closest?.('a[href]');
  if (!link || link.hasAttribute?.('download') || link.getAttribute('target') === '_blank') return;
  let url; try { url = new URL(link.href,window.location.href); } catch { return; }
  if (url.origin === siteOrigin() && url.pathname === window.location.pathname && url.search === window.location.search && url.hash) {
    event.preventDefault(); navigateTop(url.hash);
  }
});


// A proposal is a description for review. No uploaded instructions or links run.
const PROPOSAL_AGENT_UI = {
  draft: {button: '#proposal-use-agent', panel: '#proposal-agent-instructions', text: '#proposal-agent-text', followup: '#proposal-agent-followup', copy: '#copy-proposal-agent'},
  revision: {button: '#proposal-revise-agent', panel: '#proposal-revise-agent-instructions', text: '#proposal-revise-agent-text', followup: '#proposal-revise-agent-followup', copy: '#copy-proposal-revise-agent'}
};
function proposalAgentTarget(kind) {
  if (state.screen !== 'propose') return null;
  let record = null;
  if (kind === 'revision') {
    record = proposals.agentRevision;
    if (!state.user || !record || proposals.detailId !== record.id) return null;
  } else {
    if (proposals.detailId || proposals.reviewMode || proposals.pending || proposals.submitting) return null;
    if (proposals.revisingId) {
      record = proposals.revisionBase;
      if (!state.user || !record || record.id !== proposals.revisingId) return null;
    }
  }
  return {record, key: JSON.stringify([state.user?.id || null, record?.id || 'new', record?.revision || null, record?.content_sha256 || null])};
}
function proposalAgentPrompt(record) {
  const origin = siteOrigin();
  const base = record ? `\nProposal: ${origin}/#propose?proposal=${encodeURIComponent(record.id)}\nExpected base: revision ${record.revision}, content SHA-256 ${record.content_sha256}. If the fetched revision or hash differs, show me the change before editing.\n` : '\n';
  return `${record ? 'Help me revise my KEM proposal' : 'Help me prepare a new KEM proposal'} for Crucible.\n\nRead the proposal guide: ${origin}/api/protocol/proposal-guide?note=true\nFollow the current agent workflow: ${origin}/api/agent/pipeline\n${base}Keep my authored note and its specification together; state unknowns. An implementation PR is optional. Show me the draft first. Only submit for publication and review when I ask. Return the note link and review link from the receipt.`;
}
function resetProposalAgentInstructions(kind = null) {
  for (const name of kind ? [kind] : Object.keys(PROPOSAL_AGENT_UI)) {
    const ui = PROPOSAL_AGENT_UI[name];
    proposals.agentKeys[name] = null;
    $(ui.panel).hidden = true;
    $(ui.button).setAttribute('aria-expanded', 'false');
    setText(ui.text, ''); setText(ui.followup, '');
  }
}
function renderProposalAgentControls() {
  for (const [kind, ui] of Object.entries(PROPOSAL_AGENT_UI)) {
    const target = proposalAgentTarget(kind);
    $(ui.button).disabled = !target;
    if (kind === 'revision') $(ui.button).hidden = !target;
    if (proposals.agentKeys[kind] && proposals.agentKeys[kind] !== target?.key) resetProposalAgentInstructions(kind);
  }
  setText('#proposal-use-agent','Work with an agent');
}
function showProposalAgentInstructions(kind) {
  const target = proposalAgentTarget(kind);
  if (!target) return;
  const ui = PROPOSAL_AGENT_UI[kind];
  proposals.agentKeys[kind] = target.key;
  setText(ui.text, proposalAgentPrompt(target.record));
  setText(ui.followup, target.record ? `“Update my Crucible proposal ${target.record.id} using the reviewer feedback.”` : '“Help me prepare a new KEM proposal for Crucible.”');
  $(ui.panel).hidden = false;
  $(ui.button).setAttribute('aria-expanded', 'true');
}
async function copyProposalAgentInstructions(kind) {
  const target = proposalAgentTarget(kind);
  if (!target) return;
  const ui = PROPOSAL_AGENT_UI[kind];
  $(ui.copy).disabled = true;
  const current = () => proposalAgentTarget(kind)?.key === target.key && proposals.agentKeys[kind] === target.key;
  try {
    await navigator.clipboard.writeText(proposalAgentPrompt(target.record));
    if (current()) { setText(ui.copy,'Copied'); setTimeout(() => { if (current()) setText(ui.copy,'Copy prompt'); },2200); }
  } catch {
    if (current()) { showProposalAgentInstructions(kind); const pre = $(ui.text); pre.focus?.(); const selection = window.getSelection?.(); if (selection && document.createRange) { const range = document.createRange(); range.selectNodeContents(pre); selection.removeAllRanges(); selection.addRange(range); } toast('Select the prompt and copy it.'); }
  } finally { $(ui.copy).disabled = false; }
}
const SPECIFICATION_LABELS = {
  setup: 'Setup', keygen: 'Key generation', encapsulate: 'Encapsulation', decapsulate: 'Decapsulation',
  tier_meaning: 'Meaning of a level', supported_tiers: 'Supported levels', mapping: 'Parameter mapping',
  distribution: 'Sampling distribution', reuse: 'Parameter reuse', public_key: 'Public key', private_key: 'Private key',
  ciphertext: 'Ciphertext', shared_secret: 'Shared secret', shared_secret_bytes: 'Shared-secret bytes',
  kind: 'Claim type', failure_bound: 'Failure bound', argument: 'Argument', scope: 'Scope', evidence: 'Evidence',
  policy_id: 'Common correctness policy', failure_bound_exponent: 'Failure probability at most 2 to the negative exponent',
  notion: 'Security notion', model: 'Attack model', claim: 'Claim', assumptions: 'Assumptions',
  url: 'URL', sha256: 'SHA-256', runtime: 'Runtime', entrypoint: 'Entry point',
  parameter_progression: 'Parameter progression', cost_tradeoff: 'Resource costs', fixed_correctness: 'Common correctness requirement',
  endpoint_status: 'Endpoint status', endpoint_target: 'Endpoint target', endpoint_evidence: 'Endpoint evidence', intermediate_steps: 'Intermediate steps', parameter_selection: 'Parameter selection',
  objective: 'Cost objective', constraints: 'Fixed constraints', security_model: 'Security and cost model',
  statement: 'Mathematical statement', conditions: 'Conditions', configuration_coverage: 'Configuration coverage', derivation: 'Derivation',
  search_domain: 'Candidate search domain', comparison_evidence: 'Candidate comparison evidence', tradeoffs_and_uncertainty: 'Tradeoffs and uncertainty'
};
function proposalError(error) {
  setError('#proposal-error', error?.message || '');
  const list = $('#proposal-field-errors');
  list.replaceChildren();
  for (const item of (error?.fieldErrors || []).slice(0, 30)) list.append(node('li', item.path + ': ' + item.message));
  list.hidden = !list.childElementCount;
}
function proposalStatus(message) {
  setText('#proposal-status', message);
  $('#proposal-status').hidden = !message;
}
function validSpecification(spec) {
  const object = value => value && typeof value === 'object' && !Array.isArray(value);
  return object(spec) && spec.format === 'crucible-kem-spec-v1' &&
    typeof spec.name === 'string' && typeof spec.version === 'string' && typeof spec.summary === 'string' &&
    ['algorithms', 'parameters', 'encoding', 'correctness', 'security'].every(key => object(spec[key])) &&
    Array.isArray(spec.references);
}
function validProposal(record, id = null) {
  return record && typeof record.id === 'string' && /^[A-Za-z0-9_-]{1,100}$/.test(record.id) &&
    (!id || record.id === id) && ['submitted', 'changes_requested', 'declined', 'approved'].includes(record.status) &&
    Number.isSafeInteger(record.revision) && record.revision > 0 && Number.isFinite(record.created_at) &&
    typeof record.content_sha256 === 'string' && /^[a-f0-9]{64}$/.test(record.content_sha256) && validSpecification(record.specification);
}
function hasProposalTierDesign(spec) {
  const plan = spec.tier_design;
  return plan && typeof plan === 'object' && !Array.isArray(plan) &&
    ['supported-estimate', 'provisional', 'unestimated'].includes(plan.endpoint_status) &&
    ['parameter_progression', 'cost_tradeoff', 'fixed_correctness', 'endpoint_target', 'endpoint_evidence', 'intermediate_steps']
      .every(key => typeof plan[key] === 'string' && plan[key].trim());
}
function hasProposalParameterSelection(spec) {
  const plan = spec.tier_design?.parameter_selection;
  return plan && typeof plan === 'object' && !Array.isArray(plan) &&
    ['objective', 'constraints', 'security_model', 'search_domain', 'comparison_evidence', 'tradeoffs_and_uncertainty']
      .every(key => typeof plan[key] === 'string' && plan[key].trim());
}
function proposalStatusLabel(status) {
  return {submitted: 'Review pending', changes_requested: 'Changes requested', declined: 'Declined', approved: 'Approved'}[status] || status;
}
function previewValue(key, value) {
  if (value === null || value === undefined) return key === 'shared_secret_bytes' ? 'See shared-secret encoding' : 'Not provided';
  if (key === 'endpoint_status') return {'supported-estimate': 'Supported estimate', provisional: 'Provisional', unestimated: 'Unestimated'}[value] || String(value);
  if (key === 'kind' && ['mathematical-proof', 'analytical-bound', 'model-based-analysis', 'conjectural-claim'].includes(value)) return {'mathematical-proof': 'Mathematical proof', 'analytical-bound': 'Analytical bound', 'model-based-analysis': 'Model-based analysis', 'conjectural-claim': 'Conjectural claim'}[value];
  if (key === 'supported_tiers' && value && typeof value === 'object') {
    if (value.kind === 'range') return `${value.min}–${value.max} · step ${value.step}`;
    if (value.kind === 'list' && Array.isArray(value.values)) return value.values.join(', ');
  }
  return typeof value === 'object' ? JSON.stringify(value) : String(value);
}
function renderSpecification(target, spec) {
  target.replaceChildren(node('h2', spec.name), node('p', 'Version ' + spec.version, 'proposal-version'), node('p', spec.summary, 'proposal-summary'));
  for (const [key, label] of [['parameters', 'Parameters'], ['tier_design', 'Default progression'], ['algorithms', 'Algorithms'], ['encoding', 'Encoding'],
    ['correctness', 'Correctness claim'], ['security', 'Security claim'], ['implementation', 'Implementation']]) {
    const section = node('details', undefined, 'proposal-section');
    section.open = key === 'parameters';
    section.append(node('summary', label));
    const value = spec[key];
    if (value && typeof value === 'object' && !Array.isArray(value)) {
      const facts = node('dl', undefined, 'detail-list proposal-facts');
      for (const [field, content] of Object.entries(value)) {
        if (['parameter_selection', 'justification'].includes(field) && content && typeof content === 'object' && !Array.isArray(content)) {
          for (const [choice, description] of Object.entries(content)) addFact(facts,
            field === 'justification' && choice === 'kind' ? 'Justification type' : SPECIFICATION_LABELS[choice] || choice,
            previewValue(choice, description));
        } else addFact(facts, SPECIFICATION_LABELS[field] || field, previewValue(field, content));
      }
      section.append(facts);
    } else section.append(node('p', key === 'tier_design'
      ? 'Not provided in this revision. A default-progression plan is required before approval: reviewed configurations, faithful parameter scaling, resource costs, a common correctness bound, endpoint target and evidence or provisional status, and useful intermediate levels.'
      : 'Not provided. Implementation review is required before activation.', 'field-hint'));
    target.append(section);
  }
  if (spec.references.length) {
    const section = node('details', undefined, 'proposal-section');
    section.append(node('summary', 'References'));
    const list = node('ul');
    for (const reference of spec.references) {
      if (reference && typeof reference.title === 'string' && typeof reference.url === 'string') list.append(node('li', reference.title + ' · ' + reference.url));
    }
    section.append(list);
    target.append(section);
  }
}
function proposalPublicationReady() {
  const notice = $('#proposal-publication-notice'), confirm = $('#proposal-publication-confirm'), consent = $('#proposal-publication-consent');
  const retry = $('#proposal-publication-retry');
  if (!state.user || !proposals.specification) { notice.textContent = ''; confirm.hidden = retry.hidden = true; return false; }
  const owner = state.user.id;
  if (proposals.publicationPolicy?.owner !== owner) {
    const value = {owner, loading:true}; proposals.publicationPolicy = value; consent.checked = false;
    api('/api/notebook/publication-policy').then(policy => {
      if (!policy || !['disabled','automatic','shadow'].includes(policy.mode) ||
          policy.screening_required !== (policy.mode !== 'disabled') ||
          (policy.screening_required && (!/^[0-9a-f]{64}$/.test(policy.policy_id || '') || !policy.notice?.trim()))) throw Error('The publication notice could not be confirmed.');
      value.policy = policy;
    }).catch(error => { value.error = error.message; }).finally(() => {
      value.loading = false;
      if (proposals.publicationPolicy === value && state.user?.id === owner && proposalPageActive()) renderProposalDraft();
    });
  }
  const value = proposals.publicationPolicy, policy = value.policy;
  notice.textContent = value.loading ? 'Loading publication notice…' : value.error || policy?.notice || 'This revision will be submitted for publication and human scheme review.';
  retry.hidden = !value.error;
  confirm.hidden = !policy?.screening_required;
  consent.disabled = proposals.submitting || Boolean(proposals.pending);
  return Boolean(policy && (!policy.screening_required || consent.checked || proposals.pending));
}
function renderProposalDraft() {
  renderProposalAgentControls();
  const busy = proposals.validating || proposals.submitting;
  $('#upload-proposal').disabled = busy || Boolean(proposals.pending) || Boolean(proposals.revisingId && !proposals.revisionBase);
  $('#proposal-file').disabled = $('#upload-proposal').disabled;
  $('#proposal-review').hidden = !proposals.specification || Boolean(proposals.receipt);
  const publicationReady = proposalPublicationReady();
  $('#submit-proposal').disabled = busy || !proposals.specification || Boolean(state.user && !publicationReady);
  if (proposals.revisingId && !proposals.revisionBase) $('#submit-proposal').disabled = true;
  setText('#submit-proposal', proposals.submitting ? 'Submitting…' : !state.user ? 'Sign in to submit' : proposals.pending ? 'Retry submission' : 'Submit for publication and review');
  $('#proposal-sign-in').hidden = Boolean(state.user);
  $('#refresh-proposals').hidden = !state.user || (proposals.reviewMode && !state.canReviewProposals);
  if (proposals.receipt) {
    proposalStatus('Submitted for publication and review. ');
    const link = node('a', 'View your proposal', 'text-button');
    link.href = proposals.receipt.source_note?.url || '#propose?proposal=' + encodeURIComponent(proposals.receipt.id);
    $('#proposal-status').append(link);
  }
}
function clearProposalDraft() {
  proposals.specification = null;
  proposals.digest = null;
  proposals.pending = null;
  proposals.publicationPolicy = null;
  proposals.receipt = null;
  $('#proposal-preview').replaceChildren();
  $('#proposal-file').value = '';
  proposalError(null);
  proposalStatus('');
}
function resetProposalAccount(previousId) {
  resetProposalAgentInstructions();
  proposals.validationRequest++;
  proposals.submitRequest++;
  proposals.listRequest++;
  proposals.detailRequest++;
  proposals.reviewRequest++;
  proposals.validating = false;
  proposals.submitting = false;
  proposals.listUser = null;
  proposals.notePageCount = 1;
  proposals.detailId = null;
  proposals.revisingId = null;
  proposals.revisionBase = null;
  proposals.reviewPending = null;
  proposals.reviewBusy = false;
  proposals.reviewDrafts.clear();
  clearProposalReview();
  $('#proposal-list').replaceChildren();
  $('#proposal-detail-content').replaceChildren();
  // A completed anonymous preview can survive sign-in; another account's work cannot.
  if (previousId != null) clearProposalDraft();
  else if (!proposals.specification) proposalStatus('');
  renderProposalDraft();
  if (state.screen === 'propose' && state.ready) enterProposalPage(new URLSearchParams(window.location.hash.split('?')[1] || ''), true);
}
function leaveProposalPage() {
  resetProposalAgentInstructions();
  proposals.validationRequest++;
  proposals.listRequest++;
  proposals.detailRequest++;
  if (proposals.validating) proposalStatus('Choose the file again to finish checking it.');
  proposals.validating = false;
  proposals.listUser = null;
  proposals.detailId = null;
  $('#proposal-detail-content').replaceChildren();
  $('#proposal-list').replaceChildren();
  clearProposalReview();
  renderProposalDraft();
}
function enterProposalPage(params, entering) {
  const id = params.get('proposal');
  const revise = id ? null : params.get('revise');
  const reviewMode = params.get('review') === '1';
  if (id || revise || reviewMode || params.get('agent') === '1') { proposalNoteEditorRequest++; proposalNoteEditor?.hide(); $('#proposal-write-note').disabled = false; }
  const detailPin = JSON.stringify(['proposal_revision','source_note','source_revision','source_sha256'].map(key => params.get(key)));
  const pinChanged = detailPin !== proposals.detailPin;
  proposals.detailPin = detailPin;
  const agentRouteKey = JSON.stringify([id, revise, reviewMode, detailPin]);
  if (proposals.agentRouteKey !== agentRouteKey) resetProposalAgentInstructions();
  proposals.agentRouteKey = agentRouteKey;
  const modeChanged = proposals.reviewMode !== reviewMode;
  proposals.reviewMode = reviewMode;
  if (!id && !reviewMode && proposals.pending && proposals.pending.revisionId !== revise) {
    navigate(proposals.pending.revisionId ? '#propose?revise=' + encodeURIComponent(proposals.pending.revisionId) : '#propose');
    proposalError(new Error('Retry the pending submission before starting another proposal or revision.'));
    return;
  }
  if (!id && !reviewMode && proposals.revisingId !== revise) {
    clearProposalDraft();
    proposals.revisingId = revise;
    proposals.revisionBase = null;
  }
  if ((id || reviewMode || revise !== proposals.revisingId) && proposals.validating) {
    proposals.validationRequest++;
    proposals.validating = false;
    proposalStatus('Choose the file again to finish checking it.');
  }
  $('#proposal-page-back').hidden = reviewMode;
  $('#proposal-context').hidden = reviewMode;
  const implementing = params.get('phase') === 'implementation';
  $('#proposal-detail-back').href = reviewMode ? reviewerRoute('schemes', implementing ? {phase:'implementation'} : {}) : '#propose';
  setText('#proposal-detail-back', reviewMode ? '← Proposals' : '← Propose a scheme');
  $('#proposal-workspace').classList.toggle('proposal-review-workspace', reviewMode);
  $('#proposal-draft').hidden = Boolean(id) || reviewMode;
  $('#proposal-detail').hidden = !id;
  $('#proposal-revision-context').hidden = !revise;
  $('#proposal-manual-tools').hidden = !revise && !proposals.pending;
  setText('#proposal-title', revise ? 'Revise your proposal' : reviewMode ? 'Scheme proposals' : 'Propose a scheme');
  setText('#proposal-history-title', reviewMode ? 'Review queue' : 'My proposals');
  renderProposalDraft();
  const listKey = JSON.stringify([state.user?.id, reviewMode]);
  if (entering || modeChanged || proposals.listUser !== listKey) loadProposals();
  if (id && (entering || pinChanged || proposals.detailId !== id)) loadProposalDetail(id);
  else if (revise && (entering || !proposals.revisionBase)) loadProposalRevision(revise);
  else if (!id && proposals.detailId) {
    proposals.detailRequest++;
    proposals.detailId = null;
    $('#proposal-detail-content').replaceChildren();
    clearProposalReview();
  }
  renderProposalAgentControls();
  if (params.get("agent") === "1" && !id && !reviewMode) showProposalAgentInstructions("draft");
}
async function importProposal(file) {
  if (!file || proposals.submitting || proposals.pending || state.screen !== 'propose') return;
  const request = ++proposals.validationRequest;
  const account = state.user?.id;
  clearProposalDraft();
  proposals.validating = true;
  proposalStatus('Checking the specification format…');
  renderProposalDraft();
  const current = () => request === proposals.validationRequest && account === state.user?.id && state.screen === 'propose' && !proposals.detailId && !proposals.reviewMode;
  try {
    if (!Number.isFinite(file.size) || file.size > PROPOSAL_FILE_MAX_BYTES) throw new Error('Choose a JSON specification no larger than 48 KiB.');
    const text = await file.text();
    if (!current()) return;
    if (new TextEncoder().encode(text).length > PROPOSAL_FILE_MAX_BYTES) throw new Error('Choose a JSON specification no larger than 48 KiB.');
    let specification;
    try { specification = JSON.parse(text.replace(/^\uFEFF/, '')); }
    catch { throw new Error('This file is not valid JSON. Fill in the downloadable template without Markdown code fences.'); }
    if (!specification || typeof specification !== 'object' || Array.isArray(specification)) throw new Error('The specification must be a JSON object.');
    const payload = {specification};
    if (new TextEncoder().encode(JSON.stringify(payload)).length > 64 * 1024) throw new Error('The specification’s JSON request is too large. Shorten it and upload again.');
    const result = await api('/api/protocol/proposals/validate', payload);
    if (!current()) return;
    if (result.validation?.status !== 'format-valid' || !validSpecification(result.specification) ||
        typeof result.content_sha256 !== 'string' || !/^[a-f0-9]{64}$/.test(result.content_sha256)) throw new Error('The format check returned an incomplete result. Upload the file again.');
    proposals.specification = result.specification;
    proposals.digest = result.content_sha256;
    renderSpecification($('#proposal-preview'), result.specification);
    proposalStatus('Format checked. Review the specification below before submitting.');
  } catch (error) {
    if (!current()) return;
    proposalError(error);
    proposalStatus('');
  } finally {
    if (request === proposals.validationRequest) {
      proposals.validating = false;
      renderProposalDraft();
    }
  }
}
async function submitProposal() {
  if (!proposals.specification || proposals.validating || proposals.submitting || state.screen !== 'propose' || proposals.detailId) return;
  if (!state.user) return openAuth($('#submit-proposal'));
  if (!proposalPublicationReady()) return;
  const account = state.user.id;
  const request = ++proposals.submitRequest;
  if (proposals.revisingId && !proposals.revisionBase) return;
  proposals.pending ||= {
    revisionId: proposals.revisingId,
    path: proposals.revisingId ? '/api/protocol/proposals/' + encodeURIComponent(proposals.revisingId) + '/revisions' : '/api/protocol/proposals',
    payload: {specification: proposals.specification, idempotency_key: crypto.randomUUID(),
      ...(proposals.publicationPolicy.policy.screening_required ? {screening_consent:true, screening_policy_id:proposals.publicationPolicy.policy.policy_id} : {}),
      ...(proposals.revisingId ? {expected_revision: proposals.revisionBase.revision, content_sha256: proposals.revisionBase.content_sha256} : {})}
  };
  const pending = proposals.pending;
  proposals.submitting = true;
  proposalError(null);
  proposalStatus('Submitting the reviewed specification…');
  renderProposalDraft();
  try {
    const result = await api(pending.path, pending.payload);
    if (request !== proposals.submitRequest || account !== state.user?.id) return;
    if (!validProposal(result.proposal, pending.revisionId) || result.proposal.content_sha256 !== proposals.digest ||
        (pending.revisionId && result.proposal.revision !== pending.payload.expected_revision + 1)) throw new Error('The submission receipt could not be confirmed.');
    proposals.receipt = result.proposal;
    if (pending.revisionId) {
      proposals.revisionBase = result.proposal;
      setText('#proposal-revision-context', `Revision ${result.proposal.revision} submitted. The earlier revision and reviews remain recorded.`);
    }
    proposals.pending = null;
    if (state.screen === 'propose') loadProposals();
  } catch (error) {
    if (request !== proposals.submitRequest || account !== state.user?.id) return;
    const uncertain = !error.status || error.status >= 500;
    if (!uncertain) proposals.pending = null;
    if (error.status === 422) proposals.publicationPolicy = null;
    proposalError(error);
    proposalStatus(uncertain ? 'The submission could not be confirmed. Retry to recover the same receipt; a retry will not create a second proposal.' : 'The proposal was not submitted. Review the error, then try again.');
  } finally {
    if (request === proposals.submitRequest) {
      proposals.submitting = false;
      renderProposalDraft();
    }
  }
}
async function loadProposals(cursor = null) {
  const request = ++proposals.listRequest;
  const account = state.user?.id;
  const reviewing = proposals.reviewMode;
  const after = reviewing && typeof cursor === 'string' ? cursor : null;
  proposals.listUser = JSON.stringify([account, reviewing]);
  const target = $('#proposal-list');
  if (!account) { target.replaceChildren(); return; }
  if (reviewing && !state.canReviewProposals) return showEmpty(target, 'The review queue is available to configured reviewers.');
  if (!after) setLoading(target, reviewing ? 'Loading the review queue…' : 'Loading your proposals…');
  $('#refresh-proposals').disabled = true;
  const current = () => request === proposals.listRequest && account === state.user?.id && proposalPageActive() && proposals.reviewMode === reviewing;
  try {
    const [result, savedNotes] = await Promise.all([
      api(reviewing ? '/api/protocol/review-queue' + (after ? '?' + new URLSearchParams({after}) : '') : '/api/me/protocol-proposals'),
      reviewing ? Promise.resolve(null) : api(activityFirstPath('proposals'))
    ]);
    if (!current()) return;
    if (!Array.isArray(result.proposals) || result.proposals.some(record => !validProposal(record))) throw new Error('Your proposals could not be loaded.');
    if (!after) target.replaceChildren();
    const notesPage = savedNotes && activityCollectionPage('proposals', savedNotes, activityFirstPath('proposals'));
    if (!result.proposals.length && !notesPage?.records.length && !after) return showEmpty(target, reviewing ? 'No proposals awaiting your review.' : 'No proposals yet. Save a proposal note to get started.');
    for (const record of result.proposals) {
      const link = node('a', undefined, 'proposal-list-entry');
      link.href = reviewing ? reviewerRoute('schemes', {proposal: record.id,proposal_revision:String(record.revision)}) : '#propose?proposal=' + encodeURIComponent(record.id);
      const progressStatus = window.CrucibleImplementation.status(record, 'scheme');
      const badge = node('span', record.review_available === false && record.status === 'submitted' ? 'Publication required' : window.CrucibleImplementation.label(progressStatus), 'proposal-list-state'); badge.dataset.status = progressStatus;
      const heading = node('span', undefined, 'proposal-list-heading'); heading.append(node('span', reviewing && record.source_note?.title || record.specification.name, 'proposal-list-name'), badge);
      link.append(heading, node('span', 'Revision ' + record.revision + (reviewing && record.author?.handle ? ' · ' + record.author.handle : '') + ' · ' + utcDate(record.source_note?.submitted_at ?? record.created_at), 'proposal-list-meta'));
      target.append(link);
    }
    if (notesPage) appendProposalNotes(target, notesPage, new Set(result.proposals.map(record => record.source_note?.id).filter(Boolean)), current);
    if (reviewing && typeof result.next_after === 'string' && /^[A-Za-z0-9_-]{1,100}$/.test(result.next_after)) {
      const more = node('button', 'Load more proposals', 'text-button');
      more.type = 'button';
      more.addEventListener('click', async () => { more.hidden = true; await loadProposals(result.next_after); });
      target.append(more);
    }
  } catch (error) { if (current()) showInlineError(target, error.message, loadProposals); }
  finally { if (request === proposals.listRequest) $('#refresh-proposals').disabled = false; }
}
function appendProposalNotes(target, page, submitted, current, pageNumber = 1) {
  for (const note of page.records) {
    if (submitted.has(note.id)) continue;
    submitted.add(note.id);
    const revision = activityNoteRevision(note), link = node('a', undefined, 'proposal-list-entry');
    link.href = '#notebook?' + new URLSearchParams({note:note.id, from:'propose'});
    const status = note.publication_status === 'private' || !note.publication_status ? 'Draft' : activityRowCopy('proposals', note).status;
    const badge = node('span', status, 'proposal-list-state'); badge.dataset.status = note.publication_status || 'private';
    const heading = node('span', undefined, 'proposal-list-heading');
    heading.append(node('span', revision.content.title, 'proposal-list-name'), badge);
    link.append(heading, node('span', 'Revision ' + note.revision + ' · ' + utcDate(revision.created_at || note.created_at), 'proposal-list-meta'));
    target.append(link);
  }
  if (page.next) {
    const more = node('button', 'Load more proposals', 'text-button'); more.type = 'button';
    const error = node('p', undefined, 'form-error'); error.setAttribute('role', 'alert');
    const loadMore = async () => {
      if (!current() || more.disabled) return;
      more.disabled = true; error.textContent = '';
      try {
        const data = await api(page.next);
        if (!current()) return;
        const next = activityCollectionPage('proposals', data, page.next);
        proposals.notePageCount = Math.max(proposals.notePageCount, pageNumber + 1);
        more.remove(); error.remove(); appendProposalNotes(target, next, submitted, current, pageNumber + 1);
      } catch (failure) { if (current()) { error.textContent = failure.message; more.disabled = false; } }
    };
    more.addEventListener('click', loadMore);
    target.append(more, error);
    // Restore only pages this account already expanded, through fresh authorized reads.
    if (pageNumber < proposals.notePageCount) void loadMore();
  } else proposals.notePageCount = pageNumber;
}
function schemeReviewRoute(revision, source) {
  const query = new URLSearchParams(window.location.hash.split('?')[1] || '');
  query.set('proposal_revision', String(revision));
  if (source?.id && Number.isSafeInteger(source.revision) && source.content_sha256) {
    query.set('source_note', source.id);
    query.set('source_revision', String(source.revision));
    query.set('source_sha256', source.content_sha256);
  }
  return '#reviews?' + query;
}
function pinDisplayedReview(record) {
  // A legacy URL can mean "latest" only until we know what was displayed.
  // Browser Back and a conflict refresh must stay with the material read.
  const previous = window.location.hash;
  if (!proposals.reviewMode || !previous.startsWith('#reviews?') || reviewSurface() !== 'scheme-detail') return;
  const canonical = schemeReviewRoute(record.revision, record.source_note);
  if (previous === canonical) return;
  const saved = window.history.state;
  window.history.replaceState(saved?.crucibleRoute === previous ? {...saved, crucibleRoute:canonical} : saved, '', canonical);
}
function archiveSchemeFeedback(target, record) {
  const draft = proposals.reviewDrafts.get(record.id);
  if (!draft || draft.key !== schemeReviewKey(record)) return;
  discardSchemeFeedback(record.id);
  if (!proposals.reviewMode || !state.canReviewProposals || record.retracted ||
      record.source_note?.deleted || record.review_available === false || (!draft.notes && !draft.evidence)) return;
  const copy = node('details', undefined, 'proposal-section');
  copy.append(node('summary','Your unsent feedback'),node('p',draft.notes,'proposal-summary'));
  if (draft.evidence) copy.append(node('p',draft.evidence,'proposal-summary'));
  target.append(copy);
}
function schemeSourceMatches(pin, revision) {
  if (!pin.has('source_note') && !pin.has('source_revision') && !pin.has('source_sha256')) return true;
  const source = revision.source_note;
  return source && source.id === pin.get('source_note') && String(source.revision) === pin.get('source_revision') &&
    source.content_sha256 === pin.get('source_sha256');
}
function proposalUnavailable(target, message, id) {
  const link = node('a', id ? 'View current submission' : 'Back to proposals', 'text-button');
  link.href = proposals.reviewMode ? reviewerRoute('schemes', id ? {proposal:id} : {}) :
    id ? '#propose?proposal=' + encodeURIComponent(id) : '#propose';
  target.replaceChildren(node('p', message, 'panel-footnote'), link);
}
async function loadProposalDetail(id) {
  const request = ++proposals.detailRequest;
  const pin = new URLSearchParams(window.location.hash.split('?')[1] || '');
  const account = state.user?.id;
  proposals.detailId = id;
  const target = $('#proposal-detail-content');
  target.replaceChildren();
  clearProposalReview();
  if (!account) return showEmpty(target, 'Sign in to view your submitted proposal.');
  if (!/^[A-Za-z0-9_-]{1,100}$/.test(id)) return showEmpty(target, 'This proposal link is invalid.');
  setLoading(target, 'Loading your submitted specification…');
  const current = () => request === proposals.detailRequest && account === state.user?.id && proposalPageActive() && proposals.detailId === id;
  try {
    const result = await api('/api/protocol/proposals/' + encodeURIComponent(id));
    if (!current()) return;
    if (!validProposal(result.proposal, id)) throw new Error('The proposal details could not be loaded.');
    const record = result.proposal;
    const number = pin.has('proposal_revision') ? Number(pin.get('proposal_revision')) : record.revision;
    if (!Number.isSafeInteger(number) || number < 1 || number > record.revision)
      return proposalUnavailable(target, 'This proposal revision is unavailable.', id);
    if (number !== record.revision) {
      // Scheme admissions keep one ID across submissions. A historical link
      // never opens a form for a newer submission with the same ID.
      let page = result;
      if (!page.revisions?.some(rev => rev.revision === number)) {
        page = await api('/api/protocol/proposals/' + encodeURIComponent(id) + '/revisions?' +
          new URLSearchParams({before_revision:String(number + 1), limit:'1'}));
        if (!current()) return;
      }
      const prior = page.revisions?.find(rev => rev.revision === number);
      if (!prior || !schemeSourceMatches(pin, prior)) return proposalUnavailable(target, 'This proposal revision is unavailable.', id);
      pinDisplayedReview(prior);
      const reviewed = page.reviews?.find(item => item.revision === number && item.content_sha256 === prior.content_sha256);
      proposalUnavailable(target, 'Revision ' + number + ' · ' + utcDate(prior.created_at) + ' · A newer submission is available.', id);
      target.prepend(node('h3', prior.specification.name));
      if (!record.retracted) archiveSchemeFeedback(target, {...prior, id});
      if (reviewed) {
        target.append(node('h4',proposalStatusLabel(reviewed.decision)), node('p',reviewed.notes,'proposal-summary'));
        if (reviewed.evidence) target.append(node('h4','Evidence'),node('p',reviewed.evidence,'proposal-summary'));
      } else target.append(node('p','This revision was superseded before a decision was recorded.','panel-footnote'));
      if (prior.source_note?.id && !prior.source_note.deleted) {
        const source = node('a','Read this revision','text-button');
        source.href = '#notebook?' + new URLSearchParams({note:prior.source_note.id,revision:String(prior.source_note.revision),sha256:prior.source_note.content_sha256});
        target.append(source);
      }
      return;
    }
    if (!schemeSourceMatches(pin, record)) return proposalUnavailable(target, 'This link does not match the submitted note revision.', id);
    pinDisplayedReview(record);
    const old = proposals.reviewDrafts.get(id);
    if (record.retracted || record.review_available === false || record.source_note?.deleted ||
        (old && old.key !== schemeReviewKey(record))) discardSchemeFeedback(id);
    if (proposals.reviewPending?.id === id && !proposals.reviewBusy &&
        (proposals.reviewPending.payload.expected_revision !== record.revision ||
         proposals.reviewPending.payload.content_sha256 !== record.content_sha256)) proposals.reviewPending = null;
    proposals.detailRecord = record;
    proposals.detailOwn = result.author?.id === account;
    renderSpecification(target, record.specification);
    if (record.status !== 'submitted') archiveSchemeFeedback(target, record);
    const sourceDeleted = Boolean(record.source_note?.deleted);
    const declined = record.status === 'declined';
    if (record.review_available === false && !sourceDeleted) target.prepend(node('p', 'Submit the source note for publication to make this revision available for scheme review.', 'panel-footnote'));
    if (sourceDeleted) target.prepend(node('p', 'The source note was deleted. This submission is retained as history and cannot receive further review or implementation updates.', 'panel-footnote'));
    if (record.source_note?.id && !sourceDeleted) {
      const source = node('a', declined ? 'View published note' : 'Read proposal note', 'text-button');
      source.href = '#notebook?' + new URLSearchParams({note:record.source_note.id, revision:String(record.source_note.revision),sha256:record.source_note.content_sha256});
      target.prepend(source);
    }
    const revisionLabel = record.source_note?.revision && record.source_note.revision !== record.revision
      ? 'Proposal revision ' + record.revision + ' · Note revision ' + record.source_note.revision
      : 'Revision ' + record.revision;
    target.prepend(node('p', revisionLabel + ' · ' + (record.retracted ? 'Retracted' : proposalStatusLabel(record.status)) + ' · ' + utcDate(result.revisions?.find(row => row.revision === record.revision)?.created_at ?? record.created_at), 'proposal-status'));
    const implementation = node('div'); target.prepend(implementation);
    const currentReview = (result.reviews || []).find(review => review.revision === record.revision && review.content_sha256 === record.content_sha256);
    if (!sourceDeleted) window.CrucibleImplementation.mountStatus(implementation, {record:{...record,test_only_self_review:currentReview?.checks?.test_only_self_review}, review:currentReview,
      kind:'scheme', api, current, action:result.author?.id === account && record.status === 'changes_requested' && !record.retracted
        ? {label:record.source_note ? 'Open source note' : 'Revise specification',href:record.source_note?.id ? '#notebook?note=' + encodeURIComponent(record.source_note.id) : '#propose?revise=' + encodeURIComponent(record.id)} : null});
    if (!declined) window.CrucibleRetractions.mount(target, {record, kind:'scheme', api, current, onSuccess:async () => { await loadProposalDetail(id); if (proposalPageActive()) loadProposals(); }});
    const testOnlyReview = currentReview?.checks?.test_only_self_review === true;
    const adminApproval = record.status === 'approved' && currentReview?.checks?.admin_self_review === true;
    target.append(node('p', record.retracted ? 'The proposer withdrew this request. Earlier evidence and review decisions remain in the history.' : testOnlyReview ? 'Development self-review only. This decision does not satisfy independent admission review or earn scheme contribution points.' : adminApproval ? 'The submitting admin approved this revision for implementation tracking. This decision cannot satisfy independent admission review or earn scheme contribution points.' : record.status === 'approved' ? 'A reviewer approved this revision for trusted integration. Approval does not activate a challenge or certify security.' : declined ? (record.source_note && !sourceDeleted ? 'This submission is closed. The published note remains available.' : 'This submission is closed.') : record.status === 'changes_requested' ? 'The reviewer requested a revised proposal.' : 'Format checked only. This submitted specification has not been approved or activated as a live challenge.', 'panel-footnote'),
      node('p', 'Content SHA-256 · ' + record.content_sha256, 'proposal-digest'));
    renderProposalAudit(target, result);
    const own = result.author?.id === account;
    proposals.agentRevision = own && !declined && !record.retracted && !sourceDeleted ? record : null;
    renderProposalAgentControls();
    $('#proposal-detail-actions').hidden = !own && !(state.canReviewProposals && result.author?.id);
    $('#revise-proposal').hidden = !own || declined || record.retracted || sourceDeleted || window.CrucibleImplementation.status(record, 'scheme') === 'completed';
    $('#revise-proposal').href = record.source_note?.id ? '#notebook?note=' + encodeURIComponent(record.source_note.id) : '#propose?revise=' + encodeURIComponent(record.id);
    $('#revise-proposal').textContent = record.source_note ? 'Revise proposal note' : 'Upload a revised specification';
    if (proposals.reviewMode && record.review_available !== false && !record.retracted && !sourceDeleted && (!own || state.canSelfReviewProposals) && result.author?.id && state.canReviewProposals && (record.status === 'submitted' || proposals.reviewPending?.id === record.id)) {
      showProposalReview(record, true);
      mountReviewPane($('#proposal-detail'), $('#proposal-review-form'), 'Review proposal',
        record.specification.name + ' · ' + revisionLabel);
    }
  } catch (error) {
    if (!current()) return;
    if ([404,410].includes(error.status)) {
      discardSchemeFeedback(id);
      proposalUnavailable(target, 'This proposal is no longer available for review.');
    } else showInlineError(target, error.message, () => loadProposalDetail(id));
  }
}
async function loadProposalRevision(id) {
  const request = ++proposals.detailRequest;
  const account = state.user?.id;
  proposals.detailId = null;
  proposals.revisionBase = null;
  clearProposalReview();
  quietReadStatus($('#proposal-revision-context'), 'Loading the revision to replace');
  renderProposalDraft();
  const current = () => request === proposals.detailRequest && account === state.user?.id && proposalPageActive() && proposals.revisingId === id && !proposals.detailId;
  if (!account) { setText('#proposal-revision-context', 'Sign in to upload a revised specification.'); return; }
  if (!/^[A-Za-z0-9_-]{1,100}$/.test(id)) { setText('#proposal-revision-context', 'This proposal link is invalid.'); return; }
  try {
    const result = await api('/api/protocol/proposals/' + encodeURIComponent(id));
    if (!current()) return;
    if (!validProposal(result.proposal, id) || result.author?.id !== account) throw new Error('Only the proposer can upload a revised specification.');
    if (result.proposal.retracted) throw new Error('This proposal was retracted. Start a new proposal to pursue a revised idea.');
    if (result.proposal.source_note?.deleted) throw new Error('The source note was deleted. Start a new proposal to pursue a revised idea.');
    proposals.revisionBase = result.proposal;
    setText('#proposal-revision-context', `Replacing revision ${result.proposal.revision} of ${result.proposal.specification.name}. The earlier revision and reviews remain recorded. A new revision returns to review pending.`);
  } catch (error) { if (current()) { proposalError(error); setText('#proposal-revision-context', 'The revision could not be loaded. Reopen this proposal to retry.'); } }
  finally { if (current()) renderProposalDraft(); }
}
function renderProposalAudit(target, result) {
  const revisions = Array.isArray(result.revisions) ? result.revisions : [];
  const reviews = Array.isArray(result.reviews) ? result.reviews : [];
  if (!revisions.length && !reviews.length) return;
  const history = node('details', undefined, 'proposal-section');
  history.append(node('summary', 'Revision and review history'));
  history.open = ['changes_requested','declined'].includes(result.proposal?.status);
  for (const revision of revisions) {
    if (!Number.isSafeInteger(revision.revision) || !validSpecification(revision.specification)) continue;
    const item = node('details', undefined, 'proposal-audit-entry');
    item.append(node('summary', 'Revision ' + revision.revision + ' · ' + utcDate(revision.created_at)));
    const content = node('div');
    renderSpecification(content, revision.specification);
    content.append(node('p', 'Content SHA-256 · ' + revision.content_sha256, 'proposal-digest'));
    if (revision.source_note?.id && !revision.source_note.deleted) {
      const source = node('a', 'Read the note submitted with this revision', 'text-button');
      if (proposals.reviewMode) source.dataset.reviewRevision = String(revision.revision);
      source.href = '#notebook?' + new URLSearchParams({note:revision.source_note.id, revision:String(revision.source_note.revision),sha256:revision.source_note.content_sha256});
      content.append(source);
    }
    item.append(content);
    history.append(item);
    for (const review of reviews.filter(review => review.revision === revision.revision)) {
      const note = node('div', undefined, 'proposal-audit-note');
      note.append(node('h4', (review.checks?.test_only_self_review === true ? 'Development self-review · ' : '') + proposalStatusLabel(review.decision) + (review.reviewer?.handle ? ' · ' + review.reviewer.handle : '')),
        node('p', typeof review.notes === 'string' ? review.notes : '', 'proposal-summary'),
        ...(review.evidence ? [node('p', 'Evidence', 'eyebrow'), node('p', review.evidence, 'proposal-summary')] : []),
        node('p', review.checks?.tier_design === true ? 'Default progression: reviewed.' : 'Default progression: not reviewed in this decision.', 'field-hint'),
        node('p', review.checks?.parameter_selection === true ? 'Parameter selection: reviewed.' : 'Parameter selection: not reviewed in this decision.', 'field-hint'));
      if (review.checks?.test_only_self_review === true) note.append(node('p', 'Test only; independent admission and scheme contribution credit still require another reviewer.', 'field-hint'));
      history.append(note);
    }
  }
  if (Number.isSafeInteger(result.next_before_revision)) {
    const more = node('button', 'Load earlier revisions', 'text-button');
    more.type = 'button';
    more.addEventListener('click', async () => {
      const request = proposals.detailRequest;
      const account = state.user?.id;
      const id = proposals.detailId;
      more.disabled = true;
      try {
        const earlier = await api('/api/protocol/proposals/' + encodeURIComponent(id) + '/revisions?' + new URLSearchParams({before_revision: result.next_before_revision}));
        if (request !== proposals.detailRequest || account !== state.user?.id || !proposalPageActive() || proposals.detailId !== id) return;
        renderProposalAudit(history, earlier);
        more.hidden = true;
      } catch (error) { if (request === proposals.detailRequest && account === state.user?.id) { more.textContent = 'Try loading earlier revisions again'; more.title = error.message; } }
      finally { if (request === proposals.detailRequest) more.disabled = false; }
    });
    history.append(more);
  }
  target.append(history);
}
// Keep unfinished reviews in memory only. A draft must never supply an
// approval check for a different submission, including a reused specification.
function schemeReviewKey(record) {
  const source = record.source_note;
  return JSON.stringify([state.user?.id, record.id, record.revision, record.content_sha256,
    source?.id, source?.revision, source?.content_sha256]);
}
function discardSchemeFeedback(id) {
  proposals.reviewDrafts.delete(id);
}
function captureSchemeFeedback() {
  const record = proposals.detailRecord;
  if (!record || !state.canReviewProposals || !proposals.reviewMode || proposals.reviewPending ||
      proposals.reviewBusy || $('#proposal-review-form').hidden) return;
  const draft = {key:schemeReviewKey(record), decision:$('#proposal-decision').value,
    notes:$('#proposal-review-notes').value, evidence:$('#proposal-review-evidence').value,
    flag_author:$('#proposal-flag-author').checked, checks:Object.fromEntries([...document.querySelectorAll('[data-proposal-check]')]
      .map(input => [input.dataset.proposalCheck,input.checked]))};
  if (draft.notes || draft.evidence || draft.decision || draft.flag_author || Object.values(draft.checks).some(Boolean))
    proposals.reviewDrafts.set(record.id, draft);
  else discardSchemeFeedback(record.id);
}
function clearProposalReview() {
  proposals.agentRevision = null;
  resetProposalAgentInstructions('revision');
  $('#proposal-revise-agent').hidden = true;
  proposals.detailRecord = null;
  proposals.detailOwn = false;
  $('#proposal-self-review-notice').hidden = true;
  $('#proposal-detail-actions').hidden = true;
  $('#revise-proposal').hidden = true;
  $('#proposal-review-form').hidden = true;
  const pane = $('#proposal-review-form').closest('.review-pane');
  if (pane) {
    pane.querySelector('.review-pane-context').textContent = '';
    pane.querySelector('.review-pane-toggle').setAttribute('aria-expanded','false');
  }
  $('#proposal-review-form').reset();
  $('#proposal-flag-option').hidden = true;
  $('#proposal-flag-author').checked = false;
  for (const input of document.querySelectorAll('[data-proposal-check]')) input.checked = false;
  setError('#proposal-review-error', '');
  setText('#proposal-review-artifact', '');
  setText('#proposal-review-status', '');
  $('#proposal-review-status').hidden = true;
}
function showProposalReview(record, initialize = false) {
  if (state.screen !== 'reviews' || reviewSurface() !== 'scheme-detail' || !proposals.reviewMode || !state.canReviewProposals) return;
  $('#proposal-review-form').hidden = false;
  const testOnly = proposals.detailOwn && !state.canManageBetaAccess;
  $('#proposal-self-review-notice').hidden = !testOnly;
  const approvalOption = $('#proposal-decision').querySelector('[value="approved"]');
  if (approvalOption) approvalOption.textContent = testOnly ? 'Approve for testing only' : proposals.detailOwn ? 'Approve for implementation tracking' : 'Approve for trusted integration';
  const artifact = record.specification.implementation?.sha256;
  setText('#proposal-review-artifact', artifact ? 'Implementation SHA-256 · ' + artifact : 'Approval requires an implementation artifact with a SHA-256 identifier.');
  if (initialize) {
    const draft = proposals.reviewDrafts.get(record.id);
    const restore = draft?.key === schemeReviewKey(record) ? draft : null;
    if (!restore) discardSchemeFeedback(record.id);
    $('#proposal-decision').value = restore?.decision || '';
    $('#proposal-review-notes').value = restore?.notes || '';
    $('#proposal-review-evidence').value = restore?.evidence || '';
    $('#proposal-flag-author').checked = restore?.flag_author === true;
    for (const input of document.querySelectorAll('[data-proposal-check]'))
      input.checked = restore?.checks[input.dataset.proposalCheck] === true;
  }
  const pending = proposals.reviewPending;
  if (pending && pending.id === record.id && pending.payload.expected_revision === record.revision &&
      pending.payload.content_sha256 === record.content_sha256) {
    $('#proposal-decision').value = pending.payload.decision;
    $('#proposal-review-notes').value = pending.payload.notes;
    $('#proposal-review-evidence').value = pending.payload.evidence;
    $('#proposal-flag-author').checked = pending.payload.flag_author === true;
    for (const input of document.querySelectorAll('[data-proposal-check]')) input.checked = pending.payload.checks[input.dataset.proposalCheck] === true;
    if (initialize) {
      setText('#proposal-review-status', `Retry the pending decision for revision ${pending.payload.expected_revision} to confirm its receipt. The displayed specification is revision ${record.revision}.`);
      $('#proposal-review-status').hidden = false;
    }
  }
  $('#proposal-review-fields').disabled = Boolean(pending) || proposals.reviewBusy;
  $('#proposal-feedback-visibility').hidden = proposals.detailOwn;
  updateSchemeDecision(initialize);
  $('#submit-proposal-review').disabled = proposals.reviewBusy || Boolean(pending && pending.id !== record.id);
  setText('#submit-proposal-review', proposals.reviewBusy ? 'Recording review…' : pending?.id === record.id ? 'Retry review' : 'Record review');
  if (pending && pending.id !== record.id) {
    setText('#proposal-review-status', 'A previous review is awaiting confirmation. ');
    const link = node('a', 'Return to that proposal and retry.', 'text-button');
    link.href = reviewerRoute('schemes', {proposal: pending.id});
    $('#proposal-review-status').append(link);
    $('#proposal-review-status').hidden = false;
  }
}
async function submitProposalReview(event) {
  event.preventDefault();
  const record = proposals.detailRecord;
  if (!proposalPageActive() || !proposals.reviewMode || !record || proposals.reviewBusy || !state.canReviewProposals || $('#proposal-review-form').hidden || (proposals.reviewPending && proposals.reviewPending.id !== record.id)) return;
  const account = state.user?.id;
  const request = ++proposals.reviewRequest;
  const checks = Object.fromEntries([...document.querySelectorAll('[data-proposal-check]')].map(input => [input.dataset.proposalCheck, input.checked === true]));
  const decision = $('#proposal-decision').value;
  const notes = $('#proposal-review-notes').value.trim();
  const evidence = $('#proposal-review-evidence').value.trim();
  const implementation = record.specification.implementation?.sha256 || null;
  setError('#proposal-review-error', '');
  if (!proposals.reviewPending) {
    if (!['approved', 'changes_requested', 'declined'].includes(decision) || !notes) return setError('#proposal-review-error', 'Choose a decision and explain it in Feedback.');
    if (decision === 'approved' && evidence.length < 20) return setError('#proposal-review-error', 'Include the evidence supporting approval.');
    if (decision === 'approved' && !hasProposalTierDesign(record.specification)) return setError('#proposal-review-error', 'Approval requires a default-progression plan in this specification. Ask the proposer to submit a new revision with the completed plan.');
    if (decision === 'approved' && !hasProposalParameterSelection(record.specification)) return setError('#proposal-review-error', 'Approval requires a parameter-selection plan: objective, constraints, pinned model, search domain, candidate comparisons and uncertainty. Submit a completed revision first.');
    const correctness = record.specification.correctness;
    const meetsCorrectnessTarget = correctness?.kind === 'perfect' && correctness.failure_bound === '0' ||
      correctness?.kind === 'statistical' && Number.isInteger(correctness.failure_bound_exponent) &&
      correctness.failure_bound_exponent >= 128 && correctness.failure_bound_exponent <= 1_000_000;
    if (decision === 'approved' && !meetsCorrectnessTarget) return setError('#proposal-review-error', 'Approval requires an explicit correctness claim of perfect agreement or failure probability at most 2^-128. For a statistical claim, declare failure_bound_exponent as an integer at least 128. Assumptions may remain conjectural; weaker or unknown claims remain drafts.');
    const justification = correctness?.justification;
    if (decision === 'approved' && (!['mathematical-proof', 'analytical-bound', 'model-based-analysis', 'conjectural-claim'].includes(justification?.kind) || !['statement', 'conditions', 'configuration_coverage', 'derivation'].every(key => typeof justification?.[key] === 'string' && justification[key].trim()) || typeof record.specification.encoding?.private_key !== 'string' || !record.specification.encoding.private_key.trim())) return setError('#proposal-review-error', 'Approval requires an explicit correctness claim, supporting reasoning and assumptions covering every admitted configuration, plus the private-key representation. Conjectural dependencies must be identified; proof of every assumption is not required. Ask for a completed revision first.');
    if (decision === 'approved' && (!checks.parameter_selection || !checks.tier_design || !Object.values(checks).every(Boolean) || !/^[a-f0-9]{64}$/.test(implementation || '') || [...evidence].length < 20 || record.specification.correctness.kind === 'unknown')) return setError('#proposal-review-error', 'Approval requires all review checks, an explicit correctness claim, an identified implementation artifact, and a documented reproduction record.');
    captureSchemeFeedback();
    proposals.reviewPending = {id: record.id, payload: {
      expected_revision: record.revision, content_sha256: record.content_sha256, decision,
      ...(!proposals.detailOwn ? {public_feedback:true} : {}),
      ...(['changes_requested','declined'].includes(decision) && !proposals.detailOwn && $('#proposal-flag-author').checked ? {flag_author:true} : {}),
      ...(decision === 'approved' && (!proposals.detailOwn || state.canManageBetaAccess) ? {start_implementation:true} : {}),
      implementation_sha256: implementation, checks, notes, evidence, idempotency_key: crypto.randomUUID()
    }};
  }
  const pending = proposals.reviewPending;
  proposals.reviewBusy = true;
  showProposalReview(record);
  setText('#proposal-review-status', 'Recording your review…');
  $('#proposal-review-status').hidden = false;
  try {
    const result = await api('/api/protocol/proposals/' + encodeURIComponent(pending.id) + '/reviews', pending.payload);
    if (request !== proposals.reviewRequest || account !== state.user?.id) return;
    if (!validProposal(result.proposal, pending.id) || result.review?.revision !== pending.payload.expected_revision ||
        result.review?.content_sha256 !== pending.payload.content_sha256 || result.review?.decision !== pending.payload.decision) throw new Error('The review receipt could not be confirmed.');
    proposals.reviewPending = null;
    discardSchemeFeedback(pending.id);
    if (proposalPageActive()) {
      if (proposals.detailId === pending.id) loadProposalDetail(pending.id);
      loadProposals();
    }
  } catch (error) {
    if (request !== proposals.reviewRequest || account !== state.user?.id) return;
    const uncertain = !error.status || error.status >= 500;
    if (!uncertain) proposals.reviewPending = null;
    if (proposalPageActive() && proposals.detailId === pending.id && [404,409,410].includes(error.status)) {
      await loadProposalDetail(pending.id);
      if (request !== proposals.reviewRequest || account !== state.user?.id || !proposalPageActive() || proposals.detailId !== pending.id) return;
      if ($('#proposal-review-form').hidden) return;
    }
    if (proposalPageActive() && proposals.detailId === pending.id) {
      setError('#proposal-review-error', error.message + (error.fieldErrors?.length ? ' ' + error.fieldErrors.map(item => item.path + ': ' + item.message).join(' ') : ''));
      setText('#proposal-review-status', uncertain ? 'The review could not be confirmed. Retry to recover the same decision receipt.' : 'The review was not recorded. Reopen the proposal if its revision has changed.');
      $('#proposal-review-status').hidden = false;
    }
  } finally {
    if (request === proposals.reviewRequest) {
      proposals.reviewBusy = false;
      if (proposalPageActive() && proposals.detailId === pending.id && proposals.detailRecord && !$('#proposal-review-form').hidden) showProposalReview(proposals.detailRecord);
    }
  }
}
$('#upload-proposal').addEventListener('click', () => $('#proposal-file').click());
$('#proposal-file').addEventListener('change', event => { const file = event.target.files?.[0]; event.target.value = ''; importProposal(file); });
$('#submit-proposal').addEventListener('click', submitProposal);
$('#proposal-publication-consent').addEventListener('change', renderProposalDraft);
$('#proposal-publication-retry').addEventListener('click', () => { proposals.publicationPolicy = null; renderProposalDraft(); });
$('#refresh-proposals').addEventListener('click', loadProposals);
$('#proposal-sign-in').addEventListener('click', () => openAuth($('#proposal-sign-in')));
$('#proposal-review-form').addEventListener('submit', submitProposalReview);
for (const event of ['input','change']) $('#proposal-review-form').addEventListener(event, captureSchemeFeedback);
window.addEventListener('beforeunload', event => {
  if (proposals.reviewDrafts.size || proposals.reviewPending) { event.preventDefault(); event.returnValue = ''; }
});
function updateSchemeDecision(changed) {
  const decision = $('#proposal-decision').value;
  const negative = ['changes_requested','declined'].includes(decision);
  $('#proposal-flag-option').hidden = proposals.detailOwn || !negative;
  if (!negative) $('#proposal-flag-author').checked = false;
  $('#proposal-review-evidence').required = decision === 'approved';
  if (changed) $('#proposal-review-checks').open = decision === 'approved' || Boolean($('#proposal-review-evidence').value);
  const hint = {
    changes_requested:'Explain what the author should change before resubmitting.',
    declined:'Close this submission without requesting a revision. The published note stays available.',
    approved:!proposals.detailOwn ? 'Approve this revision and start integration. Challenges stay inactive until deployment.'
      : state.canManageBetaAccess ? 'This finalizes the review and starts implementation tracking. If this revision needs independent admission review or contribution credit, leave the decision to another reviewer.'
      : 'Record a development test only.'
  }[decision] || '';
  setText('#proposal-decision-help', hint);
  $('#proposal-decision-help').hidden = !hint;
}
$('#proposal-decision').addEventListener('change', () => updateSchemeDecision(true));
$('#proposal-review-evidence').addEventListener('invalid', () => { $('#proposal-review-checks').open = true; });
for (const [kind, ui] of Object.entries(PROPOSAL_AGENT_UI)) {
  $(ui.button).addEventListener('click', () => {
    if ($(ui.panel).hidden) showProposalAgentInstructions(kind);
    else resetProposalAgentInstructions(kind);
  });
  $(ui.copy).addEventListener('click', () => copyProposalAgentInstructions(kind));
}
$('#download-proposal').addEventListener('click', () => {
  const record = proposals.detailRecord;
  if (!record) return;
  const blob = new Blob([JSON.stringify(record.specification, null, 2) + '\n'], {type: 'application/json'});
  const url = URL.createObjectURL(blob);
  const link = node('a');
  link.href = url;
  link.download = 'crucible-proposal-' + record.id + '-r' + record.revision + '.json';
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});

// Research records keep claims and their conditions separate from hourly ranking.
function showWorkspace(name) {
  if (name !== 'propose') { proposalNoteEditorRequest++; proposalNoteEditor?.hide(); $('#proposal-write-note').disabled = false; }
  if (challengeRulesDialog.open && (name !== 'scheme' || challengeRulesDialog.dataset.route !== window.location.hash)) {
    dialogTriggers.delete(challengeRulesDialog); challengeRulesDialog.close();
  }
  if (name !== 'home') setHomeFeatureLink(null);
  if (challengeStartChoice && (name === 'access' || !hasAccess() || window.location.hash !== challengeStartChoice.route)) { challengeStartChoice = null; if (challengeStartDialog.open) { dialogTriggers.delete(challengeStartDialog); challengeStartDialog.close(); } }
  if (!hasAccess()) name = 'access';
  const root = document.documentElement || document.querySelector('html');
  if (name === 'access') root.setAttribute('data-beta-landing', landingLayout());
  else root.removeAttribute('data-beta-landing');
  if (pointsHelpDialog.open && (name === 'access' || pointsHelpDialog.dataset.route !== window.location.hash)) {
    dialogTriggers.delete(pointsHelpDialog); pointsHelpDialog.close();
  }
  if (schemeAssumptionsDialog.open && (name !== 'overview' || schemeAssumptionsDialog.dataset.route !== window.location.hash)) clearSchemeAssumptions();
  if (!ownResearcherProfile() && researcherEditor.open) suspendResearcherEditor();
  if (name !== 'person') renderResearcherProfile(null);
  researcherEditorControls();
  const transferLoadingFocus = name !== 'loading' && document.activeElement?.closest?.('#route-loading') === routeLoadingPanel;
  if (!RESEARCH_ENABLED && name === 'research') name = 'catalogue';
  const [pendingPath, pendingQuery = ''] = window.location.hash.split('?');
  const preparingMap = name === 'loading' && hasAccess() && ['#notebook', '#challenge'].includes(pendingPath) && new URLSearchParams(pendingQuery).get('view') === 'map';
  // Catalogue arrival must not detach the connected map being prepared for
  // this same destination. Other routes and access loss still cancel it.
  if (!['notebook', 'bounties', 'scheme-map'].includes(name) && !preparingMap) notebookWorkspace?.hide();
  if (name !== 'reviews' || ['scheme-detail', 'proposals','requests','invitations','accounts'].includes(reviewSurface())) reviewNotebookWorkspace?.hide();
  if (name !== 'assumptions') assumptionsWorkspace?.clear();
  const enteringResearch = !research.visible && name === 'research';
  research.visible = name === 'research';
  const home = $('#home-workspace');
  // Animate only a document loaded directly into Home. Internal navigation,
  // including the first visit after loading elsewhere, shows the settled page.
  if (!homeOnInitialLoad || !isHomeRoute() || (name !== 'home' && !home.hidden)) home.dataset.arrival = 'settled';
  home.hidden = name !== 'home';
  $('#access-workspace').hidden = name !== 'access';
  $('#access-branding').hidden = name !== 'access';
  if (routeLoadingPanel) {
    routeLoadingPanel.hidden = name !== 'loading';
    if (name !== 'loading') routeLoadingPanel.setAttribute('aria-busy', 'false');
  }
  $('.primary-nav').hidden = name === 'access';
  if (name === 'access') { closePrimaryNavigation(); }
  $('#nav-people').hidden = name === 'access' || !hasAccess();
  renderPageHelp();
  $('#catalogue-workspace').hidden = name !== 'catalogue';
  $('#workspace').hidden = name !== 'scheme';
  $('#overview-workspace').hidden = name !== 'overview';
  $('#assumptions-workspace').hidden = name !== 'assumptions';
  $('#notebook-workspace').hidden = !['notebook', 'bounties', 'scheme-map'].includes(name);
  $('#notebook-workspace').setAttribute('aria-label', name === 'bounties' ? 'Bounties' : name === 'scheme-map' ? 'All schemes (map)' : 'Notes');
  $('#nav-bounties').hidden = !bountyFeatureAvailable();
  $('#review-workspace').hidden = name !== 'reviews';
  $('#invitations-workspace').hidden = name !== 'reviews' || !accessReviewSection();
  $('#review-notebook-workspace').hidden = name !== 'reviews' || ['scheme-detail', 'proposals','requests','invitations','accounts'].includes(reviewSurface()) || !state.canReviewProposals;
  $('#review-proposals-workspace').hidden = name !== 'reviews' || reviewSurface() !== 'proposals' || !state.canReviewProposals;
  $('#research-workspace').hidden = !research.visible;
  $('#about-workspace').hidden = name !== 'about';
  $('#proposal-workspace').hidden = name !== 'propose' && !(name === 'reviews' && reviewSurface() === 'scheme-detail' && state.canReviewProposals);
  $('#people-workspace').hidden = name !== 'people';
  $('#activity-workspace').hidden = name !== 'activity';
  $('#activity-tab-bounties').hidden = !bountyFeatureAvailable();
  $('#history-button').classList.toggle('selected', name === 'activity');
  if (name === 'activity') $('#history-button').setAttribute('aria-current', 'page');
  else $('#history-button').removeAttribute('aria-current');
  $('#person-workspace').hidden = name !== 'person';
  $('#connect-workspace').hidden = name !== 'connect';
  const navigationSection = name === 'loading' ? window.CruciblePendingPage?.section?.() :
    ['catalogue', 'scheme', 'scheme-map', 'overview', 'assumptions', 'propose'].includes(name) ? 'challenge' : name;
  for (const kind of ['challenge', 'bounties', 'people', 'notebook', 'research', 'about']) {
    const button = $('#nav-' + kind);
    const selected = kind === navigationSection;
    button.classList.toggle('selected', selected);
    if (selected) button.setAttribute('aria-current', 'page');
    else button.removeAttribute('aria-current');
    if (kind === 'people') {
      $('#nav-menu-people').classList.toggle('selected',selected);
      if (selected) $('#nav-menu-people').setAttribute('aria-current','page'); else $('#nav-menu-people').removeAttribute('aria-current');
    }
  }
  let ownProfileSelected = name === 'person' && ownResearcherProfile();
  if (name === 'loading' && hasAccess() && state.user && pendingPath.startsWith('#person/')) {
    try { ownProfileSelected = decodeURIComponent(pendingPath.slice(8)).toLowerCase() === state.user.handle.toLowerCase(); } catch {}
  }
  $('#account-handle').classList.toggle('selected', Boolean(ownProfileSelected));
  if (ownProfileSelected) $('#account-handle').setAttribute('aria-current', 'page');
  else $('#account-handle').removeAttribute('aria-current');
  $('.skip-link').href = workspaceSelector(name); refreshAgentHandoffs();
  if (transferLoadingFocus) $(workspaceSelector(name)).focus({preventScroll: true});
  if (enteringResearch && !research.targets.length) loadResearch();
  else if (enteringResearch && research.target) loadFindings();
  renderLiveGuide();
}
function researchError(message) {
  setText('#research-error-text', message);
  $('#research-error').hidden = !message;
}
async function loadResearch() {
  researchError('');
  $('#retry-research').disabled = true;
  setLoading($('#target-catalogue'), 'Loading research targets…');
  try {
    const data = await api('/api/targets');
    research.targets = data.targets || [];
    const previous = research.target?.id;
    const target = research.targets.find(item => item.id === previous) ||
      research.targets.find(item => item.kind === research.kind) || research.targets[0];
    if (target) selectResearchTarget(target.id);
    else showEmpty($('#target-catalogue'), 'No research targets have been published yet.');
  } catch (error) {
    researchError(error.message);
    $('#target-catalogue').replaceChildren();
  } finally { $('#retry-research').disabled = false; }
}
function updateTargetTabs(focus = false) {
  for (const tab of document.querySelectorAll('[data-target-kind]')) {
    const selected = tab.dataset.targetKind === research.kind;
    tab.setAttribute('aria-selected', String(selected));
    tab.tabIndex = selected ? 0 : -1;
    if (focus && selected) tab.focus({preventScroll:true});
  }
  $('#target-catalogue').setAttribute('aria-labelledby', 'target-tab-' + research.kind);
}
function chooseTargetKind(kind, focus = false) {
  research.kind = kind;
  const target = research.targets.find(item => item.kind === kind);
  updateTargetTabs(focus);
  if (target) selectResearchTarget(target.id);
  else {
    research.target = null;
    $('#research-target').hidden = true;
    $('#findings-section').hidden = true;
    showEmpty($('#target-catalogue'), 'No targets of this kind have been published yet.');
  }
}
function selectResearchTarget(id) {
  const target = research.targets.find(item => item.id === id);
  if (!target) return;
  research.target = target;
  research.kind = target.kind;
  research.findings = [];
  research.nextBefore = null;
  updateTargetTabs();
  const catalogue = $('#target-catalogue');
  const choices = research.targets.filter(item => item.kind === target.kind);
  catalogue.replaceChildren();
  if (choices.length > 1) {
    for (const choice of choices) {
      const button = node('button', choice.name, 'target-choice' + (choice.id === target.id ? ' selected' : ''));
      button.type = 'button';
      button.setAttribute('aria-pressed', String(choice.id === target.id));
      button.addEventListener('click', () => selectResearchTarget(choice.id));
      catalogue.append(button);
    }
  } else catalogue.append(node('p', target.kind === 'scheme' ? '01 / Curated scheme' : '01 / Precisely defined problem', 'eyebrow'));
  $('#research-target').hidden = false;
  $('#findings-section').hidden = false;
  setText('#target-meta', `${target.kind === 'scheme' ? 'Scheme' : 'Assumption / problem'} · version ${target.version}`);
  setText('#target-title', target.name);
  setText('#target-summary', target.summary);
  setText('#target-definition', target.definition);
  const relationships = $('#target-related');
  relationships.replaceChildren();
  for (const relation of target.related_targets || []) {
    const related = research.targets.find(item => item.id === relation.id);
    const row = node('div', undefined, 'related-target');
    const button = node('button', related?.name || relation.id, 'text-button');
    button.type = 'button';
    button.addEventListener('click', () => selectResearchTarget(relation.id));
    row.append(button, node('span', relation.relationship, 'field-hint'));
    relationships.append(row);
  }
  loadFindings();
}
async function loadFindings(append = false) {
  if (!research.target) return;
  const targetId = research.target.id;
  const request = ++research.request;
  const previous = append ? research.findings : [];
  $('#more-findings').disabled = true;
  if (!append) setLoading($('#findings-list'), 'Loading findings and investigations…');
  let path = '/api/contributions?target_id=' + encodeURIComponent(targetId) + '&limit=20';
  if (append && research.nextBefore) path += '&before=' + encodeURIComponent(research.nextBefore);
  try {
    const data = await api(path);
    if (request !== research.request) return;
    const seen = new Set(previous.map(item => item.id));
    research.findings = previous.concat((data.contributions || []).filter(item => !seen.has(item.id)));
    research.nextBefore = data.next_before || null;
    renderFindings();
  } catch (error) {
    if (request !== research.request) return;
    if (append) researchError(error.message);
    else showInlineError($('#findings-list'), error.message, () => loadFindings());
  } finally { if (request === research.request) $('#more-findings').disabled = false; }
}
function friendlyModel(value) {
  return {'classical': 'Classical', 'quantum': 'Quantum', 'mixed': 'Mixed model', 'not-applicable': 'Model not applicable'}[value] || value;
}
function friendlyKind(value) {
  return {'argument': 'Argument', 'heuristic': 'Heuristic', 'experiment': 'Empirical result', 'mixed': 'Mixed evidence'}[value] || value;
}
function safeArtifactLink(value) {
  if (!value) return null;
  try {
    const url = new URL(value);
    if (url.protocol !== 'https:' || url.username || url.password || /\s/.test(value)) return null;
    const link = node('a', 'Open supporting artifact', 'text-button artifact-link');
    link.href = url.href;
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    return link;
  } catch { return null; }
}
function appendRevisionContent(container, revision, includeClaim = false) {
  if (includeClaim) {
    container.append(node('h4', revision.title), node('p', revision.claim, 'finding-claim preserve-lines'));
    const target = research.targets.find(item => item.id === revision.target_id);
    container.append(node('p', `${target?.name || revision.target_id} · target version ${revision.target_version}`, 'finding-meta'));
  }
  const conditions = node('div', undefined, 'finding-section');
  conditions.append(node('h4', 'Conditions and scope'), node('p', revision.conditions, 'preserve-lines'));
  const writeup = node('div', undefined, 'finding-section');
  writeup.append(node('h4', 'Write-up'), node('p', revision.body, 'preserve-lines'));
  container.append(conditions, writeup);
  if (revision.time_cost || revision.memory_cost || revision.success_probability || revision.profile_ids?.length) {
    const facts = node('dl', undefined, 'detail-list finding-quantities');
    if (revision.profile_ids?.length) addFact(facts, 'Applicable profiles', revision.profile_ids.join(', '));
    if (revision.time_cost) addFact(facts, 'Time cost', revision.time_cost);
    if (revision.memory_cost) addFact(facts, 'Memory cost', revision.memory_cost);
    if (revision.success_probability) addFact(facts, 'Success probability', revision.success_probability);
    container.append(facts);
  }
  const artifact = safeArtifactLink(revision.artifact_url);
  if (artifact) container.append(artifact);
  if (revision.verification) {
    const verification = node('div', undefined, 'verification-scope');
    verification.append(node('strong', 'Supporting recovery · key verified for one instance'), node('p', revision.verification.scope || 'The server accepted the key for this one instance before its deadline.'));
    if (revision.verification.received_at) verification.append(node('p', 'Received ' + utcDate(revision.verification.received_at), 'field-hint'));
    container.append(verification);
  }
}
async function loadRelatedFinding(id, container, button) {
  button.disabled = true;
  try {
    const data = await api('/api/contributions/' + encodeURIComponent(id));
    const record = data.contribution;
    const panel = node('div', undefined, 'referenced-finding');
    panel.append(node('p', `Referenced finding · ${record.author.handle} · revision ${record.latest.revision}`, 'eyebrow'));
    appendRevisionContent(panel, record.latest, true);
    container.replaceChildren(panel);
  } catch (error) {
    container.replaceChildren(node('p', error.message, 'form-error'));
    button.disabled = false;
  }
}
function createFindingCard(record) {
  const revision = record.latest;
  const card = node('article', undefined, 'finding-card');
  const header = node('div', undefined, 'finding-header');
  const identity = node('p', undefined, 'finding-author');
  identity.append(node('strong', record.author.handle), node('span', `Revision ${revision.revision} · ${utcDate(revision.created_at || record.updated_at)}`));
  header.append(identity, node('span', 'Unreviewed', 'status-tag muted-tag'));
  const title = node('h3', revision.title);
  const meta = node('p', `Target v${revision.target_version} · ${friendlyKind(revision.evidence_kind)} · ${friendlyModel(revision.model)}`, 'finding-meta');
  card.append(header, title, meta, node('p', revision.claim, 'finding-claim preserve-lines'));
  const details = node('details', undefined, 'finding-details');
  details.append(node('summary', 'Read conditions and write-up'));
  appendRevisionContent(details, revision);
  if (revision.related_contribution_id) {
    const relationship = node('div', undefined, 'finding-relationship');
    const original = node('button', 'View the finding this follows up', 'text-button');
    const originalContent = node('div');
    original.type = 'button';
    original.addEventListener('click', () => loadRelatedFinding(revision.related_contribution_id, originalContent, original));
    relationship.append(original, originalContent);
    details.append(relationship);
  }
  const actions = node('div', undefined, 'finding-actions');
  const followup = node('button', 'Add a follow-up', 'text-button');
  followup.type = 'button';
  followup.addEventListener('click', () => openFinding({followup: record, trigger: followup}));
  actions.append(followup);
  if (record.editable && record.author.id === state.user?.id) {
    const revise = node('button', 'Revise finding', 'text-button');
    revise.type = 'button';
    revise.addEventListener('click', () => openFinding({editing: record, trigger: revise}));
    actions.append(revise);
  }
  details.append(actions);
  if (Number(revision.revision) > 1) {
    const history = node('details', undefined, 'revision-history');
    const historyContent = node('div');
    const historyStatus = node('div');
    const earlierButton = node('button', 'Load earlier revisions ↓', 'text-button');
    earlierButton.type = 'button';
    earlierButton.hidden = true;
    historyContent.append(historyStatus, earlierButton);
    history.append(node('summary', 'Earlier revisions (' + (Number(revision.revision) - 1) + ')'), historyContent);
    let historyLoaded = false;
    let historyLoading = false;
    let nextBeforeRevision = null;
    const seenRevisions = new Set();
    async function loadHistoryPage() {
      if (historyLoading) return;
      historyLoading = true;
      earlierButton.disabled = true;
      setLoading(historyStatus, 'Loading revision history…');
      try {
        let path = '/api/contributions/' + encodeURIComponent(record.id) + '?limit=20';
        if (nextBeforeRevision !== null) path += '&before_revision=' + encodeURIComponent(nextBeforeRevision);
        const data = await api(path);
        const versions = (data.contribution.revisions || []).filter(item =>
          Number(item.revision) < Number(revision.revision) && !seenRevisions.has(String(item.id || item.revision)));
        for (const version of versions) {
          seenRevisions.add(String(version.id || version.revision));
          const item = node('details', undefined, 'previous-revision');
          item.append(node('summary', `Revision ${version.revision} · ${utcDate(version.created_at)}`));
          appendRevisionContent(item, version, true);
          historyContent.insertBefore(item, historyStatus);
        }
        historyLoaded = true;
        nextBeforeRevision = data.contribution.next_before_revision ?? null;
        historyStatus.replaceChildren();
        if (!seenRevisions.size && nextBeforeRevision === null) showEmpty(historyStatus, 'No earlier revisions were returned.');
        earlierButton.hidden = nextBeforeRevision === null;
        earlierButton.textContent = 'Load earlier revisions ↓';
      } catch (error) {
        const message = node('p', error.message, 'form-error');
        message.setAttribute('role', 'alert');
        historyStatus.replaceChildren(message);
        earlierButton.hidden = false;
        earlierButton.textContent = 'Retry loading revisions';
      } finally {
        historyLoading = false;
        earlierButton.disabled = false;
      }
    }
    earlierButton.addEventListener('click', loadHistoryPage);
    history.addEventListener('toggle', () => {
      if (history.open && !historyLoaded) loadHistoryPage();
    });
    details.append(history);
  }
  card.append(details);
  return card;
}
function renderFindings() {
  const list = $('#findings-list');
  $('#more-findings').hidden = !research.nextBefore;
  if (!research.findings.length) return showEmpty(list, 'No findings have been recorded for this target yet. A useful first contribution can be a clear argument, a reproducible experiment, or a carefully documented question.');
  list.replaceChildren(...research.findings.map(createFindingCard));
}
function findingVersion(target) {
  return research.editing?.latest.target_version || research.followup?.latest.target_version || target?.version;
}
function renderFindingProfiles(selected = []) {
  const target = research.targets.find(item => item.id === $('#finding-target').value);
  const options = $('#finding-profiles');
  options.replaceChildren();
  const version = target?.versions?.find(item => item.version === findingVersion(target));
  for (const profile of version?.profiles || target?.profiles || []) {
    const label = node('label');
    const input = node('input');
    input.type = 'checkbox';
    input.value = profile.id;
    input.checked = selected.includes(profile.id);
    label.append(input, node('span', profileLabel(profile, target)));
    options.append(label);
  }
  if (!options.childElementCount) options.append(node('p', 'No registered profiles for this target. Describe the parameter regime in Conditions and scope.', 'field-hint'));
}
async function loadSupportingRecoveries(selectedId = '') {
  const select = $('#finding-recovery');
  const enabled = $('#finding-target').value === 'teaching-dh-kem';
  $('#finding-recovery-field').hidden = !enabled;
  select.replaceChildren();
  const none = node('option', 'No recovery attached'); none.value = ''; select.append(none);
  research.recoveries = [];
  const request = ++research.recoveriesRequest;
  if (!enabled) return;
  select.disabled = true;
  quietReadStatus($('#finding-recovery-hint'), 'Loading your correct submissions');
  try {
    const data = await api('/api/me/submissions');
    if (request !== research.recoveriesRequest) return;
    const target = research.targets.find(item => item.id === $('#finding-target').value);
    research.recoveries = (data.submissions || []).filter(item => item.status === 'correct' && item.scheme_version === findingVersion(target));
    for (const recovery of research.recoveries) {
      const option = node('option', `${recovery.profile_id} · ${utcDate(recovery.received_at)} · ${recovery.method_name}`);
      option.value = recovery.id;
      select.append(option);
    }
    if (selectedId && !research.recoveries.some(item => item.id === selectedId)) {
      const previous = node('option', 'Previously attached recovery'); previous.value = selectedId; select.append(previous);
    }
    select.value = selectedId;
    setText('#finding-recovery-hint', research.recoveries.length || selectedId ?
      'The recovery verifies one instance only. Its exact profile must be selected below; the finding remains unreviewed.' :
      'No correct submissions are available to attach. You can publish a finding without one.');
  } catch (error) {
    if (request !== research.recoveriesRequest) return;
    if (selectedId) {
      const previous = node('option', 'Previously attached recovery'); previous.value = selectedId; select.append(previous); select.value = selectedId;
    }
    setText('#finding-recovery-hint', 'Recovery history could not be loaded. ' + error.message);
  } finally { if (request === research.recoveriesRequest) select.disabled = false; }
}
function openFinding({editing = null, followup = null, trigger = $('#add-finding')} = {}) {
  if (!state.user) return openAuth(trigger);
  if (research.saving) return toast('A contribution is being saved. Please wait for its result.');
  research.editing = editing;
  research.followup = followup;
  const form = $('#finding-form');
  form.reset();
  setError('#finding-error', '');
  $('#finding-target').replaceChildren();
  for (const target of research.targets) {
    const option = node('option', target.name + ' · v' + (target.id === (editing?.latest.target_id || followup?.latest.target_id) ? findingVersion(target) : target.version));
    option.value = target.id;
    $('#finding-target').append(option);
  }
  const content = editing?.latest;
  const currentTarget = content?.target_id || followup?.latest.target_id || research.target?.id;
  $('#finding-target').value = currentTarget;
  $('#finding-target').disabled = Boolean(editing || followup);
  const labels = {
    '#finding-name': content?.title, '#finding-claim': content?.claim,
    '#finding-conditions': content?.conditions, '#finding-body': content?.body,
    '#finding-artifact': content?.artifact_url, '#finding-time-cost': content?.time_cost,
    '#finding-memory-cost': content?.memory_cost, '#finding-success': content?.success_probability
  };
  for (const [selector, value] of Object.entries(labels)) $(selector).value = value || '';
  $('#finding-model').value = content?.model || 'not-applicable';
  $('#finding-kind').value = content?.evidence_kind || 'argument';
  renderFindingProfiles(content?.profile_ids || []);
  loadSupportingRecoveries(content?.submission_id || '');
  $('.finding-advanced').open = Boolean(content?.profile_ids?.length || content?.time_cost || content?.memory_cost || content?.success_probability || content?.submission_id);
  setText('#finding-title', editing ? 'Revise the finding.' : followup ? 'Follow the work.' : 'Record a finding.');
  setText('#finding-description', editing ? 'Publish an updated account of the claim. The previous version remains available.' : 'State the claim, where it applies, and enough of the work to inspect it.');
  setText('#finding-context', editing ? `Revision ${Number(content.revision) + 1}` : 'Research contribution');
  setText('#save-finding', editing ? 'Publish revision' : 'Publish finding');
  $('#finding-relationship').hidden = !followup;
  setText('#finding-relationship', followup ? 'Follow-up to: ' + followup.latest.title : '');
  openDialog(findingDialog, trigger);
}
$('#finding-form').addEventListener('submit', async event => {
  event.preventDefault();
  if (research.saving) return;
  const target = research.targets.find(item => item.id === $('#finding-target').value);
  if (!target) return setError('#finding-error', 'Choose a research target.');
  const payload = {
    target_id: target.id, target_version: findingVersion(target),
    profile_ids: [...$('#finding-profiles').querySelectorAll('input:checked')].map(item => item.value),
    title: $('#finding-name').value.trim(), claim: $('#finding-claim').value.trim(),
    conditions: $('#finding-conditions').value.trim(), body: $('#finding-body').value.trim(),
    model: $('#finding-model').value, evidence_kind: $('#finding-kind').value,
    submission_id: $('#finding-recovery-field').hidden ? null : ($('#finding-recovery').value || null)
  };
  if (!payload.title || !payload.claim || !payload.conditions || !payload.body) return setError('#finding-error', 'Complete the title, claim, conditions, and write-up.');
  const supporting = research.recoveries.find(item => item.id === payload.submission_id);
  if (supporting && !payload.profile_ids.includes(supporting.profile_id)) {
    return setError('#finding-error', `Select profile ${supporting.profile_id} to attach this recovery, or choose No recovery attached.`);
  }
  for (const [key, selector] of Object.entries({artifact_url: '#finding-artifact', time_cost: '#finding-time-cost', memory_cost: '#finding-memory-cost', success_probability: '#finding-success'})) {
    const value = $(selector).value.trim();
    if (value) payload[key] = value;
  }
  const editing = research.editing;
  const relation = research.followup?.id || editing?.latest.related_contribution_id;
  if (relation) payload.related_contribution_id = relation;
  if (editing) payload.expected_revision = Number(editing.latest.revision);
  research.saving = true;
  $('#save-finding').disabled = true;
  setText('#save-finding', 'Publishing…');
  setError('#finding-error', '');
  try {
    const path = editing ? '/api/contributions/' + encodeURIComponent(editing.id) + '/revisions' : '/api/contributions';
    await api(path, payload);
    findingDialog.close();
    selectResearchTarget(target.id);
    toast(editing ? 'Revision published. Earlier versions remain in the record.' : 'Finding published as unreviewed.');
  } catch (error) {
    setError('#finding-error', (error.status === 0 || error.status >= 500) ? 'The save could not be confirmed. Check the research list before publishing again. ' + error.message : error.message);
    if (error.status === 403) synchronizeSession();
  } finally {
    research.saving = false;
    $('#save-finding').disabled = false;
    setText('#save-finding', editing ? 'Publish revision' : 'Publish finding');
  }
});
const taglineSpots = [...document.querySelectorAll('.scrutiny-wording')].filter(element => !element.closest('#home-title')).map(element => ({element, x: null, y: null, strength: 0}));
let taglinePointer = null, taglineFrame = null, taglineTime = 0;
function requestTaglineFrame() {
  if (taglineFrame === null) taglineFrame = window.requestAnimationFrame(animateTaglineDots);
}
function animateTaglineDots(time) {
  taglineFrame = null;
  const elapsed = taglineTime ? Math.min(time - taglineTime, 32) : 16;
  const easing = 1 - Math.exp(-elapsed / 65);
  taglineTime = time;
  let unsettled = false;
  const motionAllowed = !window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches;
  for (const spot of taglineSpots) {
    const box = spot.element.getBoundingClientRect();
    const nearby = taglinePointer && motionAllowed && box.width > 0 && box.height > 0;
    const x = nearby ? taglinePointer.x - box.left : spot.x;
    const y = nearby ? taglinePointer.y - box.top : spot.y;
    const distance = nearby ? Math.hypot(Math.max(-x, 0, x - box.width), Math.max(-y, 0, y - box.height)) : 85;
    const proximity = Math.max(0, 1 - distance / 85);
    const target = proximity * proximity * (3 - 2 * proximity);
    if (spot.x === null || spot.strength < .002) { spot.x = x; spot.y = y; }
    else { spot.x += (x - spot.x) * easing; spot.y += (y - spot.y) * easing; }
    spot.strength += (target - spot.strength) * easing;
    if (Math.abs(target - spot.strength) > .001 || (target > 0 && Math.hypot(x - spot.x, y - spot.y) > .1)) unsettled = true;
    if (spot.strength > .002) {
      spot.element.style.setProperty('--dot-x', spot.x.toFixed(2) + 'px');
      spot.element.style.setProperty('--dot-y', spot.y.toFixed(2) + 'px');
      spot.element.style.setProperty('--dot-strength', spot.strength.toFixed(4));
      spot.element.classList.add('is-dotted');
    } else {
      if (!target) spot.strength = 0;
      spot.element.classList.remove('is-dotted');
    }
  }
  if (unsettled) requestTaglineFrame();
  else taglineTime = 0;
}
window.addEventListener('pointermove', event => {
  if (event.pointerType === 'touch' || window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches) return;
  taglinePointer = {x: event.clientX, y: event.clientY};
  requestTaglineFrame();
});
function clearTaglinePointer() { taglinePointer = null; requestTaglineFrame(); }
window.addEventListener('pointerout', event => { if (!event.relatedTarget) clearTaglinePointer(); });
window.addEventListener('pointercancel', clearTaglinePointer);
window.addEventListener('blur', clearTaglinePointer);
const landingBrand = $('#site-brand'), landingIcon = $('#brand-animate'), landingFire = landingBrand.querySelector('.brand-fire-ghost');
const logoMotionPreference = window.matchMedia?.('(prefers-reduced-motion: reduce)');
let logoAnimationRun = 0;
function stopLogoAnimation() {
  logoAnimationRun++;
  landingBrand.classList.remove('brand-ignited');
}
function igniteLandingLogo() {
  stopLogoAnimation();
  if (logoMotionPreference?.matches) return;
  // Own each hover animation so an older completion cannot stop a newer run.
  void landingBrand.offsetWidth;
  landingBrand.classList.add('brand-ignited');
  const run = logoAnimationRun;
  const animation = landingFire.getAnimations?.().find(item => item.animationName === 'flame-visit');
  const finish = () => { if (run === logoAnimationRun) landingBrand.classList.remove('brand-ignited'); };
  // Own the exact animation: a cancelled earlier run must not finish this one.
  if (animation) animation.finished.then(finish, finish);
  else finish();
}
logoMotionPreference?.addEventListener?.('change', event => { if (event.matches) stopLogoAnimation(); });
landingIcon.addEventListener('pointerenter',event => { if (event.pointerType !== 'touch') igniteLandingLogo(); });
landingIcon.addEventListener('pointerleave',stopLogoAnimation);
landingIcon.addEventListener('pointercancel',stopLogoAnimation);
window.addEventListener('blur',stopLogoAnimation);
window.addEventListener('pagehide',stopLogoAnimation);
$('#overview-stage-slider').addEventListener('input', event => {
  const scheme = selectedScheme();
  if (!hasAccess() || state.screen !== 'overview' || !scheme) return;
  const profiles = overviewProfiles(scheme), index = Number(event.target.value);
  if (!Number.isSafeInteger(index) || index < 0 || index >= profiles.length) return;
  const profile = profiles[index];
  updateOverviewSelection(scheme, profile);
  window.CrucibleGraphPoints?.select(releaseKey(scheme.id, scheme.version), profileId(profile));
});
$('#overview-stage-slider').addEventListener('change', () => {
  const scheme = selectedScheme();
  if (hasAccess() && state.screen === 'overview' && scheme) {
    const profile = overviewSelectedProfile(scheme);
    if (profile) saveOverviewLevel(scheme, profile);
  }
});
for (const category of ['security', 'correctness']) $('#overview-' + category + '-button').addEventListener('click', event => {
  if (state.noteJustificationsAvailable !== true || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button) return;
  event.preventDefault(); openSchemeAssumptions(event.currentTarget, category);
});
for (const brand of document.querySelectorAll('a.brand, a.brand-wordmark')) brand.addEventListener('click', event => {
  if (event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
  event.preventDefault();
  navigateTop('#home');
});
$('#nav-challenge').addEventListener('click', () => navigateTop('#challenge'));
for (const id of ['#review-notebook-workspace', '#proposal-detail']) $(id).addEventListener('click', rememberReviewSource);
for (const id of ['#profile-review-link','#review-center-button']) $(id).addEventListener('click', event => {
  event.preventDefault();
  if (!canUseReviewCenter()) return;
  closeAccountMenu();
  navigateTop(reviewerRoute(state.canReviewProposals ? 'flagged' : state.canInviteParticipants ? 'requests' : 'accounts'));
});
$('#scheme-map-button').addEventListener('click', () => navigateTop('#challenge?view=map'));
const schemeMapEntry = $('#scheme-map-button').parentElement;
schemeMapEntry.addEventListener('pointerenter', () => schemeMapEntry.classList.remove('is-hint-dismissed'));
const withinSchemeMapHint = event => {
  const box = $('#scheme-map-hint').getBoundingClientRect();
  return event.clientX >= box.left && event.clientX <= box.right && event.clientY >= box.top - 7 && event.clientY <= box.bottom;
};
schemeMapEntry.addEventListener('pointerleave', event => {
  schemeMapEntry.classList.toggle('is-hint-hover', withinSchemeMapHint(event));
  schemeMapEntry.classList.remove('is-hint-dismissed');
});
document.addEventListener('pointermove', event => {
  if (schemeMapEntry.classList.contains('is-hint-hover') && !withinSchemeMapHint(event)) schemeMapEntry.classList.remove('is-hint-hover');
});
$('#scheme-map-button').addEventListener('blur', () => schemeMapEntry.classList.remove('is-hint-dismissed'));
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && (document.activeElement === $('#scheme-map-button') || schemeMapEntry.matches(':hover') || schemeMapEntry.classList.contains('is-hint-hover'))) schemeMapEntry.classList.add('is-hint-dismissed');
});
$('#propose-scheme-button').addEventListener('click', () => navigateTop('#propose'));
$('#nav-people').addEventListener('click', () => navigateTop('#people'));
$('#nav-menu-people').addEventListener('click', () => navigateTop('#people'));
$('#points-help-button').addEventListener('click', () => {
  if (hasAccess() && state.screen === 'people' && !pointsHelpDialog.open) openDialog(pointsHelpDialog, $('#points-help-button'));
});
$('#nav-notebook').addEventListener('click', () => navigateTop('#notebook'));
$('#nav-bounties').addEventListener('click', () => navigateTop('#bounties'));
$('#refresh-people').addEventListener('click', () => loadPeople());
$('#more-people').addEventListener('click', () => loadPeople(true));
$('#nav-about').addEventListener('click', () => navigateTop('#about'));
$('#nav-research').hidden = !RESEARCH_ENABLED;
$('#nav-research').addEventListener('click', () => { if (RESEARCH_ENABLED) navigateTop('#research'); });
$('#retry-research').addEventListener('click', loadResearch);
$('#add-finding').addEventListener('click', () => openFinding());
$('#more-findings').addEventListener('click', () => loadFindings(true));
$('#finding-target').addEventListener('change', () => { renderFindingProfiles(); loadSupportingRecoveries(); });
$('#finding-recovery').addEventListener('change', () => {
  const selected = research.recoveries.find(item => item.id === $('#finding-recovery').value);
  if (selected) {
    for (const checkbox of $('#finding-profiles').querySelectorAll('input')) {
      if (checkbox.value === selected.profile_id) checkbox.checked = true;
    }
  }
});
const targetTabs = [...document.querySelectorAll('[data-target-kind]')];
for (const [index, tab] of targetTabs.entries()) {
  tab.addEventListener('click', () => chooseTargetKind(tab.dataset.targetKind));
  tab.addEventListener('keydown', event => {
    const indices = {ArrowRight: (index + 1) % targetTabs.length, ArrowLeft: (index - 1 + targetTabs.length) % targetTabs.length, Home: 0, End: targetTabs.length - 1};
    if (event.key in indices) {
      event.preventDefault();
      chooseTargetKind(targetTabs[indices[event.key]].dataset.targetKind, true);
    }
  });
}

for (const event of ['pointerenter', 'focus']) {
  $('#nav-people').addEventListener(event, () => primeRead('people', '/api/people?limit=50&offset=0&include_records=false'));
  $('#account-handle').addEventListener(event, () => {
    if (state.user) primeRead('person:' + state.user.handle.toLowerCase(), '/api/people/' + encodeURIComponent(state.user.handle) + '?include_milestones=false');
  });
  $('#nav-notebook').addEventListener(event, () => {
    if (!browseWarmAllowed() || notebookAssetsReady) return;
    void loadNotebookAsset('/notebook/notebook.css', true).catch(() => {});
    for (const path of ['/notebook/seed.js', '/notebook/store.js', '/notebook/statement-workflow.js', '/notebook/notebook.js']) void loadNotebookAsset(path).catch(() => {});
  });
  $('#nav-bounties').addEventListener(event, () => {
    if (!bountyFeatureAvailable() || !browseWarmAllowed() || navigator.connection?.saveData) return;
    const owner = state.user?.id, csrf = state.csrf, lifecycle = documentEpoch;
    void ensureNotebookAssets().then(() => {
      if (ownsDocument(lifecycle) && browseWarmAllowed() && state.user?.id === owner && state.csrf === csrf) return getNotebookWorkspace().warm('bounties');
    }).catch(() => {});
  });
  $('#scheme-map-button').addEventListener(event, () => {
    if (!browseWarmAllowed() || navigator.connection?.saveData) return;
    const owner = state.user?.id, csrf = state.csrf, lifecycle = documentEpoch;
    void ensureNotebookAssets().then(() => {
      if (ownsDocument(lifecycle) && browseWarmAllowed() && state.user?.id === owner && state.csrf === csrf) return getNotebookWorkspace().warm('map');
    }).catch(() => {});
  });
}
async function initialize() {
  if (documentRetired) return;
  const token = ++initializationRequest, lifecycle = documentEpoch;
  initializationPending = true;
  let revision = state.sessionRevision;
  const current = () => !documentRetired && lifecycle === documentEpoch && token === initializationRequest && revision === state.sessionRevision;
  globalError('');
  if (!state.sessionResolved) {
    $('#access-loading-preview').hidden = false;
    $('#access-workspace').setAttribute('aria-busy', 'true');
    $('#access-workspace').removeAttribute('data-catalogue-pending');
    const path = window.location.hash.split('?')[0];
    setText('#access-title', path === '#bounties' ? 'Bounties' : path === '#notebook' ? 'Notes' : path === '#about' ? 'About us' : path === '#people' ? 'Leaderboard' : path === '#activity' ? 'My activity' : 'Crucible');
    $('#access-title').removeAttribute('aria-hidden');
    window.CruciblePendingPage?.apply();
    setText('#access-description', 'Checking access…');
  }
  $('#retry-button').disabled = true;
  $('#challenge-loading').hidden = false;
  capturePasswordResetLink();
  captureInvitation();
  try {
    const session = await api('/api/session', undefined, {initialSession: true});
    if (!current()) return;
    setSession(session);
    revision = state.sessionRevision;
    // Public preview entry carries only a bounded UI intent, never identity or
    // admission. Resolve the real session first; ordinary link checks still run.
    const entry = new URLSearchParams(window.location.search || '').get('entry');
    if (entry === 'join' || entry === 'signin') {
      const entryURL = new URL(window.location.href);
      entryURL.searchParams.delete('entry');
      window.history.replaceState(window.history.state, '', entryURL.pathname + entryURL.search + entryURL.hash);
      if (!hasAccess() && !['suspended','revoked'].includes(state.access?.status)) {
        if (entry === 'join') openCreateAccount($('#access-create-account'));
        else signInExistingAccount($('#access-sign-in'));
        return;
      }
    }
    if (await handleAuthenticationRoute()) return;
    if (!current()) return;
    if (!hasAccess()) return;
    await loadAuthorizedWorkspace();
  } catch (error) {
    if (!current()) return;
    if (hasAccess()) { showRouteLoading(); showInlineError(routeLoadingTarget(), error.message, initialize); }
    else {
      document.body.removeAttribute('data-access-pending');
      $('#access-loading-preview').hidden = true;
      $('#access-workspace').setAttribute('aria-busy', 'false');
      if (!state.sessionResolved && error.code === 'network_unreachable') {
        const retry = node('button', 'Try again', 'text-button'); retry.type = 'button';
        retry.id = 'access-retry'; retry.addEventListener('click', initialize);
        $('#access-description').replaceChildren(node('span', 'Access could not be checked. Check your connection, then '), retry);
      } else {
        globalError(error.message);
        if (!state.sessionResolved) setText('#access-description', 'Access could not be checked. Try again.');
      }
    }
    $('#challenge-loading').hidden = true;
  } finally {
    if (token === initializationRequest) initializationPending = false;
    if (current()) $('#retry-button').disabled = false;
  }
}
setInterval(updateClock, 1000);
setInterval(() => { if (!document.hidden) synchronizeSession(); }, 60000);
// Optional page orientation shares the real guides' geometry and lifecycle guards.
newcomerOrientation = window.CrucibleOrientation?.create({
  launcher:$('#how-it-works'),
  context:() => !documentRetired && state.ready && hasAccess() && state.user ? JSON.stringify([state.user.id,state.csrf,documentEpoch]) : null,
  navigate:(route,{restore = false} = {}) => { if (restore || orientationReadRoute(route)) navigateTop(route); },
  allowedRoute:orientationReadRoute,
  isHome:() => state.screen === 'home',
  steps:orientationHelpSteps,
  journey:gettingStartedSteps,
  pageKey:orientationPageKey,
  syncRoute:orientationSyncRoute,
  flushRoute:flushOverviewRoute,
  overview:() => [
    {route:'#propose',icon:'proposal',title:'Propose a scheme',body:'Bring a construction. We’ll guide your submission.',action:'propose',featured:true},
    {route:'#challenge',icon:'schemes',title:'Schemes',body:'Explore cryptographic constructions.'},
    ...(bountyFeatureAvailable() ? [{route:'#bounties',icon:'bounties',title:'Bounties',body:'Tackle research tasks.'}] : []),
    {route:'#notebook',icon:'notes',title:'Notes',body:'Read and share evidence.'},
    {route:'#activity?kind=notes',icon:'activity',title:'My activity',body:'Track your submissions and reviews.'},
    {route:'#people',icon:'people',title:'Leaderboard',body:'See contributors and points.'},
    {route:'#people',icon:'points',title:'How points work',body:'See what earns points.',action:'points'}
  ],
  actions:{
    propose:() => { startLiveGuide('scheme'); navigateTop('#propose'); },
    points:() => openPointsHelp()
  },
  getStarted:startGettingStarted,
  presentation:{create:() => createGuideOverlay('orientation-guide-mask'),place:positionGuide,anchor:guideAnchor},
  onStart:() => {
    orientationReturnRoute = liveGuide ? window.location.hash : null; orientationSuspended = true;
    liveGuidePanel.hidden = true; liveGuideOverlay?.setAttribute('hidden',''); setHomeFeatureLink(null);
  },
  onStop:reason => {
    orientationSuspended = false; const route = orientationReturnRoute; orientationReturnRoute = null;
    if (reason === 'pagehide' || !hasAccess()) return;
    if (liveGuide?.intro) delete liveGuide.introRevealTarget;
    if (reason === 'action' && liveGuide) liveGuideMinimized = true;
    if (route && liveGuide?.owner === state.user?.id && ['close','complete'].includes(reason)) navigateTop(route);
    renderLiveGuide();
  }
});
$('#home-agent-entry').append(createAgentHandoff({label:'Connect your AI agent',prompt:schemeAgentPrompt,current:() => state.screen === 'home',key:() => JSON.stringify([state.screen,state.schemeId,state.schemeVersion])}));

registrationController = window.CrucibleRegistration?.create({api,
  context:()=>({accountId:state.user?.id,csrf:state.csrf,enabled:state.auth?.registration_flow,
    github:state.auth?.github_enabled,now:now()}),
  panel:()=>showAuthPanel('registration'),
  title:(heading,copy)=>{setText('#auth-title',heading);setText('#auth-description',copy);$('#auth-description').hidden=!copy;},
  joined:async data=>{setSession(data);clearInvitation();authDialog.close();await finishAuthentication();},
  signIn:()=>signInExistingAccount($('#registration-signin')),
  startGitHub:async (registration,canNavigate=()=>true)=>{
    const data=await api('/api/auth/github/start',{mode:'signup',registration,return_route:'#home'});
    const url=new URL(data.authorization_url);
    if(url.origin!=='https://github.com'||url.pathname!=='/login/oauth/authorize'||url.username||url.password)throw new Error('GitHub signup could not be started. Try again.');
    if(canNavigate())window.location.assign(url.href);
  }
});
initialize();
