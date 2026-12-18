/* Production bounty view. Server records own terms, allowances and decisions. */
(() => {
  'use strict';
  const sorts = {'points-high': 'Highest points first', 'points-low': 'Lowest points first'};
  const bountyPhases = {all:'All statuses', draft:'Drafts', pending:'Awaiting review', changes_requested:'Changes requested', active:'Active', completed:'Completed', closed_bounty:'Closed', declined:'Not accepted', withdrawn:'Withdrawn', cancelled:'Cancelled'};
  const solutionPhases = {all:'All statuses', pending:'Awaiting review', declined:'Not accepted', withdrawn:'Withdrawn', awarded:'Awarded', not_reviewed:'Not reviewed', approved_no_award:'Approved, no award'};
  const personalView = status => ['mine', 'solutions'].includes(status);
  const collectionLabel = status => ({mine:'Your bounties', solutions:'Your solutions', past:'Past bounties', open:'Active bounties'})[status];
  const workTags = ['Construction', 'Implementation', 'Stress-test', 'Theory'];
  const workTag = tag => workTags.find(label => label.toLowerCase() === String(tag).trim().toLowerCase());
  function taskTags(tags, primary = false) {
    const result = el('div', primary ? 'bty-work-tags' : 'bty-skills');
    for (const tag of [...new Set(tags.map(value => primary ? workTag(value) : !workTag(value) && value).filter(Boolean))]) result.append(el('span', '', tag));
    result.hidden = !result.childElementCount; return result;
  }
  const statuses = {draft: 'Draft', submitted: 'Awaiting review', pending: 'Awaiting review', changes_requested: 'Changes requested', open: 'Active', under_review: 'Under assessment', frozen: 'Under assessment', completed: 'Completed', closed: 'Closed', withdrawn: 'Withdrawn', declined: 'Not accepted', cancelled: 'Cancelled'};
  const contributionStatuses = {pending:'Awaiting review', qualified:'Previously approved', declined:'Not accepted', awarded:'Awarded'};
  const el = (tag, cls, text) => { const node = document.createElement(tag); if (cls) node.className = cls; if (text !== undefined) node.textContent = String(text); return node; };
  function button(text, action, cls = 'nb-button') {
    const node = el('button', cls, text); node.type = 'button'; node.addEventListener('click', action); return node;
  }
  let fieldNumber = 0;
  function field(label, name, value, {rows, options, max = 2000, required = true, placeholder, counter = false} = {}) {
    const wrap = el('label', 'nb-field'), input = el(options ? 'select' : rows ? 'textarea' : 'input');
    const labelRow = el('span'), caption = el('span', '', label); caption.id = 'bounty-field-' + ++fieldNumber; labelRow.append(caption);
    if (required) { const mark = el('span', 'nb-required-marker', ' *'); mark.setAttribute('aria-hidden', 'true'); labelRow.append(mark); }
    wrap.append(labelRow); input.name = name; input.required = required; input.setAttribute('aria-labelledby', caption.id);
    if (rows) input.rows = rows;
    if (!options) input.maxLength = max;
    if (placeholder) input.placeholder = placeholder;
    if (options) for (const [key, text] of options) { const option = el('option', '', text); option.value = key; input.append(option); }
    input.value = value ?? ''; wrap.append(input);
    if (counter) {
      const count = el('small', 'bty-character-count'); count.id = caption.id + '-count';
      input.setAttribute('aria-describedby', count.id);
      const update = () => { count.textContent = input.value.length + ' / ' + max + ' characters'; };
      input.addEventListener('input', update); update(); wrap.append(count);
    }
    return {wrap, input};
  }
  function reward(value) {
    return el('span', 'bty-points', Number.isSafeInteger(value) && value >= 0 ? value.toLocaleString('en-US') + ' points' : 'Reward not set');
  }
  function unavailableBoost(task, cls = 'nb-button') {
    // On an active bounty, only ownership and a previous boost remove this capability.
    const reason = task.boosted_by_you ? 'You have already boosted this bounty' : 'You may not boost your own bounty';
    const label = task.boosted_by_you ? 'Boosted' : 'Boost';
    const control = el('button', cls + ' bty-boost-unavailable', label);
    control.setAttribute('data-guide-boost','');
    if (task.boosted_by_you) {
      const check = el('span', 'bty-boost-check', '✓'); check.setAttribute('aria-hidden', 'true'); control.append(check);
    }
    control.title = reason; control.setAttribute('aria-label', label); control.setAttribute('aria-description', reason);
    control.type = 'button'; control.disabled = true; return control;
  }
  function statusBadge(status, extra = '') {
    const badge = el('span', 'nb-row-state bty-status' + (extra ? ' ' + extra : ''), statuses[status] || status);
    badge.dataset.bountyStatus = status;
    badge.classList.toggle('nb-in-review', ['submitted','pending','under_review','frozen'].includes(status));
    return badge;
  }
  function contributionState(task, item) {
    const status = item.status === 'partial' ? 'pending' : item.status;
    if (status === 'withdrawn') return {status, label:'Withdrawn', description:'The private solution note was deleted. This submission cannot receive an award.'};
    // A recorded approval/pending claim is historical once another solution
    // receives the single award. Never invent a decline or promise more review.
    if (['completed','closed','cancelled'].includes(task.status) && ['pending','qualified'].includes(status)) {
      const completed = task.status === 'completed';
      const label = {pending:'Not reviewed',qualified:'Approved, no award'}[status];
      const summary = completed ? 'Another solution received the award.' : task.status === 'closed' ? 'The bounty was closed without an award.' : 'The bounty was cancelled.';
      const description = status === 'pending'
        ? completed ? 'Another solution received the bounty award before this submission was reviewed.' : summary + ' This submission was not reviewed.'
        : summary + ' This submission was approved but did not receive the bounty award.';
      return {status:task.status,label,summary,description};
    }
    return {status,label:contributionStatuses[status] || status || '',
      description:status === 'qualified' ? 'Approved under the earlier review rules. An earlier submission still needs review.' : ''};
  }
  function reviewAlert() {
    const icon = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    icon.setAttribute('class', 'bty-review-alert'); icon.setAttribute('viewBox', '0 0 24 24');
    icon.setAttribute('aria-hidden', 'true'); icon.setAttribute('focusable', 'false');
    const path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    path.setAttribute('d', 'M12 3 2 21h20L12 3ZM12 9v5m0 3h.01'); icon.append(path);
    return icon;
  }
  function reference(pin, compact = false) {
    const number = pin.note_number ?? pin.number;
    const link = el(pin.unavailable ? 'span' : 'a', compact ? 'nb-link' : 'bty-note-ref', pin.unavailable ? 'Unavailable note' : pin.title || (Number.isInteger(number) ? '#' + String(number).padStart(4, '0') : 'Research note'));
    if (!pin.unavailable) link.href = '#notebook?' + new URLSearchParams({note: pin.note_id, revision: String(pin.revision), sha256: pin.content_sha256});
    if (!compact) link.append(el('small', '', 'Revision ' + pin.revision + ' · ' + pin.content_sha256.slice(0, 12))); return link;
  }
  function mount(host, {api, navigate, agentHandoff, current = () => true, canWarm = () => true, settleScroll = () => {}, reviewOnly = false, client: suppliedClient}) {
    const client = suppliedClient || window.CrucibleBountyAPI.createClient(api, current);
    let active = false, destroyed = false, request = 0, state = {}, policy = null, allowance = null, allowanceFailed = false, selected = null, signature = '';
    let nextFocus = null, focusOrigin = null, pageTimer = null, action = null, pickerNumber = 0, proposalControls = null;
    let boostContext = null, boostEpoch = 0, boostBackdrop = null;
    const drafts = new Map(), pendingWrites = new Map(), completedWrites = new Map();
    let reviewReceipt = null;
    const owns = () => !destroyed && current();
    const present = () => active && owns();
    const root = el('div', 'bty-root'); root.setAttribute('data-bounty-workspace',''); host.replaceChildren(root);
    const heading = el('div', 'bty-heading'), title = el(reviewOnly ? 'h2' : 'h1', '', 'Bounties'); title.tabIndex = -1;
    const titleRow = el('div', 'bty-title-row'); titleRow.append(title);
    const headingActions = el('div', 'bty-heading-actions'), allowanceNode = el('span', 'bty-allowance');
    allowanceNode.hidden = reviewOnly;
    const propose = button('Propose a bounty', () => change({compose: true, id: ''}, 'bounty-title'), 'nb-button nb-primary');
    propose.setAttribute('data-bounty-propose','');
    headingActions.append(allowanceNode, propose); heading.append(titleRow, headingActions);
    const notice = el('div', 'bty-notice'); notice.setAttribute('role', 'status');
    const board = el('section'), listHeading = el('div', 'bty-list-heading'), count = el('span', 'bty-count');
    const reviewQueues=el('nav','review-proposal-phases bty-review-queues');reviewQueues.setAttribute('aria-label','Bounty review queues');
    const queueLinks=new Map();
    for(const [queue,label] of [['proposals','Bounty proposals'],['solutions','Solution submissions'],['active','Active bounties']]) {
      const link=el('a','',label);link.href='#reviews?'+new URLSearchParams({section:'bounties',...(queue!=='proposals'?{phase:queue}:{})});
      link.addEventListener('click',event=>{event.preventDefault();change({queue,id:'',detail:'brief',page:1},'heading');});
      queueLinks.set(queue,link);reviewQueues.append(link);
    }
    const sortField = field('Sort by', 'bounty-sort', 'points-high', {options: Object.entries(sorts), required:false}); sortField.wrap.classList.add('bty-sort');
    sortField.input.addEventListener('change', () => change({sort: sortField.input.value, page: 1}, 'bounty-sort'));
    const phaseField = field('Status', 'bounty-phase', 'all', {options:Object.entries(bountyPhases),required:false}); phaseField.wrap.classList.add('bty-sort');
    phaseField.input.addEventListener('change', () => change({phase:phaseField.input.value,page:1}, 'bounty-phase'));
    listHeading.append(count, sortField.wrap, phaseField.wrap);
    const entries = el('div', 'bty-grid'), pagination = el('nav', 'bty-pagination'); pagination.setAttribute('aria-label', 'Bounty pages');
    const secondary = el('nav', 'bty-collections'); secondary.setAttribute('aria-label', 'Bounty collections');
    const collection = status => change({status,phase:'all',page:1}, 'heading');
    const open = button('Active bounties', () => collection('open'), 'bty-collection');
    const mine = button('Your bounties', () => collection('mine'), 'bty-collection');
    const solutions = button('Your solutions', () => collection('solutions'), 'bty-collection');
    const past = button('Past bounties', () => collection('past'), 'bty-collection');
    const personal = el('div','bty-personal-intro');
    const personalCopy = el('p'), personalFlow = bountyReviewFlow(); personal.append(personalCopy, personalFlow);
    secondary.append(open, mine, solutions, past); board.append(reviewQueues, secondary, personal, listHeading, entries, pagination);
    const reader = el('section', 'bty-reader'), composer = el('section', 'bty-composer'); reader.hidden = composer.hidden = true;
    const boostDialog = el('dialog', 'nb-dialog bty-boost-dialog'); boostDialog.setAttribute('aria-label', 'Boost bounty');
    root.append(heading, notice, board, reader, composer, boostDialog);
    function announce(text, error = false) { notice.replaceChildren(); notice.classList.toggle('nb-sr-only', !error); if (text) notice.append(el('p', error ? 'bty-error' : 'nb-notice', text)); }
    function route(next = state) {
      const params = new URLSearchParams(reviewOnly ? {section: 'bounties'} : {});
      if(reviewOnly && next.queue && next.queue!=='proposals')params.set('phase',next.queue);
      if (next.status && next.status !== 'open') params.set('status', next.status);
      if (personalView(next.status) && next.phase && next.phase !== 'all') params.set('phase',next.phase);
      if (next.sort && next.sort !== 'points-high') params.set('sort', next.sort);
      if (next.page > 1) params.set('page', String(next.page));
      if (next.id) params.set('bounty', next.id);
      if (next.detail && next.detail !== 'brief') params.set('detail', next.detail);
      if (next.compose) params.set('compose', 'bounty');
      return (reviewOnly ? '#reviews' : '#bounties') + (params.size ? '?' + params : '');
    }
    function change(patch, focus) {
      if (!present()) return;
      nextFocus = focus; focusOrigin = document.activeElement; action = null; navigate(route({...state, ...patch}));
    }
    function receiptSelection(task) {
      // Private proposals belong to the owner's activity, not the open board.
      const collection = !reviewOnly && ['draft', 'pending', 'changes_requested', 'withdrawn', 'declined'].includes(task.status)
        ? {status: 'mine', phase:'all', page: 1} : {};
      return {...collection, id: task.id, compose: false, detail: 'brief'};
    }
    function focusAfter() {
      if (!nextFocus || !present()) return;
      const focused = document.activeElement;
      // A pending reader must not take focus back after the user opens the
      // account menu or another control outside this workspace.
      if (focusOrigin && focused && focused !== document.body && focused !== focusOrigin && focused.isConnected && !root.contains(focused)) {
        nextFocus = null; focusOrigin = null; return;
      }
      const node = nextFocus === 'heading' ? (reviewOnly ? queueLinks.get(state.queue) : title) : root.querySelector('[data-bounty-focus="' + nextFocus + '"]') || root.querySelector('[name="' + nextFocus + '"]');
      const target = node && !node.disabled ? node : reviewOnly ? queueLinks.get(state.queue) : title;
      const actionTransition = nextFocus.startsWith('action-');
      target.focus({preventScroll: true}); nextFocus = null; focusOrigin = null; settleScroll();
      if (actionTransition) (target.closest('.bty-action-panel') || target).scrollIntoView({block: 'nearest'});
      if (target.dataset.bountyFocus === 'review-receipt') target.scrollIntoView({block:'center'});
    }
    function updateAllowance() {
      updateAllowanceActions();
      updateProposalControls();
      const stamp = JSON.stringify({allowance, allowanceFailed});
      if (allowanceNode.dataset.stamp === stamp) return;
      allowanceNode.dataset.stamp = stamp; allowanceNode.replaceChildren();
      if (reviewOnly) return;
      if (allowanceFailed) {
        allowanceNode.title = '';
        const recovery = el('span', 'bty-allowance-recovery');
        const retry = button('Try again', () => { void loadAllowance(true); }, 'text-button bty-allowance-retry');
        retry.setAttribute('aria-label', 'Retry loading bounty allowance');
        recovery.append(el('span', '', 'Unavailable'), retry);
        allowanceNode.append(el('span', '', 'Monthly bounty allowance'), recovery);
        return;
      }
      if (!allowance) return;
      allowanceNode.append(el('span', '', 'Monthly bounty allowance'), el('strong', '', `${allowance.available_units} of ${allowance.monthly_units} remaining`));
      allowanceNode.title = 'Unused allowance expires at the end of each UTC calendar month. Refunds return to their original month.';
      if (allowance.policy_status === 'pending') allowanceNode.append(el('small', '', 'Allocation policy pending'));
    }
    function lacksAllowance(cost) {
      return Number.isSafeInteger(allowance?.available_units) && Number.isSafeInteger(cost) && allowance.available_units < cost;
    }
    function setAllowanceDisabled(control, disabled) {
      control.disabled = disabled;
      if (disabled) control.title = allowance.available_units === 0 ? 'No monthly bounty allowance remaining.' : 'Not enough monthly bounty allowance remaining.';
      else control.removeAttribute('title');
    }
    function updateAllowanceActions() {
      // Read-only tour copy uses the same current terms as the real controls.
      for (const [name,value] of Object.entries({monthlyUnits:policy?.monthly_units,boostPoints:policy?.points_per_boost,boostCost:policy?.boost_cost_units,proposalCost:policy?.proposal_cost_units})) {
        allowanceNode.dataset[name] = policy?.status === 'ready' && Number.isSafeInteger(value) && value > 0 ? String(value) : '';
      }
      // Writing a draft is free; the composer checks allowance before submission.
      setAllowanceDisabled(propose, false);
      root.querySelectorAll('[data-boost-task]').forEach(control => {
        const key = 'boost:' + control.dataset.boostTask;
        setAllowanceDisabled(control, lacksAllowance(policy?.boost_cost_units) && !pendingWrites.has(key) && !completedWrites.has(key));
      });
    }
    async function loadAllowance(refresh = false) {
      const token = request;
      allowanceFailed = false;
      try { const result = await client.allowance({refresh}); if (present() && token === request) { allowance = result.allowance; policy = result.policy || policy; updateAllowance(); } }
      catch (error) { if (present() && token === request && !error.retired) { allowanceFailed = true; updateAllowance(); } }
    }
    function placeholder(target, list = false) {
      target.setAttribute('aria-busy', 'true'); target.replaceChildren();
      const reserve = el('div', 'bty-pending'); reserve.setAttribute('aria-hidden', 'true');
      if (list) { for (let i = 0; i < 3; i++) target.append(reserve.cloneNode(true)); }
      else target.append(reserve);
    }
    function errorView(target, error, retry, retained) {
      target.removeAttribute('aria-busy');
      if (error?.retired || !present()) return;
      const keep = retained && ![401, 403, 404, 410].includes(error?.status);
      if (!keep) target.replaceChildren();
      const message = el('div', 'bty-error bty-read-error'); message.setAttribute('role', 'alert');
      message.append(el('p', '', keep ? 'Refresh failed. Previously loaded information remains visible.' : error.status === 503 ? 'Bounties are temporarily unavailable. Please try again.' : error.message || 'Bounties could not be retrieved.'), button('Try again', retry));
      target.append(message);
    }
    function listOptions() { return {status: state.status, sort: state.sort, phase:state.phase, page: state.page, review: reviewOnly, reviewKind:state.queue}; }
    function paintList(result) {
      policy = result.policy || policy;
      const nextSignature = JSON.stringify([state.status, state.sort, state.phase, state.page, state.queue, result]);
      entries.removeAttribute('aria-busy');
      entries.querySelectorAll('.bty-read-error').forEach(node => node.remove());
      if (signature === nextSignature && entries.childElementCount) { updateAllowanceActions(); focusAfter(); return; }
      signature = nextSignature; entries.replaceChildren(); pagination.replaceChildren();
      const openBoard = state.status === 'open' && !reviewOnly;
      entries.classList.toggle('bty-grid', openBoard); entries.classList.toggle('bty-management-list', !openBoard);
      count.hidden = reviewOnly;
      count.textContent = reviewOnly ? '' : collectionLabel(state.status);
      if (!result.bounties.length) entries.append(el('p', 'bty-no-results', reviewOnly ? state.queue==='active'?'No active bounties.':state.queue==='solutions'?'No solution submissions awaiting review.':'No bounty proposals awaiting review.' : personalView(state.status) ? state.phase !== 'all' ? 'No entries match this status.' : state.status === 'mine' ? 'Your saved drafts and bounty proposals will appear here.' : 'Your submitted solutions will appear here.' : state.status === 'past' ? 'No past bounties yet.' : 'No active bounties yet.'));
      for (const item of result.bounties) {
        const ownContribution = !reviewOnly && state.status === 'solutions' ? item.your_submission : null;
        const openTask = button('', () => change({id: item.id, detail: ownContribution || reviewOnly&&state.queue==='solutions'?'contributions':'brief'}, 'reader-title'), openBoard ? 'bty-card-open' : 'bty-management-row');
        const card = openBoard ? el('article', 'nb-card bty-question') : openTask;
        card.dataset.bounty = item.id; openTask.dataset.bountyFocus = item.id;
        const title = el('span', 'bty-question-title', ownContribution ? ownContribution.note_title || 'Submitted solution' : item.title);
        if (openBoard) {
          const cardHeading = el('span', 'nb-title-copy bty-card-heading'); cardHeading.append(title);
          const tags = taskTags(item.background_tags, true);
          const footer = el('div', 'bty-card-top'), rewards = el('div', 'bty-card-actions');
          if (item.status === 'open' && item.capabilities.boost === true) {
            const boost = button('Boost', () => { void openBoostDialog(item, boost); }, 'nb-button bty-card-boost');
            boost.dataset.boostTask = item.id;
            boost.setAttribute('data-guide-boost','');
            boost.dataset.bountyFocus = 'boost:' + item.id;
            boost.setAttribute('aria-label', 'Boost bounty: ' + item.title); rewards.append(boost);
          } else if (item.status === 'open' && item.capabilities.boost === false) rewards.append(unavailableBoost(item, 'nb-button bty-card-boost'));
          footer.append(reward(item.reward_points), rewards);
          openTask.append(cardHeading, tags, el('span', 'bty-question-summary', item.summary));
          card.append(footer, openTask);
        } else {
          const ownState = ownContribution ? contributionState(item, ownContribution) : null;
          const solutionReview = reviewOnly && state.queue === 'solutions';
          const text = el('span'), badge = statusBadge(solutionReview ? 'pending' : ownState?.status || item.status, 'bty-management-status');
          if (ownContribution) badge.textContent = ownState.label;
          else if (solutionReview) badge.textContent = 'Solutions · Awaiting review';
          text.append(badge, title);
          if (ownContribution) text.append(el('span','bty-management-context','Bounty: ' + item.title));
          if (ownState?.summary) text.append(el('span','bty-management-explanation',ownState.summary));
          const next = ownContribution ? (ownContribution.status === 'declined' ? 'Read feedback' : 'View your solution') : reviewOnly ? state.queue==='active'?'View bounty':state.queue==='solutions'?'Review solutions':item.capabilities.review_admission?'Review proposal':'View proposal' : {draft:'Continue draft',pending:'View submission',changes_requested:'Read feedback & revise',declined:'Read decision',withdrawn:'View withdrawn proposal',completed:'View outcome',closed:'Read closure reason'}[item.status] || 'View bounty';
          card.append(text, el('span','bty-next-step',next));
        }
        entries.append(card);
      }
      if (state.page > 1 || result.pagination.has_more) {
        const previous = button('Previous', () => change({page: state.page - 1}, 'previous'));
        const next = button('Next', () => change({page: state.page + 1}, 'next'));
        previous.disabled = state.page <= 1; next.disabled = !result.pagination.has_more;
        previous.dataset.bountyFocus = 'previous'; next.dataset.bountyFocus = 'next';
        pagination.append(previous, el('span', '', 'Page ' + state.page), next);
      }
      updateAllowanceActions(); focusAfter();
    }
    async function loadList() {
      const token = request, options = listOptions(), cached = client.cachedList(options);
      if (cached && (options.page === 1 || cached.bounties.length)) paintList(cached); else { signature = ''; placeholder(entries, true); pagination.replaceChildren(); }
      try {
        const result = await client.list(options);
        if (!present() || token !== request) return;
        // A decision can remove the sole item on the last page. A copied
        // link may also specify a page far beyond the end of the queue.
        if (options.page > 1 && !result.bounties.length) {
          // Replace the stale address so Back cannot repeatedly reopen it.
          const corrected = route({...state, page:1});
          window.history?.replaceState(null, '', corrected);
          change({page:1}, 'heading');
          return;
        }
        paintList(result); prepareNext(result, options);
      } catch (error) { if (present() && token === request) errorView(entries, error, () => { signature = ''; void loadList(); }, cached); }
    }
    function prepareNext(result, options) {
      clearTimeout(pageTimer);
      if (!result.pagination.has_more || !canWarm()) return;
      const token = request;
      pageTimer = setTimeout(() => {
        pageTimer = null;
        if (present() && token === request && canWarm() && !document.hidden && !window.navigator?.connection?.saveData) {
          void client.list({...options, page: options.page + 1}).catch(() => {});
        }
      }, 200);
    }
    function section(title, text) {
      const node = el('section', 'bty-section'); node.append(el('h3', '', title), el('p', '', text || '')); return node;
    }
    function reviewFeedback(decision, title, headingLevel = 'h4', expandedLabel = 'Read full review', repeatedStatus = null) {
      const node = el('section', 'bty-review-feedback'), header = el('div', 'bty-review-heading');
      const heading = el(headingLevel, '', title); heading.id = 'bounty-review-' + ++fieldNumber;
      node.setAttribute('aria-labelledby', heading.id);
      const label = {approved:'Approved',declined:'Not accepted',changes_requested:'Changes requested'}[decision.decision]
        || statuses[decision.decision] || String(decision.decision || '').replaceAll('_', ' ');
      header.append(heading);
      if(label!==repeatedStatus)header.append(el('span', 'bty-review-decision', label));
      node.append(header);
      if (Number.isFinite(decision.created_at)) {
        const date = new Date(decision.created_at * 1000);
        if (Number.isFinite(date.getTime())) {
          const time = el('time', 'bty-review-date', date.toLocaleString(undefined, {day:'numeric',month:'short',year:'numeric',hour:'numeric',minute:'2-digit',timeZoneName:'short'}));
          time.setAttribute('datetime', date.toISOString()); node.append(time);
        }
      }
      const text = String(decision.reason || ''), copy = el('div', 'bty-review-copy');
      const render = (target, source) => {
        if (window.CrucibleMath?.markdown) window.CrucibleMath.markdown(target, source);
        else target.replaceChildren(el('p', '', source));
      };
      // Use the same bounded, inert Markdown/TeX renderer as notes. Only format
      // a lengthy review once it is opened; closed histories need no math load.
      let formatted = false;
      const format = () => { if (!formatted) {render(copy, text); formatted = true;} };
      if (text.length > 900 || text.split('\n').length > 10) {
        const cut = text.split(/\n\s*\n/)[0].split('\n').slice(0, 4).join('\n').slice(0, 280), boundary = cut.lastIndexOf(' ');
        const excerpt = el('p', 'bty-review-excerpt', cut.length < text.length ? cut.slice(0, boundary > 180 ? boundary : cut.length).trimEnd() + '…' : text);
        copy.textContent = text;
        const details = el('details', 'bty-review-more'), summary = el('summary', '', expandedLabel);
        details.append(summary, copy);
        details.addEventListener('toggle', () => {
          if (details.open) format();
          excerpt.hidden = details.open;
          summary.textContent = details.open ? 'Show less' : expandedLabel;
        });
        node.append(excerpt, details);
      } else {format(); node.append(copy);}
      return node;
    }
    function bountyReviewFlow() {
      const details = el('details','nb-workflow'); details.append(el('summary','','How bounty review works'));
      const steps = el('ol','nb-workflow-steps');
      for (const [title,description] of [['Submit brief','Task and completion criteria.'],['Approval','Reviewer checks the brief.'],['Active bounty','Participants submit solution notes.'],['Award points','After a reviewer approves the solution.']]) {
        const step = el('li'); step.append(el('strong','',title),el('span','',description)); steps.append(step);
      }
      details.append(steps);
      return details;
    }
    function draftFor(key, initial) {
      if (!drafts.has(key)) drafts.set(key, {values: initial, dirty: false});
      return drafts.get(key);
    }
    function attachForm(form, fields, draft, key) {
      for (const [name, field] of Object.entries(fields)) {
        field.input.disabled = pendingWrites.has(key);
        field.input.addEventListener('input', () => { draft.values[name] = field.input.value; draft.dirty = true; });
        form.append(field.wrap);
      }
    }
    function sourceNotePicker(form, draft, key, {solution = false} = {}) {
      const wrap = el('div', 'nb-field bty-note-picker'), label = el('label'), input = el('input');
      if (solution) wrap.classList.add('bty-solution-picker');
      const identifier = 'bounty-source-' + ++pickerNumber, ownerRoute = route();
      input.id = identifier; input.name = solution ? 'contribution-note' : 'bounty-sources'; input.type = 'search'; input.maxLength = 200;
      input.value = draft.sourceQuery || ''; input.placeholder = solution ? 'Find your solution note…' : 'Search notes by title or #ID…';
      input.disabled = pendingWrites.has(key); input.setAttribute('autocomplete', 'off');
      input.setAttribute('role', 'combobox'); input.setAttribute('aria-autocomplete', 'list');
      input.setAttribute('aria-haspopup', 'listbox'); input.setAttribute('aria-expanded', 'false');
      label.setAttribute('for', identifier); label.textContent = solution ? 'Solution note' : 'Source-note citations';
      const tags = el('div', 'bty-source-tags'); tags.setAttribute('role', 'list'); tags.setAttribute('aria-label', solution ? 'Selected solution note' : 'Selected source notes');
      const help = el('p', 'bty-note-picker-help', solution ? 'Choose one of your notes. A private solution is shared only with reviewers until acceptance publishes this exact version and awards the bounty. Later edits stay private.' : 'Select up to 12 notes. Source notes must be published before you submit the bounty for review.');
      help.id = identifier + '-help'; input.setAttribute('aria-describedby', help.id);
      const popup = el('div', 'bty-note-dropdown'), list = el('div', 'bty-note-options'), status = el('p', 'bty-note-search-status');
      popup.hidden = true; list.id = identifier + '-options'; list.setAttribute('role', 'listbox'); list.setAttribute('aria-label', solution ? 'Your notes' : 'Source notes');
      input.setAttribute('aria-controls', list.id); status.setAttribute('role', 'status');
      const more = button('Show more notes', () => { if (editable()) { input.focus({preventScroll: true}); void load(true); } }, 'nb-link bty-note-more');
      const retry = button('Try note search again', () => { if (editable()) { input.focus({preventScroll: true}); void load(); } }, 'nb-link bty-note-more');
      more.dataset.sourceControl = retry.dataset.sourceControl = 'true';
      for (const control of [more, retry]) control.addEventListener('pointerdown', event => event.preventDefault());
      popup.append(list, status, more, retry); wrap.append(label, input, tags, help, popup);
      let records = [], next = null, activeIndex = -1, generation = 0, timer = null, busy = false, failure = '', rows = [];
      const current = () => present() && form.isConnected && route() === ownerRoute;
      const editable = () => current() && !input.disabled && !pendingWrites.has(key) && !completedWrites.has(key);
      const noteLabel = note => Number.isSafeInteger(note.number) && note.number > 0 ? '#' + String(note.number).padStart(4, '0') : note.note_id;
      function close() {
        generation++; clearTimeout(timer); timer = null; popup.hidden = true;
        input.setAttribute('aria-expanded', 'false'); input.removeAttribute('aria-activedescendant');
      }
      function paintTags() {
        tags.replaceChildren(); input.dataset.noteSelected = String(Boolean(draft.values.sources.length));
        for (const pin of draft.values.sources) {
          const tag = el('span', 'bty-source-tag'); tag.setAttribute('role', 'listitem');
          const text = el('span', 'bty-source-id', solution ? (pin.title || noteLabel(pin)) : noteLabel(pin)); text.title = (pin.title || pin.note_id) + ' · Revision ' + pin.revision;
          const remove = button('×', () => {
            if (!editable() || !remove.isConnected) return;
            draft.values.sources = draft.values.sources.filter(source => source !== pin); draft.dirty = true;
            paintTags(); input.focus({preventScroll: true}); if (!popup.hidden) void load();
          }, 'bty-source-remove');
          remove.dataset.sourceControl = 'true'; remove.disabled = input.disabled;
          remove.setAttribute('aria-label', (solution ? 'Remove solution note ' : 'Remove source ') + noteLabel(pin) + ', revision ' + pin.revision);
          remove.addEventListener('pointerdown', event => event.preventDefault());
          tag.append(text, remove); tags.append(tag);
        }
        tags.hidden = !draft.values.sources.length;
      }
      function highlight(index) {
        activeIndex = index;
        rows.forEach((row, position) => row.setAttribute('aria-selected', String(position === index)));
        if (rows[index]) { input.setAttribute('aria-activedescendant', rows[index].id); rows[index].scrollIntoView({block: 'nearest'}); }
        else input.removeAttribute('aria-activedescendant');
      }
      function selectable(note) {
        // Curated revisions are public sources, never a solver's own work.
        if (note.note_id.startsWith('curated:')) return !solution && note.publication_status === 'curated';
        return note.publication_status === 'approved' || (solution && note.can_submit_private_solution);
      }
      function choose(note, row) {
        if (!editable() || popup.hidden || !row.isConnected || (!solution && draft.values.sources.length >= 12) ||
            draft.values.sources.some(pin => pin.note_id === note.note_id) || !selectable(note)) return;
        if (solution) draft.values.sources = [{...note}]; else draft.values.sources.push({...note}); draft.dirty = true; draft.sourceQuery = ''; input.value = '';
        paintTags(); input.focus({preventScroll: true}); if (solution) close(); else void load();
      }
      function paint() {
        list.replaceChildren(); rows = []; activeIndex = -1; input.removeAttribute('aria-activedescendant');
        const selected = new Set(draft.values.sources.map(pin => pin.note_id));
        for (const note of records.filter(note => !selected.has(note.note_id))) {
          const row = button('', () => choose(note, row), 'bty-note-option'); row.setAttribute('role', 'option'); row.tabIndex = -1;
          row.setAttribute('aria-label', noteLabel(note) + ' ' + (note.title || 'Untitled note') + ', revision ' + note.revision);
          row.id = identifier + '-option-' + rows.length; row.setAttribute('aria-selected', 'false'); row.dataset.sourceControl = 'true';
          const eligible = selectable(note);
          row.disabled = input.disabled || (!solution && draft.values.sources.length >= 12) || !eligible;
          const name = el('span', 'bty-note-option-title'); name.append(el('strong', '', noteLabel(note)), el('span', '', note.title || 'Untitled note'));
          let hint = 'Publish this note before submitting';
          if (eligible && !solution) hint = 'Revision ' + note.revision;
          else if (eligible) hint = note.can_submit_private_solution ? 'Private · publishes if accepted' : 'Published';
          else if (solution && note.note_id.startsWith('curated:')) hint = 'Choose your own note';
          row.append(name, el('small', '', hint));
          row.addEventListener('pointerdown', event => event.preventDefault());
          row.addEventListener('pointermove', () => { if (!row.disabled) highlight(rows.indexOf(row)); });
          rows.push(row); list.append(row);
        }
        list.setAttribute('aria-busy', String(busy));
        status.textContent = (!solution && draft.values.sources.length >= 12) ? '12 notes selected. Remove a tag to add another.' : failure ||
          (busy ? 'Searching notes…' : rows.length ? '' : records.length ? 'These notes are already selected.' : input.value.trim() ? 'No matching notes.' : 'No notes are available.');
        more.hidden = !next || Boolean(failure) || (!solution && draft.values.sources.length >= 12);
        more.disabled = busy || input.disabled; retry.hidden = !failure; retry.disabled = input.disabled;
      }
      async function load(append = false) {
        clearTimeout(timer); timer = null;
        if (!editable()) return;
        const token = ++generation, query = input.value.trim(), after = append ? next : null;
        popup.hidden = false; input.setAttribute('aria-expanded', 'true'); failure = ''; busy = true;
        if (!append) { records = []; next = null; }
        paint();
        if ((!solution && draft.values.sources.length >= 12)) { busy = false; paint(); return; }
        try {
          const result = await client.notes({query, after, scope: solution ? 'mine' : 'all'});
          if (!current() || input.disabled || token !== generation || query !== input.value.trim()) return;
          if (after && result.next_after === after) throw Error('The next note page could not be verified.');
          const known = new Set(records.map(note => note.note_id));
          records = [...records, ...result.notes.filter(note => !known.has(note.note_id))]; next = result.next_after;
          for (const pin of draft.values.sources) {
            const found = records.find(note => note.note_id === pin.note_id);
            if (found) { pin.number = found.number; if (!pin.title && pin.revision === found.revision) pin.title = found.title; }
          }
          busy = false; paintTags(); paint();
        } catch (error) {
          if (!current() || token !== generation) return;
          if (error.retired) { close(); return; }
          busy = false; records = []; next = null; failure = error.message || 'Notes could not be retrieved.'; paint();
        }
      }
      const open = () => { if (editable() && popup.hidden) void load(); };
      input.addEventListener('focus', open); input.addEventListener('click', open);
      input.addEventListener('input', () => {
        if (!editable()) return;
        draft.sourceQuery = input.value; generation++; clearTimeout(timer); records = []; next = null; busy = true; failure = '';
        popup.hidden = false; input.setAttribute('aria-expanded', 'true'); paint();
        timer = setTimeout(() => { if (editable()) void load(); }, 180);
      });
      input.addEventListener('keydown', event => {
        if (!editable()) return;
        if (event.key === 'Escape') { event.preventDefault(); close(); }
        else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
          event.preventDefault();
          if (popup.hidden) {
            const pending = load(), token = generation;
            void pending.then(() => { if (editable() && token === generation && !popup.hidden && rows.length) highlight(event.key === 'ArrowDown' ? 0 : rows.length - 1); });
            return;
          }
          if (rows.length && (solution || draft.values.sources.length < 12)) highlight(activeIndex < 0 ? (event.key === 'ArrowDown' ? 0 : rows.length - 1) : (activeIndex + (event.key === 'ArrowDown' ? 1 : rows.length - 1)) % rows.length);
        } else if (event.key === 'Enter') { event.preventDefault(); if (!popup.hidden && rows[activeIndex]) rows[activeIndex].click(); else open(); }
      });
      wrap.addEventListener('focusout', event => { if (event.relatedTarget?.closest?.('.bty-note-picker') !== wrap) close(); });
      form.addEventListener('submit', close); paintTags();
      if (draft.values.sources.some(pin => !Number.isSafeInteger(pin.number))) {
        // Resolve permanent display numbers without loading note bodies or
        // changing the exact revisions already selected in the saved draft.
        void client.noteIndex().then(result => {
          if (!current() || input.disabled) return;
          for (const pin of draft.values.sources) {
            const found = result.notes.find(note => note.note_id === pin.note_id);
            if (found) pin.number = found.number;
          }
          paintTags();
        }).catch(() => {}); // The full saved note ID remains a valid label.
      }
      return wrap;
    }
    function formActions(form, key, label, run, {draftAction = false, draftLabel = 'Save draft'} = {}) {
      if (completedWrites.has(key)) {
        const receipt = completedWrites.get(key);
        for (const input of form.querySelectorAll('input, textarea, select, [data-source-control]')) input.disabled = true;
        form.append(el('p', 'nb-notice', 'This request was saved while you were browsing.'), button(receipt.deleted ? 'Your bounties' : 'View bounty', () => {
          completedWrites.delete(key); drafts.delete(key);
          if (receipt.deleted) deleted(receipt); else change(receiptSelection(receipt.bounty), 'reader-title');
        }));
        return;
      }
      const controls = el('div', 'nb-form-actions'), error = el('p', 'bty-error'); error.setAttribute('role', 'alert');
      const save = el('button', 'nb-button nb-primary', pendingWrites.has(key) ? 'Retry the same request' : label); save.type = 'submit';
      controls.append(save);
      const draftButton = draftAction ? el('button','nb-button',draftLabel) : null;
      if (draftButton) { draftButton.type='submit'; draftButton.value='draft'; draftButton.disabled=pendingWrites.has(key); controls.append(draftButton); }
      form.append(error, controls);
      form.addEventListener('submit', async event => {
        event.preventDefault();
        const savingDraft = event.submitter?.value === 'draft';
        if (!present() || form.dataset.submitting === 'true' || (savingDraft ? !draftButton || draftButton.disabled : save.disabled)) return;
        if (reviewOnly) {
          if (!form.isConnected || reader.hidden || selected?.id !== state.id) return;
          const decision = form.querySelector('[name="admission-decision"]') || form.querySelector('[name="bounty-decision"]');
          if (decision && !decision.value) {
            error.textContent = 'Choose a decision before recording this review.';
            decision.focus();
            return;
          }
        }
        form.dataset.submitting = 'true';
        for (const control of controls.querySelectorAll('button')) control.disabled = true;
        error.textContent = '';
        for (const input of form.querySelectorAll('input, textarea, select, [data-source-control]')) input.disabled = true;
        try { await run(error, event.submitter?.value); }
        catch (failure) { if (present() && !failure.retired) error.textContent = failure.message || 'This request could not be completed.'; }
        finally {
          form.removeAttribute('data-submitting');
          if (present() && save.isConnected) { for (const control of controls.querySelectorAll('button')) control.disabled = control.value === 'draft' && pendingWrites.has(key); save.textContent = pendingWrites.has(key) ? 'Retry the same request' : label; for (const input of form.querySelectorAll('input, textarea, select, [data-source-control]')) input.disabled = pendingWrites.has(key); updateProposalControls(); }
        }
      });
      return save;
    }
    async function mutate(key, make, perform, success) {
      // A hidden request may finish after a retry form has already reopened.
      // Consume its receipt before creating any new write identity.
      if (completedWrites.has(key)) {
        const receipt = completedWrites.get(key); completedWrites.delete(key); success(receipt); return;
      }
      let pending = pendingWrites.get(key);
      if (!pending) {
        pending = {body: {...make(), idempotency_key: crypto.randomUUID()}, uncertain: false};
        pendingWrites.set(key, pending);
      }
      const ownerRoute = route();
      try {
        const result = await perform(pending.body);
        if (!owns()) return;
        pendingWrites.delete(key); client.invalidateReads(); allowance = null;
        if (present() && ownerRoute === route()) { policy = result.policy || policy; success(result); }
        else {
          completedWrites.set(key, result);
          if (drafts.has(key)) drafts.get(key).dirty = false;
        }
      } catch (error) {
        if (owns()) {
          // A later rejection cannot prove that an earlier lost response did
          // not commit. Preserve its identity until the receipt is recovered.
          if (!pending.uncertain && error.status >= 400 && error.status < 500) pendingWrites.delete(key);
          else pending.uncertain = true;
        }
        throw error;
      }
    }
    function saved(result, message, detail = 'brief', collection = {}) {
      selected = result.bounty; action = null;
      if (reviewOnly) reviewReceipt = {id:selected.id, version:selected.version, detail, message};
      else announce(message);
      change({...receiptSelection(selected), ...collection, detail}, reviewOnly ? 'review-receipt' : 'reader-title');
    }
    function deleted(result) {
      for (const key of drafts.keys()) if (key.endsWith(':' + result.bounty_id)) drafts.delete(key);
      selected = null; action = null; announce('Bounty draft deleted.');
      change({status:'mine', phase:'all', page:1, id:null, compose:false, detail:'brief'}, 'heading');
    }
    function updateProposalControls() {
      if (!proposalControls || !proposalControls.form.isConnected) return;
      const {form, key, task, hint, retry, save} = proposalControls;
      if (!save) return;
      const recovering = pendingWrites.has(key), held = task?.reservation?.status === 'held';
      const cost = policy?.proposal_cost_units;
      const ready = policy?.status === 'ready' && Number.isSafeInteger(cost) && cost > 0;
      if (recovering) hint.textContent = 'Retry the original request to recover its result. This cannot create another bounty or spend allowance twice.';
      else if (!ready) hint.textContent = policy ? 'The bounty allocation policy is not ready yet.' : allowanceFailed ? 'The bounty allowance could not be loaded. Retry to see the cost before submitting.' : 'Loading bounty allowance…';
      else if (held) hint.textContent = `Your existing reservation of ${task.reservation.units} remains attached. Submitting these changes uses no additional allowance; the bounty becomes public after approval.`;
      else hint.textContent = `Submitting reserves ${cost} of your monthly bounty allowance. After approval, the bounty is public with a ${policy.proposal_reward_points ?? policy.default_base_reward_points ?? policy.points_per_boost}-point reward. Declining or withdrawing the proposal returns the reservation to its original month.`;
      const insufficient = !held && lacksAllowance(cost);
      if (ready && insufficient && !recovering) hint.textContent = 'No monthly bounty allowance remains for a new proposal. Your writing stays here while you browse.';
      save.disabled = form.dataset.submitting === 'true' || (!recovering && (!ready || insufficient));
      retry.hidden = ready || recovering || (!policy && !allowanceFailed);
      retry.disabled = form.dataset.submitting === 'true';
    }
    function proposalForm(task = null) {
      const key = task ? 'edit:' + task.id : 'new';
      const terms = task?.terms || {};
      const sources = (terms.source_notes || []).map(pin => {
        const detail = task?.sources?.find(item => item.note_id === pin.note_id && item.revision === pin.revision && item.content_sha256 === pin.content_sha256);
        return {...pin, number: detail?.number ?? detail?.note_number ?? null, title: detail?.title || ''};
      });
      // Retain the legacy scope value for API compatibility; it is no longer a human classification.
      const draft = draftFor(key, {title: terms.title || '', summary: terms.summary || '', work: (terms.background_tags || []).map(workTag).find(Boolean) || '', tags: (terms.background_tags || []).filter(tag => !workTag(tag)).join(', '), scope: String(terms.scope || 3), completion: terms.completion_criteria || '', verification: terms.verification_plan || '', sources});
      if (task && !Number.isInteger(draft.baseVersion)) draft.baseVersion = task.version;
      composer.replaceChildren(button('← Bounties', () => change({compose: false, detail: 'brief'}, 'heading'), 'nb-link'));
      const heading = el(reviewOnly ? 'h2' : 'h1', '', task ? 'Edit bounty proposal' : 'Propose a bounty');
      const headingRow = el('div', 'bty-composer-heading'); headingRow.append(heading);
      if (!reviewOnly && typeof agentHandoff === 'function') {
        const workspace = './crucible-bounty-' + crypto.randomUUID().slice(0, 8);
        const agent = agentHandoff({label:'Or work with an agent',
          description:'Your agent can prepare and submit this bounty proposal directly, with your approval.',
          current:() => present() && state.compose && composer.contains(headingRow),
          key:() => JSON.stringify([task?.id, task?.version, draft.values]),
          prompt:() => bountyProposalPrompt(task, draft.values, workspace)});
        agent.setAttribute('data-bounty-agent', ''); headingRow.append(agent);
      }
      composer.append(headingRow);
      if (task && draft.baseVersion !== task.version && !pendingWrites.has(key)) {
        const reset = button('Discard local edits and load the latest draft', () => { drafts.delete(key); proposalForm(task); });
        composer.append(el('p', 'bty-form-hint', 'This draft changed elsewhere. Your local edits remain here until you choose to replace them.'), reset);
      }
      const form = el('form', 'nb-form bty-form'), v = draft.values;
      const fields = {
        title: field('The task', 'bounty-title', v.title, {max: 160, placeholder:'e.g. Reproduce the reference attack for a scheme'}),
        summary: field('A short description', 'bounty-summary', v.summary, {rows: 2, max: 180, counter: true, placeholder:'What useful result should someone produce?'}),
        completion: field('What counts as completion?', 'bounty-completion', v.completion, {rows: 4, max: 6000, placeholder:'Describe the result, evidence, or artifact that would complete this task.'}),
        verification: field('How will it be verified?', 'bounty-verification', v.verification, {rows: 4, max: 6000, placeholder:'Explain how someone else can check the result or reproduce the work.'}),
        work: field('Type of work', 'bounty-work', v.work, {options: [['', 'Choose a tag (optional)'], ...workTags.map(tag => [tag, tag])], required: false}),
        tags: field('Useful background', 'bounty-tags', v.tags, {max: 300, required: false, placeholder:'e.g. lattices, probability, Python'}),
      };
      attachForm(form, {title: fields.title, summary: fields.summary, completion: fields.completion, verification: fields.verification}, draft, key);
      form.append(sourceNotePicker(form, draft, key));
      attachForm(form, {work: fields.work, tags: fields.tags}, draft, key);
      const hint = el('p', 'bty-form-hint'), retry = button('Retry allowance', () => { void loadAllowance(true); });
      form.append(hint, retry);
      const save = formActions(form, key, 'Submit for approval', async (_error, choice) => {
        await mutate(key, () => {
          const v = draft.values;
          return {...(task ? {expected_version: draft.baseVersion} : {}), ...(choice === 'draft' ? {} : {policy_id: policy.id, confirm_cost_units: policy.proposal_cost_units}),
            terms: {title: v.title.trim(), summary: v.summary.trim(), background_tags: [...(v.work ? [v.work] : []), ...v.tags.split(',').map(t => t.trim()).filter(Boolean)], scope: Number(v.scope), completion_criteria: v.completion.trim(), verification_plan: v.verification.trim(), source_notes: v.sources.map(({note_id, revision, content_sha256}) => ({note_id, revision, content_sha256}))}};
        }, body => body.policy_id ? task ? client.reviseProposal(task.id, body) : client.propose(body)
          : task ? client.revise(task.id, body) : client.create(body), result => {
          drafts.delete(key); saved(result, result.bounty.status === 'pending' ? 'Bounty submitted for approval.' : result.bounty.status === 'draft' ? 'Draft saved in Your bounties.' : 'Changes saved in Your bounties.');
        });
      }, {draftAction:true,draftLabel:task?.reservation ? 'Save changes' : 'Save draft'});
      form.append(el('p','bty-form-hint',task?.reservation ? 'Save changes keeps your edits without resubmitting. Earlier review decisions remain attached to the versions reviewed.' : 'Save draft keeps this brief in Your bounties, visible only to you, without using allowance.'));
      proposalControls = {form, key, task, hint, retry, save};
      composer.append(form); updateProposalControls(); focusAfter();
    }
    function bountyProposalPrompt(task, values, workspace) {
      const origin = new URL(window.location.href).origin;
      const cli = 'python3 crucible_cli.py --server ' + origin;
      const context = {title:values.title, summary:values.summary, type_of_work:values.work,
        useful_background:values.tags, completion_criteria:values.completion, verification_plan:values.verification,
        source_notes:values.sources.map(({note_id,revision,content_sha256}) => ({note_id,revision,content_sha256}))};
      const begin = task ? `Revise my existing bounty ${task.id}, starting from its current server version. Use ${cli} bounty edit ${task.id} --path ${workspace}; do not create a duplicate.` :
        `Create a fresh local workspace with ${cli} bounty init --path ${workspace} and edit its terms.json.`;
      return `Help me ${task ? 'revise' : 'create'} a research bounty proposal on Crucible: ${origin}/${route({...state,compose:true})}\n\n` +
        `You can prepare and submit the proposal directly through Crucible; I do not need to copy it into the website form. Ask me for the research goal or any missing requirements, then show me the final brief and the current allowance cost before submitting.\n\n` +
        `Read the current agent workflow at ${origin}/api/agent/pipeline and bounty instructions at ${origin}/api/agent/guidance/bounties.txt. Get the current CLI from ${origin}/api/agent/client, save it as crucible_cli.py and inspect it before running. Reuse a suitable existing connection. Otherwise run python3 crucible_cli.py --server ${origin} login --no-browser --scope bounties:read --scope bounties:write and let me approve the connection in my browser. Request notebook:read only if needed to inspect source notes.\n\n` +
        `Check existing bounties and known results to avoid duplicates. Write a specific useful task, a title of at most 160 characters, a summary of at most 180 characters, clear completion criteria and a reproducible verification plan. Completion criteria and the verification plan each allow up to 6,000 characters. Choose a work tag and useful background tags; keep the CLI template's scope value in its allowed range. Use exact source-note IDs, revisions and SHA-256 hashes from actual saved records; do not invent citations or research claims. No source notes are required to begin a draft.\n\n` +
        `${begin} Keep my current form text as the starting point, preserve any existing work, and follow the current CLI contract. Use ${cli} bounty save --path ${workspace} to save a private draft without using allowance, then ${cli} bounty status --path ${workspace} to check it.\n\n` +
        `When I authorize submission and its current allowance cost, use a connection that also has bounties:spend and run ${cli} bounty request --path ${workspace} --confirm-allowance COST, replacing COST with the exact policy cost recorded by the server. Submit for review. Do not claim the bounty is already active. Preserve the CLI retry files and repeat an uncertain request unchanged instead of creating a duplicate. Return the bounty link, ID/version, receipt and actual status.\n\n` +
        `My current form text (a draft, not a submitted or approved bounty):\n${JSON.stringify(context,null,2)}`;
    }
    function exactContext(task) { return {expected_version: task.version, terms_sha256: task.terms_sha256}; }
    function actionButton(text, kind, run, cls) {
      const trigger = button(text, run, cls); trigger.dataset.bountyFocus = 'action-' + kind;
      if (kind === 'boost') {
        trigger.dataset.boostTask = state.id;
        setAllowanceDisabled(trigger, lacksAllowance(policy?.boost_cost_units) && !pendingWrites.has('boost:' + state.id) && !completedWrites.has('boost:' + state.id));
      }
      return trigger;
    }
    function showAction(result, kind) {
      action = kind; signature = ''; nextFocus = 'action-panel'; paintDetail(result);
    }
    function closeAction(task, kind) {
      action = null; signature = ''; nextFocus = 'action-' + kind; paintDetail({bounty: task});
    }
    function confirmAction(task, kind, options = {}) {
      const key = kind + ':' + task.id;
      const recovering = pendingWrites.has(key) || completedWrites.has(key);
      const panel = el('section', 'bty-action-panel'), form = el('form', 'nb-form bty-form');
      let text, cost;
      if (kind === 'boost') {
        cost = policy?.boost_cost_units;
        text = Number.isSafeInteger(policy?.points_per_boost) ? `Use ${cost} of your monthly bounty allowance to add ${policy.points_per_boost} reward points.` : 'The bounty allocation policy is not ready.';
      } else {
        cost = policy?.proposal_cost_units;
        text = Number.isSafeInteger(cost) ? `Reserve ${cost} of your monthly bounty allowance. Approval opens a public ${policy?.proposal_reward_points ?? policy?.default_base_reward_points ?? policy?.points_per_boost}-point bounty.` : 'The bounty allocation policy is not ready.';
      }
      if (recovering) text = 'Check the result of your previous request. Retrying uses the same request and cannot spend allowance twice.';
      const insufficient = kind === 'boost' && !recovering && lacksAllowance(cost);
      if (insufficient) text = 'No monthly bounty allowance remains for this boost.';
      if (kind !== 'boost' && task.reservation?.status === 'held') text = 'Your existing reservation covers this submission; no additional allowance is used.';
      if (!options.modal) panel.append(el('h3', '', kind === 'boost' ? 'Confirm bounty boost' : 'Submit for review?'));
      panel.append(el('p', 'bty-form-hint', text));
      if (kind === 'admission' && !recovering) panel.append(el('p','bty-form-hint','Declining or withdrawing returns the allowance to its original month.'));
      if (kind === 'boost') panel.append(el('p', 'bty-form-hint', 'If a solution submitted before your boost receives the award, your boost allowance returns to its original month; expired allowance cannot be spent.'));
      const cancel = button('Cancel', () => options.close ? options.close() : closeAction(task, kind));
      const canConfirm = !insufficient && (recovering || policy?.status === 'ready' && Number.isSafeInteger(cost));
      if (!options.modal || !canConfirm) panel.append(cancel);
      if (canConfirm) {
        const policyId = policy?.id;
        formActions(form, key, kind === 'boost' ? 'Confirm boost' : 'Submit for review', async () => {
          if (options.allowed && !options.allowed()) return;
          options.busy?.(true);
          try { await mutate(key, () => ({...exactContext(task), policy_id: policyId, confirm_cost_units: cost, ...(kind === 'boost' ? {units: 1} : {})}),
            body => kind === 'boost' ? client.boost(task.id, body) : client.admission(task.id, body), options.success || (result => saved(result, kind === 'boost' ? 'Bounty boost recorded.' : 'Bounty submitted for review.'))); }
          finally { options.busy?.(false); }
        });
        panel.append(form);
        if (options.modal) form.querySelector('.nb-form-actions')?.prepend(cancel);
      }
      return panel;
    }
    function closeBoostDialog(force = false) {
      if (boostContext?.writing && !force) return;
      const trigger = boostContext?.trigger;
      boostContext = null; boostEpoch++; boostBackdrop = null;
      if (boostDialog.open) boostDialog.close();
      boostDialog.replaceChildren(); boostDialog.removeAttribute('aria-busy');
      if (!force && present() && trigger?.isConnected) trigger.focus({preventScroll: true});
    }
    function openBoostDialog(task, trigger) { return openConfirmationDialog(task, trigger, 'boost'); }
    async function openConfirmationDialog(task, trigger, kind) {
      if (!present() || reviewOnly || boostDialog.open) return;
      const ownerRoute = route(), epoch = ++boostEpoch;
      const key = kind + ':' + task.id;
      const context = {trigger, writing: false}; boostContext = context;
      const valid = () => present() && boostDialog.open && boostContext === context && boostEpoch === epoch && route() === ownerRoute;
      const heading = el('div', 'nb-dialog-heading'), title = el('h2', '', kind === 'boost' ? 'Confirm bounty boost' : 'Submit for review?'); title.tabIndex = -1;
      boostDialog.setAttribute('aria-label', kind === 'boost' ? 'Boost bounty' : 'Submit bounty for review');
      const close = button('×', () => closeBoostDialog(), 'nb-close'); close.setAttribute('aria-label', kind === 'boost' ? 'Close boost confirmation' : 'Close review confirmation');
      heading.append(title, close);
      const body = el('div', 'bty-boost-body'), taskTitle = el('p', 'bty-boost-task', task.title);
      boostDialog.replaceChildren(heading, taskTitle, body); boostDialog.showModal(); title.focus({preventScroll: true});
      let preparing = false;
      async function prepare() {
        if (!valid() || preparing) return;
        preparing = true;
        body.replaceChildren(); body.setAttribute('aria-busy', 'true');
        try {
          const [result, wallet] = await Promise.all([client.detail(task.id, {refresh: true}), client.allowance({refresh: true})]);
          if (!valid()) return;
          const recovering = pendingWrites.has(key) || completedWrites.has(key);
          if (!recovering && kind === 'boost' && (result.bounty.status !== 'open' || !result.bounty.capabilities.boost)) throw Error('This bounty can no longer be boosted.');
          if (!recovering && kind === 'admission' && !result.bounty.capabilities.request_admission) throw Error('This proposal can no longer be submitted. Refresh the bounty.');
          allowance = wallet.allowance; policy = result.policy || wallet.policy || policy; updateAllowance(); taskTitle.textContent = result.bounty.title;
          const panel = confirmAction(result.bounty, kind, {modal: true, close: () => closeBoostDialog(), allowed: valid,
            busy(value) { if (valid()) { context.writing = value; close.disabled = value; boostDialog.setAttribute('aria-busy', String(value)); panel.querySelectorAll('button').forEach(control => { if (control.type !== 'submit') control.disabled = value; }); } },
            success(receipt) {
              if (!valid()) { completedWrites.set(key, receipt); return; }
              closeBoostDialog(true);
              if (kind === 'admission') { saved(receipt,'Bounty submitted for review.'); return; }
              announce('Bounty boost recorded.');
              const card = entries.querySelector('[data-bounty="' + task.id + '"]');
              const points = card?.querySelector('.bty-points'); if (points) points.textContent = reward(receipt.bounty.reward_points).textContent;
              if (trigger?.isConnected) trigger.focus({preventScroll: true});
              void loadAllowance();
              void client.list(listOptions()).then(result => {
                if (!present() || route() !== ownerRoute) return;
                const focused = document.activeElement?.dataset?.bountyFocus;
                if (focused?.startsWith('boost:')) nextFocus = focused;
                paintList(result);
              }).catch(() => {});
            }});
          body.replaceChildren(panel);
        } catch (error) {
          if (!valid() || error.retired) return;
          const message = el('p', 'bty-error', error.message || 'The bounty could not be checked.'); message.setAttribute('role', 'alert');
          body.replaceChildren(message, button('Try again', () => { void prepare(); }), button('Cancel', () => closeBoostDialog()));
        } finally { preparing = false; if (valid()) body.removeAttribute('aria-busy'); }
      }
      await prepare();
    }
    boostDialog.addEventListener('cancel', event => { event.preventDefault(); closeBoostDialog(); });
    const outsideBoostDialog = event => {
      if (event.target !== boostDialog || !boostDialog.open) return false;
      const bounds = boostDialog.getBoundingClientRect();
      return event.clientX < bounds.left || event.clientX > bounds.right || event.clientY < bounds.top || event.clientY > bounds.bottom;
    };
    boostDialog.addEventListener('pointerdown', event => { boostBackdrop = event.isPrimary && event.button === 0 && outsideBoostDialog(event) ? boostEpoch : null; });
    boostDialog.addEventListener('pointercancel', () => { boostBackdrop = null; });
    boostDialog.addEventListener('click', event => { const outside = boostBackdrop === boostEpoch; boostBackdrop = null; if (outside && outsideBoostDialog(event)) closeBoostDialog(); });
    async function beginAction(kind) {
      if (!present() || !selected || reviewOnly) return;
      if (kind === 'admission' && !reviewOnly) return openConfirmationDialog(selected, document.activeElement, kind);
      const id = selected.id, token = request;
      try {
        const [result, wallet] = await Promise.all([client.detail(id, {refresh: true}), client.allowance({refresh: true})]);
        if (!present() || request !== token || state.id !== id) return;
        allowance = wallet.allowance; policy = result.policy || wallet.policy || policy; updateAllowance();
        if (!result.bounty.capabilities[kind === 'boost' ? 'boost' : 'request_admission']) throw Error('This action is no longer available. Refresh the bounty.');
        showAction(result, kind);
      } catch (error) { if (present() && token === request && !error.retired) announce(error.message, true); }
    }
    function solutionPin(draft) {
      if (draft.values.sources.length !== 1) throw Error('Choose your solution note.');
      const {note_id, revision, content_sha256} = draft.values.sources[0];
      return {note_id, revision, content_sha256};
    }
    function contributionForm(task) {
      const key = 'contribute:' + task.id;
      const draft = draftFor(key, {sources: [], explanation: ''}), form = el('form', 'nb-form bty-form bty-contribution-form');
      form.append(sourceNotePicker(form, draft, key, {solution: true}));
      const fields = {explanation: field('What does it establish?', 'contribution-explanation', draft.values.explanation, {rows: 4, max: 6000})};
      attachForm(form, fields, draft, key);
      form.append(el('p', 'bty-form-hint', 'Submit only a complete solution that meets every task criterion. Solutions are reviewed in submission order; the first approved solution receives the award.'));
      form.append(el('p', 'bty-form-hint', 'Your submission and feedback are visible only to you and reviewers. Submitting a private note authorizes publication of this exact version if accepted. The awarded solution becomes public and is linked from the bounty. Deleting it before acceptance withdraws the submission.'));
      const ownerRoute = route(), ownerRequest = request;
      const current = () => present() && form.isConnected && route() === ownerRoute && request === ownerRequest;
      const refreshTask = async () => {
        const result = await client.detail(task.id, {refresh: true});
        if (!current()) return null;
        if (!result.bounty.capabilities.submit) {
          signature = ''; nextFocus = 'reader-title'; paintDetail(result); return null;
        }
        if (result.bounty.terms_sha256 !== task.terms_sha256) {
          throw Error('The task requirements changed. Your draft is saved; open The task to review them before submitting.');
        }
        task = result.bounty;
        return result;
      };
      formActions(form, key, 'Submit solution', async () => {
        // A review, boost or another participant's claim can advance the task
        // version without changing this solution. Check current eligibility
        // before creating a new write, retaining the exact evidence selection.
        if (!pendingWrites.has(key) && !completedWrites.has(key)) {
          solutionPin(draft);
          if (!await refreshTask()) return;
        }
        const attemptedVersion = task.version;
        try {
          await mutate(key, () => ({...exactContext(task), contribution_note: solutionPin(draft), claim: 'solution', explanation: draft.values.explanation.trim(),
            ...(draft.values.sources[0]?.can_submit_private_solution ? {publish_private_solution:true} : {})}),
            body => client.submit(task.id, body), result => { drafts.delete(key); saved(result, 'Solution submitted for review.', 'contributions', {status:'solutions',phase:'all',page:1}); });
        } catch (failure) {
          // Only a definite rejection permits a fresh request. Lost replies
          // keep their original idempotency key and payload for receipt recovery.
          if (failure.status === 409 && !pendingWrites.has(key) && current()) {
            client.invalidateReads();
            let refreshed;
            try { refreshed = await refreshTask(); }
            catch (readFailure) {
              if (readFailure.retired || !current()) return;
              throw readFailure;
            }
            if (!refreshed) return;
            if (task.version !== attemptedVersion) throw Error('The bounty was updated while you submitted. Your draft is saved; select Submit solution again.');
          }
          throw failure;
        }
      });
      return form;
    }
    function submissionNotice({link = true} = {}) {
      const notice = el('div', 'bty-submission-notice');
      const hint = el('p', 'bty-form-hint', 'Your solution is awaiting review.');
      hint.id = 'bounty-submission-hint-' + ++fieldNumber;
      if (link) {
        hint.append(el('span', '', ' '), button('View your solution', () => change({detail:'contributions'}, 'reader-title'), 'nb-link'));
      }
      const submitted = button('Solution already submitted', () => {}, 'nb-link');
      submitted.disabled = true; submitted.setAttribute('aria-describedby', hint.id);
      submitted.setAttribute('data-bounty-submit', '');
      notice.append(hint, submitted);
      return notice;
    }
    function deletionForm(task) {
      const key = 'delete:' + task.id, draft = draftFor(key, {});
      const panel = el('section', 'bty-action-panel'), form = el('form', 'nb-form bty-form');
      panel.append(el('h3', '', 'Delete bounty draft'), el('p', 'bty-form-hint', 'This permanently deletes the unsubmitted draft and its saved versions. Linked notes are kept.'));
      attachForm(form, {}, draft, key);
      formActions(form, key, 'Delete draft', () => mutate(key, () => ({expected_version: task.version}), body => client.remove(task.id, body), deleted));
      panel.append(button('Cancel', () => closeAction(task, 'delete')), form); return panel;
    }
    function withdrawalForm(task) {
      const key = 'withdraw:' + task.id, draft = draftFor(key, {});
      const panel = el('section', 'bty-action-panel'), form = el('form', 'nb-form bty-form');
      panel.append(el('h3', '', 'Withdraw bounty proposal'), el('p', 'bty-form-hint', 'A pending reservation returns to its original month. An expired allowance cannot be spent.'));
      attachForm(form, {}, draft, key);
      formActions(form, key, 'Confirm withdrawal', () => mutate(key, () => ({expected_version: task.version}), body => client.withdraw(task.id, body), result => { drafts.delete(key); saved(result, 'Bounty proposal withdrawn.'); }));
      panel.append(button('Cancel', () => closeAction(task, 'withdraw')), form); return panel;
    }
    function closureForm(task) {
      const key = 'close:' + task.id, draft = draftFor(key, {reason:''});
      const panel = el('section', 'bty-action-panel'), form = el('form', 'nb-form bty-form');
      panel.append(el('h3', '', 'Close bounty'), el('p', 'bty-form-hint', 'Move this bounty to Past bounties and stop submissions, boosts and awards. Existing work and feedback are kept. Boost allowance returns to its original month; expired allowance cannot be spent.'));
      if (task.pending_claim_count) panel.append(el('p', 'bty-form-hint', task.pending_claim_count + ' unresolved submission(s) will receive no award. Closure does not record a rejection of their work.'));
      const fields = {reason:field('Public reason for closing', 'closure-reason', draft.values.reason, {rows:4,max:6000})};
      form.append(fields.reason.wrap); attachForm(form, fields, draft, key);
      formActions(form, key, 'Confirm closure', () => mutate(key, () => ({expected_version:task.version,reason:draft.values.reason.trim()}), body => client.close(task.id, body), result => { drafts.delete(key); saved(result, 'Bounty closed.'); }));
      panel.append(button('Cancel', () => closeAction(task, 'close')), form); return panel;
    }
    function decisionForm(task, submission) {
      const kind = 'pipeline';
      const key = ['decision', task.id, task.terms_sha256, submission.id, submission.contribution_note.content_sha256, kind].join(':');
      const draft = draftFor(key, {decision: '', reason: ''}), form = el('form', 'nb-form bty-form');
      const fields = {decision: field('Decision', 'bounty-decision', draft.values.decision, {options: [['', 'Choose a decision'], ['approved', 'Approve'], ['declined', 'Decline']]}), reason: field('Reason and evidence', 'bounty-decision-reason', draft.values.reason, {rows: 4, max: 6000})};
      attachForm(form, fields, draft, key);
      if (!submission.capabilities.admin_self_review) reviewAuthorFlag(form,draft,key,fields.decision.input);
      form.append(el('p', 'bty-form-hint', submission.capabilities.admin_self_review
        ? 'Approval completes the bounty. You receive no points for approving your own solution. All boosts return to their original month.'
        : 'Review solutions in submission order. Approving this solution awards the bounty and marks it completed.'));
      if (submission.will_publish_on_acceptance) form.append(el('p','bty-form-hint','Acceptance also publishes this exact private solution. Review the note for publication as well as whether it solves the bounty.'));
      formActions(form, key, 'Record reviewer decision', () => mutate(key, () => ({expected_version: task.version, kind, decision: draft.values.decision, reason: draft.values.reason.trim(),...(draft.values.decision==='declined'&&draft.values.flagAuthor?{flag_author:true}:{}),
        ...(draft.values.decision==='approved'&&submission.will_publish_on_acceptance?{publish_private_solution:true}:{})}), body => client.decision(task.id, submission.id, body), result => { drafts.delete(key); saved(result, (draft.values.decision === 'approved' ? 'Approved' : 'Declined') + ' · ' + (submission.contribution_note_title || 'Solution') + ' by ' + (submission.author?.handle || 'participant') + '.', result.bounty.status === 'completed' ? 'brief' : 'contributions'); }));
      return form;
    }
    function paintContributions(body, task) {
      const records = [...(task.submissions || [])];
      // Put the next review first, keeping resolved/history entries below the
      // queue. Participant readers retain ordinary newest-first history.
      const waiting = reviewOnly && ['open','frozen'].includes(task.status)
        ? records.filter(item => item.claim === 'solution' && ['pending','qualified'].includes(item.status)) : [];
      const waitingIds = new Set(waiting.map(item => item.id));
      const previous = records.filter(item => !waitingIds.has(item.id)).reverse();
      const submissions = reviewOnly ? [...waiting, ...previous] : records.reverse();
      if (!submissions.length) body.append(el('p', 'bty-empty-progress', 'No solutions submitted yet.'));
      for (const item of submissions) {
        if (reviewOnly && waiting.length && item === previous[0]) body.append(el('p', 'bty-submission-history-label', 'Previous submissions'));
        const row = el('article', 'bty-progress-item'), heading = el('div', 'bty-submission-heading'), title = el('h3');
        row.dataset.bountySubmission = item.id;
        const note = reference({...item.contribution_note, title:item.contribution_note_title});
        note.querySelector('small')?.remove();
        if (reviewOnly && !item.contribution_note.unavailable) note.append(el('small','','Read submitted note'));
        title.append(note);
        const active=/^[A-Za-z0-9_]{3,32}$/.test(item.author?.handle||'');
        const author = el(active?'a':'span', 'bty-byline', item.author?.handle || 'Participant'); if(active)author.href = '#person/' + encodeURIComponent(item.author.handle);
        const state = contributionState(task, item), outcome = statusBadge(state.status, 'bty-contribution-status');
        outcome.textContent = state.label;
        heading.append(title, outcome);
        const meta = el('div', 'bty-submission-meta');
        meta.append(author, el('span', '', 'Revision ' + item.contribution_note.revision));
        if (Number.isFinite(item.created_at)) {
          const date = new Date(item.created_at * 1000), time = el('time', '', date.toLocaleString(undefined, {year:'numeric',month:'short',day:'numeric',hour:'numeric',minute:'2-digit',timeZoneName:'short'}));
          time.dateTime = date.toISOString(); meta.append(time);
        }
        row.append(heading, meta);
        if (state.description) row.append(el('p','bty-contribution-explanation',state.description));
        if (item.explanation) row.append(el('p', 'bty-progress-summary', item.explanation));
        const canReadFeedback = item.capabilities?.read_reviews === true;
        const value = canReadFeedback ? item.pipeline_decision : null;
        const status = typeof value === 'string' ? value : value?.decision;
        if (status && !(value && typeof value === 'object' && value.reason)) {
          const decisions = el('div', 'bty-approvals');
          decisions.append(el('span', status === 'approved' ? 'bty-approved' : '', 'Reviewer · ' + status));
          row.append(decisions);
        }
        if (canReadFeedback) {
          const history = [...(item.review_history || [])];
          // The bounded history may predate the latest decision. Keep that
          // decision visible without repeating it when it is already included.
          for (const decision of [item.poster_decision, item.pipeline_decision]) {
            if (decision && typeof decision === 'object' && !history.some(entry => entry.id === decision.id)) history.push(decision);
          }
          for (const decision of history.reverse()) {
            if (!decision.reason) continue;
            const title = decision.kind === 'poster' ? 'Historical proposer feedback' : 'Reviewer feedback';
            const repeated = decision.id && decision.id === item.pipeline_decision?.id ? state.label : null;
            row.append(reviewFeedback(decision, title, 'h4', 'Read full review', repeated));
          }
        }
        if (reviewOnly && item.capabilities?.qualify) {
          const form = decisionForm(task, item);
          form.dataset.reviewForSubmission = item.id;
          row.append(form);
        }
        else if (reviewOnly && item.review_blocked_reason === 'earlier_submission') row.append(el('p', 'bty-form-hint', 'An earlier solution must be reviewed first.'));
        else if (reviewOnly && item.review_blocked_reason === 'own_solution') row.append(el('p', 'bty-form-hint', 'Another reviewer must assess this submission. You cannot review your own solution.'));
        body.append(row);
      }
    }
    function admissionKey(task) {
      return ['review', task.id, task.version, task.revision, task.terms_sha256].join(':');
    }
    function showEarlierDraft(body, task) {
      // A changed packet must never inherit the old verdict, flags or checks.
      // Keep unsent text available for copying in this account's memory only.
      const exact = admissionKey(task);
      for (const [key,draft] of drafts) {
        if (!key.startsWith('review:' + task.id + ':') || (key === exact && task.capabilities.review_admission)) continue;
        if (!draft.dirty && !pendingWrites.has(key)) { drafts.delete(key); continue; }
        const panel = el('details','bty-earlier-draft');
        panel.append(el('summary','', pendingWrites.has(key) ? 'An earlier review is unconfirmed. Check Reviews before deciding.' : 'This proposal changed. View your earlier draft.'));
        panel.append(el('p','bty-form-hint','Review the current terms before recording a new decision. Earlier checks and flags have been cleared.'));
        if (draft.values.reason) panel.append(el('p','bty-review-excerpt',draft.values.reason));
        if (!pendingWrites.has(key)) panel.append(button('Discard earlier draft', () => { drafts.delete(key); panel.remove(); }, 'nb-link'));
        body.append(panel);
      }
    }
    function admissionReview(task) {
      const key = admissionKey(task);
      const draft = draftFor(key, {decision: '', reason: '', scope: false, verification: false, duplicates: false, ownership: false});
      const panel = el('section', 'bty-action-panel'), form = el('form', 'nb-form bty-form'); panel.append(el('h3', '', 'Admission review'));
      const decision=field('Decision', 'admission-decision', draft.values.decision, {options: [['', 'Choose a decision'], ['approved', 'Admit bounty'], ['changes_requested', 'Request changes'], ['declined', 'Decline']]});
      attachForm(form, {decision, reason: field('Review findings', 'admission-reason', draft.values.reason, {rows: 4, max: 6000})}, draft, key);
      const checklist = el('fieldset', 'bty-review-checklist'), hint = el('p', 'bty-form-hint', 'Confirm all four items before admitting the bounty.');
      hint.id = 'bounty-checklist-hint-' + ++fieldNumber; checklist.setAttribute('aria-describedby', hint.id);
      checklist.append(el('legend', '', 'Approval checklist'), hint);
      const ownership = task.capabilities.admin_self_review ? 'I take responsibility for this task.'
        : 'The proposer is responsible for this task, and I am independent of them.';
      for (const [name, label] of [['scope', 'The task and completion criteria are clear.'], ['verification', 'The verification plan gives a workable way to check a solution.'], ['duplicates', 'I checked for duplicate bounties and already-known answers.'], ['ownership', ownership]]) {
        const wrap = el('label', 'nb-check'), input = el('input'); input.type = 'checkbox'; input.checked = draft.values[name]; input.disabled = pendingWrites.has(key);
        input.addEventListener('change', () => { draft.values[name] = input.checked; draft.dirty = true; }); wrap.append(input, el('span', '', label)); checklist.append(wrap);
      }
      form.append(checklist);
      const showChecks = () => { checklist.hidden = decision.input.value !== 'approved'; };
      decision.input.addEventListener('change', showChecks);
      showChecks();
      if (!task.capabilities.admin_self_review) reviewAuthorFlag(form,draft,key,decision.input);
      // Older servers require the evidence wire flag, but already verify sources
      // themselves before approval. It is not an additional manual confirmation.
      formActions(form, key, 'Record admission decision', () => mutate(key, () => ({...exactContext(task), decision: draft.values.decision, reason: draft.values.reason.trim(),...(['changes_requested','declined'].includes(draft.values.decision)&&draft.values.flagAuthor?{flag_author:true}:{}), checks: {...Object.fromEntries(['scope', 'verification', 'duplicates', 'ownership'].map(name => [name, draft.values.decision === 'approved' && draft.values[name]])), evidence: draft.values.decision === 'approved'}}), body => client.admissionDecision(task.id, body), result => { drafts.delete(key); saved(result, ({approved:'Admitted',declined:'Declined',changes_requested:'Changes requested'})[draft.values.decision] + ' · ' + task.title); }));
      panel.append(form); return panel;
    }
    function reviewAuthorFlag(form,draft,key,decision) {
      const row=el('label','nb-review-flag-option'),input=el('input');input.type='checkbox';input.name='flag_author';
      input.checked=Boolean(draft.values.flagAuthor);input.disabled=pendingWrites.has(key);
      input.addEventListener('change',()=>{draft.values.flagAuthor=input.checked;draft.dirty=true;});
      row.append(input,el('span','','Flag author (internal)'));form.append(row);
      const render=()=>{row.hidden=!['changes_requested','declined'].includes(decision.value);if(row.hidden){input.checked=false;draft.values.flagAuthor=false;}};
      decision.addEventListener('change',render);render();
    }
    function paintDetail(result) {
      const task = result.bounty; selected = task; policy = result.policy || policy; reader.removeAttribute('aria-busy');
      const canReadReviews = task.capabilities?.read_reviews === true;
      const showSubmissions = Boolean(task.submissions?.length);
      const recoveringSubmission = pendingWrites.has('contribute:' + task.id) || completedWrites.has('contribute:' + task.id);
      const submissionBlocked = task.submit_blocked_reason === 'awaiting_review' && !recoveringSubmission;
      const detail = state.detail === 'reviews' && !canReadReviews || state.detail === 'contributions' && !showSubmissions ? 'brief'
        : state.detail === 'contribute' && submissionBlocked && showSubmissions ? 'contributions'
        : state.detail === 'contribute' && !task.capabilities.submit && !recoveringSubmission ? 'brief' : state.detail;
      reader.querySelectorAll('.bty-read-error').forEach(node => node.remove());
      const nextSignature = JSON.stringify([state.detail, task, policy, action]);
      if (signature === nextSignature && reader.childElementCount) { focusAfter(); return; }
      // Reviewer forms are recreated from drafts scoped to these exact terms.
      if (!reviewOnly && reader.querySelector('form') && signature && action === null && state.detail !== 'contribute') return;
      signature = nextSignature; reader.replaceChildren();
      reader.append(button('← ' + (reviewOnly ? queueLinks.get(state.queue).textContent : state.status === 'open' ? 'Bounties' : collectionLabel(state.status)), () => change({id: '', detail: 'brief'}, task.id), 'nb-link bty-reader-back'));
      const article = el('article', 'bty-detail'), heading = el('div', 'bty-detail-heading'), title = el(reviewOnly ? 'h2' : 'h1', '', task.title); title.tabIndex = -1; title.dataset.bountyFocus = 'reader-title';
      const taskStatus = statusBadge(task.status);
      if (task.your_submission || detail === 'contributions') taskStatus.textContent = 'Bounty: ' + (statuses[task.status] || task.status);
      heading.append(taskStatus, title, el('p', 'bty-byline', 'Posted by ' + task.owner.handle));
      const facts = el('div', 'bty-task-facts');
      if (['open','frozen','completed','cancelled'].includes(task.status)) facts.append(reward(task.reward_points));
      else if (['draft','pending'].includes(task.status)) facts.append(el('span','bty-form-hint',task.status === 'draft' ? 'Private draft · no allowance used' : 'Submitted for approval · not yet on the public board'));
      if (reviewOnly && Number.isInteger(task.revision)) facts.append(el('span','bty-form-hint','Terms revision ' + task.revision));
      if (facts.childElementCount) heading.append(facts);
      heading.append(taskTags(task.background_tags, true), taskTags(task.background_tags));
      const latestAdmission = (task.decisions || []).filter(row => row.kind === 'admission').at(-1);
      const needsReviewAttention = task.status === 'changes_requested' && Boolean(latestAdmission);
      const tabs = el('nav', 'bty-detail-tabs'); tabs.setAttribute('aria-label', 'Bounty information');
      for (const [name, label] of [['brief', 'The task'], ['notes', 'Starting notes'], ...(canReadReviews ? [['reviews','Reviews']] : []), ...(showSubmissions ? [['contributions', 'Submissions']] : [])]) {
        const tab = button(label, () => change({detail: name}, name), 'nb-link'); tab.dataset.bountyFocus = name;
        if (name === 'reviews' && needsReviewAttention) {
          const hint = el('span', '', 'Review feedback needs attention.'); hint.hidden = true;
          hint.id = 'bounty-review-hint-' + ++fieldNumber; tabs.append(hint);
          tab.setAttribute('aria-describedby', hint.id); tab.title = 'Review feedback needs attention'; tab.append(reviewAlert());
        }
        tab.setAttribute('aria-pressed', String(detail === name || name === 'contributions' && detail === 'contribute')); tabs.append(tab);
      }
      const body = el('div', 'bty-detail-body'); article.append(heading, tabs, body); reader.append(article);
      if (reviewOnly && reviewReceipt?.id === task.id && reviewReceipt.version === task.version && reviewReceipt.detail === detail) {
        const receipt = el('p', 'nb-notice', reviewReceipt.message);
        receipt.setAttribute('role','status');
        receipt.tabIndex = -1;
        receipt.dataset.bountyFocus = 'review-receipt';
        body.append(receipt);
      }
      if (reviewOnly && detail === 'brief') showEarlierDraft(body, task);
      if (task.closure) {
        const closure = reviewFeedback({...task.closure, decision:'closed'}, 'Why this bounty was closed', 'h3', 'Read full reason');
        closure.classList.add('bty-closure'); body.append(closure);
      }
      if (detail === 'notes') {
        const pins = task.sources || task.terms.source_notes || [];
        pins.forEach(pin => body.append(reference(pin)));
        if (!pins.length) body.append(el('p', 'bty-empty-progress', 'No starting notes are linked.'));
      }
      else if (detail === 'reviews') {
        body.append(bountyReviewFlow());
        const history = el('section','bty-review-history'); history.append(el('h3','','Review history'));
        for (const decision of [...(task.decisions || [])].reverse()) {
          const submission = (task.submissions || []).find(item => item.review_history?.some(review => review.id === decision.id));
          const context = submission ? ' · ' + (submission.contribution_note_title || 'Solution') + ' by ' + (submission.author?.handle || 'participant')
            : decision.terms_revision ? ' · Terms revision ' + decision.terms_revision : '';
          const entry=reviewFeedback(decision, (({admission:'Admission review',poster:'Historical proposer assessment',pipeline:'Completion review'})[decision.kind] || 'Review') + context);
          history.append(entry);
        }
        if (!task.decisions?.length) history.append(el('p','bty-form-hint',task.status === 'pending' ? reviewOnly ? 'Awaiting review. Open The task to read the terms and record a decision.' : 'Your proposal is awaiting a reviewer. Their decision and feedback will appear here.' : 'No review decisions have been recorded.'));
        body.append(history);
        if (!reviewOnly && task.status === 'changes_requested' && task.capabilities.edit) body.append(button('Revise proposal', () => change({compose:true},'bounty-title'),'nb-button nb-primary'));
      }
      else if (!reviewOnly && detail === 'contribute' && (task.capabilities.submit || recoveringSubmission)) body.append(contributionForm(task));
      else if (detail === 'contributions') {
        if (!reviewOnly && state.detail === 'contribute' && submissionBlocked) body.append(submissionNotice({link:false}));
        paintContributions(body, task);
      }
      else {
        const requirements = el('div'); requirements.setAttribute('data-bounty-requirements','');
        requirements.append(section('Completion criteria', task.terms.completion_criteria), section('How it is verified', task.terms.verification_plan));
        body.append(el('p', 'bty-context', task.summary), requirements);
        const actions = el('div', 'bty-actions');
        if(!reviewOnly) {
        if (task.capabilities.edit && task.status !== 'changes_requested') actions.append(button('Continue draft', () => change({compose: true}, 'bounty-title')));
        if (task.capabilities.request_admission) actions.append(actionButton('Submit for review', 'admission', () => { void beginAction('admission'); }));
        if (task.capabilities.boost) { const boost = actionButton('Boost this bounty', 'boost', () => { void beginAction('boost'); }, 'nb-button nb-primary'); boost.dataset.boostTask = task.id; boost.setAttribute('data-guide-boost',''); actions.append(boost); }
        else if (task.status === 'open' && task.capabilities.boost === false) actions.append(unavailableBoost(task));
        if (task.capabilities.submit) {
          const submit = button('Submit a solution', () => change({detail: 'contribute'}, 'contribution-note'), 'nb-link');
          submit.setAttribute('data-bounty-submit',''); actions.append(submit);
        }
        else if (submissionBlocked) actions.append(submissionNotice());
        if (task.capabilities.delete) actions.append(actionButton('Delete draft', 'delete', () => showAction({bounty: task}, 'delete'), 'nb-link'));
        else if (task.capabilities.withdraw) actions.append(actionButton('Withdraw proposal', 'withdraw', () => showAction({bounty: task}, 'withdraw'), 'nb-link'));
        body.append(actions);
        if (action) {
          const panel = action === 'delete' ? deletionForm(task) : action === 'withdraw' ? withdrawalForm(task) : confirmAction(task, action);
          const heading = panel.querySelector('h3'); heading.tabIndex = -1; heading.dataset.bountyFocus = 'action-panel';
          body.append(panel);
        }
        }
        if (reviewOnly && task.capabilities.review_admission) body.append(admissionReview(task));
        else if (reviewOnly && task.status === 'pending') body.append(el('p', 'bty-form-hint', 'Another reviewer must decide this proposal.'));
        const recoveringClosure = pendingWrites.has('close:' + task.id) || completedWrites.has('close:' + task.id);
        if (reviewOnly && (task.capabilities.close || recoveringClosure)) {
          const reviewActions = el('div', 'bty-actions');
          reviewActions.append(actionButton(recoveringClosure ? 'Resolve closure request' : 'Close bounty', 'close', () => showAction({bounty:task}, 'close')));
          body.append(reviewActions);
          if (action === 'close') {
            const panel = closureForm(task), heading = panel.querySelector('h3');
            heading.tabIndex = -1; heading.dataset.bountyFocus = 'action-panel'; body.append(panel);
          }
        }
        if (task.award) {
          const winner = task.award.author || task.submissions?.find(item => item.id === task.award.submission_id)?.author;
          const award = section('Recorded award', `${task.award.points} points${winner ? ' · ' + winner.handle : ''}`);
          const pin = task.award.solution_note;
          if (pin) {
            if (pin.unavailable) award.append(el('p','bty-form-hint','The awarded note is no longer available.'));
            else {
              const link = reference({...pin,title:'View solution'}, true);link.classList.add('bty-awarded-solution');
              award.append(link);
            }
          }
          body.append(award);
        }
      }
      if (reviewOnly) {
        const admission = body.querySelector('[name="admission-decision"]')?.closest('.bty-action-panel');
        const solution = body.querySelector('[data-review-for-submission]');
        const submission = solution && task.submissions?.find(row => row.id === solution.dataset.reviewForSubmission);
        if (admission) window.CrucibleReviewPane?.mount(reader, admission,'Review bounty','Terms revision ' + task.revision);
        else if (submission) window.CrucibleReviewPane?.mount(reader, solution, 'Review solution',
          (submission.author?.handle ? '@' + submission.author.handle : 'Participant') + ' · Revision ' +
          submission.contribution_note.revision + ' · ' + (submission.contribution_note_title || 'Solution'));
      }
      focusAfter();
    }
    async function loadDetail() {
      const token = request, id = state.id;
      let cached;
      try {
        cached = client.cachedDetail(id);
        if (state.compose) placeholder(composer);
        else if (cached && !reviewOnly) paintDetail(cached);
        else { signature = ''; placeholder(reader); }
        const result = await client.detail(id, {refresh: reviewOnly || state.compose || ['contribute','contributions'].includes(state.detail)});
        if (!present() || token !== request || state.id !== id) return;
        if (state.compose && result.bounty.capabilities.edit) { selected = result.bounty; policy = result.policy || policy; proposalForm(selected); }
        else paintDetail(result);
      } catch (error) { if (present() && token === request) errorView(state.compose ? composer : reader, error, () => { signature = ''; void loadDetail(); }, cached); }
    }
    async function show(params) {
      if (!owns()) return;
      active = true; request++; clearTimeout(pageTimer); pageTimer = null;
      const next = {status: ['mine', 'solutions', 'past'].includes(params.get('status')) ? params.get('status') : 'open', sort: Object.hasOwn(sorts, params.get('sort')) ? params.get('sort') : 'points-high', page: Math.max(1, Math.min(1000, parseInt(params.get('page'), 10) || 1)), id: params.get('bounty') || '', detail: ['notes', 'contribute', 'reviews', 'contributions'].includes(params.get('detail')) ? params.get('detail') : 'brief', compose: !reviewOnly && params.get('compose') === 'bounty'};
      const phases = next.status === 'solutions' ? solutionPhases : bountyPhases;
      next.phase = personalView(next.status) && Object.hasOwn(phases,params.get('phase')) ? params.get('phase') : 'all';
      if(reviewOnly&&next.detail==='contribute')next.detail='contributions';
      next.queue = ['solutions','active'].includes(params.get('phase')) ? params.get('phase')
        : reviewOnly && !params.has('phase') && next.id && next.detail === 'contributions' ? 'solutions' : 'proposals';
      if (reviewReceipt && (next.id !== reviewReceipt.id || next.detail !== reviewReceipt.detail)) reviewReceipt = null;
      if (JSON.stringify(next) !== JSON.stringify(state)) { signature = ''; action = null; closeBoostDialog(true); }
      state = next;
      count.textContent = reviewOnly ? '' : collectionLabel(state.status);
      entries.classList.toggle('bty-grid', state.status === 'open' && !reviewOnly);
      entries.classList.toggle('bty-management-list', state.status !== 'open' || reviewOnly);
      const inReader = Boolean(state.id) && !state.compose;
      board.hidden = inReader || state.compose; reader.hidden = !inReader; composer.hidden = !state.compose; heading.hidden = inReader || state.compose;
      title.textContent = reviewOnly ? 'Bounty reviews' : 'Bounties';
      if(reviewOnly)heading.hidden=true;
      reviewQueues.hidden=!reviewOnly;
      for(const [queue,link] of queueLinks){if(queue===state.queue)link.setAttribute('aria-current','page');else link.removeAttribute('aria-current');}
      listHeading.hidden = reviewOnly;
      propose.hidden = reviewOnly; secondary.hidden = reviewOnly; sortField.wrap.hidden = reviewOnly || state.status !== 'open'; sortField.input.value = state.sort;
      personal.hidden = reviewOnly || !personalView(state.status); phaseField.wrap.hidden = personal.hidden;
      personalCopy.textContent = state.status === 'solutions' ? 'Your submitted solutions, grouped by bounty. Open an entry to see its submissions and feedback.' : 'Your bounty drafts, proposals and admitted bounties, with the most recently updated first.';
      personalFlow.hidden = state.status === 'solutions';
      if (phaseField.input.dataset.collection !== state.status) {
        phaseField.input.replaceChildren(...Object.entries(phases).map(([value,label]) => {const option = el('option','',label); option.value = value; return option;}));
        phaseField.input.dataset.collection = state.status;
      }
      phaseField.input.value = state.phase;
      for (const [name,control] of [['open',open],['mine',mine],['solutions',solutions],['past',past]]) control.setAttribute('aria-pressed',String(state.status === name));
      void loadAllowance();
      if (state.compose && !state.id) proposalForm();
      else if (state.id) await loadDetail();
      else await loadList();
    }
    function hide() { active = false; reviewReceipt = null; request++; closeBoostDialog(true); clearTimeout(pageTimer); pageTimer = null; }
    function invalidateReads() {
      client.invalidateReads(); signature = '';
      // Invalidation is passive: page retirement and other workspace writes must
      // not launch new reads. The next owned show refreshes the exact route; a
      // valid write receipt retains independent route/session ownership.
    }
    const beforeUnload = event => { if (owns() && ([...drafts.values()].some(draft => draft.dirty) || pendingWrites.size)) { event.preventDefault(); event.returnValue = ''; } };
    window.addEventListener('beforeunload', beforeUnload);
    return {show, hide, route: () => route(), invalidateReads,
      async warm() { if (!owns() || !canWarm()) return {bytes: 0}; const result = await client.list({status: 'open', sort: 'points-high', page: 1}); return {bytes: client.bytes(result)}; },
      destroy() { hide(); destroyed = true; client.invalidateReads(); drafts.clear(); pendingWrites.clear(); completedWrites.clear(); window.removeEventListener('beforeunload', beforeUnload); root.remove(); }};
  }
  window.CrucibleBounties = {mount};
})();
