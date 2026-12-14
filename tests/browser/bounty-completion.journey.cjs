const {test, expect, openReview, signIn, accountAction, navigationAction} = require('./helpers.cjs');
test.use({actionTimeout: 10000});

// All task mutations below use the rendered form and the real disposable API.
// The contribution note is setup through the real notebook publication workflow;
// it is explicitly synthetic, and no participant or hosted data is involved.
test('a reviewed bounty spends explicit allowance and awards one independently approved solution', async ({page}) => {
  test.setTimeout(90000);
  const panel = () => page.locator('[data-nb="bounties"]:visible');
  async function as(actor) {
    if (await page.locator('#account-menu').isVisible()) {
      await accountAction(page, '#logout-button');
      await expect(page.locator('#access-sign-in')).toBeVisible();
    }
    await signIn(page, actor);
  }
  async function write(path, click) {
    const receipt = page.waitForResponse(r => new URL(r.url()).pathname === path && r.request().method() === 'POST');
    await click(); const response = await receipt;
    expect(response.status()).toBe(200);
    await expect(panel().locator('button[type="submit"]:disabled')).toHaveCount(0);
    await expect(panel().locator('[aria-busy="true"]:visible')).toHaveCount(0);
    return response.json();
  }
  async function visit(id, reviewer = false, detail = '') {
    await page.goto('/' + (reviewer ? '#reviews?section=bounties' : '#notebook?view=bounties') + '&bounty=' + id + (detail ? '&detail=' + detail : ''));
    await expect(panel().getByRole('heading', {name:'Synthetic full bounty journey', exact:true})).toBeVisible();
  }
  await as('queueauthor');
  await navigationAction(page, '#nav-bounties');
  await expect(page).toHaveURL(/#bounties$/);
  await panel().getByRole('button', {name:'Propose a bounty', exact:true}).click();
  for (const [label,value] of [
    ['The task','Synthetic full bounty journey'],
    ['A short description','Disposable interface verification, not a research claim.'],
    ['What counts as completion?','A published synthetic note documenting this disposable workflow.'],
    ['How will it be verified?','A reviewer independent of the task poster and solver inspects the pinned synthetic evidence.']
  ]) await panel().getByLabel(label, {exact:true}).fill(value);
  const created = await write('/api/bounties', () => panel().getByRole('button', {name:'Save draft',exact:true}).click());
  const id = created.bounty.id, base = '/api/bounties/' + id;
  expect(created.allowance.available_units).toBe(10);
  await panel().getByRole('button', {name:'← Your bounties',exact:true}).click();
  const proposal = () => panel().locator('[data-bounty="' + id + '"]');
  await expect(proposal()).toContainText('Draft');
  await expect(proposal()).toBeFocused();
  await proposal().click();
  await panel().getByRole('button', {name:'Submit for review',exact:true}).click();
  await expect(panel().getByRole('dialog',{name:'Submit bounty for review',exact:true})).toBeVisible();
  await expect(panel().getByRole('heading',{name:'Submit for review?',exact:true})).toBeFocused();
  const pending = await write(base + '/admission-requests', () => panel().locator('.bty-action-panel').getByRole('button', {name:'Submit for review',exact:true}).click());
  expect(pending.bounty.status).toBe('pending'); expect(pending.allowance.available_units).toBe(9);
  await panel().getByRole('button', {name:'← Your bounties',exact:true}).click();
  await expect(proposal()).toContainText('Awaiting review');
  await page.reload();
  await expect(proposal()).toContainText('Awaiting review');

  await as('queuereviewer');
  await page.goto('/#reviews?section=bounties');await expect(panel().locator('[data-bounty="'+id+'"]')).toBeVisible();
  await visit(id, true);
  await expect(panel().getByRole('button',{name:'Boost this bounty',exact:true})).toHaveCount(0);
  await expect(panel().getByRole('button',{name:'Submit a solution',exact:true})).toHaveCount(0);
  await openReview(page);
  await expect(panel().getByLabel('Flag author (internal)',{exact:true})).toBeHidden();
  await panel().getByLabel('Decision',{exact:true}).selectOption('changes_requested');
  await expect(panel().getByLabel('Flag author (internal)',{exact:true})).toBeVisible();
  // Ordinary revision feedback must not flag the author implicitly.
  await expect(panel().getByLabel('Flag author (internal)',{exact:true})).not.toBeChecked();
  await panel().getByLabel('Review findings',{exact:true}).fill('Please specify exactly what the synthetic note must document.');
  const returned=await write(base+'/admission-decisions',()=>panel().getByRole('button',{name:'Record admission decision',exact:true}).click());
  expect(returned.bounty.status).toBe('changes_requested');expect(returned.bounty.reward_points).toBe(0);
  await as('queueauthor');await visit(id,false,'reviews');
  await expect(panel()).toContainText('Please specify exactly what the synthetic note must document.');
  await panel().getByRole('button',{name:'Revise proposal',exact:true}).click();
  await panel().getByLabel('What counts as completion?',{exact:true}).fill('A published synthetic note documenting the author, reviewer and exact saved evidence used in this disposable workflow.');
  const revised=await write(base+'/proposals',()=>panel().getByRole('button',{name:'Submit for approval',exact:true}).click());
  expect(revised.bounty.status).toBe('pending');expect(revised.allowance.available_units).toBe(9);
  await as('queuereviewer');await visit(id,true);
  await openReview(page);
  await expect(panel().getByLabel('Flag author (internal)',{exact:true})).toBeHidden();
  await expect(panel().getByLabel('Decision',{exact:true})).toHaveValue('');
  await panel().getByLabel('Decision',{exact:true}).selectOption('approved');
  for (const box of await panel().locator('.bty-review-checklist input').all()) await box.check();
  await panel().getByLabel('Review findings', {exact:true}).fill('Synthetic task has explicit completion and verification criteria; no scientific claim is made.');
  const admitted = await write(base + '/admission-decisions', () => panel().getByRole('button', {name:'Record admission decision',exact:true}).click());
  expect(admitted.bounty.status).toBe('open'); expect(admitted.bounty.reward_points).toBe(100);

  await as('bob'); await visit(id);
  await panel().getByRole('button', {name:'Boost this bounty',exact:true}).click();
  const boosted = await write(base + '/boosts', () => panel().getByRole('button', {name:'Confirm boost',exact:true}).click());
  expect(boosted.bounty.reward_points).toBe(200); expect(boosted.allowance.available_units).toBe(9);
  await expect(panel().locator('.bty-boost-dialog')).not.toBeVisible();

  await as('alice');
  const pin = await page.evaluate(async () => {
    const result = await api('/api/notebook/notes', {idempotency_key:crypto.randomUUID(), content:{
      title:'Synthetic bounty evidence', claim:'This note exists only in an isolated browser fixture.',
      conditions:'No mathematical or performance claim.', body:'The disposable participant workflow is being verified.', tags:['fixture']}});
    const note = result.note, ref = {note_id:note.id, revision:note.revision, content_sha256:note.content_sha256};
    await api('/api/notebook/notes/' + note.id + '/publication-requests', {...ref, note_id:undefined, idempotency_key:crypto.randomUUID()});
    return ref;
  });
  await as('queuereviewer');
  await page.evaluate(async pin => api('/api/notebook/notes/' + pin.note_id + '/publication-reviews', {
    revision:pin.revision, content_sha256:pin.content_sha256, idempotency_key:crypto.randomUUID(),
    decision:'approved', reason:'Disposable synthetic evidence is explicitly labeled; this is not technical certification.'}), pin);

  await as('alice'); await visit(id);
  await panel().getByRole('button', {name:'Submit a solution',exact:true}).click();
  await panel().getByRole('combobox', {name:'Solution note', exact:true}).fill('Synthetic bounty evidence');
  await panel().getByRole('option', {name:/Synthetic bounty evidence/}).click();
  await panel().getByLabel('What does it establish?', {exact:true}).fill('The exact published fixture note supplies the requested synthetic evidence.');
  const submitted = await write(base + '/submissions', () => panel().getByRole('button', {name:'Submit solution',exact:true}).click());
  expect(submitted.bounty.submissions.find(item => item.id === submitted.receipt.submission_id).contribution_note).toMatchObject(pin);
  expect(submitted.bounty.award).toBeNull(); const submissionId = submitted.receipt.submission_id;

  await as('queueauthor'); await visit(id, false, 'contributions');
  await expect(panel().getByRole('button', {name:/Record (?:poster|reviewer) decision/})).toHaveCount(0);
  await as('queuereviewer');
  await page.goto('/#reviews?section=bounties');await expect(panel().locator('[data-bounty="'+id+'"]')).toHaveCount(0);
  await panel().getByRole('link',{name:'Solution submissions',exact:true}).click();await expect(panel().locator('[data-bounty="'+id+'"]')).toBeVisible();
  await panel().locator('[data-bounty="'+id+'"]').click();
  await openReview(page);
  await expect(panel().getByLabel('Reason and evidence',{exact:true})).toBeVisible();
  await expect(panel().getByRole('button',{name:'Boost this bounty',exact:true})).toHaveCount(0);
  await expect(panel().getByRole('button',{name:'Submit a solution',exact:true})).toHaveCount(0);
  await expect(panel().getByLabel('Decision',{exact:true})).toHaveValue('');
  await panel().getByLabel('Decision',{exact:true}).selectOption('approved');
  await panel().getByLabel('Reason and evidence', {exact:true}).fill('Independent inspection confirms the exact stated synthetic completion criteria.');
  const completed = await write(base + '/submissions/' + submissionId + '/decisions', () => panel().getByRole('button', {name:'Record reviewer decision',exact:true}).click());
  expect(completed.bounty.status).toBe('completed'); expect(completed.bounty.award.points).toBe(200);
  await expect(panel()).toContainText('Recorded award'); await expect(panel()).toContainText('200 points · browser_alice');
  await page.reload(); await expect(panel()).toContainText('200 points · browser_alice');
  await page.goto('/#person/browser_alice');
  await expect(page.locator('.person-points-stat > dd')).toHaveText('200');
});
