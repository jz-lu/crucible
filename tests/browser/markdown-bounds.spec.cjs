const {test, expect, signIn, notebookReady, navigationAction} = require('./helpers.cjs');

for (const width of [1440, 390]) {
  test(`bounded note parsing preserves readable maths and navigation at ${width}px`, async ({page}, testInfo) => {
    await page.setViewportSize({width, height:1000});
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await signIn(page, 'numbers');
    await notebookReady(page, 'numbers');
    const body = '# A conditional bound\n\nThe **public key** identifies the problem. For $x \\geq 0$, the following estimate holds.\n\n## Assumption\n\n$$\\Pr[E] \\leq 2^{-128}$$\n\nRead the [primary source](https://example.org/spec).\n\n```text\nLiteral <code>, $not math$.\n```';
    const {note} = await page.evaluate(body => api('/api/notebook/notes', {
      idempotency_key:crypto.randomUUID(), content:{title:'Readable rendering check', claim:'Synthetic only.',
      conditions:'A disposable browser fixture.', body, tags:['human-written']}
    }), body);
    await page.goto('/#notebook?' + new URLSearchParams({note:note.id}));
    const reader = page.locator('#notebook-workspace [data-nb="full"]');
    await expect(reader.locator('.katex')).toHaveCount(2);
    await expect(reader.locator('a[href="https://example.org/spec"]')).toHaveText('primary source');
    await expect(reader.locator('pre code')).toHaveText('Literal <code>, $not math$.');
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.screenshot({path:testInfo.outputPath(`bounded-reading-${width}.png`), fullPage:true});
    // Real browser + loaded passage model, not the inert Node DOM. The exact
    // comparison-count regression is separate; this generous ceiling catches
    // multi-second main-thread stalls rather than judging machine speed.
    const costs = await page.evaluate(() => {
      const target = document.createElement('div'), rows = [];
      document.querySelector('#notebook-workspace').append(target);
      for (const [kind, text] of [
        ['math', '\\('.repeat(20000)], ['links', '['.repeat(40000)],
        ['ticks', 'x' + '`'.repeat(39999)]]) {
        const start = performance.now();
        CrucibleMath.markdown(target, text);
        rows.push({kind, milliseconds:performance.now()-start, intact:target.textContent === text});
      }
      target.remove();
      return rows;
    });
    for (const row of costs) {
      expect(row.intact, row.kind).toBe(true);
      expect(row.milliseconds, row.kind).toBeLessThan(1000);
    }
    await testInfo.attach('malformed-render-cost', {body:JSON.stringify(costs), contentType:'application/json'});
    await navigationAction(page, '#nav-about');
    await expect(page.locator('#about-workspace')).toBeVisible();
    expect(errors).toEqual([]);
  });
}
