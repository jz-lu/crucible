const {test, expect, openReview, closeReview, signIn} = require('./helpers.cjs');

for (const width of [1440, 390, 320]) {
  test(`Published proposals submit separately and remain citable after terminal withdrawal at ${width}px`, async ({page, browser, baseURL}, testInfo) => {
    await page.setViewportSize({width, height:1000});
    await signIn(page, 'alice');
    const saved = await page.evaluate(async () => {
      const specification = await api('/api/protocol/spec?scheme_id=teaching-dh-kem&version=4');
      const value = await api('/api/protocol/proposals/validate', {specification});
      return (await api('/api/notebook/notes', {idempotency_key:crypto.randomUUID(),
        content:{...value.note_content, title:'Disposable publication and review browser fixture'}})).note;
    });
    const context = await browser.newContext({baseURL, viewport:{width,height:1000}});
    await context.route('**/*', route => new URL(route.request().url()).origin === new URL(baseURL).origin ? route.continue() : route.abort());
    const reviewer = await context.newPage();
    try {
      await signIn(reviewer, 'queuereviewer');
      const sourcePath = '/api/notebook/notes/' + saved.id;
      const sourceStatus = () => reviewer.evaluate(async path => (await fetch(path, {credentials:'same-origin',cache:'no-store',redirect:'error'})).status, sourcePath);
      expect(await sourceStatus()).toBe(404);
      await page.goto('/#notebook?note=' + saved.id);
      const full = page.locator('[data-nb="full"]');
      await full.getByRole('button', {name:'Publish', exact:true}).click();
      const dialog = page.locator('#notebook-workspace dialog[data-nb="dialog"]');
      await expect(dialog).toHaveAttribute('aria-label', 'Request publication');
      await expect(dialog).not.toContainText('also sends this exact revision for scheme review');
      const publication = page.waitForResponse(response => response.request().method() === 'POST' &&
        new URL(response.url()).pathname === sourcePath + '/publication-requests');
      await dialog.getByRole('button', {name:'Send publish request', exact:true}).click();
      const response = await publication;
      expect(response.status()).toBe(200);
      const published = (await response.json()).note;
      expect(published.revisions.find(row => row.revision === saved.revision).scheme_review).toBeNull();
      await reviewer.evaluate(async note => api('/api/notebook/notes/' + note.id + '/publication-reviews', {
        revision:note.revision, content_sha256:note.content_sha256, idempotency_key:crypto.randomUUID(),
        decision:'approved', reason:'Synthetic publication precondition; no scientific approval.'
      }), saved);
      await page.reload();
      await full.getByRole('button', {name:'Submit proposal', exact:true}).click();
      await expect(dialog).toHaveAttribute('aria-label', 'Submit proposal?');
      const submission = page.waitForResponse(result => result.request().method() === 'POST' &&
        new URL(result.url()).pathname === sourcePath + '/proposal-submissions');
      await dialog.getByRole('button', {name:'Submit proposal', exact:true}).click();
      const submitted = await submission; expect(submitted.status()).toBe(200);
      const proposal = (await submitted.json()).proposal;
      expect(proposal.review_available).toBe(true);
      const queue = await reviewer.evaluate(async () => (await api('/api/protocol/review-queue')).proposals);
      expect(queue.some(row => row.id === proposal.id)).toBe(true);
      await reviewer.goto('/#reviews?section=proposals');
      await reviewer.locator('#review-schemes-list a[href^="#reviews?section=proposals&proposal='+proposal.id+'&proposal_revision='+proposal.revision+'"]').click();
      if (width === 390) await reviewer.goto('/#reviews?section=proposals&proposal='+proposal.id);
      await expect(reviewer).toHaveURL(/&source_sha256=[a-f0-9]{64}$/);
      const pinnedReview=reviewer.url();
      const pin=new URLSearchParams(new URL(pinnedReview).hash.split('?')[1]);
      expect(pin.get('proposal_revision')).toBe(String(proposal.revision));
      expect(pin.get('source_revision')).toBe(String(proposal.source_note.revision));
      expect(pin.get('source_note')).toBe(proposal.source_note.id);
      expect(pin.get('source_sha256')).toBe(proposal.source_note.content_sha256);
      await openReview(reviewer);
      await expect(reviewer.locator('#proposal-decision')).toHaveValue('');
      await expect(reviewer.locator('#proposal-feedback-visibility')).toContainText('Everyone who can read this proposal');
      await reviewer.locator('#proposal-review-notes').fill('Synthetic proposal feedback: explain the configuration coverage.');
      if (width < 960) {
        const position = await reviewer.evaluate(() => scrollY);
        await reviewer.keyboard.press('Escape');
        await expect(reviewer.locator('#proposal-review-notes')).toBeHidden();
        await openReview(reviewer);
        expect(await reviewer.evaluate(() => scrollY)).toBe(position);
        await expect(reviewer.locator('#proposal-review-notes')).toHaveValue('Synthetic proposal feedback: explain the configuration coverage.');
      } else {
        await reviewer.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
        await expect(reviewer.locator('#submit-proposal-review')).toBeInViewport();
      }
      await closeReview(reviewer);
      await reviewer.getByRole('link',{name:'Read proposal note',exact:true}).click();
      await reviewer.getByRole('button',{name:'← Proposal review',exact:true}).click();
      await expect(reviewer).toHaveURL(pinnedReview);
      await openReview(reviewer);
      await expect(reviewer.locator('#proposal-review-notes')).toHaveValue('Synthetic proposal feedback: explain the configuration coverage.');
      await reviewer.locator('#proposal-review-checks summary').click();
      await reviewer.locator('#proposal-review-evidence').fill('Disposable browser workflow fixture, not a scientific review.');
      await reviewer.locator('#proposal-decision').selectOption('changes_requested');
      expect(await reviewer.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
      await reviewer.screenshot({path:testInfo.outputPath('scheme-review-form.png'),fullPage:true});
      const reviewed=reviewer.waitForResponse(result=>result.request().method()==='POST' &&
        new URL(result.url()).pathname==='/api/protocol/proposals/'+proposal.id+'/reviews');
      await reviewer.locator('#submit-proposal-review').click();
      const reviewResponse=await reviewed;expect(reviewResponse.status()).toBe(200);
      expect((await reviewResponse.json()).review).toMatchObject({revision:proposal.revision,
        content_sha256:proposal.content_sha256,decision:'changes_requested'});
      await page.reload();
      await full.getByRole('button',{name:'Reviews',exact:true}).click();
      await full.getByRole('link',{name:'Review & feedback',exact:true}).click();
      await expect(page.locator('#proposal-detail')).toContainText('Synthetic proposal feedback: explain the configuration coverage.');
      expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
      await page.screenshot({path:testInfo.outputPath('scheme-author-feedback.png'),fullPage:true});
      await page.goto('/#notebook?note='+saved.id);
      await full.getByRole('button', {name:'Withdraw', exact:true}).click();
      await expect(dialog).toHaveAttribute('aria-label', 'Withdraw this note?');
      await expect(dialog).toContainText('Published versions will remain readable');
      expect(await dialog.evaluate(element => element.scrollWidth <= element.clientWidth)).toBe(true);
      const withdrawal = page.waitForResponse(result => result.request().method() === 'POST' &&
        new URL(result.url()).pathname === sourcePath + '/author-withdrawals');
      await dialog.getByRole('button', {name:'Withdraw', exact:true}).click();
      expect(await (await withdrawal).json()).toMatchObject({note_id:saved.id, withdrawn:true});
      await expect(full.locator('[data-publication-status="author-withdrawn"]')).toHaveText('Withdrawn');
      await expect(full.locator('.nb-request-label')).toHaveText('Proposal');
      await expect(full.getByRole('button',{name:'Reviews',exact:true})).not.toHaveAttribute('title', 'Review feedback needs attention');
      await expect(full.getByRole('button',{name:'Edit',exact:true})).toHaveCount(0);
      await expect(full.getByRole('button',{name:'Delete',exact:true})).toHaveCount(0);
      expect(await sourceStatus()).toBe(200);
      await page.screenshot({path:testInfo.outputPath('withdrawn-published-proposal.png'), fullPage:true});
      const after = await reviewer.evaluate(async () => (await api('/api/protocol/review-queue')).proposals);
      expect(after.some(row => row.id === proposal.id)).toBe(false);
    } finally { await context.close(); }
  });
}
