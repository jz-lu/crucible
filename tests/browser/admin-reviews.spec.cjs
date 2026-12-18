const {test, expect, openReview, signIn} = require('./helpers.cjs');

async function save(page, button, suffix) {
  const receipt = page.waitForResponse(r => r.request().method() === 'POST' && new URL(r.url()).pathname.endsWith(suffix));
  await button.click();
  const response = await receipt;
  expect(response.status()).toBe(200);
  return response.json();
}

test('admin reviews the submitted revision and follows the ordinary proposal action', async ({page}) => {
  await page.setViewportSize({width:390, height:844});
  await signIn(page, 'queuereviewer');
  const note = await page.evaluate(async () => {
    const {note} = await api('/api/notebook/notes', {idempotency_key:crypto.randomUUID(),content:{
      title:'Synthetic admin proposal', claim:'An explicit workflow test.', conditions:'Disposable data.',
      body:'This is a synthetic proposal to check reviewer navigation.', tags:['ai-written'],
      extensions:{note_type:'proposal',proposal_kind:'general_proposal'}}});
    await api('/api/notebook/notes/' + note.id + '/publication-requests', {
      revision:note.revision, content_sha256:note.content_sha256, idempotency_key:crypto.randomUUID()});
    return note;
  });
  await page.goto('/#reviews?section=flagged&note=' + note.id + '&revision=' + note.revision);
  const work = page.locator('#review-notebook-workspace');
  await openReview(page);
  await expect(work).not.toContainText('development-only self-review');
  await work.locator('[name="decision"]').selectOption('changes_requested');
  await expect(work.locator('[name="flag_author"]')).toBeHidden();
  await work.locator('[name="decision"]').selectOption('approved');
  await work.locator('[name="reason"]').fill('This synthetic revision is ready to share.');
  const published = await save(page, work.getByRole('button',{name:'Record publication decision'}), '/publication-reviews');
  expect(published.note.publication_status).toBe('approved');
  const record = await page.evaluate(async n => (await api('/api/notebook/research-requests', {
    purpose:'general_proposal', title:n.revisions[0].content.title, question:'Please review the proposed change.',
    sources:[{note_id:n.id,revision:n.revision,content_sha256:n.content_sha256}], idempotency_key:crypto.randomUUID()
  })).request, note);
  await page.goto('/#notebook?note=' + note.id);
  const link = page.locator('#notebook-workspace').getByRole('link',{name:'Review proposal',exact:true});
  await expect(link).toHaveAttribute('href', '#reviews?section=proposals&research_request=' + record.id);
  await link.click();
  await openReview(page);
  await expect(work).not.toContainText('development self-review');
  await work.locator('[name="assessment-findings"]').fill('The synthetic workflow and its acceptance criteria are complete.');
  await work.locator('[name="assessment-outcome"]').selectOption('recommend');
  await save(page, work.getByRole('button',{name:'Save review',exact:true}), '/assessments');
  await expect(work.getByRole('button',{name:'Mark implemented',exact:true})).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});

test('a final scheme decision distinguishes tracking from independent admission', async ({page}) => {
  await page.setViewportSize({width:390, height:844});
  await signIn(page, 'queuereviewer');
  // A catalogue export alone intentionally lacks the evidence needed for approval.
  const original = await page.evaluate(() => api('/api/protocol/spec?scheme_id=teaching-dh-kem&version=4'));
  const reviewed = require('node:child_process').execFileSync(process.env.CRUCIBLE_BROWSER_PYTHON || 'python',
    ['-B', '-c', 'import json, sys; from proposal_fixtures import correctness_review_spec, tier_design; ' +
      'print(json.dumps(correctness_review_spec(dict(json.load(sys.stdin), tier_design=tier_design()))))'],
    {cwd:require('node:path').resolve(__dirname, '..'), input:JSON.stringify(original), encoding:'utf8'});
  const id = await page.evaluate(async specification => {
    const {note_content} = await api('/api/protocol/proposals/validate', {specification});
    const {note} = await api('/api/notebook/notes', {idempotency_key:crypto.randomUUID(),
      content:{...note_content, title:'Synthetic admin workflow scheme'}});
    const path = '/api/notebook/notes/' + note.id;
    const pin = {revision:note.revision, content_sha256:note.content_sha256};
    await api(path + '/publication-requests', {...pin, idempotency_key:crypto.randomUUID()});
    await api(path + '/publication-reviews', {...pin, idempotency_key:crypto.randomUUID(),
      decision:'approved', reason:'Synthetic publication for a browser test.'});
    return (await api(path + '/proposal-submissions', {...pin, idempotency_key:crypto.randomUUID()})).proposal.id;
  }, JSON.parse(reviewed));
  await page.goto('/#reviews?section=proposals&proposal=' + id);
  await openReview(page);
  await expect(page.locator('#proposal-feedback-visibility')).toBeHidden();
  const choice = page.locator('#proposal-decision');
  await choice.selectOption('declined');
  await expect(page.locator('#proposal-flag-option')).toBeHidden();
  await choice.selectOption('approved');
  await expect(choice.locator('option:checked')).toHaveText('Approve for implementation tracking');
  await expect(page.locator('#proposal-decision-help')).toContainText('leave the decision to another reviewer');
  await page.locator('#proposal-review-notes').fill('Synthetic approval to verify implementation tracking.');
  for (const input of await page.locator('[data-proposal-check]').all()) await input.check();
  await page.locator('#proposal-review-evidence').fill('Disposable evidence in a synthetic browser fixture.');
  const result = await save(page, page.locator('#submit-proposal-review'), '/reviews');
  expect(result.review.checks.admin_self_review).toBe(true);
  await expect(page.locator('#proposal-detail')).toContainText('The submitting admin approved this revision');
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});

