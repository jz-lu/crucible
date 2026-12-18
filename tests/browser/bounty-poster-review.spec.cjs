const {test, expect, openReview, signIn, accountAction} = require('./helpers.cjs');

// Only disposable local accounts and real API records. Both reviewer roles
// may assess another author's solution. Only the admin can also admit their own brief.
for (const width of [1440, 390]) for (const choice of ['approved', 'declined']) {
  test(`a reviewer assesses someone else's solution to their bounty (${choice}, ${width}px)`, async ({page}, info) => {
    test.setTimeout(90000);
    await page.setViewportSize({width, height: 1000});
    const poster = choice === 'approved' ? 'queuereviewer' : 'reviewonly';
    const admissionReviewer = poster === 'queuereviewer' ? 'reviewonly' : 'queuereviewer';
    const title = `Synthetic poster review ${choice} ${width}`;
    const panel = () => page.locator('[data-nb="bounties"]:visible');
    async function as(actor) {
      if (await page.locator('#account-menu').isVisible()) {
        await accountAction(page, '#logout-button');
        await expect(page.locator('#access-sign-in')).toBeVisible();
      }
      await signIn(page, actor);
    }
    await as(poster);
    const taskId = await page.evaluate(async title => {
      const created = await api('/api/bounties', {idempotency_key:crypto.randomUUID(), terms:{
        title, summary:'Disposable reviewer-permission check.', background_tags:[], scope:4,
        completion_criteria:'A published synthetic note documenting the local test.',
        verification_plan:'A reviewer other than the solution author checks the exact note.', source_notes:[]}});
      await api('/api/bounties/' + created.bounty.id + '/admission-requests', {
        expected_version:created.bounty.version, terms_sha256:created.bounty.terms_sha256,
        policy_id:created.policy.id, confirm_cost_units:1, idempotency_key:crypto.randomUUID()});
      return created.bounty.id;
    }, title);
    await page.goto('/#reviews?section=bounties&bounty=' + taskId);
    await expect(panel().getByRole('heading', {name:title, exact:true})).toBeVisible();
    if (poster === 'queuereviewer') await openReview(page);
    await expect(panel().getByRole('button', {name:'Record admission decision', exact:true})).toHaveCount(poster === 'queuereviewer' ? 1 : 0);
    await as(admissionReviewer);
    await page.evaluate(async id => {
      const {bounty:task} = await api('/api/bounties/' + id);
      await api('/api/bounties/' + id + '/admission-decisions', {
        expected_version:task.version, terms_sha256:task.terms_sha256,
        idempotency_key:crypto.randomUUID(), decision:'approved',
        reason:'Synthetic criteria checked by a different reviewer.',
        checks:{scope:true, verification:true, duplicates:true, ownership:true}});
    }, taskId);

    async function submitSolution(evidenceTitle) {
      await as('alice');
      const pin = await page.evaluate(async title => {
        const {note} = await api('/api/notebook/notes', {idempotency_key:crypto.randomUUID(), content:{
          title, claim:'Synthetic local workflow evidence.',
          conditions:'No scientific claim.', body:'This is disposable browser test data.', tags:['fixture']}});
        await api('/api/notebook/notes/' + note.id + '/publication-requests', {
          revision:note.revision, content_sha256:note.content_sha256, idempotency_key:crypto.randomUUID()});
        return {note_id:note.id, revision:note.revision, content_sha256:note.content_sha256};
      }, evidenceTitle);
      await as(admissionReviewer);
      await page.evaluate(async pin => api('/api/notebook/notes/' + pin.note_id + '/publication-reviews', {
        revision:pin.revision, content_sha256:pin.content_sha256, idempotency_key:crypto.randomUUID(),
        decision:'approved', reason:'Explicitly synthetic fixture, not research certification.'}), pin);
      await as('alice');
      return page.evaluate(async ({taskId, pin}) => {
        const {bounty:task} = await api('/api/bounties/' + taskId);
        const saved = await api('/api/bounties/' + taskId + '/submissions', {
          expected_version:task.version, terms_sha256:task.terms_sha256, contribution_note:pin,
          claim:'solution', explanation:'Exact published fixture evidence.', idempotency_key:crypto.randomUUID()});
        return saved.receipt.submission_id;
      }, {taskId, pin});
    }
    const submissionId = await submitSolution('Evidence for ' + title);

    await as(poster);
    await page.goto('/#reviews?section=bounties');
    await panel().getByRole('link', {name:'Solution submissions', exact:true}).click();
    await panel().locator('[data-bounty="' + taskId + '"]').click();
    await expect(panel().getByRole('heading', {name:title, exact:true})).toBeVisible();
    await openReview(page);
    await expect(panel().getByLabel('Reason and evidence', {exact:true})).toBeVisible();
    await expect(panel().getByRole('button', {name:'Boost this bounty', exact:true})).toHaveCount(0);
    await expect(panel().getByRole('button', {name:'Submit a solution', exact:true})).toHaveCount(0);
    await panel().getByLabel('Decision', {exact:true}).selectOption(choice);
    const reason = `Private ${choice} feedback from the bounty poster.`;
    await panel().getByLabel('Reason and evidence', {exact:true}).fill(reason);
    if (choice === 'declined') await expect(panel().getByLabel('Flag author (internal)', {exact:true})).not.toBeChecked();
    const control = panel().getByRole('button', {name:'Record reviewer decision', exact:true});
    await control.scrollIntoViewIfNeeded();
    await expect(control).toBeInViewport();
    await page.screenshot({path:info.outputPath('Poster-review.png')});
    const responsePromise = page.waitForResponse(response => new URL(response.url()).pathname ===
      '/api/bounties/' + taskId + '/submissions/' + submissionId + '/decisions' && response.request().method() === 'POST');
    await control.click();
    const response = await responsePromise;
    expect(response.status()).toBe(200);
    const result = await response.json();
    expect(result.bounty.status).toBe(choice === 'approved' ? 'completed' : 'open');
    expect(result.bounty.submissions.find(item => item.id === submissionId).pipeline_decision.reason).toBe(reason);
    if (choice === 'approved') expect(result.bounty.award.points).toBe(100);
    else expect(result.bounty.award).toBeNull();
    await panel().getByRole('button', {name:'Submissions', exact:true}).click();
    if(choice==='approved')await expect(panel().locator('.bty-review-feedback .bty-review-decision')).toContainText('Approved');
    else{
      await expect(panel().locator('.bty-review-feedback .bty-review-decision')).toHaveCount(0);
      await expect(panel().locator('.bty-contribution-status')).toContainText('Not accepted');
    }
    await page.reload();
    await expect(panel()).toContainText(reason);

    await as('alice');
    const authored = await page.evaluate(async id => api('/api/bounties/' + id), taskId);
    expect(authored.bounty.submissions.find(item => item.id === submissionId).pipeline_decision.reason).toBe(reason);
    await as('bob');
    const publicRead = await page.evaluate(async id => api('/api/bounties/' + id), taskId);
    // Submissions, as well as their reviews, are now private to their author
    // and authorized reviewers. The published winning note remains separate.
    expect(publicRead.bounty.submissions).toEqual([]);
    expect(JSON.stringify(publicRead)).not.toContain(reason);

    if (choice === 'declined') {
      // Finish this test's bounty through the real correction workflow. Leaving
      // it open would contaminate later empty-board guide checks in this shard.
      const revisedId = await submitSolution('Revised evidence for ' + title);
      await as(poster);
      await page.goto('/#reviews?section=bounties&bounty=' + taskId + '&detail=contributions');
      await openReview(page);
      await expect(panel().getByLabel('Decision',{exact:true})).toHaveValue('');
      await panel().getByLabel('Decision',{exact:true}).selectOption('approved');
      await panel().getByLabel('Reason and evidence', {exact:true}).fill('The new exact evidence resolves the synthetic findings.');
      const completedResponse = page.waitForResponse(response => new URL(response.url()).pathname ===
        '/api/bounties/' + taskId + '/submissions/' + revisedId + '/decisions' && response.request().method() === 'POST');
      await panel().getByRole('button', {name:'Record reviewer decision', exact:true}).click();
      const response = await completedResponse;
      expect(response.status()).toBe(200);
      const completed = await response.json();
      expect(completed.bounty.status).toBe('completed');
      expect(completed.bounty.award.submission_id).toBe(revisedId);
      expect(completed.bounty.submissions.find(item => item.id === submissionId).status).toBe('declined');
      await expect(panel()).toContainText('Recorded award');
    }
  });
}
