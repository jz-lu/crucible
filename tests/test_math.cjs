// Exercise the real vendored renderer with a DOM double that forbids HTML input.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

class Node {
  constructor(document, tag = '', text = null) {
    this.ownerDocument = document;
    this.tagName = tag.toUpperCase();
    this.nodeType = text === null ? (tag === '#fragment' ? 11 : 1) : 3;
    this.data = text;
    this.childNodes = [];
    this.style = {};
    this.attributes = new Map();
    this.className = '';
  }
  set innerHTML(_) { throw new Error('HTML input is forbidden'); }
  get firstChild() { return this.childNodes[0] || null; }
  get textContent() { return this.nodeType === 3 ? this.data : this.childNodes.map(n => n.textContent).join(''); }
  set textContent(value) { this.replaceChildren(String(value)); }
  setAttribute(key, value) { this.attributes.set(key, String(value)); if (key === 'class') this.className = String(value); }
  getAttribute(key) { return this.attributes.get(key) ?? null; }
  appendChild(node) {
    if (node.nodeType === 11) this.childNodes.push(...node.childNodes);
    else this.childNodes.push(node);
    return node;
  }
  removeChild(node) { this.childNodes.splice(this.childNodes.indexOf(node), 1); return node; }
  append(...nodes) { for (const node of nodes) this.appendChild(typeof node === 'string' ? this.ownerDocument.createTextNode(node) : node); }
  replaceChildren(...nodes) { this.childNodes = []; this.append(...nodes); }
  querySelectorAll(selector) {
    const found = [];
    const match = node => selector.startsWith('.') ? node.className.split(/\s+/).includes(selector.slice(1)) : node.tagName === selector.toUpperCase();
    const visit = node => { for (const child of node.childNodes) { if (match(child)) found.push(child); visit(child); } };
    visit(this);
    return found;
  }
  querySelector(selector) { return this.querySelectorAll(selector)[0] || null; }
}

const document = {
  compatMode: 'CSS1Compat',
  createElement(tag) { return new Node(this, tag); },
  createElementNS(_, tag) { return this.createElement(tag); },
  createTextNode(text) { return new Node(this, '', String(text)); },
  createDocumentFragment() { return new Node(this, '#fragment'); },
};
const context = {document, console, URL, module: {exports:{}}};
context.window = context;
vm.createContext(context);
const web = path.resolve(__dirname, '../web');
vm.runInContext(fs.readFileSync(path.join(web, 'vendor/katex/katex.min.js'), 'utf8'), context);
vm.runInContext(fs.readFileSync(path.join(web, 'math.js'), 'utf8'), context);
const target = () => document.createElement('p');
const render = text => { const node = target(); context.CrucibleMath.render(node, text); return node; };
let groups = 0;
function check(name, run) { run(); groups++; console.log('ok - ' + name); }

check('explicit inline expressions render with MathML and preserve prose as text', () => {
  const node = render(String.raw`Given \(c = g^r \bmod p\), compute \(\mathbb{Z}_q\).`);
  assert.equal(node.querySelectorAll('.math-inline').length, 2);
  assert.equal(node.querySelectorAll('.katex').length, 2);
  assert.equal(node.querySelectorAll('math').length, 2);
  assert.equal(node.childNodes[0].nodeType, 3);
  assert.equal(node.childNodes[0].textContent, 'Given ');
  assert.equal(node.childNodes.at(-1).textContent, '.');
});

check('unselected bracket display, escaped delimiters, and plain HTML stay literal', () => {
  for (const text of [String.raw`\[x^2\]`, String.raw`\\(x^2\\)`, '<img src=x onerror=alert(1)>']) {
    const node = render(text);
    assert.equal(node.textContent, text);
    assert.equal(node.querySelectorAll('.katex').length, 0);
    assert.equal(node.querySelectorAll('img').length, 0);
  }
});

check('malformed input is readable text and replaces earlier content', () => {
  for (const text of [String.raw`before \(x^2`, String.raw`\(\frac{a}{\)`, String.raw`\(\)`]) {
    const node = target();
    node.append(document.createElement('img'));
    context.CrucibleMath.render(node, text);
    assert.equal(node.textContent, text);
    assert.equal(node.querySelectorAll('img').length, 0);
  }
});