test('admin admits a brief and accepts a private solution using the existing forms', async ({page}) => {
  await page.setViewportSize({width:1440, height:980});
  await signIn(page, 'queuereviewer');
  const id = await page.evaluate(async () => {
    const {policy} = await api('/api/me/bounty-allowance');
    const task = await api('/api/bounties/proposals', {terms:{title:'Synthetic admin acceptance',
      summary:'A test of the standard review forms.', background_tags:[], scope:3,
      completion_criteria:'Submit the named synthetic note.', verification_plan:'Read this exact synthetic revision.',
      source_notes:[]},policy_id:policy.id,confirm_cost_units:1,idempotency_key:crypto.randomUUID()});
    return task.bounty.id;
  });
  const route = '/#reviews?section=bounties&bounty=' + id;
  const panel = page.locator('[data-nb="bounties"]:visible');
  await page.goto(route);
  await openReview(page);
  const decision = panel.getByLabel('Decision',{exact:true});
  await decision.selectOption('approved');
  await expect(panel.locator('.bty-review-checklist')).toContainText('I take responsibility');
  await expect(panel.locator('.bty-review-checklist')).not.toContainText('independent of');
  await expect(panel.locator('.bty-review-checklist input')).toHaveCount(4);
  for (const input of await panel.locator('.bty-review-checklist input').all()) await input.check();
  await panel.getByLabel('Review findings',{exact:true}).fill('Reviewed all requested criteria and the verification procedure.');
  const opened = await save(page, panel.getByRole('button',{name:'Record admission decision'}), '/admission-decisions');
  expect(opened.bounty.status).toBe('open');
  const solution = await page.evaluate(async task => {
    const {note} = await api('/api/notebook/notes', {idempotency_key:crypto.randomUUID(),content:{
      title:'Synthetic private answer', claim:'A workflow test.', conditions:'Disposable data.',
      body:'This solution is private until approved.',tags:['fixture']}});
    return api('/api/bounties/' + task.id + '/submissions', {
      expected_version:task.version, terms_sha256:task.terms_sha256,
      contribution_note:{note_id:note.id,revision:note.revision,content_sha256:note.content_sha256},
      claim:'solution', explanation:'Synthetic answer for this exact brief.',
      publish_private_solution:true, idempotency_key:crypto.randomUUID()});
  }, opened.bounty);
  await page.setViewportSize({width:320,height:740});
  await page.goto(route + '&detail=contributions');
  await openReview(page);
  await expect(panel).toContainText('no points');
  await expect(panel).toContainText('publishes this exact private solution');
  await decision.selectOption('declined');
  await expect(panel.locator('[name="flag_author"]')).toHaveCount(0);
  await decision.selectOption('approved');
  await panel.getByLabel('Reason and evidence',{exact:true}).fill('The synthetic answer meets the criteria.');
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  const result = await save(page, panel.getByRole('button',{name:'Record reviewer decision'}), '/decisions');
  expect(result.bounty.award.submission_id).toBe(solution.receipt.submission_id);
  expect(result.bounty.award.points).toBe(0);
  expect(result.receipt.published_solution).toEqual(solution.bounty.submissions[0].contribution_note);
});
