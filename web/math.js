// Render TeX only in explicitly selected fields and Markdown passages.
// Prose is always appended as text; there is no page-wide auto-render or HTML input.
(() => {
  'use strict';

  const MAX_TEXT_LENGTH = 64000;
  // Markdown bodies can span the entire note. Keep ordinary field, search
  // and formula budgets independent of the editor's full body limit.
  const MAX_MARKDOWN_LENGTH = 120000;
  const MAX_EXPRESSION_LENGTH = 2000;
  const MAX_EXPRESSIONS = 64;
  // A readable section contains several paragraphs and definitions. Keep the
  // smaller bound for individual fields, with a separate bounded section budget.
  const MAX_READING_EXPRESSIONS = 128;
  const script = document.currentScript;
  const assetURL = (name, path) => {
    const value = script?.getAttribute('data-katex-' + name);
    return value === path || (typeof value === 'string' && value.startsWith(path + '?v=') && /^[a-f0-9]{24}$/.test(value.slice(path.length + 3))) ? value : path;
  };
  const scriptURL = assetURL('script', '/vendor/katex/katex.min.js');
  const styleURL = assetURL('style', '/vendor/katex/katex.min.css');
  const pending = new WeakMap();
  const assetLoads = new Map(), attempts = new Map();
  let rendererReady = typeof window.katex?.render === 'function';
  let rendererLoad = null;
  let pageLoaded = document.readyState === 'complete';
  if (!pageLoaded) window.addEventListener?.('load', () => { pageLoaded = true; }, {once:true});
  let readingLayoutPending = false;

  function scheduleReadingLayout() {
    if (readingLayoutPending || typeof window.requestAnimationFrame !== 'function' || typeof window.getComputedStyle !== 'function') return;
    readingLayoutPending = true;
    window.requestAnimationFrame(() => {
      readingLayoutPending = false;
      // Inspect only live, visible reading content. No retained private DOM or
      // per-expression observers; measure first, then update styles together.
      const changes = [];
      for (const span of document.querySelectorAll('.nb-root:not(.nb-review-workspace).nb-note-reader .math-inline')) {
        if (!span.getClientRects().length) continue;
        const block = span.closest('p,li,h1,h2,h3,h4,h5,h6,.nb-reading-equation') || span.parentElement;
        const style = window.getComputedStyle(block);
        const available = block.clientWidth - parseFloat(style.paddingLeft || 0) - parseFloat(style.paddingRight || 0);
        if (available <= 0) continue;
        const groups = [...span.querySelectorAll('.katex-html > .katex-base, .katex-html > .base')];
        const wide = groups.some(group => group.getBoundingClientRect().width > available + 1);
        if (span.classList.contains('math-wide') !== wide) changes.push({span,wide});
      }
      for (const {span,wide} of changes) {
        span.classList.toggle('math-wide',wide);
        if (wide) span.tabIndex = 0; else span.removeAttribute('tabindex');
      }
    });
  }
  window.addEventListener?.('resize', scheduleReadingLayout, {passive:true});
  document.fonts?.addEventListener?.('loadingdone', scheduleReadingLayout);

  function pendingElements() {
    return [...(document.querySelectorAll?.('[data-crucible-math-pending]') || [])].filter(element => {
      const entry = pending.get(element);
      if (entry && element.firstChild === entry.node && entry.node.textContent === entry.source) return true;
      pending.delete(element); element.removeAttribute('data-crucible-math-pending'); return false;
    });
  }
  function loadAsset(path, stylesheet) {
    if (assetLoads.has(path)) return assetLoads.get(path);
    const attempt = (attempts.get(path) || 0) + 1; attempts.set(path, attempt);
    const element = document.createElement(stylesheet ? 'link' : 'script');
    const url = path + (attempt > 1 ? (path.includes('?') ? '&' : '?') + 'asset_attempt=' + attempt : '');
    if (stylesheet) { element.rel = 'stylesheet'; element.href = url; }
    else { element.async = true; element.src = url; }
    const task = new Promise((resolve, reject) => {
      let settled = false;
      const timer = setTimeout(() => finish(new Error('Math formatting timed out.')), 15000);
      function finish(error) {
        if (settled) return;
        settled = true; clearTimeout(timer); element.onload = element.onerror = null;
        if (error) {
          element.remove();
          if (assetLoads.get(path) === task) assetLoads.delete(path);
          reject(error);
        } else resolve();
      }
      element.onload = () => finish(!stylesheet && typeof window.katex?.render !== 'function' ?
        new Error('Math formatting is unavailable.') : undefined);
      element.onerror = () => finish(new Error('Math formatting is unavailable.'));
    });
    assetLoads.set(path, task);
    // In WebKit a dynamic script appended between readyState=complete and
    // window.load can prevent both load and document.fonts.ready from firing.
    // Let that last event run first. Ordinary loads and retries start now.
    if (!stylesheet && attempt === 1 && !pageLoaded && document.readyState === 'complete') {
      window.addEventListener('load', () => {
        if (element.onload) document.querySelector('head').append(element);
      }, {once:true});
    } else document.querySelector('head').append(element);
    return task;
  }
  function ensureRenderer() {
    if (rendererLoad || !document.querySelector?.('head')) return;
    rendererLoad = Promise.all([
      loadAsset(styleURL, true),
      loadAsset(scriptURL, false)
    ]).then(() => {
      if (typeof window.katex?.render !== 'function') throw new Error('Math formatting is unavailable.');
      rendererReady = true;
      for (const element of pendingElements()) render(element, pending.get(element).source, pending.get(element).options);
    }).catch(() => {
      rendererLoad = null;
      for (const element of pendingElements()) {
        if (element.querySelector('.math-retry')) continue;
        const retry = document.createElement('button');
        retry.type = 'button'; retry.className = 'text-button math-retry';
        retry.textContent = 'Retry math formatting';
        retry.addEventListener('click', () => {
          for (const pendingElement of pendingElements()) pendingElement.querySelector('.math-retry')?.remove();
          ensureRenderer();
        });
        element.append(' ', retry);
      }
    });
  }

  function delimiter(source, token, from) {
    let at = source.indexOf(token, from);
    while (at !== -1) {
      let preceding = 0;
      for (let i = at - 1; i >= 0 && source[i] === '\\'; i--) preceding++;
      if (preceding % 2 === 0) return at;
      at = source.indexOf(token, at + token.length);
    }
    return -1;
  }

  // Successful-expression limits do not bound repeated failed delimiter
  // searches. Share a character-comparison budget across each reading section.
  // Once spent, leave the remaining source literal; never truncate research.
  function searchBudget(length) { return {remaining: 16 * length + 64, exhausted: false}; }
  function scanner(source, budget = searchBudget(source.length)) {
    function step() {
      if (budget.remaining <= 0) { budget.exhausted = true; return false; }
      budget.remaining--; return true;
    }
    function escaped(at) {
      let slashes = 0;
      for (let i = at - 1; i >= 0 && source[i] === '\\'; i--) {
        if (!step()) return true;
        slashes++;
      }
      return slashes % 2 === 1;
    }
    function find(token, from, limit = source.length, ignoreEscaped = false) {
      for (let at = from; at <= limit - token.length; at++) {
        let matched = true;
        for (let j = 0; j < token.length; j++) {
          if (!step()) return -1;
          if (source[at + j] !== token[j]) { matched = false; break; }
        }
        if (matched && (!ignoreEscaped || !escaped(at)) && !budget.exhausted) return at;
      }
      return -1;
    }
    return {source, budget, escaped, find};
  }

  function mathSpan(scan, start, displayOnly = false) {
    const {source} = scan;
    const opening = ['\\[', '\\(', '$$', '$'].find(token => source.startsWith(token, start));
    if (!opening || scan.escaped(start)) return null;
    const displayMode = opening === '\\[' || opening === '$$';
    if (displayOnly && !displayMode) return null;
    if (opening[0] === '$' && (source[start - 1] === '$' || source[start + opening.length] === '$')) return null;
    const closing = {'\\[':'\\]', '\\(':'\\)', '$$':'$$', '$':'$'}[opening];
    const from = start + opening.length;
    const end = scan.find(closing, from, source.length, true);
    if (end === -1) return null;
    if (opening === '$') {
      // Inline dollars stay on one line. Tight delimiters and no digit after
      // the closer keep ordinary prices such as "$5 and $10" as prose.
      if (!source[from] || /\s/.test(source[from]) || /\s/.test(source[end - 1]) ||
          /[\d$]/.test(source[end + 1] || '') || /[\r\n]/.test(source.slice(from, end))) return null;
    } else if (opening === '$$' && source[end + 2] === '$') return null;
    return {start, end:end + closing.length, expression:source.slice(from, end).trim(), displayMode};
  }

  function nextMath(scan, from, displayOnly) {
    const {source} = scan;
    const tokens = /\\[([]|\$+/g;
    tokens.lastIndex = from;
    let token;
    while (!scan.budget.exhausted && (token = tokens.exec(source))) {
      // Preserve the existing field renderer's opt-in for bracket display math.
      if (!displayOnly && token[0] === '\\[') continue;
      const span = mathSpan(scan, token.index, displayOnly);
      if (span) return span;
    }
    return null;
  }

  function render(element, value, options = {}) {
    const source = String(value ?? '');
    const document = element.ownerDocument;
    const katex = window.katex;
    pending.delete(element);
    element.removeAttribute?.('data-crucible-math-pending');
    element.replaceChildren();
    if (source.length > MAX_TEXT_LENGTH) { element.append(source); return element; }
    const scan = scanner(source);
    let match = nextMath(scan, 0, options.displayMode === true);
    if (!match) {
      element.append(source); return element;
    }
    if (!rendererReady || !katex || typeof katex.render !== 'function') {
      // Keep source only under a weak DOM key. Detached/replaced private content
      // is never retained in a global queue or resurrected by a late download.
      const fallback = element.ownerDocument.createElement('span');
      fallback.textContent = source; element.append(fallback);
      pending.set(element, {source, node: fallback, options: {displayMode: options.displayMode === true}});
      element.setAttribute('data-crucible-math-pending', '');
      ensureRenderer();
      return element;
    }

    let cursor = 0;
    let expressions = 0;
    while (match && expressions < MAX_EXPRESSIONS) {
      const {start, end, expression, displayMode} = match;
      element.append(source.slice(cursor, start));
      const original = source.slice(start, end);
      if (!expression || expression.length > MAX_EXPRESSION_LENGTH) {
        element.append(original);
      } else {
        const span = document.createElement('span');
        span.className = displayMode ? 'math-display' : 'math-inline';
        try {
          katex.render(expression, span, {
            displayMode,
            output: 'htmlAndMathml',
            trust: false,
            throwOnError: false,
            strict: 'error',
            maxSize: 10,
            maxExpand: 1000,
            // Never let \gdef in one expression change another expression.
            macros: {},
          });
          if (span.querySelector('.katex-error')) span.textContent = original;
        } catch (_) {
          // Error messages can contain the input: preserve the source as text.
          span.textContent = original;
        }
        element.append(span);
      }
      cursor = end;
      expressions++;
      match = expressions < MAX_EXPRESSIONS ? nextMath(scan, cursor, options.displayMode === true) : null;
    }
    element.append(source.slice(cursor));
    scheduleReadingLayout();
    return element;
  }

  // A bounded, inert reading format. This deliberately shares the application's
  // lazy renderer and its retry/detached-node policy, rather than adding a
  // second Markdown/TeX loader. Full-text source citations still use body lines.
  function markdown(target, value, {onBlock, lineOffset = 0} = {}) {
    const source = String(value ?? '');
    const doc = target.ownerDocument;
    target.replaceChildren();
    if (source.length > MAX_MARKDOWN_LENGTH) { target.append(source); return target; }
    const node = (tag, text) => { const n = doc.createElement(tag); if (text !== undefined) n.textContent = text; return n; };
    let expressions = 0;
    const budget = searchBudget(source.length);
    function inline(parent, text) {
      // Recognize starts only. Pairing is bounded explicitly, so an unmatched
      // code run/link cannot cause regex backtracking over the whole note.
      const token = /\\[([]|\$+|\*\*|`+|\[/g;
      const scan = scanner(text, budget);
      const prose = text => text.replace(/\\([\\$])/g, (whole, char) => char === '$' ? '$' : whole);
      let at = 0, match;
      while (!budget.exhausted && (match = token.exec(text))) {
        const mathToken = /^(?:\\[([]|\$)/.test(match[0]);
        const math = mathToken ? mathSpan(scan, match.index) : null;
        if (mathToken && !math) continue;
        let end = math?.end, strong, code, label, href;
        const from = token.lastIndex;
        if (match[0] === '**') {
          const close = scan.find('*', from);
          if (close <= from || !text.startsWith('**', close) || scan.find('\n', from, close) !== -1) continue;
          strong = text.slice(from, close); end = close + 2;
        } else if (match[0][0] === '`') {
          let close = scan.find(match[0], from);
          while (close !== -1 && text[close + match[0].length] === '`' && !budget.exhausted) close = scan.find(match[0], close + 1);
          if (close === -1) continue;
          code = text.slice(from, close); end = close + match[0].length;
        } else if (match[0] === '[') {
          const close = scan.find(']', from);
          if (close <= from || text[close + 1] !== '(' || scan.find('\n', from, close) !== -1) continue;
          const finish = scan.find(')', close + 2);
          if (finish === -1) continue;
          href = text.slice(close + 2, finish);
          if (!/^(?:https?:\/\/[^\s)]+|\/(?!\/)[^\s)]+|#[^\s)]+)$/.test(href)) continue;
          label = text.slice(from, close); end = finish + 1;
        }
        if (budget.exhausted) break;
        parent.append(prose(text.slice(at, match.index)));
        if (math) {
          const span = node('span');
          const {displayMode} = math;
          const original = text.slice(math.start, math.end);
          if (displayMode) span.className = 'nb-reading-equation';
          if (++expressions <= MAX_READING_EXPRESSIONS) render(span, original, {displayMode}); else span.textContent = original;
          parent.append(span);
        } else if (label !== undefined) {
          const link = node('a', label);
          try {
            const internal = /^[/#]/.test(href);
            const base = new URL(window.location?.href || 'https://crucible.invalid/');
            const url = new URL(href, base);
            if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password) throw new Error();
            if (internal && (url.origin !== base.origin || /[\\\u0000-\u001f\u007f]/.test(href))) throw new Error();
            link.href = internal ? href : url.href; link.rel = 'noreferrer noopener'; parent.append(link);
          } catch (_) { parent.append(text.slice(match.index, end)); }
        } else parent.append(node(strong !== undefined ? 'strong' : 'code', strong ?? code));
        token.lastIndex = end;
        at = end;
      }
      parent.append(prose(text.slice(at)));
    }
    const lines = source.replace(/\r\n?/g, '\n').split('\n');
    const structure = source.trim() && window.TheoryStore?.markdownStructure?.(source);
    const headings = structure ? new Map(structure.headings.map(item => [item.line,item])) : null;
    const fences = structure ? new Set(structure.fence_lines) : null, mathLines = structure ? new Set(structure.math_lines) : null;
    const headingAt = i => headings ? headings.get(i + 1) : (() => {
      const match = /^(#{1,6})[ \t]+(.+)$/.exec(lines[i]);
      return match ? {level:match[1].length,title:match[2].replace(/[ \t]+#+[ \t]*$/, '').trim()} : null;
    })();
    const fenceAt = (line, i) => (!fences || fences.has(i + 1)) && /^ {0,3}(`{3,}|~{3,})/.exec(line);
    const mathAt = (line, i) => (!mathLines || mathLines.has(i + 1)) && ['\\[','$$'].includes(line.trim());
    const append = (block, start, end, kind) => {
      if (onBlock) onBlock(block, start + 1, end, kind);
      else { block.setAttribute('data-markdown-start', start + 1 + lineOffset); block.setAttribute('data-markdown-end', end + lineOffset); target.append(block); }
    };
    for (let i = 0; i < lines.length;) {
      const startLine = i, line = lines[i];
      if (!line.trim()) { i++; continue; }
      if (/^(?: {4}|\t)/.test(line)) {
        const body = [];
        while (i < lines.length && /^(?: {4}|\t)/.test(lines[i])) body.push(lines[i++].replace(/^(?: {4}|\t)/, ''));
        const pre = node('pre'); pre.append(node('code', body.join('\n'))); append(pre, startLine, i, 'code'); continue;
      }
      if (mathAt(line, i)) {
        const closing = line.trim() === '$$' ? '$$' : '\\]';
        const start = i++;
        while (i < lines.length && delimiter(lines[i], closing, 0) === -1) i++;
        const block = node('div'); block.className = 'nb-reading-equation';
        let text = lines.slice(start, i).join('\n'), endLine = i;
        if (i < lines.length) {
          endLine = i + 1;
          const end = delimiter(lines[i], closing, 0) + 2;
          text += '\n' + lines[i].slice(0, end);
          const remainder = lines[i].slice(end);
          if (remainder.trim()) lines[i] = remainder;
          else i++;
        }
        if (++expressions <= MAX_READING_EXPRESSIONS) render(block, text, {displayMode: true}); else block.textContent = text;
        append(block, startLine, endLine, 'math'); continue;
      }
      const fence = fenceAt(line, i);
      if (fence) {
        const body = []; i++;
        while (i < lines.length) {
          const close = /^ {0,3}(`+|~+)[ \t]*$/.exec(lines[i]);
          if (close && close[1][0] === fence[1][0] && close[1].length >= fence[1].length) break;
          body.push(lines[i++]);
        }
        if (i < lines.length) i++;
        const pre = node('pre'); pre.append(node('code', body.join('\n'))); append(pre, startLine, i, 'code'); continue;
      }
      const heading = headingAt(i);
      if (heading) { const h = node('h' + Math.min(heading.level + 2, 6)); inline(h, heading.title); i++; append(h, startLine, i, 'heading'); continue; }
      if (/^[-*] /.test(line)) {
        const list = node('ul');
        while (i < lines.length && /^[-*] /.test(lines[i])) { const li = node('li'); inline(li, lines[i++].slice(2)); list.append(li); }
        append(list, startLine, i, 'list'); continue;
      }
      const body = [];
      while (i < lines.length && lines[i].trim() && !/^(?: {4}|\t)/.test(lines[i]) && !mathAt(lines[i], i) && !headingAt(i) && !/^[-*] /.test(lines[i]) && !fenceAt(lines[i], i)) body.push(lines[i++]);
      const p = node('p'); inline(p, body.join('\n')); append(p, startLine, i, 'paragraph');
    }
    return target;
  }

  window.CrucibleMath = Object.freeze({render, markdown, scheduleReadingLayout});
  // Pure scanner access for deterministic Node work-bound checks; no browser
  // global or renderer setting is added by the test entry point.
  if (typeof module !== 'undefined' && module.exports) module.exports = {scanner, searchBudget};
})();