check('untrusted commands cannot create links, external images, or custom HTML', () => {
  for (const text of [String.raw`\(\href{javascript:alert(1)}{x}\)`, String.raw`\(\includegraphics{https://example.invalid/a.png}\)`, String.raw`\(\htmlClass{injected}{x}\)`, String.raw`\(\text{<script>alert(1)</script>}\)`]) {
    const node = render(text);
    assert.equal(node.querySelectorAll('a').length, 0);
    assert.equal(node.querySelectorAll('img').length, 0);
    assert.equal(node.querySelectorAll('script').length, 0);
    assert.equal(node.querySelectorAll('.injected').length, 0);
  }
});

check('global macros cannot persist into another expression', () => {
  render(String.raw`\(\gdef\custom{x}\custom\)`);
  const node = render(String.raw`\(\custom\)`);
  assert.ok(node.textContent.includes('\\custom'));
});

check('input, expression count, and expansion bounds keep oversized input literal', () => {
  const longExpression = '\\(' + 'x'.repeat(2001) + '\\)';
  assert.equal(render(longExpression).textContent, longExpression);
  const longText = 'a'.repeat(64001) + String.raw`\(x\)`;
  assert.equal(render(longText).textContent, longText);
  assert.equal(render(String.raw`\(x\)`.repeat(70)).querySelectorAll('.katex').length, 64);
  assert.equal(render(String.raw`\(\def\loop{\loop}\loop\)`).querySelectorAll('.katex').length, 0);
});

check('missing library and unexpected rendering errors preserve safe text', () => {
  const saved = context.katex;
  const text = String.raw`safe \(<img src=x>\)`;
  context.katex = undefined;
  assert.equal(render(text).textContent, text);
  context.katex = {render() { throw new Error('<img src=x>'); }};
  const node = render(text);
  assert.equal(node.textContent, text);
  assert.equal(node.querySelectorAll('img').length, 0);
  context.katex = saved;
});

check('readable sections support display math and safe prose without interpreting HTML', () => {
  const element = target();
  context.CrucibleMath.markdown(element, String.raw`## Agreement

The **honest** outputs agree when \(e=0\).

\[
\Pr[K'=K]=1
\]

- [Primary source](https://example.org/spec)
- \`literal\`

<img src=x onerror=alert(1)>

\`\`\`
<script>unsafe()</script>
\`\`\``.replaceAll('\\`', '`'));
  assert.equal(element.querySelectorAll('.katex').length, 2);
  assert.equal(element.querySelectorAll('.katex-display').length, 1);
  assert.equal(element.querySelectorAll('strong').length, 1);
  assert.equal(element.querySelectorAll('a').length, 1);
  assert.equal(element.querySelector('a').href, 'https://example.org/spec');
  assert.equal(element.querySelectorAll('img').length, 0);
  assert.equal(element.querySelectorAll('script').length, 0);
  assert.ok(element.textContent.includes('<script>unsafe()</script>'));
});

check('readable sections reject executable and credential-bearing links and bound math', () => {
  const element = target();
  context.CrucibleMath.markdown(element, '[unsafe](javascript:alert(1)) [secret](https://user:pass@example.org/)');
  assert.equal(element.querySelectorAll('a').length, 0);
  context.CrucibleMath.markdown(element, Array(140).fill(String.raw`\(x\)`).join('\n\n'));
  assert.equal(element.querySelectorAll('.katex').length, 128);
});

check('a full-length note keeps its headings and line anchors within the Markdown budget', () => {
  const element = target();
  const body = '## Note\n\n' + 'x'.repeat(120000 - '## Note\n\n'.length);
  const blocks = [];
  context.CrucibleMath.markdown(element, body, {onBlock(node, first, last, kind) {
    blocks.push([first, last, kind]); element.append(node);
  }});
  assert.deepEqual(blocks, [[1, 1, 'heading'], [3, 3, 'paragraph']]);
  assert.equal(element.querySelector('h4').textContent, 'Note');
  context.CrucibleMath.markdown(element, body + 'x');
  assert.equal(element.textContent, body + 'x');
});

