const {test,expect,signIn}=require('./helpers.cjs');
const {randomUUID}=require('node:crypto');

for(const width of [1440,390,320])test('unfinished registration is hidden and safely discarded at '+width+'px',async({page},info)=>{
  await page.setViewportSize({width,height:900});
  const handle='unfinished_'+width+'_'+randomUUID().slice(0,6);
  await page.goto('/#home');
  const pending=await page.evaluate(async handle=>api('/api/auth/register',{
    handle,password:'Synthetic registration password',invitation_token:'cri_'+'v'.repeat(43)}),handle);
  expect(pending.access.status).toBe('pending');
  await page.context().clearCookies();await page.reload();await signIn(page,'queuereviewer');
  const board=await page.evaluate(()=>api('/api/people?limit=100&include_records=false'));
  expect(board.people.some(person=>person.handle===handle)).toBe(false);
  await page.goto('/#reviews?section=accounts&status=pending&q='+handle);
  const card=page.locator('.moderation-account').filter({hasText:'@'+handle});
  await expect(card).toBeVisible();await expect(card.locator('a.moderation-username')).toHaveCount(0);
  await card.getByRole('button',{name:'Discard registration',exact:true}).click();
  await expect(card.locator('.moderation-action-form')).toContainText('Accounts that have joined or contributed cannot be discarded.');
  await page.screenshot({path:info.outputPath('discard-registration-'+width+'.png'),fullPage:true});
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
  await card.locator('.moderation-action-form').getByRole('button',{name:'Discard registration',exact:true}).click();
  await expect(page.locator('#moderation-status')).toContainText('username is available again');
  await expect(card).toHaveCount(0);
  await page.reload();await expect(card).toHaveCount(0);
  await page.context().clearCookies();await page.reload();await page.goto('/#home');
  const replacement=await page.evaluate(async handle=>api('/api/auth/register',{
    handle,password:'Another synthetic registration password',invitation_token:'cri_'+'v'.repeat(43)}),handle);
  expect(replacement.access.status).toBe('pending');
  expect(replacement.user.id).not.toBe(pending.user.id);
});

