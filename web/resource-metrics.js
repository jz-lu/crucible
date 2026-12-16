/* Data-only resource publications. No uploaded HTML or code is rendered. */
(() => {
  'use strict';
  const cache = new Map(), selections = new Map();
  const freshFor = 60000, retainFor = 300000, maxReports = 24, maxBytes = 8 * 1024 * 1024;
  let revision = 0;
  const key = scheme => JSON.stringify([scheme.id, String(scheme.version)]);
  const requestKey = (scheme, publicationId) => key(scheme) + ':' + (publicationId || 'current');
  const states = new Set(['current', 'not_calculated', 'queued', 'failed', 'outdated', 'retired', 'cancelled', 'timed_out']);
  const stateLabels = {current: 'Current', not_calculated: '', queued: 'Queued', failed: 'Failed', outdated: 'Outdated', retired: 'Retired', cancelled: 'Cancelled', timed_out: 'Timed out'};
  const usable = entry => entry?.data && Date.now() - entry.loadedAt < retainFor ? entry.data : null;
  const currentData = scheme => usable(cache.get(requestKey(scheme)));
  const operations = [['keygen', 'Key generation'], ['encapsulate', 'Encapsulation'], ['decapsulate', 'Decapsulation']];
  const operationDescriptions = {
    keygen: 'Create a public key and a private key.',
    encapsulate: 'Use the public key to create a shared secret and a ciphertext.',
    decapsulate: 'Use the private key and ciphertext to recover the shared secret.'
  };
  let operationHintSequence = 0;
  const views = {
    public: [['public_key', 'Public key'], ['fresh', 'Fresh exchange']],
    cipher: [['ciphertext', 'Ciphertext']],
    computation: [['warm', 'Operation time']]
  };
  const labels = Object.fromEntries(Object.values(views).flat());
  const field = view => view === 'stack' ? 'stack_evidence' : view === 'heap_stack' ? 'memory_evidence' : 'native_evidence';
  const number = value => typeof value === 'number' && Number.isFinite(value) && value >= 0 ? value : null;
  const sampleCount = value => Number.isSafeInteger(value) && value > 0 ? value : null;
  function rssScope(record) {
    const method = record?.profile?.method, environment = record?.profile?.environment;
    const includesLauncher = environment?.os === 'Linux' && ['serialized-native-honest-v1', 'serialized-native-honest-v2'].includes(method?.id);
    if (includesLauncher) return {includesLauncher, text: 'Linux getrusage RSS includes the pre-exec Python launcher’s memory high-water mark. These retained values are not the current executable’s RSS alone.'};
    const declared = method?.memory?.rss_methods?.[environment?.os];
    return {includesLauncher: false, text: declared?.id === environment?.rss_method && typeof declared?.scope === 'string' ? declared.scope : ''};
  }
  function timingRange(p) {
    return p.q1 !== null && p.q3 !== null ? `${p.q1}–${p.q3}` : '—';
  }
  function pointDescription(p, unit, timed) {
    if (!timed) return `${p.label}: ${p.text} ${unit.toLowerCase()}`;
    return `${p.label}: median ${p.text} ${unit.toLowerCase()}; ${p.q1 !== null && p.q3 !== null ? 'middle 50% ' + timingRange(p) + ' ' + unit.toLowerCase() : 'quartiles unavailable'}; ${p.samples === null ? 'sample count unavailable' : p.samples + ' samples'}. Within-run variation, not a confidence interval or hardware correction.`;
  }
  function exact(value) {
    if (Number.isSafeInteger(value) && value >= 0) return String(value);
    if (value?.type === 'integer' && typeof value.decimal === 'string' && /^(0|[1-9][0-9]*)$/.test(value.decimal)) return value.decimal;
    return null;
  }
  function coordinate(value) {
    const text = exact(value);
    return text !== null && BigInt(text) <= BigInt(Number.MAX_SAFE_INTEGER) ? Number(text) : null;
  }
  function element(tag, text, className) {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = String(text);
    if (className) node.className = className;
    return node;
  }
  function svg(tag, attrs = {}, text) {
    const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
    for (const [name, value] of Object.entries(attrs)) node.setAttribute(name, value);
    if (text !== undefined) node.textContent = String(text);
    return node;
  }
  function control(caption, values, current, change) {
    const label = element('label', caption + ' ', 'resource-control'), select = element('select');
    select.setAttribute('aria-label', caption);
    for (const [value, text] of values) { const option = element('option', text); option.value = value; select.append(option); }
    select.value = current; select.addEventListener('change', () => {
      const chart = select.closest('.resource-chart'), focused = document.activeElement === select;
      change(select.value);
      if (focused) chart?.querySelector('select[aria-label="' + caption + '"]')?.focus();
    }); label.append(select); return label;
  }
  // A chart can outlive the current edition of the measurement note.
  // The December pilot predates comparison IDs. Only its profile uses revision 2.
  const methodNotes = new Map([
    ['provisional:83e84f957d543794354751a8c2fb6f8329669efc0abee0e9e574bd97ef773ab8',
      'revision=2&sha256=2315de2598df4c4f52f3a31610955821048b92191e71b34b95b08000974c92c2'],
    ['same-machine:bb3e1bbb441b65e2f969a765251848c59dd80211f1f184b04197e9182875e0fc',
      'revision=3&sha256=e92e5b8be75e5fe6abb0dd03a76efd7ceb129fa89a267afc438be57483bf914b'],
  ]);

  function measurementSummary(record, publication) {
    const profile = record?.profile || {}, environment = profile.environment || record?.environment || {};
    const reference = profile.platform_context?.declaration?.reference_profile;
    const machine = reference?.physical_host?.cpu || environment.hardware?.['machdep.cpu.brand_string'] || environment.cpu;
    const summary = element('p', undefined, 'overview-chart-note resource-measurement-summary');
    const provisional = publication?.measurement_status === 'provisional';
    const diagnostic = publication?.measurement_status === 'diagnostic';
    const comparison = publication?.measurement_status === 'same-machine';
    // Some Linux ARM guests expose register identifiers in place of a CPU name.
    // Keep the exact inventory in the report and on the caption itself.
    const rawArm = typeof machine === 'string' && machine.startsWith('CPU architecture=') &&
      environment.os === 'Linux' && ['arm64', 'aarch64'].includes(environment.architecture);
    const label = rawArm ? 'Linux ARM64' : machine;
    const description = diagnostic ? 'Diagnostic median · GitHub runner'
      : comparison ? 'Median warm time · Reference VM'
      : provisional && publication?.source?.machine_profile_sha256 ? 'Provisional median · Reference VM'
      : provisional ? 'Provisional median time' : 'Median warm time';
    const caption = element('span', description + (label ? ' · ' + label : ''));
    if (rawArm) caption.title = machine;
    if (diagnostic) caption.title = 'Runner hardware varies. Use these timings only within this report.';
    summary.append(caption);
    const identity = comparison ? publication.provenance?.comparison_sha256
      : provisional ? publication.source?.machine_profile_sha256 : null;
    const edition = publication?.source?.kind === 'packaged-reference' &&
      methodNotes.get(publication.measurement_status + ':' + identity);
    if (edition) {
      const link = element('a', 'How these are measured');
      link.href = '#notebook?note=curated%3Aresearch-resource-measurement&' + edition;
      summary.append(link);
      return summary;
    }
    if (/^[a-f0-9]{64}$/.test(publication?.id)) {
      const link = element('a', 'Measurement report');
      link.href = '/api/resource-publications/' + publication.id + '/download'; summary.append(link);
    }
    return summary;
  }
  function operationButtons(current, change) {
    const group = element('div', undefined, 'overview-metric-options resource-operation-options');
    group.setAttribute('role', 'group'); group.setAttribute('aria-label', 'Operation');
    group.addEventListener('keydown', event => {
      const options = [...group.children];
      if (event.key !== 'Escape' || options.every(option => option.classList.contains('is-hint-dismissed'))) return;
      event.preventDefault(); options.forEach(option => option.classList.add('is-hint-dismissed'));
    });
    for (const [value, text] of operations) {
      const option = element('div', undefined, 'resource-operation');
      const button = element('button', text); button.type = 'button'; button.dataset.resourceOperation = value;
      const hint = element('span', operationDescriptions[value], 'resource-operation-hint');
      hint.id = 'resource-operation-hint-' + ++operationHintSequence; hint.setAttribute('role', 'tooltip');
      button.setAttribute('aria-describedby', hint.id);
      button.setAttribute('aria-pressed', String(value === current));
      button.addEventListener('click', event => {
        // WebKit can leave focus on the page after a pointer click. Keep the
        // selected operation as the starting point for the next Tab press.
        if (event.detail > 0 && document.activeElement !== button) button.focus({preventScroll: true});
        if (value === current) return;
        const card = button.closest('.overview-card'), focused = document.activeElement === button;
        change(value);
        if (focused) card?.querySelector('[data-resource-operation="' + value + '"]')?.focus({preventScroll: true});
      });
      option.addEventListener('mouseenter', () => option.classList.remove('is-hint-dismissed'));
      option.addEventListener('focusin', () => option.classList.remove('is-hint-dismissed'));
      option.append(button, hint); group.append(option);
    }
    return group;
  }
  function load(scheme, api, changed, {refresh = false, publicationId = null, speculative = false} = {}) {
    const id = requestKey(scheme, publicationId), old = cache.get(id);
    if (old?.status === 'loading') {
      if (changed) old.listeners.add(changed);
      if (!speculative) old.foreground = true;
      return old.task;
    }
    if (old && !refresh && Date.now() - (old.checkedAt || 0) < freshFor) {
      cache.delete(id); cache.set(id, old);
      return Promise.resolve({bytes: 0});
    }
    const entry = {status: 'loading', data: usable(old), loadedAt: old?.loadedAt, revision: old?.revision,
      signature: old?.signature, bytes: old?.bytes || 0, foreground: !speculative, listeners: new Set(changed ? [changed] : [])};
    cache.delete(id); cache.set(id, entry);
    while (cache.size > maxReports) cache.delete(cache.keys().next().value);
    entry.task = (async () => {
      let bytes = 0;
      try {
        const query = {scheme_id: scheme.id, version: scheme.version, projection: 'charts'};
        if (publicationId) query.publication_id = publicationId;
        const data = await api('/api/protocol/resources?' + new URLSearchParams(query), undefined, {readRecovery: true});
        if (cache.get(id) !== entry) return {bytes: 0};
        const signature = JSON.stringify(data);
        bytes = new TextEncoder().encode(signature).length;
        if (data.scheme_id !== scheme.id || String(data.version) !== String(scheme.version)) throw new Error('Resource report names another release.');
        if (!states.has(data.state) || !Array.isArray(data.historical)) throw new Error('Resource report has no lifecycle identity.');
        if (publicationId && data.publication?.id !== publicationId) throw new Error('Resource report names another publication.');
        if (data.publication && (!Array.isArray(data.resources?.configurations) || !Array.isArray(data.publication.binding?.profiles))) throw new Error('Resource report is incomplete.');
        if (bytes > maxBytes) throw new Error('Resource report exceeds the browsing cache limit.');
        entry.revision = signature === entry.signature ? entry.revision : ++revision;
        entry.signature = signature; entry.data = data; entry.bytes = bytes;
        entry.status = 'ready'; entry.checkedAt = entry.loadedAt = Date.now();
        let total = [...cache.values()].reduce((sum, item) => sum + (item.bytes || 0), 0);
        for (const [otherId, other] of cache) {
          if (total <= maxBytes) break;
          if (otherId !== id) { total -= other.bytes || 0; cache.delete(otherId); }
        }
      } catch (error) {
        if (cache.get(id) === entry) {
          entry.status = 'error'; entry.checkedAt = Date.now();
          if ([401, 403, 404, 410].includes(error?.status)) { entry.data = null; entry.loadedAt = 0; entry.bytes = 0; entry.signature = null; }
          // An unsuccessful optional read must not poison a later first visit.
          // Once a visible reader joins, it owns the ordinary error/retry state.
          if (!entry.foreground && !usable(entry)) cache.delete(id);
        }
      }
      if (cache.get(id) === entry) {
        const listeners = [...entry.listeners]; entry.listeners.clear();
        for (const listener of listeners) listener();
      }
      return {bytes};
    })();
    return entry.task;
  }
  function invalidateReads() {
    // A restored document can reuse completed snapshots, never the old visit's
    // in-flight promise or listeners. Late completions fail the identity check.
    for (const [id, entry] of cache) if (entry.status === 'loading') {
      if (usable(entry)) cache.set(id, {...entry, status: 'ready', checkedAt: 0, task: null, listeners: new Set()});
      else cache.delete(id);
    }
  }
  function point(row, view, op, profile, implementation) {
    if (!row) return {value: null, text: 'Not measured'};
    if (['public_key', 'private_key', 'ciphertext', 'fresh', 'cached'].includes(view)) {
      const value = view === 'fresh' ? row.communication?.fresh_exchange_bytes : view === 'cached' ? row.communication?.cached_exchange_bytes : row.sizes_bytes?.[view];
      return {value: coordinate(value), text: exact(value) ?? 'Not declared'};
    }
    const evidence = row[field(view)]?.find(item => item.comparison_profile === profile &&
      (!implementation || item.implementation?.sha256 === implementation.sha256));
    if (!evidence) return {value: null, text: 'Different measurement profile'};
    if (view === 'warm' || view === 'first') {
      const result = (view === 'warm' ? evidence.computation : evidence.first_call)?.[op];
      const stats = result?.duration_ns;
      if (result?.complete !== true || !evidence.platform_identified || number(stats?.median) === null) return {value: null, text: 'Not measured'};
      const quartiles = number(stats.q1) !== null && number(stats.q3) !== null && stats.q1 <= stats.median && stats.median <= stats.q3;
      return {value: stats.median / 1000, text: String(stats.median / 1000), q1: quartiles ? stats.q1 / 1000 : null, q3: quartiles ? stats.q3 / 1000 : null, samples: sampleCount(stats.n)};
    }
    if (view === 'rss') {
      const result = evidence.memory_components?.[op + ':rss'];
      return evidence.platform_identified && result?.complete === true ? {value: coordinate(result.values?.max), text: exact(result.values?.max) ?? 'Not measured', samples: result.values?.n} : {value: null, text: 'Not measured'};
    }
    const result = evidence.operations?.[op];
    return result?.measured === result?.planned && result?.measured > 0 ? {value: coordinate(result.max_observed_bytes), text: exact(result.max_observed_bytes) ?? 'Not measured', samples: result.measured} : {value: null, text: 'Not measured'};
  }
  function selection(scheme, cardId) {
    const id = key(scheme) + cardId;
    if (!selections.has(id)) selections.set(id, {view: views[cardId][0][0], op: 'keygen', profiles: {}, report: 'current'});
    return selections.get(id);
  }
  function reportControl(scheme, choice, redraw) {
    const reports = currentData(scheme)?.historical || [];
    const choices = [['current', 'Current resources']];
    for (const report of reports) {
      if (!/^[a-f0-9]{64}$/.test(report.id)) continue;
      const when = Number.isFinite(report.received_at) ? new Date(report.received_at * 1000).toLocaleDateString() : report.id.slice(0, 8);
      choices.push([report.id, `${when} · ${report.binding?.implementation?.id || 'Earlier report'}${report.completeness === 'complete' ? '' : ' · incomplete'}`]);
    }
    if (choice.report !== 'current' && !choices.some(([value]) => value === choice.report)) choices.push([choice.report, 'Selected report']);
    return choices.length > 1 ? control('Report', choices, choice.report, value => { choice.report = value; redraw(); }) : null;
  }
  function retryControl(scheme, choice, api, redraw) {
    const refresh = element('button', 'Refresh resource measurements', 'text-button'); refresh.type = 'button';
    refresh.addEventListener('click', () => load(scheme, api, redraw, {refresh: true, publicationId: choice.report === 'current' ? null : choice.report}));
    return refresh;
  }
  function render({scheme, cardId, target, profiles, profileId, profileLabel, stagePosition, named, recoveryFor, redraw, api, cleanPresentation = false, securityAxis = null, levelAxisLabel = null}) {
    if (!views[cardId]) return false;
    const choice = selection(scheme, cardId);
    if (cleanPresentation) { choice.view = views[cardId][0][0]; choice.report = 'current'; }
    const historical = choice.report !== 'current', publicationId = historical ? choice.report : null;
    const entry = cache.get(requestKey(scheme, publicationId)), data = usable(entry);
    if (!data) load(scheme, api, redraw, {publicationId});
    const publication = data?.publication, binding = publication?.binding;
    const localReport = ['local-reference', 'packaged-reference'].includes(publication?.source?.kind);
    const complete = publication?.completeness === 'complete';
    const eligible = complete && (historical || data?.state === 'current');
    const reportLabel = historical ? data?.selected_historical === false ? 'Selected report' : 'Historical' : 'Main';
    const view = choice.view, timed = ['warm', 'first'].includes(view);
    const computational = cardId === 'computation', unit = timed ? 'Microseconds' : 'Bytes';
    const rows = new Map((eligible ? data.resources.configurations : []).map(row => [row.configuration, row]));
    const mapping = new Map((binding?.profiles || []).map(row => [row.profile_id, row.configuration]));
    const evidence = [...rows.values()].flatMap(row => row[field(view)] || []);
    const methods = [...new Set(evidence.filter(row => row.implementation?.sha256 === binding?.implementation?.sha256).map(row => row.comparison_profile))].filter(value => typeof value === 'string' && value);
    if (!methods.includes(choice.profiles[field(view)])) choice.profiles[field(view)] = methods[0];
    const method = choice.profiles[field(view)];
    const measurement = evidence.find(row => row.comparison_profile === method && row.implementation?.sha256 === binding?.implementation?.sha256);
    const record = measurement ? {...(data.resources.measurement_profiles?.[method] || {}), ...measurement} : null;
    const rss = view === 'rss' ? rssScope(record) : null;
    let segment = 0;
    const points = profiles.map((profile, index) => {
      const reference = securityAxis?.reference(profile), stage = named ? index + 1 : stagePosition(profile);
      const x = securityAxis ? number(reference?.bits) : stage;
      if (x === null) segment++;
      return {...point(rows.get(mapping.get(profileId(profile))), view, choice.op, method, binding?.implementation),
        label: profileLabel(profile, scheme), x, stage, segment, id: profileId(profile),
        securityModel: securityAxis ? [reference?.model?.computation_model_id || reference?.model?.id, reference?.model?.unit].join(':') : ''};
    });
    const plottedPoints = securityAxis ? points.slice().sort((a, b) => (a.x ?? Infinity) - (b.x ?? Infinity) || a.stage - b.stage) : points;
    const recovery = recoveryFor?.(points.map(p => ({tier: p.stage, profileId: p.id, label: p.label}))) || {points: [], tier: null, label: '', meaning: ''};
    const axisLabel = securityAxis?.label || levelAxisLabel || (named ? 'Parameter set (see values)' : 'Challenge level');
    const attackBoundAxis = securityAxis?.kind === 'attack-bound';
    const estimateLabel = attackBoundAxis ? 'Attack work bound' : 'Security estimate';
    const missingEstimate = securityAxis?.emptyLabel || (attackBoundAxis ? 'No numerical attack bound' : 'No numerical security estimate');
    const bitsLabel = p => Number.isFinite(p.x) ? p.x.toLocaleString('en-US', {maximumFractionDigits: 1}) + ' ' + (securityAxis?.valueUnit || 'bits') : estimateLabel + ' unavailable';
    const description = p => p.label + (securityAxis ? ' · ' + bitsLabel(p) : '') + ' · ' + (p.value === null ? 'No comparable measurement' : p.value.toLocaleString('en-US', {maximumSignificantDigits: 4}) + (timed ? ' µs' : ' bytes'));
    const plotWidth = Math.max(220, Math.round(target.clientWidth || 480)), right = plotWidth - 15;
    const renderKey = JSON.stringify([key(scheme), cardId, choice, cleanPresentation, entry?.revision, Boolean(data), entry?.status === 'error', cache.get(requestKey(scheme))?.revision, points.map(p => [p.id, p.label, p.stage, p.x, p.securityModel]), securityAxis?.metric, axisLabel, named, recovery, plotWidth]);
    if (target.dataset.resourceRenderKey === renderKey) return true;
    const focused = document.activeElement?.closest('.resource-chart') === target ? document.activeElement : null;
    const focusChart = focused?.matches?.('.overview-svg') === true;
    const previewState = focusChart ? window.CrucibleGraphPoints?.capturePreview(focused) : null;
    const focusLabel = focusChart ? null : focused?.getAttribute('aria-label'), focusRefresh = focused?.dataset.resourceRefresh === 'true';
    const focusOperation = focused?.dataset.resourceOperation;
    const focusSummary = focused && !focusLabel && !focusRefresh;
    const detailsOpen = target.querySelector('details')?.open === true;
    target.replaceChildren();
    target.dataset.resourceRenderKey = renderKey;
    target.dataset.plotWidth = String(plotWidth);
    target.classList.add('resource-chart');
    const heading = document.querySelector('#overview-title-' + cardId);
    if (heading) heading.textContent = computational ? 'Computation' : labels[view];
    document.querySelector('#overview-badge-' + cardId).textContent = historical ? reportLabel : publication?.source?.kind === 'packaged-reference' ? 'Reference measurement' : localReport ? 'Local measurement' : stateLabels[data?.state] || '';
    const controls = element('div', undefined, 'resource-controls' + (cleanPresentation ? ' resource-clean-controls' : ''));
    if (!cleanPresentation && views[cardId].length > 1) controls.append(control('Measure', views[cardId], view, value => { choice.view = value; redraw(); }));
    if (computational) controls.append(cleanPresentation
      ? operationButtons(choice.op, value => { choice.op = value; redraw(); })
      : control('Operation', operations, choice.op, value => { choice.op = value; redraw(); }));
    if (controls.childElementCount) target.append(controls);
    const measured = points.filter(p => p.value !== null && Number.isFinite(p.x));
    const xs = points.map(p => p.x).filter(Number.isFinite), low = xs.length ? Math.min(...xs) : 0, high = xs.length ? Math.max(...xs) : 0;
    const maximum = Math.max(1, ...measured.map(p => p.value));
    const scaleX = value => !Number.isFinite(value) ? NaN : high === low ? plotWidth / 2 + 15 : 48 + (value - low) * (right - 48) / (high - low);
    const coordinates = new Map(points.map(p => [p.stage, p.x]));
    const x = stage => scaleX(coordinates.get(stage));
    const y = value => 190 - value * 147 / maximum;
    const chartLabel = labels[view] + (rss?.includesLauncher ? ' · includes launcher memory' : '');
    const chart = svg('svg', {viewBox: `0 0 ${plotWidth} 240`, role: 'img', class: 'overview-svg', 'aria-label': `${chartLabel} by ${securityAxis ? axisLabel.toLowerCase() : named ? 'parameter set' : 'level'}`});
    const positions = securityAxis ? ' ' + securityAxis.description + ' Configurations without a numerical estimate are not positioned on this axis.' : !points.length ? ' No challenge levels published.' : named ? ' Distinct named parameter sets are not interpolated.' : xs.length ? ` Challenge levels ${low} to ${high}.` : ' No valid level coordinates published.';
    const recoveryMeaning = securityAxis ? 'Red markers identify recovered configurations at ' + (attackBoundAxis ? 'the plotted attack work bounds' : 'their estimated security') + '; other configurations do not inherit the recovery.' : recovery.meaning;
    chart.append(svg('title', {}, chartLabel), svg('desc', {}, `${measured.length} comparable observations. Missing values are gaps.${positions}${timed ? ' Dots show medians. Sample variation is retained in ' + (cleanPresentation ? 'the measurement report.' : 'Values, method & source.') : ''}${rss?.text ? ' ' + rss.text : ''}${recovery.label ? ' ' + recovery.label + '. ' + recoveryMeaning : ''}`));
    chart.append(svg('text', {x: 48, y: 19, class: 'chart-axis-title'}, unit));
    if (!securityAxis && Number.isFinite(recovery.tier) && x(recovery.tier) > 48) chart.append(svg('rect', {x: 48, y: 43, width: x(recovery.tier) - 48, height: 147, class: 'chart-recovery-area', 'aria-hidden': 'true'}));
    for (let i = 0; i <= 3; i++) chart.append(svg('line', {x1: 48, x2: right, y1: 43 + i * 49, y2: 43 + i * 49, class: 'chart-gridline'}));
    chart.append(svg('path', {d: `M48 43V190H${right}`, class: 'chart-axis'}));
    for (const value of [0, maximum]) chart.append(svg('text', {x: 40, y: y(value) + 4, 'text-anchor': 'end', class: 'chart-tick'}, value.toLocaleString('en-US', {maximumSignificantDigits: 4})));
    if (xs.length) for (const value of [...new Set([low, securityAxis ? (low + high) / 2 : xs[Math.floor((xs.length - 1) / 2)], high])]) chart.append(svg('text', {x: scaleX(value), y: 210, 'text-anchor': 'middle', class: 'chart-tick'}, securityAxis ? value.toLocaleString('en-US', {maximumFractionDigits: 1}) : value));
    const interactiveAxis = typeof securityAxis?.switchModel === 'function' && axisLabel.startsWith(securityAxis.switchLabel);
    if (!interactiveAxis) chart.append(svg('text', {x: plotWidth / 2 + 10, y: 235, 'text-anchor': 'middle', class: 'chart-axis-title'}, axisLabel));
    let path = '', connected = false, previous = null;
    for (const p of plottedPoints) {
      if (p.value === null || !Number.isFinite(p.x)) { connected = false; continue; }
      path += `${connected && (!securityAxis || previous.securityModel === p.securityModel && previous.segment === p.segment) ? 'L' : 'M'}${scaleX(p.x)} ${y(p.value)} `; connected = true; previous = p;
    }
    if (!named && path) chart.append(svg('path', {d: path, class: 'chart-series'}));
    for (const p of measured) {
      const dot = svg('circle', {cx: scaleX(p.x), cy: y(p.value), r: 3, class: 'chart-point' + (measured.length > 20 ? ' chart-idle-muted' : ''), 'data-profile-id': p.id, 'data-tier': p.stage, 'data-value': p.value, 'aria-hidden': 'true', ...(securityAxis ? {'data-security-bits': p.x} : {})});
      dot.append(svg('title', {}, pointDescription(p, unit, timed) + (securityAxis ? ' ' + estimateLabel + ': ' + bitsLabel(p) + '.' : '') + (rss?.includesLauncher ? ' Includes pre-exec launcher memory.' : ''))); chart.append(dot);
    }
    if (!measured.length && !interactiveAxis) {
      const empty = securityAxis && points.some(p => p.value !== null) ? missingEstimate : publication ? complete ? 'No comparable measurements' : 'Incomplete report · not plotted' : data ? 'Resources not calculated' : entry?.status === 'error' ? 'Resources unavailable' : '';
      chart.append(svg('text', {x: plotWidth / 2 + 10, y: 110, 'text-anchor': 'middle', class: 'chart-empty-label'}, empty));
    }
    for (const p of recovery.points) {
      if (!Number.isFinite(x(p.tier))) continue;
      const marker = svg('line', {x1: x(p.tier), x2: x(p.tier), y1: 43, y2: 190, class: 'chart-recovery-line', 'data-tier': p.tier, 'data-profile-id': p.profileId});
      marker.append(svg('title', {}, named ? 'Recovered · ' + p.label : recovery.label)); chart.append(marker);
    }
    const readout = element('div', undefined, 'chart-point-readout');
    if (interactiveAxis) {
      const plot = element('div', undefined, 'resource-plot'), caption = element('div', undefined, 'resource-axis-caption');
      const toggle = element('button', securityAxis.switchLabel, 'resource-model-switch');
      toggle.type = 'button'; toggle.dataset.resourceModelSwitch = 'true';
      toggle.setAttribute('aria-label', 'Switch to ' + (securityAxis.metric === 'quantum' ? 'classical' : 'quantum') + ' attack estimates');
      toggle.addEventListener('click', () => {
        const restore = document.activeElement === toggle;
        securityAxis.switchModel();
        if (restore) target.querySelector('[data-resource-model-switch]')?.focus({preventScroll:true});
      });
      caption.append(toggle, element('span', axisLabel.slice(securityAxis.switchLabel.length)));
      plot.append(chart, caption);
      if (!measured.length) plot.append(element('p', points.some(p => p.value !== null) ? missingEstimate : entry?.status === 'loading' ? 'Loading measurements…' : 'No comparable measurements', 'resource-model-empty'));
      target.append(plot, readout);
    } else target.append(chart, readout);
    window.CrucibleGraphPoints?.attach({svg: chart, readout,
      key: JSON.stringify([scheme.id, String(scheme.version)]),
      interactionKey: JSON.stringify([cardId, view, choice.op, choice.report]), previewState,
      points: plottedPoints.map(p => ({...p, position: p.stage})), x, y,
      onReadout: cleanPresentation ? (p, content) => {
        content.append(element('span', p.label + (securityAxis ? ' · ' + bitsLabel(p) : ''), 'chart-point-stage'));
        const value = element('span', undefined, 'chart-point-value');
        if (p.value === null) value.append(element('span', 'Not measured', 'chart-point-unit'));
        else {
          value.append(element('strong', p.value.toLocaleString('en-US', {maximumSignificantDigits: 4})));
          value.append(element('span', timed ? 'µs' : 'bytes', 'chart-point-unit'));
        }
        content.append(value);
      } : undefined,
      describe: description});
    if (recovery.label) target.append(element('p', recovery.label, 'overview-recovery-note'));
    if (cleanPresentation) {
      target.classList.toggle('overview-chart-empty', !measured.length && !interactiveAxis);
      const unpositioned = securityAxis && points.some(p => p.value !== null) && !measured.length;
      target.classList.toggle('resource-coordinate-missing', Boolean(unpositioned));
      if (!measured.length && !interactiveAxis) {
        chart.setAttribute('aria-hidden', 'true'); chart.setAttribute('tabindex', '-1');
        const empty = element('div', undefined, 'overview-empty-state');
        empty.append(element('p', unpositioned ? missingEstimate : entry?.status === 'loading' ? 'Loading measurements…' : publication ? complete ? 'No comparable measurements' : 'This report is incomplete' : 'No measurements available in this view', 'overview-empty-title'));
        empty.append(element('p', unpositioned ? 'Resource values are available, but this ' + (attackBoundAxis ? 'attack' : 'security') + ' model does not provide coordinates for the graph.' : publication ? 'No compatible values are available for this operation and measurement profile.' : 'A complete report for this release is needed to plot these values.'));
        target.append(empty);
      }
      const actions = element('div', undefined, 'resource-evidence-links resource-chart-actions');
      if (entry?.status === 'error') {
        target.append(element('p', data ? 'Refresh failed · retained measurements shown.' : 'Measurements unavailable.', 'overview-chart-note resource-summary'));
        const retry = retryControl(scheme, choice, api, redraw); retry.textContent = 'Try again'; retry.dataset.resourceRefresh = 'true'; actions.append(retry);
      }
      if (actions.childElementCount) target.append(actions);
      if (computational && record) target.append(measurementSummary(record, publication));
      if (focusChart) chart.focus({preventScroll: true});
      else if (focusOperation) target.querySelector('[data-resource-operation="' + focusOperation + '"]')?.focus({preventScroll: true});
      else if (focusRefresh) target.querySelector('[data-resource-refresh]')?.focus({preventScroll: true});
      return true;
    }
    const notes = {
      public_key: 'Complete serialized public key. Shared built-in parameters are recorded in the evidence.',
      private_key: 'Serialized private-key storage. This is local storage, not transmitted communication.',
      fresh: 'Primitive payload for setup delivery, one public key and one ciphertext. Application framing and certificates are outside this profile.',
      ciphertext: 'Complete serialized ciphertext.', cached: 'Ciphertext payload with the recipient key and required public setup already cached.',
      warm: 'Median warm operation time. Process startup and warmups are outside these samples.',
      first: 'Median of one first call per fresh worker, kept separate from warm operation timings.',
      rss: 'Maximum observed fresh-worker resident RAM, including initialization, dependencies and caller buffers. Baseline is retained in the evidence; it is not subtracted.',
      stack: 'Maximum observed stack watermark in the 8 MiB probe. Reserved but unwritten stack can be missed.',
      heap_stack: 'Maximum observed tracked heap plus stack in the same Massif snapshot, including estimated allocator overhead. Code, static data and some allocations are outside this instrument.'
    };
    const stateDetail = {queued: 'The measurement workflow is queued.', failed: 'The latest measurement attempt failed.', cancelled: 'The latest measurement attempt was cancelled.', timed_out: 'The latest measurement attempt timed out.', outdated: 'No complete report matches the expected implementation and measurement policy.', retired: 'This resource binding has been retired.'};
    let summaryText = publication ? `${historical ? (reportLabel === 'Historical' ? 'Historical report' : reportLabel) + ' · ' : ''}${measured.length} of ${points.length} configurations shown.` : stateDetail[data?.state] || '';
    if (measured.length && timed) summaryText += ' Median.';
    if (measured.length && rss?.includesLauncher) summaryText += ' Includes pre-exec launcher memory.';
    if (entry?.status === 'error') summaryText = data ? 'Refresh failed. Retained report shown; retry below.' : 'The resource report could not be retrieved. Retry below.';
    const showSummary = !publication || historical || measured.length < points.length || rss?.includesLauncher || entry?.status === 'error';
    // Reserve the existing two-line status area while the report is pending.
    // A missing/outdated response must not push the following cards down.
    target.append(element('p', showSummary ? summaryText : '', 'overview-chart-note resource-summary'));
    const details = element('details'), summary = element('summary', 'Values, method & source'); details.append(summary); details.open = detailsOpen;
    if (!showSummary && summaryText) details.append(element('p', summaryText, 'overview-chart-note resource-summary'));
    const evidenceControls = element('div', undefined, 'resource-controls');
    const reports = reportControl(scheme, choice, redraw);
    if (reports) evidenceControls.append(reports);
    if (computational && methods.length > 1) evidenceControls.append(control('Measurement profile', methods.map(value => [value, value.slice(0, 12)]), method, value => { choice.profiles[field(view)] = value; redraw(); }));
    if (evidenceControls.childElementCount) details.append(evidenceControls);
    details.append(element('p', notes[view], 'overview-chart-note'));
    if (timed) {
      const sampling = record?.profile?.sampling;
      const plan = sampleCount(sampling?.workers) && (view === 'first' || sampleCount(sampling?.trials))
        ? view === 'first' ? ` Sampling plan: ${sampling.workers} fresh workers, one first call each.` : ` Sampling plan: ${sampling.workers} workers × ${sampling.trials} measured calls each.` : '';
      details.append(element('p', 'The table retains the middle 50% (sample quartiles). This is variation within one run, not a confidence interval or a hardware correction.' + plan, 'overview-chart-note'));
    }
    if (rss?.text) details.append(element('p', rss.text, 'overview-chart-note'));
    if (data?.lifecycle && stateDetail[data.lifecycle.phase]) details.append(element('p', stateDetail[data.lifecycle.phase], 'overview-chart-note'));
    if (data?.lifecycle?.reason === 'measurement_incomplete') details.append(element('p', 'The attempt did not produce complete measurements. Its retained report is available from Report.', 'overview-chart-note'));
    if (['rss', 'stack', 'heap_stack'].includes(view)) details.append(element('p', 'Observed peaks do not prove a worst-case device RAM requirement.', 'overview-chart-note'));
    const table = element('table'), header = element('tr');
    for (const title of timed ? ['Configuration', 'Median (µs)', 'Middle 50% (µs)', 'Samples'] : ['Configuration', unit, 'Samples']) header.append(element('th', title));
    const thead = element('thead'); thead.append(header); const tbody = element('tbody');
    for (const p of points) {
      const tr = element('tr'); tr.append(element('td', p.label), element('td', p.text));
      if (timed) tr.append(element('td', p.value === null ? '—' : timingRange(p)));
      tr.append(element('td', p.samples ?? '—')); tbody.append(tr);
    }
    table.append(thead, tbody); const scroll = element('div', undefined, 'overview-values-scroll'); scroll.tabIndex = 0;
    scroll.setAttribute('aria-label', chartLabel + ' values by ' + (named ? 'parameter set' : 'challenge level'));
    scroll.append(table); details.append(scroll);
    const source = publication?.source || {};
    if (publication) {
      const measured = localReport && typeof source.measured_at === 'string' ? Date.parse(source.measured_at) : NaN;
      const received = typeof publication.received_at === 'number' ? publication.received_at * 1000 : NaN;
      const date = Number.isFinite(measured) ? measured : received;
      const when = Number.isFinite(date) ? ` ${localReport ? 'Measured' : 'Published'} ${new Date(date).toLocaleString()}.` : '';
      details.append(element('p', `${reportLabel} implementation: ${binding.implementation.id}.${when}`, 'overview-chart-note'));
      if (publication.measurement_status === 'provisional') details.append(element('p', 'Provisional typical costs. Small differences may reflect machine variability.', 'overview-chart-note'));
      if (publication.measurement_status === 'diagnostic') details.append(element('p', 'GitHub runners use different hardware. Compare timings only within this report.', 'overview-chart-note'));
    }
    if (computational) {
      const methodDetails = {comparison_profile: method, implementation_sha256: binding?.implementation?.sha256,
        environment: record?.environment || record?.profile?.environment, method: record?.profile,
        compiler: record?.compiler || record?.profile?.compiler};
      details.append(element('pre', JSON.stringify(methodDetails, null, 2), 'resource-method'));
    }
    const links = element('p', undefined, 'resource-evidence-links');
    const evidenceLink = element('a', 'Download measurements & evidence');
    if (/^[a-f0-9]{64}$/.test(publication?.id)) { evidenceLink.href = '/api/resource-publications/' + publication.id + '/download'; links.append(evidenceLink); }
    if (['countableclouds/crucible-kems', 'countableclouds/crucible-schemes'].includes(source.repository) &&
        /^[a-f0-9]{40}$/.test(source.commit)) {
      const commit = element('a', 'Source commit ' + source.commit.slice(0, 8)); commit.href = 'https://github.com/' + source.repository + '/tree/' + source.commit; links.append(commit);
      if (/^[1-9][0-9]+$/.test(source.run_id)) { const run = element('a', 'Measurement workflow'); run.href = 'https://github.com/' + source.repository + '/actions/runs/' + source.run_id; links.append(run); }
    }
    details.append(links, element('p', (localReport ? 'Reference measurements with raw samples, source and runtime identities. ' : 'Repository workflow provenance and receipt consistency checks. ') + 'Security, correctness guarantees and side-channel resistance are assessed separately.', 'overview-chart-note'));
    const refresh = retryControl(scheme, choice, api, redraw); refresh.dataset.resourceRefresh = 'true'; details.append(refresh); target.append(details);
    if (focusChart) chart.focus({preventScroll: true});
    else if (focusLabel) target.querySelector('select[aria-label="' + focusLabel + '"]')?.focus({preventScroll: true});
    else if (focusRefresh) refresh.focus({preventScroll: true});
    else if (focusSummary) summary.focus({preventScroll: true});
    return true;
  }
  window.CrucibleResources = {load, render, invalidateReads, clear: () => { cache.clear(); selections.clear(); }, point, rssScope, exact, coordinate};
})();