check('exact internal note links render without permitting cross-origin relative escapes', () => {
  const element = target();
  const route = '/#notebook?note=test&revision=1&sha256=' + 'a'.repeat(64) + '&statement=bound';
  context.CrucibleMath.markdown(element, '[Read the statement](' + route + ') [Review](/#reviews?section=proposals)');
  assert.deepEqual(element.querySelectorAll('a').map(a => a.href), [route, '/#reviews?section=proposals']);
  assert.equal(element.textContent, 'Read the statement Review');
  context.CrucibleMath.markdown(element, String.raw`[bad](//evil.invalid/) [escape](/\evil.invalid/) [code](javascript:alert(1))`);
  assert.equal(element.querySelectorAll('a').length, 0);
});

check('readable sections render compact display equations and preserve surrounding prose', () => {
  const element = target();
  context.CrucibleMath.markdown(element, String.raw`\[x^2+y^2=z^2\]

Before \[\Pr[E]\le\varepsilon\] after, with \(x\) inline.

\`\[literal code\]\``.replaceAll('\\`', '`'));
  assert.equal(element.querySelectorAll('.katex-display').length, 2);
  assert.equal(element.querySelectorAll('.katex').length, 3);
  assert.ok(element.textContent.includes('Before '));
  assert.ok(element.textContent.includes(' after, with '));
  assert.equal(element.querySelector('code').textContent, String.raw`\[literal code\]`);
});

