/* Based on feature/quick-tour (4f596b8): optional workspace orientation.
   Explicit action clicks use real page controls; navigation itself does not write. */
(() => {
  'use strict';
  const routes = new Set(['#challenge','#notebook','#bounties','#activity?kind=notes']);
  let sequence = 0;
  const node = (tag,className,text) => {
    const element = document.createElement(tag); element.className = className;
    if (text !== undefined) element.textContent = text; return element;
  };
  function featureIcon(kind) {
    const shared = document.querySelector(kind === 'bounties' ? '#home-bounties-title svg' : kind === 'schemes' ? '#home-weekly-title svg' : '.no-shared-feature-icon');
    if (shared?.cloneNode) { const svg = shared.cloneNode(true); svg.setAttribute('class','orientation-feature-icon'); svg.setAttribute('data-icon',kind); return svg; }
    const paths = {
      schemes:'M3 7l9-5 9 5-9 5-9-5Zm0 5 9 5 9-5M3 17l9 5 9-5',
      bounties:'m8 3 2 4h4l2-4M9 8c-3 3-6 5-6 9 0 3 3 5 9 5s9-2 9-5c0-4-3-6-6-9M12 12v6m-2-5h3a1.5 1.5 0 0 1 0 3h-2a1.5 1.5 0 0 0 0 3h3',
      notes:'M15 2H5v20h14V6l-4-4v5h4M8 11h8M8 15h8M8 19h5',
      activity:'M12 4a8 8 0 1 1-8 8M4 4v5h5M12 7v5l4 2',
      people:'M4 21v-7h4v7M10 21V4h4v17M16 21V9h4v12',
      proposal:'m4 16 11-11 4 4L8 20l-5 1 1-5ZM13 7l4 4M18 1v3M21 4h3',
      points:'m12 2 3 6 7 1-5 5 1 7-6-3-6 3 1-7-5-5 7-1Z',
      about:'M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20M12 10v7M12 6v1'
    };
    if (!document.createElementNS) return node('span','orientation-feature-icon','↗');
    const svg = document.createElementNS('http://www.w3.org/2000/svg','svg'), path = document.createElementNS('http://www.w3.org/2000/svg','path');
    svg.setAttribute('viewBox','0 0 24 24'); svg.setAttribute('data-icon',kind); svg.setAttribute('class','orientation-feature-icon'); svg.setAttribute('aria-hidden','true'); path.setAttribute('d',paths[kind] || paths.schemes); svg.append(path); return svg;
  }
  function create({launcher,context,navigate,steps,presentation,overview,journey,pageKey = route => route,syncRoute,flushRoute,actions = {},isHome = () => false,allowedRoute = route => routes.has(route),getStarted,onStart = () => {},onStop = () => {}}) {
    let active = false, minimized = false, identity = null, itinerary = [], index = 0, expectedRoute = null;
    let dialog, card, overlay, progress, sectionMenu, sectionSelect, title, body, back, next, hide, close, begin, points;
    let journeySections = null, journeyJump = null, journeyProgress = null;
    let mode = 'tour', followingJourney = false, journeyTotal = 0, journeyPlannedTotal = 0, interactive = false, renderedBody = null, reopening = false;
    let observer = null, resizeObserver = null, targetObserver = null, deadline = null, target = null, contextTarget = null, revealEpoch = 0;
    let placement = {}, viewportSize = null, scrollPosition = null;
    let revealing = false, pageChanged = false, pageTopShown = false, dragging = null;
    function visible(element) {
      if (!element?.isConnected || element.closest?.('[hidden]') || element.getClientRects && !element.getClientRects().length) return false;
      const style = window.getComputedStyle?.(element);
      return !style || !['hidden','collapse'].includes(style.visibility);
    }
    function clearTargetWatch() {
      revealEpoch++;
      revealing = false; dragging = null; card?.classList.remove('is-dragging');
      observer?.disconnect(); observer = null;
      resizeObserver?.disconnect(); resizeObserver = null;
      targetObserver?.disconnect(); targetObserver = null;
      if (deadline !== null) window.clearTimeout(deadline); deadline = null;
      target?.classList.remove('orientation-target'); target = null;
      contextTarget?.classList.remove('orientation-context');
      contextTarget = null;
    }
    function restoreFocus() {
      const destination = visible(launcher) ? launcher : Array.from(document.querySelectorAll('h1,h2')).find(visible);
      if (!destination) return;
      const added = !destination.hasAttribute?.('tabindex') && destination !== launcher;
      if (added) destination.setAttribute('tabindex','-1'); destination.focus({preventScroll:true});
      if (added) destination.removeAttribute('tabindex');
    }
    function stop(restore = true, reason = 'close') {
      if (!active) return;
      active = false; clearTargetWatch();
      window.removeEventListener('hashchange',checkContext); window.removeEventListener('popstate',checkContext);
      window.removeEventListener('resize',place); window.removeEventListener('scroll',place,true); window.removeEventListener('pagehide',pagehide);
      window.visualViewport?.removeEventListener('resize',place); window.visualViewport?.removeEventListener('scroll',place);
      document.removeEventListener?.('keydown',pageKeydown);
      document.removeEventListener?.('change',place); document.removeEventListener?.('click',refreshCopy);
      if (dialog.open) dialog.close(); card.remove(); overlay.remove(); dialog.remove();
      identity = null; itinerary = []; expectedRoute = null; minimized = false;
      onStop(reason); if (restore) restoreFocus();
    }
    function cancel() { stop(); }
    function pagehide() { stop(false,'pagehide'); }
    function refreshCopy() { if (active && !minimized) place(); }
    function holdControlPosition() {
      if (!active || minimized || mode !== 'tour' || placement.manual) return;
      const box = card.getBoundingClientRect();
      // Once someone aims at a guide control, a late target must not move it
      // between pointer down and up. The next explicit step resets placement.
      placement.position = {x:box.left,y:box.top};
      placement.manual = true; placement.fixed = true;
      placement.preparing = false; placement.stationary = true;
    }
    function pageKeydown(event) {
      if (!active || minimized || event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
      const editing = /^(INPUT|TEXTAREA|SELECT)$/.test(event.target?.tagName) || ['[contenteditable="true"]','[role="slider"]','[role="tablist"]','.scheme-controls','#overview-stage-control'].some(selector => event.target?.closest?.(selector));
      if (!editing && !Array.from(document.querySelectorAll('dialog')).some(element => element !== dialog && element.open)) {
        const control = event.key === 'ArrowRight' ? next : event.key === 'ArrowLeft' ? back : null;
        if (control && !control.disabled && !control.hidden) { event.preventDefault(); control.click(); return; }
      }
      if (!minimized && event.key === 'Escape' && !event.defaultPrevented && !Array.from(document.querySelectorAll('dialog')).some(element => element !== dialog && element.open)) {
        event.preventDefault(); setMinimized(true);
      }
    }
    function checkContext() {
      if (!active) return false;
      if (context() !== identity) { stop(false,'context'); return false; }
      if (window.location.hash !== expectedRoute && pageKey(window.location.hash) === pageKey(expectedRoute)) {
        // Stage selection updates the URL without leaving the scheme. Carry
        // that setting through Back/Next instead of resetting the slider.
        for (const step of itinerary) {
          const updated = syncRoute?.(step.route,window.location.hash,{active:step === itinerary[index]});
          if (updated && allowedRoute(updated)) step.route = updated;
          else if (pageKey(step.route) === pageKey(expectedRoute)) step.route = window.location.hash;
        }
        expectedRoute = window.location.hash;
      }
      if (!minimized && window.location.hash !== expectedRoute) {
        const continuation = followingJourney && itinerary[index]?.follow?.(window.location.hash);
        if (validSteps(continuation)) {
          itinerary.splice(index+1, itinerary.length, ...continuation.map(step => ({...step})));
          journeyTotal = journeyPlannedTotal;
          showStep(index+1); return active;
        }
        stop(true,'navigation'); return false;
      }
      return true;
    }
    function place(event) {
      if (!checkContext()) return;
      if (mode === 'overview' && !minimized) { overlay.setAttribute('hidden',''); return; }
      if (!minimized) { renderBody(); renderNavigation(); }
      const viewport = window.visualViewport;
      const size = [window.innerWidth,window.innerHeight,viewport?.width,viewport?.height,viewport?.scale].join(':');
      const scroll = [window.scrollX || 0,window.scrollY || 0,viewport?.offsetLeft || 0,viewport?.offsetTop || 0].join(':');
      if (viewportSize !== null && viewportSize !== size) { placement.locked = true; placement.stationary = false; if (!placement.preparing) placement.fixed = false; }
      // A layout observer can run after the page moved but before its scroll
      // event. Detect that movement before it can replace the remembered card
      // position; otherwise the later scroll event freezes an already moved card.
      else if (!revealing && placement.position && (event?.type === 'scroll' || scrollPosition !== null && scrollPosition !== scroll)) placement.stationary = true;
      viewportSize = size; scrollPosition = scroll;
      // The explicit step reveal owns page scrolling. Repositioning the card
      // during a scroll must not fight the reader's own movement.
      const selector = itinerary[index]?.extraTarget;
      const extraTarget = selector ? Array.from(document.querySelectorAll(selector)).find(visible) : null;
      return presentation.place({panel:card,overlay,target,extraTarget,contextTarget,minimized,adjusted:true,placementMemory:placement});
    }
    function renderSections() {
      sectionSelect.replaceChildren();
      const current = node('option','',progress.textContent+' — Jump to section'); current.value = ''; current.disabled = true;
      sectionSelect.append(current);
      const choices = followingJourney && journeySections ? journeySections(itinerary) : itinerary.map((step,position) => ({id:String(position),title:step.title}));
      for (const choice of choices) {
        const option = node('option','',choice.title); option.value = choice.id; option.disabled = Boolean(choice.disabled); sectionSelect.append(option);
      }
      sectionSelect.value = ''; sectionMenu.hidden = false;
    }
    function beforeStepChange() {
      if (!active || context() !== identity) return checkContext();
      flushRoute?.();
      return checkContext();
    }
    function jumpToSection() {
      if (!beforeStepChange()) return;
      const selection = sectionSelect.value;
      if (!selection) return;
      const plan = followingJourney && journeyJump ? journeyJump(selection,itinerary) : {steps:itinerary,index:Number(selection)};
      if (!plan || !validSteps(plan.steps) || !Number.isInteger(plan.index) || plan.index < 0 || plan.index >= plan.steps.length) { sectionSelect.value = ''; return; }
      itinerary = plan.steps.map(step => ({...step}));
      if (followingJourney) journeyTotal = plan.total || itinerary.length;
      showStep(plan.index);
    }
    function validSteps(proposed) {
      if (!Array.isArray(proposed) || !proposed.length || proposed.some(step => !allowedRoute(step?.route) || step.target !== null && (typeof step.target !== 'string' || !step.target) || typeof step.title !== 'string' || !['string','function'].includes(typeof step.body) ||
        ['fallback','root','reveal','extraTarget','contextTarget','watch','nextLabel','waitLabel','waitAction'].some(key => step[key] !== undefined && typeof step[key] !== 'string') ||
        step.scroll !== undefined && !['top','overview'].includes(step.scroll) ||
        step.align !== undefined && !['right','bottom-right'].includes(step.align) ||
        step.wideWidth !== undefined && (!Number.isInteger(step.wideWidth) || step.wideWidth<280 || step.wideWidth>600) ||
        ['follow','nextSteps','ready'].some(key => step[key] !== undefined && typeof step[key] !== 'function'))) return false;
      try { for (const step of proposed) for (const key of ['target','fallback','root','reveal','interaction','extraTarget','contextTarget','watch','waitAction']) if (step[key]) document.querySelector(step[key]); } catch (_) { return false; }
      return true;
    }
    function waitingAction(step) {
      return step.waitAction && Array.from(document.querySelectorAll(step.waitAction)).find(element => element.tagName === 'BUTTON' && visible(element));
    }
    function renderNavigation() {
      const step = itinerary[index];
      const waiting = followingJourney && step.ready && !step.ready();
      const action = waiting && waitingAction(step);
      next.disabled = Boolean(followingJourney && step.follow || waiting && (!action || action.disabled));
      const label = followingJourney && step.follow ? 'Choose a scheme' : waiting ? action?.getAttribute('aria-busy') === 'true' ? 'Preparing…' : step.waitLabel || 'Next' :
        followingJourney && step.nextSteps ? step.nextLabel || 'Next' : index === itinerary.length-1 ? 'Finish' : 'Next';
      if (next.textContent !== label) next.textContent = label;
    }
    function renderBody() {
      const source = itinerary[index]?.body, text = typeof source === 'function' ? source() : source;
      const links = Object.entries(itinerary[index]?.links || {}).map(([label,selector]) => [label,Array.from(document.querySelectorAll(selector)).find(element => visible(element) && (element.getAttribute('href') || ['SUMMARY','BUTTON'].includes(element.tagName)))]);
      const signature = JSON.stringify([text,links.map(([label,element]) => [label,element?.getAttribute('href'),element?.tagName])]);
      if (typeof text !== 'string' || signature === renderedBody) return;
      renderedBody = signature; body.replaceChildren();
      // Copy stays text. Explicit links reuse a real page link and its action.
      for (const paragraph of text.split(/\n\s*\n/)) {
        const line = node('p','');
        for (const part of paragraph.split(/(\*\*[^*]+\*\*)/g)) {
          if (!part.startsWith('**') || !part.endsWith('**')) { line.append(part); continue; }
          const label = part.slice(2,-2), control = links.find(([text]) => text === label)?.[1];
          if (!control) { line.append(node('strong','',label)); continue; }
          const href = control.getAttribute('href'), link = node(href ? 'a' : 'button','orientation-inline-link',label);
          if (href) link.href = href; else link.type = 'button';
          link.addEventListener('click',event => {
            if (event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
            event.preventDefault();
            if (checkContext() && visible(control)) {
              // The forwarded control click owns this action. Letting the
              // original guide click bubble would immediately dismiss the
              // prompt it just opened as an outside click.
              event.stopPropagation();
              // Leave room for the actual agent prompt; Continue guide keeps
              // the reader's place without initiating an agent connection.
              if (!href) setMinimized(true);
              control.click();
            }
          });
          line.append(link);
        }
        body.append(line);
      }
    }
    function openPresentation() {
      // A tour explains the page without making the rest of it inert. Keep
      // scrolling, ordinary controls and keyboard navigation available.
      dialog.classList.add('is-interactive');
      reopening = true;
      try {
        if (dialog.open) dialog.close();
        dialog.show();
      } finally { reopening = false; }
    }
    function validFeatures() {
      const features = overview?.();
      return Array.isArray(features) && features.length && features.every(feature => allowedRoute(feature?.route) && typeof feature.title === 'string' && typeof feature.body === 'string' && (!feature.action || typeof actions[feature.action] === 'function')) ? features : null;
    }
    function showOverview() {
      if (!checkContext()) return;
      const features = validFeatures(); if (!features) return;
      clearTargetWatch(); mode = 'overview'; followingJourney = false; expectedRoute = window.location.hash;
      if (interactive) { interactive = false; openPresentation(); }
      card.classList.add('is-overview');
      for (const property of ['left','top','width','maxHeight']) card.style[property] = '';
      progress.textContent = 'Overview'; sectionMenu.hidden = true; title.textContent = 'Explore Crucible'; body.replaceChildren();
      const list = node('div','orientation-features');
      for (const feature of features) {
        const choice = node('button','orientation-feature'+(feature.featured ? ' is-featured' : '')+(feature.action === 'points' ? ' orientation-points' : '')); choice.type = 'button';
        const icon = featureIcon(feature.icon);
        const copy = node('span','orientation-feature-copy'); copy.append(node('strong','',feature.title),node('span','',feature.body));
        choice.append(icon,copy);
        choice.addEventListener('click',() => {
          if (!checkContext()) return;
          if (feature.action) { stop(false,'action'); actions[feature.action](); return; }
          const proposed = steps(feature.route); if (!validSteps(proposed)) return;
          itinerary = proposed.map(step => ({...step})); showStep(0);
        });
        list.append(choice);
      }
      body.append(list); back.hidden = next.hidden = true; back.parentElement.hidden = true; begin.hidden = !getStarted; points.hidden = true;
      overlay.setAttribute('hidden',''); title.focus({preventScroll:true});
    }
    function watchTarget() {
      clearTargetWatch();
      const epoch = revealEpoch;
      let discoveryExpired = false;
      const followSize = () => {
        if (!active || minimized || revealEpoch !== epoch) return;
        if (!revealing && !placement.preparing && !placement.manual) placement.fixed = false;
        place();
        if (!placement.preparing) placement.fixed = true;
      };
      // Both callbacks run before painting. Scheduling another frame here
      // leaves the old cutout visible after a disclosure has already resized.
      if (typeof window.ResizeObserver === 'function') resizeObserver = new window.ResizeObserver(followSize);
      if (typeof MutationObserver === 'function') targetObserver = new MutationObserver(() => resolve());
      const resolve = () => {
        if (!checkContext() || minimized) return;
        const step = itinerary[index];
        const contextElement = step.contextTarget ? Array.from(document.querySelectorAll(step.contextTarget)).find(visible) : null;
        if (contextTarget !== contextElement) {
          contextTarget?.classList.remove('orientation-context');
          contextTarget = contextElement || null; contextTarget?.classList.add('orientation-context');
        }
        // Encapsulated widgets can expose their open shadow host explicitly.
        // Keep ordinary tours scoped to the document, without global DOM walks.
        const scope = step.root ? Array.from(document.querySelectorAll(step.root)).find(host => host.shadowRoot && visible(host))?.shadowRoot : document;
        const primary = step.target && Array.from(scope?.querySelectorAll(step.target) || []).find(visible);
        const candidate = primary || (step.fallback && Array.from(document.querySelectorAll(step.fallback)).find(visible)) || null;
        if (target !== candidate) {
          target?.classList.remove('orientation-target'); target = candidate || null; target?.classList.add('orientation-target');
          const start = card.getBoundingClientRect?.() || {left:16,top:16};
          const held = placement.manual === true;
          placement = {position:placement.position || {x:start.left,y:start.top},fixed:true,preparing:!held,manual:held};
          viewportSize = null; scrollPosition = null;
          resizeObserver?.disconnect(); resizeObserver?.observe(card);
          if (target) resizeObserver?.observe(presentation.anchor?.(target) || target);
          targetObserver?.disconnect();
          if (target) targetObserver?.observe(target,{childList:true,subtree:true,characterData:true,attributes:true,attributeFilter:['open','hidden']});
          for (const selector of [step.extraTarget,step.contextTarget,step.watch].filter(Boolean)) for (const element of document.querySelectorAll(selector)) {
            resizeObserver?.observe(element);
            targetObserver?.observe(element,{childList:true,subtree:true,characterData:true,attributes:true,attributeFilter:['open','hidden']});
          }
          const epoch = revealEpoch, owner = identity, route = expectedRoute;
          const reveal = () => {
            if (!active || minimized || revealEpoch !== epoch || context() !== owner || window.location.hash !== route || target !== candidate || !visible(candidate) || placement.manual) return;
            placement.stationary = false; scrollPosition = null; revealing = true;
            const anchor = presentation.anchor?.(candidate) || candidate, box = anchor.getBoundingClientRect?.();
            const scroll = window.scrollY || 0, viewport = window.visualViewport;
            const floor = Math.max(16,(document.querySelector('.site-header')?.getBoundingClientRect?.().bottom || 0)+16);
            const ceiling = (viewport?.offsetTop || 0)+(viewport?.height || window.innerHeight)-16;
            const total = document.documentElement?.scrollHeight;
            const maximum = Number.isFinite(total) ? Math.max(0,total-window.innerHeight) : Math.max(0,scroll+(box?.top || 0)-floor);
            const bounded = delta => Math.max(0,Math.min(maximum,scroll+delta))-scroll;
            const topEntry = step.scroll === 'top' || step.scroll === 'overview' && window.innerWidth>800;
            let delta = topEntry ? -scroll : 0;
            placement.preparing = false; placement.fixed = false;
            if (box && !topEntry) {
              // First try the reader's existing viewport. Only move it when
              // the target is clipped or the explanation cannot fit beside it.
              // Background context never pulls a same-page reader back up.
              const contextBox = contextTarget?.getBoundingClientRect?.();
              const focus = contextBox && contextBox.top>=floor && contextBox.bottom<=ceiling && Math.max(box.bottom,contextBox.bottom)-Math.min(box.top,contextBox.top)<=ceiling-floor
                ? {top:Math.min(box.top,contextBox.top),bottom:Math.max(box.bottom,contextBox.bottom)} : box;
              const prompt = card.getBoundingClientRect(), gap = contextTarget ? 24 : 44;
              const shifts = [...new Set([0,focus.top-floor,focus.bottom-ceiling,
                focus.bottom-(ceiling-prompt.height-gap),focus.top-(floor+prompt.height+gap)].map(bounded))];
              let best = null;
              for (const shift of shifts) {
                placement.scrollShift = shift;
                const positioned = place();
                const visibleHeight = Math.max(0,Math.min(ceiling,focus.bottom-shift)-Math.max(floor,focus.top-shift));
                const clipped = Math.max(0,Math.min(focus.bottom-focus.top,ceiling-floor)-visibleHeight);
                const overlap = positioned?.overlap || 0;
                const score = [Math.round(clipped),Math.round(overlap),Math.abs(shift)];
                if (!best || score.some((value,i) => value<best.score[i] && score.slice(0,i).every((prior,j)=>prior===best.score[j]))) best={shift,score};
                if (shift===0 && clipped<1 && overlap<1) break;
              }
              delta=best?.shift || 0;
            }
            // One final layout and one instant scroll, never an animated
            // reveal or an automatic response to the reader's later scrolling.
            placement.scrollShift = delta; place(); placement.fixed = true; placement.scrollShift = 0;
            if (Math.abs(delta) > 2) window.scrollBy?.({top:delta,behavior:'instant'});
            place(); revealing = false;
          };
          if (candidate && pageChanged && !pageTopShown && !placement.manual) {
            pageTopShown = true;
            window.scrollTo?.({top:0,left:0,behavior:'instant'});
          }
          reveal();
        }
        if (!candidate && step.target === null && placement.preparing) { placement.preparing = false; placement.fixed = false; place(); placement.fixed = true; }
        else place();
        // A slow lazy page may still be showing its fallback after the initial
        // discovery window. Keep watching until its real target arrives; the
        // step, route, account and Hide/Close lifecycle still retire this watch.
        if (discoveryExpired && (primary || step.target === null)) { observer?.disconnect(); observer = null; }
      };
      if (typeof MutationObserver === 'function') {
        observer = new MutationObserver(resolve);
        observer.observe(document.body,{childList:true,subtree:true,attributes:true,attributeFilter:['hidden','class']});
      }
      deadline = window.setTimeout(() => { deadline = null; discoveryExpired = true; resolve(); },8000);
      resolve();
    }
    function setMinimized(value) {
      if (!active || context() !== identity) return false;
      if (!value && Array.from(document.querySelectorAll('dialog')).some(element => element !== dialog && element.open)) return false;
      if (value && !beforeStepChange()) return false;
      minimized = value;
      hide.textContent = minimized ? 'Continue guide' : 'Hide guide';
      hide.setAttribute('aria-label',hide.textContent); card.classList.toggle('is-minimized',minimized);
      if (minimized) {
        clearTargetWatch(); overlay.setAttribute('hidden',''); if (dialog.open) dialog.close();
        card.remove(); document.body.append(card); place(); hide.focus({preventScroll:true});
      } else {
        // This route was validated when the step opened. Resume the original
        // page and step even if the reader explored elsewhere while hidden.
        try { if (window.location.hash !== expectedRoute) navigate(expectedRoute,{restore:true}); }
        catch (_) { stop(false,'unavailable'); return false; }
        overlay.remove(); card.remove();
        dialog.append(overlay,card);
        try { openPresentation(); } catch (_) { stop(false,'unavailable'); return false; }
        if (mode === 'overview') showOverview();
        else showStep(index);
      }
      return true;
    }
    function showStep(position) {
      if (context() !== identity) { stop(false,'context'); return; }
      const previousRoute = expectedRoute, previousBox = card.getBoundingClientRect?.() || {left:16,top:16};
      clearTargetWatch(); mode = 'tour'; card.classList.remove('is-overview'); index = position; const step = itinerary[index]; expectedRoute = step.route;
      pageChanged = pageKey(previousRoute) !== pageKey(expectedRoute); pageTopShown = false;
      placement = {position:{x:previousBox.left,y:previousBox.top},fixed:true,preparing:true}; viewportSize = null;
      const wasInteractive = interactive; interactive = step.interactive === true;
      card.classList.toggle('is-explainer',interactive); card.dataset.guideWidth = step.contextTarget ? '560' : interactive ? '440' : '380';
      card.dataset.guideWideWidth=step.wideWidth ? String(step.wideWidth) : '';
      card.classList.toggle('has-context',Boolean(step.contextTarget));
      card.dataset.guideAlign = step.align || '';
      if (wasInteractive !== interactive) openPresentation();
      const count = followingJourney && journeyProgress ? journeyProgress(itinerary,index,journeyTotal) : {current:index+1,total:followingJourney ? journeyTotal : itinerary.length};
      progress.textContent = count.current+' / '+count.total; renderSections(); title.textContent = step.title; renderedBody = null; renderBody();
      back.hidden = next.hidden = false; back.parentElement.hidden = false; begin.hidden = points.hidden = true;
      back.disabled = index === 0; renderNavigation();
      try { if (!overview || window.location.hash !== step.route) navigate(step.route); } catch (_) { stop(true,'unavailable'); return; }
      if (!checkContext()) return;
      if (step.reveal) for (const element of document.querySelectorAll(step.reveal)) if (element.tagName === 'DETAILS') element.open = true;
      watchTarget(); title.focus({preventScroll:true});
    }
    function start(asJourney = false) {
      if (active) return minimized ? setMinimized(false) : false;
      if (Array.from(document.querySelectorAll('dialog')).some(element => element.open)) return false;
      flushRoute?.();
      const plan = asJourney ? journey?.() : null;
      const currentIdentity = context(), showDirectory = !asJourney && Boolean(overview && isHome()), proposed = asJourney ? plan?.steps : showDirectory ? [] : steps();
      if (typeof currentIdentity !== 'string' || !currentIdentity || !presentation || (showDirectory ? !validFeatures() : !validSteps(proposed))) return false;
      itinerary = proposed.map(step => ({...step})); identity = currentIdentity; followingJourney = asJourney; journeyTotal = plan?.total || itinerary.length;
      journeyPlannedTotal = journeyTotal;
      journeySections = plan?.sections; journeyJump = plan?.jump; journeyProgress = plan?.progress;
      interactive = itinerary[0]?.interactive === true;
      const id = ++sequence;
      dialog = node('dialog','orientation-tour'); card = node('section','live-guide orientation-card'); overlay = presentation.create();
      progress = node('p','live-guide-progress orientation-progress');
      sectionMenu = node('div','orientation-step-menu'); sectionMenu.title = 'Jump to a section';
      sectionSelect = node('select','orientation-sections'); sectionSelect.setAttribute('aria-label','Jump to a guide section');
      progress.setAttribute('aria-hidden','true'); sectionMenu.append(progress,sectionSelect);
      sectionSelect.addEventListener('change',jumpToSection);
      title = node('h2','orientation-title'); title.id = 'orientation-title-'+id; title.setAttribute('tabindex','-1');
      body = node('div','live-guide-copy orientation-body'); body.id = 'orientation-body-'+id;
      dialog.setAttribute('aria-labelledby',title.id); dialog.setAttribute('aria-describedby',body.id);
      const top = node('div','live-guide-top'), controls = node('div','guide-navigation orientation-controls');
      hide = node('button','guide-hide','Hide guide'); hide.setAttribute('aria-label','Hide guide');
      close = node('button','guide-close','×'); close.setAttribute('aria-label','Exit guide'); close.title = 'Exit guide';
      back = node('button','text-button guide-back','Back'); next = node('button','button button-primary guide-next','Next');
      begin = node('button','button button-primary orientation-begin','Getting started');
      points = node('button','text-button orientation-points','How points work');
      for (const button of [back,next,hide,close,begin,points]) button.type = 'button';
      begin.addEventListener('click',() => { if (!checkContext() || !getStarted) return; stop(false,'action'); getStarted(); });
      points.addEventListener('click',() => { if (!checkContext() || !actions.points) return; stop(false,'action'); actions.points(); });
      back.addEventListener('click',() => { if (beforeStepChange() && index > 0) showStep(index-1); });
      next.addEventListener('click',event => {
        event.stopPropagation(); if (!beforeStepChange() || next.disabled) return;
        const step = itinerary[index];
        if (followingJourney && step.ready && !step.ready()) {
          const action = waitingAction(step);
          // This deliberate click uses the real page action, including its
          // permission, pending-request and duplicate-generation guards.
          if (action && !action.disabled) action.click();
          renderNavigation(); return;
        }
        if (followingJourney && itinerary[index].nextSteps) {
          const continuation = itinerary[index].nextSteps(itinerary[index]); if (!validSteps(continuation)) return;
          itinerary.splice(index+1,itinerary.length,...continuation.map(step => ({...step}))); journeyTotal = itinerary.length;
        }
        if (index+1 < itinerary.length) showStep(index+1); else { const home = followingJourney; stop(!home,'complete'); if (home) navigate('#home'); }
      });
      hide.addEventListener('click',() => setMinimized(!minimized)); close.addEventListener('click',event => { event.stopPropagation(); cancel(); });
      dialog.addEventListener('cancel',event => { event.preventDefault(); setMinimized(true); });
      dialog.addEventListener('close',() => { if (active && !minimized && !reopening && !dialog.open) stop(); });
      const overviewActions = node('div','orientation-overview-actions'); overviewActions.append(begin);
      const interactiveControl = element => ['button','a','input','textarea','select','summary','[contenteditable="true"]'].some(selector => element?.closest?.(selector));
      card.addEventListener('pointerenter',holdControlPosition);
      card.addEventListener('pointerdown',holdControlPosition,true);
      card.addEventListener('pointermove',event => { if (interactiveControl(event.target)) holdControlPosition(); },true);
      card.addEventListener('focusin',event => { if (interactiveControl(event.target)) holdControlPosition(); });
      const setPosition = (x,y) => { placement.manual = true; placement.fixed = true; placement.stationary = true; placement.position = {x,y}; place(); };
      card.title = 'Drag this box to move it. Alt + arrow keys also move it.';
      card.setAttribute('aria-keyshortcuts','Alt+ArrowLeft Alt+ArrowRight Alt+ArrowUp Alt+ArrowDown');
      card.addEventListener('pointerdown',event => {
        if (event.button !== 0 || minimized || interactiveControl(event.target)) return;
        const box = card.getBoundingClientRect(); dragging = {id:event.pointerId,x:event.clientX,y:event.clientY,left:box.left,top:box.top};
        revealing = false; placement.preparing = false;
        if (window.scrollTo) window.scrollTo({top:window.scrollY || 0,left:window.scrollX || 0,behavior:'instant'});
        setPosition(box.left,box.top);
        card.classList.add('is-dragging'); card.setPointerCapture?.(event.pointerId); event.preventDefault();
      });
      card.addEventListener('pointermove',event => { if (dragging?.id === event.pointerId) { event.preventDefault(); setPosition(dragging.left+event.clientX-dragging.x,dragging.top+event.clientY-dragging.y); } });
      const release = () => { dragging = null; card.classList.remove('is-dragging'); };
      card.addEventListener('pointerup',release); card.addEventListener('pointercancel',release); card.addEventListener('lostpointercapture',release);
      card.addEventListener('keydown',event => {
        const delta = {ArrowLeft:[-16,0],ArrowRight:[16,0],ArrowUp:[0,-16],ArrowDown:[0,16]}[event.key];
        if (!event.altKey || !delta || minimized || interactiveControl(event.target)) return; event.preventDefault(); event.stopPropagation();
        const box = card.getBoundingClientRect(); setPosition(box.left+delta[0],box.top+delta[1]);
      });
      top.append(sectionMenu,hide,close); controls.append(back,next); card.append(top,title,body,controls,overviewActions); dialog.append(overlay,card); document.body.append(dialog);
      try { openPresentation(); } catch (_) { dialog.remove(); itinerary = []; identity = null; return false; }
      // This is a nonmodal guide: ordinary page clicks remain ordinary page
      // clicks. Hide/Close/Escape are the consistent dismissal controls.
      active = true; minimized = false; onStart();
      document.addEventListener('keydown',pageKeydown);
      document.addEventListener('change',place); document.addEventListener('click',refreshCopy);
      window.addEventListener('hashchange',checkContext); window.addEventListener('popstate',checkContext);
      window.addEventListener('resize',place); window.addEventListener('scroll',place,true); window.addEventListener('pagehide',pagehide);
      window.visualViewport?.addEventListener('resize',place); window.visualViewport?.addEventListener('scroll',place);
      expectedRoute = window.location.hash;
      if (showDirectory) showOverview(); else showStep(0); return active;
    }
    return Object.freeze({start:() => start(),restart:() => { stop(false,'restart'); return start(); },startJourney:() => start(true),refresh:place,cancel,checkContext,minimize:() => setMinimized(true)});
  }
  window.CrucibleOrientation = Object.freeze({create});
})();
