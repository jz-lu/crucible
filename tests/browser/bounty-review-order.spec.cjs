const {test, expect, openReview, closeReview, signIn, accountAction} = require('./helpers.cjs');

for (const width of [1440,390,320]) test(`solutions are reviewed in order and approval awards immediately (${width}px)`, async ({page},info)=>{
  test.setTimeout(120000);
  await page.setViewportSize({width,height:width === 320 ? 640 : 1000});
  const errors=[];page.on('pageerror',error=>errors.push(error.message));
  const panel=()=>page.locator('[data-nb="bounties"]:visible');
  async function as(actor){
    if(await page.locator('#account-menu').isVisible()) await accountAction(page,'#logout-button');
    await signIn(page,actor);
  }
  await as('queueauthor');
  const taskId=await page.evaluate(async title=>{
    const created=await api('/api/bounties',{idempotency_key:crypto.randomUUID(),terms:{title,
      summary:'Disposable ordered review test.',background_tags:[],scope:4,
      completion_criteria:'A complete synthetic solution.',verification_plan:'Independent inspection of the exact evidence.',source_notes:[]}});
    await api('/api/bounties/'+created.bounty.id+'/admission-requests',{
      expected_version:created.bounty.version,terms_sha256:created.bounty.terms_sha256,
      policy_id:created.policy.id,confirm_cost_units:1,idempotency_key:crypto.randomUUID()});
    return created.bounty.id;
  },'Synthetic ordered review '+width);
  await as('queuereviewer');
  await page.evaluate(async id=>{
    const {bounty}=await api('/api/bounties/'+id);
    await api('/api/bounties/'+id+'/admission-decisions',{expected_version:bounty.version,
      terms_sha256:bounty.terms_sha256,idempotency_key:crypto.randomUUID(),decision:'approved',
      reason:'Explicitly synthetic local task.',checks:{scope:true,verification:true,duplicates:true,ownership:true}});
  },taskId);
  const ids=[];
  for(const actor of ['alice','bob']){
    await as(actor);
    const pin=await page.evaluate(async title=>{
      const {note}=await api('/api/notebook/notes',{idempotency_key:crypto.randomUUID(),content:{title,
        claim:'Synthetic workflow evidence.',conditions:'No scientific claim.',body:'Disposable exact published evidence.',tags:['fixture']}});
      await api('/api/notebook/notes/'+note.id+'/publication-requests',{
        revision:note.revision,content_sha256:note.content_sha256,idempotency_key:crypto.randomUUID()});
      return {note_id:note.id,revision:note.revision,content_sha256:note.content_sha256};
    },'Ordered solution '+actor+' '+width);
    await as('queuereviewer');
    await page.evaluate(async pin=>api('/api/notebook/notes/'+pin.note_id+'/publication-reviews',{
      revision:pin.revision,content_sha256:pin.content_sha256,idempotency_key:crypto.randomUUID(),
      decision:'approved',reason:'Synthetic evidence, not research certification.'}),pin);
    await as(actor);
    await page.goto('/#bounties?bounty='+taskId);
    await panel().getByRole('button',{name:'Submit a solution',exact:true}).click();
    await expect(panel()).toContainText('Submit only a complete solution that meets every task criterion.');
    await panel().getByRole('combobox',{name:'Solution note',exact:true}).fill('Ordered solution '+actor+' '+width);
    await panel().getByRole('option',{name:new RegExp('Ordered solution '+actor+' '+width)}).click();
    await panel().getByLabel('What does it establish?',{exact:true}).fill('A claimed complete solution to the synthetic criteria.');
    const pending=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/bounties/'+taskId+'/submissions'&&r.request().method()==='POST');
    await panel().getByRole('button',{name:'Submit solution',exact:true}).click();
    const response=await pending;expect(response.status()).toBe(200);ids.push((await response.json()).receipt.submission_id);
  }
  await as('queuereviewer');
  await page.goto('/#reviews?section=bounties&bounty='+taskId+'&detail=contributions');
  const rows=()=>panel().locator('.bty-progress-item');
  const submission=index=>panel().locator('[data-bounty-submission="'+ids[index]+'"]');
  const editor=index=>panel().locator('[data-review-for-submission="'+ids[index]+'"]');
  await expect(rows()).toHaveCount(2);
  await expect(rows().first()).toHaveAttribute('data-bounty-submission',ids[0]);
  await openReview(page);
  await expect(editor(0)).toBeVisible();
  await expect(editor(1)).toHaveCount(0);
  const savedReason='Private synthetic feedback for the first submitted solution.';
  await editor(0).getByLabel('Reason and evidence',{exact:true}).fill(savedReason);
  await closeReview(page);
  await submission(0).locator('a.bty-note-ref').click();
  await page.getByRole('button',{name:'← Solution review',exact:true}).click();
  await openReview(page);
  await expect(editor(0).getByLabel('Reason and evidence',{exact:true})).toHaveValue(savedReason);
  await expect(submission(1)).toContainText('An earlier solution must be reviewed first.');
  await expect(submission(1)).not.toContainText('your own solution');
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
  await page.screenshot({path:info.outputPath('Ordered-review.png'),fullPage:true});
  for(const [index,choice] of [[0,'declined'],[1,'approved']]){
    await editor(index).getByLabel('Decision',{exact:true}).selectOption(choice);
    await editor(index).getByLabel('Reason and evidence',{exact:true}).fill('Private synthetic '+choice+' review.');
    const pending=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/bounties/'+taskId+'/submissions/'+ids[index]+'/decisions'&&r.request().method()==='POST');
    await editor(index).getByRole('button',{name:'Record reviewer decision',exact:true}).click();
    const response=await pending;expect(response.status()).toBe(200);
    const result=await response.json();
    expect(result.bounty.status).toBe(index===0?'open':'completed');
    if(index===0){
      await expect(editor(1)).toHaveCount(1);
      const receipt=panel().locator('[data-bounty-focus="review-receipt"]');
      await expect(receipt).toBeFocused();
      await expect(receipt).toBeInViewport({ratio:1});
      if (width < 960) {
        const bar=await panel().locator('.review-pane-toggle').boundingBox();
        const box=await receipt.boundingBox();
        expect(box.y+box.height).toBeLessThanOrEqual(bar.y);
      }
      await openReview(page);
      await expect(editor(1)).toBeVisible();
      await expect(editor(1).getByLabel('Reason and evidence',{exact:true})).toHaveValue('');
      await expect(editor(1).getByLabel('Decision',{exact:true})).toHaveValue('');
      await expect(rows().first()).toHaveAttribute('data-bounty-submission',ids[1]);
      await expect(rows().last()).toHaveAttribute('data-bounty-submission',ids[0]);
      await expect(panel().locator('.bty-submission-history-label')).toHaveText('Previous submissions');
    }
    else{expect(result.bounty.award.submission_id).toBe(ids[1]);expect(result.bounty.award.points).toBe(100);}
  }
  await expect(panel()).toContainText('Recorded award');
  await expect(panel()).not.toContainText('awaiting settlement');
  await expect(panel().getByRole('button',{name:'Record reviewer decision',exact:true})).toHaveCount(0);
  await page.screenshot({path:info.outputPath('Immediate-award.png'),fullPage:true});
  await as('queueauthor');
  // Owning the bounty does not reveal either solver's claim or private review.
  await page.goto('/#bounties?bounty='+taskId+'&detail=contributions');
  await expect(panel().getByRole('button',{name:'Submissions',exact:true})).toHaveCount(0);
  await expect(panel().locator('.bty-progress-item')).toHaveCount(0);
  await expect(panel()).not.toContainText('Private synthetic');
  const awardedNote=panel().getByRole('link',{name:'View solution',exact:true});
  await expect(awardedNote).toBeVisible();
  await expect(awardedNote).toHaveAttribute('href',/#notebook\?note=[^&]+&revision=1&sha256=[a-f0-9]{64}$/);
  await expect(awardedNote.locator('small')).toHaveCount(0);
  await page.screenshot({path:info.outputPath('Public-winning-note.png'),fullPage:true});
  await awardedNote.click();
  await expect(page.locator('.nb-full-title:visible')).toHaveText('Ordered solution bob '+width);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
  expect(errors).toEqual([]);
});
