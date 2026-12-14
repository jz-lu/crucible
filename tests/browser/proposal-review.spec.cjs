const {test, expect, openReview, closeReview, signIn} = require('./helpers.cjs');

for (const width of [1440, 390, 320]) test(`proposal review preserves reader navigation and completes cleanly at ${width}px`, async ({page, browser, baseURL}, testInfo) => {
  await page.setViewportSize({width, height:1000}); await signIn(page, 'alice');
  const note = await page.evaluate(async () => (await api('/api/notebook/notes', {
    idempotency_key:crypto.randomUUID(), content:{title:'Synthetic review navigation fixture',
      claim:'Exercise the proposal review workflow.', conditions:'Disposable browser fixture; no scientific claim.',
      body:'## Proposed change\nA disposable workflow check.\n\n## Evidence\nNo scientific claim is made.',
      tags:['ai-written'], extensions:{note_type:'proposal', proposal_kind:'general_proposal'}}})).note);
  await page.evaluate(async note => api('/api/notebook/notes/' + note.id + '/publication-requests', {
    revision:note.revision, content_sha256:note.content_sha256, idempotency_key:crypto.randomUUID()}), note);
  const context = await browser.newContext({baseURL, viewport:{width,height:1000}});
  await context.route('**/*', route => new URL(route.request().url()).origin === new URL(baseURL).origin ? route.continue() : route.abort());
  try {
    const reviewer = await context.newPage(); await signIn(reviewer, 'queuereviewer');
    await reviewer.evaluate(async note => api('/api/notebook/notes/' + note.id + '/publication-reviews', {
      revision:note.revision, content_sha256:note.content_sha256, idempotency_key:crypto.randomUUID(),
      decision:'approved', reason:'Synthetic publication precondition.'}), note);
    await page.goto('/#notebook?note=' + note.id);
    const reader = page.locator('#notebook-workspace [data-nb="full"]');
    await reader.getByRole('button', {name:'Edit',exact:true}).click();
    const editor = page.locator('#notebook-workspace dialog');
    await expect(editor.getByRole('checkbox', {name:'Proposal',exact:true})).toHaveCount(0);
    await editor.getByRole('button', {name:'Cancel',exact:true}).click();
    await reader.getByRole('button', {name:'Submit proposal',exact:true}).click();
    await expect(page.getByRole('dialog', {name:'Submit proposal?',exact:true})).toBeVisible();
    await page.screenshot({path:testInfo.outputPath('author-submit-confirmation.png')});
    const submission = page.waitForResponse(r => r.request().method() === 'POST' && new URL(r.url()).pathname === '/api/notebook/research-requests');
    await page.getByRole('dialog', {name:'Submit proposal?',exact:true}).getByRole('button', {name:'Submit proposal',exact:true}).click();
    const response = await submission; expect(response.status()).toBe(200);
    const record = (await response.json()).request;
    await expect(reader).toContainText('Proposal');
    await page.screenshot({path:testInfo.outputPath('author-submitted.png'),fullPage:true});
    await reviewer.goto('/#reviews?section=proposals');
    const queueEntry = reviewer.locator('#review-changes-list a').filter({hasText:note.revisions[0].content.title});
    await expect(queueEntry).toHaveAttribute('href','#reviews?section=proposals&research_request=' + record.id);
    await reviewer.screenshot({path:testInfo.outputPath('reviewer-queue.png'),fullPage:true});
    await queueEntry.click();
    const workspace = reviewer.locator('#review-notebook-workspace');
    await openReview(reviewer);
    await workspace.locator('[name="assessment-findings"]').fill('Synthetic acceptance: the navigation check is ready.');
    expect(await reviewer.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
    await reviewer.screenshot({path:testInfo.outputPath('reviewer-decision-form.png'),fullPage:true});
    await closeReview(reviewer);
    await workspace.getByRole('link', {name:'Open submitted note',exact:true}).click();
    await expect(reviewer.locator('#notebook-workspace .nb-full-title')).toHaveText(note.revisions[0].content.title);
    await reviewer.getByRole('button',{name:'← Proposal review',exact:true}).click();
    await openReview(reviewer);
    await expect(workspace.locator('[name="assessment-findings"]')).toHaveValue('Synthetic acceptance: the navigation check is ready.');
    await workspace.locator('[name="assessment-outcome"]').selectOption('recommend');
    await workspace.getByRole('button', {name:'Save review',exact:true}).click();
    const complete = workspace.getByRole('button', {name:'Mark implemented',exact:true});
    await expect(complete).toBeVisible();
    const feedback = workspace.locator('.proposal-feedback > summary');
    await expect(feedback).toHaveText('Review decision');
    const a = await feedback.boundingBox(), b = await complete.boundingBox();
    expect(b.y - a.y - a.height).toBeGreaterThanOrEqual(14);
    await reviewer.screenshot({path:testInfo.outputPath('proposal-review-' + width + '.png'),fullPage:true});
    await complete.click();
    await reviewer.getByRole('dialog', {name:'Mark implemented?',exact:true}).getByRole('button', {name:'Mark implemented',exact:true}).click();
    await expect(workspace).toContainText('Proposal — Implemented');
    await expect(workspace.getByRole('button', {name:'Mark implemented',exact:true})).toHaveCount(0);
    await page.reload();
    await expect(reader).toContainText('Proposal — Implemented');
    await expect(reader.getByRole('button', {name:'Submit proposal',exact:true})).toHaveCount(0);
    await expect(reader.getByRole('button', {name:'Edit',exact:true})).toHaveCount(0);
    await expect(reader.getByRole('button', {name:'Withdraw',exact:true})).toBeVisible();
    await reader.getByRole('button',{name:'Reviews',exact:true}).click();
    await page.reload();
    await expect(reader.getByRole('button',{name:'Reviews',exact:true})).toHaveAttribute('aria-pressed','true');
    await reader.getByRole('link',{name:'Review & feedback',exact:true}).click();
    await expect(page.locator('#notebook-workspace')).toContainText('Synthetic acceptance: the navigation check is ready.');
    const decision=page.locator('#notebook-workspace .proposal-feedback');
    if (!(await decision.evaluate(el=>el.open))) await decision.locator('summary').click();
    await expect(decision.getByText('Synthetic acceptance: the navigation check is ready.',{exact:true})).toBeVisible();
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
    await page.screenshot({path:testInfo.outputPath('author-reviewed.png'),fullPage:true});
    const queue = await reviewer.evaluate(async () => (await api('/api/proposal-implementations?scope=review')).implementations);
    expect(queue.some(row => row.target_id === record.id)).toBe(false);
  } finally { await context.close(); }
});
