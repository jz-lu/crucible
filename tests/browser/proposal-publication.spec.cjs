const {test, expect, signIn} = require('./helpers.cjs');

for (const width of [1440, 390]) {
  test(`Publication submits a scheme for review and a returned private note remains deletable at ${width}px`, async ({page, browser, baseURL}, testInfo) => {
    await page.setViewportSize({width, height:1000});
    await signIn(page, 'alice');
    const saved = await page.evaluate(async () => {
      const specification = await api('/api/protocol/spec?scheme_id=teaching-dh-kem&version=4');
      const value = await api('/api/protocol/proposals/validate', {specification});
      return (await api('/api/notebook/notes', {idempotency_key:crypto.randomUUID(),
        content:{...value.note_content, title:'Disposable publication and review browser fixture'}})).note;
    });
    const context = await browser.newContext({baseURL});
    await context.route('**/*', route => new URL(route.request().url()).origin === new URL(baseURL).origin ? route.continue() : route.abort());
    const reviewer = await context.newPage();
    try {
      await signIn(reviewer, 'queuereviewer');
      const sourcePath = '/api/notebook/notes/' + saved.id;
      expect((await context.request.get(sourcePath)).status()).toBe(404);
      await page.goto('/#notebook?note=' + saved.id);
      const full = page.locator('[data-nb="full"]');
      await full.getByRole('button', {name:'Publish', exact:true}).click();
      const dialog = page.locator('#notebook-workspace dialog[data-nb="dialog"]');
      await expect(dialog).toHaveAttribute('aria-label', 'Submit proposal');
      await expect(dialog).toContainText('also sends this exact revision for scheme review');
      const publication = page.waitForResponse(response => response.request().method() === 'POST' &&
        new URL(response.url()).pathname === sourcePath + '/publication-requests');
      await dialog.getByRole('button', {name:'Submit for publication and review', exact:true}).click();
      const response = await publication;
      expect(response.status()).toBe(200);
      const published = (await response.json()).note;
      const proposal = published.revisions.find(row => row.revision === saved.revision).scheme_review;
      expect(proposal.review_available).toBe(true);
      const queue = await reviewer.evaluate(async () => (await api('/api/protocol/review-queue')).proposals);
      expect(queue.some(row => row.id === proposal.id)).toBe(true);
      await reviewer.evaluate(async note => api('/api/notebook/notes/' + note.id + '/publication-reviews', {
        revision:note.revision, content_sha256:note.content_sha256, idempotency_key:crypto.randomUUID(),
        decision:'changes_requested', reason:'Synthetic returned-note fixture; no scientific assessment.'
      }), saved);
      await page.reload();
      await expect(full).toContainText('Changes requested');
      await full.getByRole('button', {name:'Delete', exact:true}).click();
      await expect(dialog).toHaveAttribute('aria-label', 'Delete note?');
      expect(await dialog.evaluate(element => element.scrollWidth <= element.clientWidth)).toBe(true);
      await page.screenshot({path:testInfo.outputPath('returned-note-delete.png'), fullPage:true});
      const deletion = page.waitForResponse(result => result.request().method() === 'POST' &&
        new URL(result.url()).pathname === sourcePath + '/delete');
      await dialog.getByRole('button', {name:'Delete', exact:true}).click();
      expect(await (await deletion).json()).toMatchObject({deleted:true, permanent:true});
      expect((await context.request.get(sourcePath)).status()).toBe(404);
      const after = await reviewer.evaluate(async () => (await api('/api/protocol/review-queue')).proposals);
      expect(after.some(row => row.id === proposal.id)).toBe(false);
    } finally { await context.close(); }
  });
}