for(const width of [1440,390,320])test('own solution decision agrees across list, filter and private feedback at '+width+'px',async({page},info)=>{
  // This full handoff signs into several separate accounts and republishes a
  // revision. Keep individual assertions bounded; allow the whole journey the
  // same budget as the ordered-review journey.
  test.setTimeout(120000);
  await page.setViewportSize({width,height:900});
  const feedback='Private fixture feedback: add the missing reproducible inputs.\n\n'+
    'The note addresses the task, but its experiment does not yet let another person repeat the claimed result. '.repeat(3)+
    String.raw`\n\n## Probability calculation
For \(r\) independent trials with failure probability \(p\), account for the full repetition cost:
\[
\Pr[\text{all trials fail}] = p^r, \qquad W_{\mathrm{total}} = r W_{\mathrm{trial}} + W_{\mathrm{preparation}}.
\]
- State the independence premise and which quantity is actually measured.
- Retain the exact inputs and the command python verify.py --seed 12.

The literal input <img src=x onerror=alert(1)> and [unsafe link](javascript:alert(1)) must not become executable content.`.replace(/^\\n\\n/,'\n\n')+
    '\n\nPlease include the inputs, the command used, the output and an explanation of how they satisfy each completion criterion.\n\n'+
    'Revise and publish the evidence note, then submit that exact revision as a new solution. The earlier review stays with the earlier submission. '+
    'This synthetic reference tests wrapping: '+('abcdef0123456789'.repeat(12))+'.';
  const as=async actor=>{await page.context().clearCookies();if(page.url().startsWith('http'))await page.reload();await signIn(page,actor);};
  await as('queueauthor');
  const bounty=await page.evaluate(async width=>{
    let value=await api('/api/bounties',{idempotency_key:crypto.randomUUID(),terms:{
      title:'Participant status fixture '+width,summary:'Synthetic list and feedback check.',background_tags:['fixture'],scope:4,
      completion_criteria:'Document this isolated interface check.',verification_plan:'Inspect the exact synthetic note.',source_notes:[]}});
    return api('/api/bounties/'+value.bounty.id+'/admission-requests',{
      expected_version:value.bounty.version,terms_sha256:value.bounty.terms_sha256,policy_id:value.policy.id,
      confirm_cost_units:1,idempotency_key:crypto.randomUUID()});
  },width);
  await as('queuereviewer');
  const open=await page.evaluate(value=>api('/api/bounties/'+value.bounty.id+'/admission-decisions',{
    expected_version:value.bounty.version,terms_sha256:value.bounty.terms_sha256,decision:'approved',
    reason:'Explicitly synthetic interface fixture.',checks:{scope:true,verification:true,duplicates:true,ownership:true},idempotency_key:crypto.randomUUID()}),bounty);
  await as('alice');
  const note=await page.evaluate(async()=>{
    const {note}=await api('/api/notebook/notes',{idempotency_key:crypto.randomUUID(),content:{
      title:'Participant status evidence',claim:'Synthetic fixture only.',conditions:'No research claim.',body:'Isolated feedback workflow check.',tags:['fixture']}});
    await api('/api/notebook/notes/'+note.id+'/publication-requests',{
      revision:note.revision,content_sha256:note.content_sha256,idempotency_key:crypto.randomUUID()});return note;
  });
  await as('queuereviewer');
  await page.evaluate(note=>api('/api/notebook/notes/'+note.id+'/publication-reviews',{
    revision:note.revision,content_sha256:note.content_sha256,idempotency_key:crypto.randomUUID(),decision:'approved',reason:'Synthetic fixture only.'}),note);
  await as('alice');
  const submission=await page.evaluate(({value,note})=>api('/api/bounties/'+value.bounty.id+'/submissions',{
    expected_version:value.bounty.version,terms_sha256:value.bounty.terms_sha256,
    contribution_note:{note_id:note.id,revision:note.revision,content_sha256:note.content_sha256},
    claim:'solution',explanation:'Synthetic evidence for the requested fixture.',idempotency_key:crypto.randomUUID()}),{value:open,note});
  await as('queuereviewer');
  await page.evaluate(({value,feedback})=>api('/api/bounties/'+value.bounty.id+'/submissions/'+value.receipt.submission_id+'/decisions',{
    expected_version:value.bounty.version,kind:'pipeline',decision:'declined',
    reason:feedback,idempotency_key:crypto.randomUUID()}),{value:submission,feedback});
  await as('alice');
  await page.goto('/#bounties?status=mine');
  await expect(page.locator('[data-bounty="'+bounty.bounty.id+'"]')).toHaveCount(0);
  await page.getByRole('button',{name:'Your solutions',exact:true}).click();
  const row=page.locator('[data-bounty="'+bounty.bounty.id+'"]');
  await expect(row).toContainText('Not accepted');
  await expect(row).toContainText('Read feedback');
  await expect(row.locator('.bty-question-title')).toHaveText('Participant status evidence');
  await expect(row.locator('.bty-management-context')).toContainText('Participant status fixture '+width);
  await page.screenshot({path:info.outputPath('solution-status-'+width+'.png'),fullPage:true});
  await row.click();
  await expect(page.locator('.bty-contribution-status')).toContainText('Not accepted');
  await expect(page.locator('.bty-reader')).toContainText('Private fixture feedback: add the missing reproducible inputs.');
  const review=page.locator('.bty-review-feedback');
  await expect(review).toHaveCount(1);
  await expect(review.locator('.bty-review-copy')).toBeHidden();
  await expect(review.locator('.bty-review-excerpt')).toBeVisible();
  await page.screenshot({path:info.outputPath('solution-feedback-'+width+'.png'),fullPage:true});
  await review.getByText('Read full review',{exact:true}).focus();await page.keyboard.press('Enter');
  await expect(review.locator('.bty-review-copy')).toBeVisible();
  const recorded=await page.evaluate(id=>api('/api/bounties/'+id),bounty.bounty.id);
  expect(recorded.bounty.submissions[0].pipeline_decision.reason).toBe(feedback);
  await expect(review.locator('.katex')).toHaveCount(3);
  expect(await review.locator('.katex-display>.katex>.katex-html').evaluate(node=>getComputedStyle(node).whiteSpace)).toBe('nowrap');
  await expect(review.locator('.bty-review-copy ul li')).toHaveCount(2);
  await expect(review.locator('img,script,a[href^="javascript:"]')).toHaveCount(0);
  expect(await review.locator('.bty-review-copy').evaluate(node=>node.scrollWidth<=node.clientWidth+1)).toBe(true);
  await expect(review.locator('.bty-review-excerpt')).toBeHidden();
  expect(await review.locator('.bty-review-copy').evaluate(node=>getComputedStyle(node).overflowY)).toBe('visible');
  await page.screenshot({path:info.outputPath('solution-feedback-expanded-'+width+'.png'),fullPage:true});
  await review.getByText('Show less',{exact:true}).click();
  await expect(review.locator('.bty-review-copy')).toBeHidden();
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
  const id=bounty.bounty.id;
  const state=await page.evaluate(async id=>({
    active:await api('/api/bounties?status=mine&phase=active'),closed:await api('/api/bounties?status=mine&phase=closed'),
    detail:await api('/api/bounties/'+id)}),id);
  expect(state.active.bounties.some(item=>item.id===id)).toBe(false);
  expect(state.closed.bounties.some(item=>item.id===id)).toBe(true);
  expect(state.detail.bounty.status).toBe('open');
  const revised=await page.evaluate(async note=>{
    const {note:next}=await api('/api/notebook/notes/'+note.id+'/revisions',{
      expected_revision:note.revision,content_sha256:note.content_sha256,idempotency_key:crypto.randomUUID(),
      content:{title:'Revised participant status evidence',claim:'Synthetic revised fixture only.',
        conditions:'No research claim.',body:'Adds the requested reproducible inputs.',tags:['fixture']}});
    await api('/api/notebook/notes/'+note.id+'/publication-requests',{
      revision:next.revision,content_sha256:next.content_sha256,idempotency_key:crypto.randomUUID()});return next;
  },note);
  await as('queuereviewer');
  await page.evaluate(note=>api('/api/notebook/notes/'+note.id+'/publication-reviews',{
    revision:note.revision,content_sha256:note.content_sha256,idempotency_key:crypto.randomUUID(),
    decision:'approved',reason:'Synthetic revised fixture only.'}),revised);
  await as('alice');
  const before=await page.evaluate(id=>api('/api/bounties/'+id),id);
  expect(before.bounty.your_submission.status).toBe('declined');
  expect(before.bounty.submissions).toHaveLength(1); // Publishing a revision is not a resubmission.
  await page.goto('/#bounties?bounty='+id+'&detail=contribute');
  const form=page.locator('[data-nb="bounties"]:visible .bty-contribution-form');
  await form.getByLabel('Solution note',{exact:true}).fill('Revised participant status evidence');
  await form.getByRole('option',{name:'#'+String(revised.number).padStart(4,'0')+' Revised participant status evidence, revision '+revised.revision,exact:true}).click();
  await form.getByLabel('What does it establish?',{exact:true}).fill('Revised evidence for this same bounty.');
  // Advance the version after the form opens, as a separate review/boost/claim
  // can. The fresh submission must retain its exact pin and use current terms.
  const boosted=await page.evaluate(value=>api('/api/bounties/'+value.bounty.id+'/boosts',{
    expected_version:value.bounty.version,terms_sha256:value.bounty.terms_sha256,
    policy_id:value.policy.id,confirm_cost_units:1,units:1,idempotency_key:crypto.randomUUID()}),before);
  const submittedResponse=page.waitForResponse(response=>new URL(response.url()).pathname==='/api/bounties/'+id+'/submissions'&&response.request().method()==='POST');
  await form.getByRole('button',{name:'Submit solution',exact:true}).click();
  const posted=await submittedResponse;expect(posted.status()).toBe(200);
  expect(posted.request().postDataJSON().expected_version).toBe(boosted.bounty.version);
  expect(posted.request().postDataJSON().contribution_note).toEqual({note_id:revised.id,revision:revised.revision,content_sha256:revised.content_sha256});
  await expect(page.locator('[data-nb="bounties"]:visible .bty-progress-item')).toHaveCount(2);
  await page.getByRole('button',{name:'The task',exact:true}).click();
  const notice=page.locator('[data-nb="bounties"]:visible .bty-submission-notice');
  await expect(notice).toContainText('Your solution is awaiting review.');
  await expect(notice.getByRole('button',{name:'Solution already submitted',exact:true})).toBeDisabled();
  await expect(page.getByRole('button',{name:'Submit a solution',exact:true})).toHaveCount(0);
  await page.screenshot({path:info.outputPath('solution-already-submitted-'+width+'.png'),fullPage:true});
  await notice.getByRole('button',{name:'View your solution',exact:true}).click();
  await expect(page.locator('[data-nb="bounties"]:visible .bty-progress-item')).toHaveCount(2);
  await page.goto('/#bounties?status=solutions');
  await expect(row).toContainText('Awaiting review');
  await expect(row.locator('.bty-question-title')).toHaveText('Revised participant status evidence');await row.click();
  const attempts=page.locator('.bty-progress-item');
  await expect(attempts).toHaveCount(2);
  await expect(attempts.first().locator('.bty-submission-meta')).toContainText('Revision 2');
  await expect(attempts.first()).toContainText('Awaiting review');
  await expect(attempts.first().locator('.bty-note-ref')).toContainText('Revised participant status evidence');
  await expect(attempts.last().locator('.bty-note-ref')).toContainText('Participant status evidence');
  await expect(attempts.first()).not.toContainText('Private fixture feedback');
  await expect(attempts.last().locator('.bty-submission-meta')).toContainText('Revision 1');
  await expect(attempts.last()).toContainText('Private fixture feedback: add the missing reproducible inputs.');
  await page.screenshot({path:info.outputPath('resubmission-history-'+width+'.png'),fullPage:true});
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
  await as('queuereviewer');
  await page.goto('/#reviews?section=bounties&phase=solutions');
  const reviewRow=page.locator('[data-bounty="'+id+'"]');
  const reviewList=page.locator('[data-nb="bounties"]:visible');
  await expect(reviewList.locator('.bty-management-row').first()).toBeVisible();
  // Earlier unresolved fixtures remain ahead of this new submission. Follow
  // the real queue pages rather than assuming every new task is on page one.
  for(let pageNumber=1;pageNumber<10&&!(await reviewRow.count());pageNumber++){
    const pagination=reviewList.locator('.bty-pagination'),next=pagination.getByRole('button',{name:'Next',exact:true});
    await expect(next).toBeEnabled();const before=await pagination.locator('span').textContent();
    await next.click();await expect(pagination.locator('span')).not.toHaveText(before);
    await expect(reviewList.locator('.bty-management-row').first()).toBeVisible();
  }
  await expect(reviewRow).toContainText('Solutions · Awaiting review');await reviewRow.click();
  const reviewerPanel=page.locator('[data-nb="bounties"]:visible');
  await expect(reviewerPanel.locator('.bty-detail-heading .bty-status')).toHaveText('Bounty: Active');
  await expect(reviewerPanel.locator('.bty-progress-item')).toHaveCount(2);
  await expect(reviewerPanel.locator('.bty-progress-item').last()).toContainText('Not accepted');
  await expect(reviewerPanel.locator('.bty-progress-item').first()).toContainText('Awaiting review');
  await expect(reviewerPanel.locator('.bty-progress-item').last().locator('form')).toHaveCount(0);
  await expect(reviewerPanel.locator('.bty-progress-item').first().getByLabel('Reason and evidence',{exact:true})).toBeVisible();
  await page.screenshot({path:info.outputPath('reviewer-resubmission-'+width+'.png'),fullPage:true});
  await as('bob');
  const other=await page.evaluate(id=>api('/api/bounties/'+id),id);
  expect(JSON.stringify(other)).not.toContain('Private fixture feedback');
  expect(other.bounty.submissions).toEqual([]);expect(other.bounty.pending_claim_count).toBeNull();
  await page.goto('/#bounties?bounty='+id+'&detail=contributions');
  await expect(page.locator('[data-nb="bounties"]:visible .bty-detail-heading')).toBeVisible();
  await expect(page.locator('[data-nb="bounties"]:visible .bty-progress-item')).toHaveCount(0);
  await expect(page.locator('[data-nb="bounties"]:visible').getByRole('button',{name:'Submissions',exact:true})).toHaveCount(0);
  await expect(page.locator('[data-nb="bounties"]:visible .bty-review-feedback')).toHaveCount(0);
});