check('every current human-readable section renders its authored formulas', () => {
  const corpus = JSON.parse(fs.readFileSync(path.join(web, '../crucible/data/scheme_note_presentations.json'), 'utf8'));
  const literalText = node => {
    if (['CODE', 'PRE'].includes(node.tagName) || node.className?.split(/\s+/).includes('katex')) return '';
    return node.nodeType === 3 ? node.textContent : node.childNodes.map(literalText).join('');
  };
  for (const [release, row] of Object.entries(corpus.releases)) for (const section of row.sections) {
    const element = target();
    context.CrucibleMath.markdown(element, section.body);
    assert.doesNotMatch(literalText(element), /\\[([]/, `${release}: ${section.id}`);
    assert.equal(element.querySelectorAll('.katex-error').length, 0, `${release}: ${section.id}`);
  }
});

check('display math preserves trailing prose, escaped delimiters and incomplete source', () => {
  const element = target();
  context.CrucibleMath.markdown(element, String.raw`\[
x+y
\] followed by \(z\), then \[a\] and \[b\].

Escaped \\[literal\\] and \\(literal\\).

\[
unfinished`);
  assert.equal(element.querySelectorAll('.katex-display').length, 3);
  assert.equal(element.querySelectorAll('.katex').length, 4);
  assert.ok(element.textContent.includes(' followed by '));
  assert.ok(element.textContent.includes(String.raw`\\[literal\\]`));
  assert.ok(element.textContent.includes(String.raw`\\(literal\\)`));
  assert.ok(element.textContent.endsWith('\\[\nunfinished'));
});


check('Markdown block callbacks retain original line coordinates across grouping and math', () => {
  const element = document.createElement('div'), blocks = [];
  context.CrucibleMath.markdown(element, '# Title\n\nA **bold** line.\nContinued.\n\n- One\n- Two\n\n\\[\nx^2\n\\]\n\n```\ncode\n```', {
    onBlock(node, start, end, kind) { blocks.push([start,end,kind]); element.append(node); }
  });
  assert.deepEqual(blocks, [[1,1,'heading'],[3,4,'paragraph'],[6,7,'list'],[9,11,'math'],[13,15,'code']]);
  assert.equal(element.querySelectorAll('strong').length,1);
});

check('note reference boundaries and rendered heading boundaries agree', () => {
  context.TheoryStore = require('../web/notebook/store.js');
  const fixtures = JSON.parse(fs.readFileSync(path.join(__dirname, 'fixtures/heading-passages.json'), 'utf8'));
  for (const fixture of fixtures) {
    if (fixture.invalid) continue;
    const n = target();context.CrucibleMath.markdown(n,fixture.body);
    const rendered = n.childNodes.filter(x => /^H[3-6]$/.test(x.tagName));
    assert.deepEqual(rendered.map(x => Number(x.getAttribute('data-markdown-start'))), context.TheoryStore.markdownHeadings(fixture.body).map(x => x.line), fixture.name);
  }
});


check('dollar math renders inline, compact display and multiline display', () => {
  const element = target();
  const blocks = [];
  context.CrucibleMath.markdown(element, 'Given $x^2$, compute $$x+y$$.\n\n$$\n\\Pr[K=K_1]=1\n$$', {
    onBlock(node,start,end,kind) { element.append(node); blocks.push([start,end,kind]); }
  });
  assert.equal(element.querySelectorAll('.katex').length, 3);
  assert.equal(element.querySelectorAll('.katex-display').length, 2);
  assert.deepEqual(blocks, [[1,1,'paragraph'],[3,5,'math']]);
  assert.equal(render('$x$ and $$y$$').querySelectorAll('.katex').length, 2);
});
check('prices, escaped dollars, invalid delimiters and code stay literal', () => {
  const element = target();
  context.CrucibleMath.markdown(element, String.raw`Prices $5 and $10; escaped \$x\$; $ spaced $; unmatched $x.

Inline \`$x$\` and \`\`$y$ with \` ticks\`\`.

\`\`\`tex
$$x^2$$
\`\`\`

    $y^2$`.replaceAll('\\`', '`'));
  assert.equal(element.querySelectorAll('.katex').length, 0);
  assert.ok(element.textContent.includes('Prices $5 and $10; escaped $x$;'));
  assert.deepEqual(element.querySelectorAll('code').map(n => n.textContent), ['$x$', '$y$ with ` ticks', '$$x^2$$', '$y^2$']);
  context.CrucibleMath.markdown(element, '$5 and $10, followed by $x$; $x$ and $y$.');
  assert.equal(element.querySelectorAll('.katex').length, 3);
});
check('dollar expressions retain the existing safety and size bounds', () => {
  for (const value of [String.raw`$\href{javascript:alert(1)}{x}$`, String.raw`$$\includegraphics{https://example.invalid/x}$$`]) {
    const element = render(value);
    assert.equal(element.querySelectorAll('a').length, 0);
    assert.equal(element.querySelectorAll('img').length, 0);
  }
  const long = '$' + 'x'.repeat(2001) + '$';
  assert.equal(render(long).textContent, long);
  assert.equal(render(Array(70).fill('$x$').join(' ')).querySelectorAll('.katex').length, 64);
});
check('failed pairing has a shared linear character-comparison budget', () => {
  const {scanner, searchBudget} = context.module.exports;
  for (const length of [4000, 16000, 40000, 64000, 120000]) {
    for (const [value, token] of [[String.raw`\(`.repeat(length / 2), String.raw`\)`],
                                 ['['.repeat(length), ']'], ['`'.repeat(length - 1) + 'x', '```y']]) {
      const budget = searchBudget(value.length), initial = budget.remaining;
      const scan = scanner(value, budget);
      let probes = 0;
      while (!budget.exhausted && probes < value.length) scan.find(token, probes++);
      assert.equal(initial, 16 * value.length + 64);
      assert.equal(budget.remaining, 0);
      assert.ok(budget.exhausted && probes < 20, `${length}: repeated whole-tail searches stopped`);
      assert.equal(scan.find(token, 0), -1);
      assert.equal(budget.remaining, 0);
    }
  }
});

check('max-size malformed Markdown and fields remain intact and inert', () => {
  // Test the real rendering entry points, not only the scanner. The explicit
  // work-count test above establishes the bound independently of wall time.
  for (const length of [4000, 16000, 40000, 64000, 120000]) {
    for (const text of [String.raw`\(`.repeat(length / 2), '['.repeat(length),
                        'x' + '`'.repeat(length - 1), '*'.repeat(length - 1) + 'x']) {
      context.boundInput = text;
      vm.runInContext('boundTarget = document.createElement("div"); CrucibleMath.markdown(boundTarget, boundInput)', context, {timeout:2000});
      assert.equal(context.boundTarget.textContent, text);
      assert.equal(context.boundTarget.querySelectorAll('a').length, 0);
      vm.runInContext('CrucibleMath.render(boundTarget, boundInput)', context, {timeout:2000});
      assert.equal(context.boundTarget.textContent, text);
    }
  }
  delete context.boundInput; delete context.boundTarget;
});
console.log(`${groups} math rendering groups passed.`);
