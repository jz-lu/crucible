const {test, expect, openReview, signIn, accountAction} = require('./helpers.cjs');

for (const width of [1440,390]) test(`private solution publication and award at ${width}px`, async ({page},info) => {
  test.setTimeout(90000);
  await page.setViewportSize({width,height:width===390?844:1000});
  async function as(actor) {
    await accountAction(page,'#logout-button');
    await expect(page.locator('#access-sign-in')).toBeVisible();
    await signIn(page,actor);
  }
  await signIn(page,'alice');
  const task=await page.evaluate(async width=>{
    const {policy}=await api('/api/me/bounty-allowance');
    return (await api('/api/bounties/proposals',{terms:{title:'Private solution fixture '+width,
      summary:'Disposable private solution acceptance.',background_tags:['theory'],scope:4,
      completion_criteria:'Present the exact synthetic solution.',verification_plan:'Inspect the disposable fixture.',source_notes:[]},
      policy_id:policy.id,confirm_cost_units:policy.proposal_cost_units,idempotency_key:crypto.randomUUID()})).bounty;
  },width);
  await as('queuereviewer');
  await page.evaluate(async task=>api('/api/bounties/'+task.id+'/admission-decisions',{
    expected_version:task.version,terms_sha256:task.terms_sha256,idempotency_key:crypto.randomUUID(),
    decision:'approved',reason:'Synthetic task admission.',checks:{scope:true,verification:true,duplicates:true,ownership:true}}),task);
  await as('numbers');
  const title='Private solution '+width+' '+Date.now();
  const note=await page.evaluate(async title=>(await api('/api/notebook/notes',{idempotency_key:crypto.randomUUID(),content:{
    title,claim:'Synthetic solution.',conditions:'Disposable browser data.',body:'Private solution body for the fixture.',tags:['fixture']}})).note,title);
  const notePath='/api/notebook/notes/'+note.id+'?revision='+note.revision+'&sha256='+note.content_sha256;
  await page.goto('/#bounties?bounty='+task.id+'&detail=contribute');
  const panel=()=>page.locator('[data-nb="bounties"]:visible');
  const search=panel().getByRole('combobox',{name:'Solution note'});
  await search.fill(title);
  const option=panel().getByRole('option',{name:new RegExp(title)});
  await expect(option).toContainText('Private · publishes if accepted');
  await option.click();
  await panel().getByLabel('What does it establish?',{exact:true}).fill('Complete synthetic solution, private until accepted.');
  await expect(panel()).toContainText('Submitting a private note authorizes publication of this exact version if accepted.');
  await page.screenshot({path:info.outputPath('private-solution-submit-'+width+'.png'),fullPage:true});
  const pending=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/bounties/'+task.id+'/submissions'&&r.request().method()==='POST');
  await panel().getByRole('button',{name:'Submit solution',exact:true}).click();
  const response=await pending;expect(response.status()).toBe(200);
  expect(response.request().postDataJSON().publish_private_solution).toBe(true);
  const value=await response.json();
  await as('alice');
  expect(await page.evaluate(async path=>(await fetch(path)).status,notePath)).toBe(404);
  const publicTask=await page.evaluate(async id=>(await api('/api/bounties/'+id)).bounty,task.id);
  expect(publicTask.submissions).toEqual([]);expect(publicTask.pending_claim_count).toBeNull();
  expect(JSON.stringify(publicTask)).not.toContain(note.id);
  await as('queuereviewer');
  expect(await page.evaluate(async path=>(await fetch(path)).status,notePath)).toBe(200);
  await page.goto('/#reviews?section=bounties&bounty='+task.id+'&detail=contributions');
  await openReview(page);
  await expect(panel()).toContainText('Acceptance also publishes this exact private solution.');
  await expect(panel().getByLabel('Decision',{exact:true})).toHaveValue('');
  await panel().getByLabel('Decision',{exact:true}).selectOption('approved');
  await panel().getByLabel('Reason and evidence',{exact:true}).fill('The exact synthetic note solves the task and is suitable for publication.');
  await page.screenshot({path:info.outputPath('private-solution-review-'+width+'.png'),fullPage:true});
  const accepted=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/bounties/'+task.id+'/submissions/'+value.receipt.submission_id+'/decisions'&&r.request().method()==='POST');
  await panel().getByRole('button',{name:'Record reviewer decision',exact:true}).click();
  const decision=await accepted;expect(decision.status()).toBe(200);
  expect(decision.request().postDataJSON().publish_private_solution).toBe(true);
  const outcome=await decision.json();
  expect(outcome.bounty.status).toBe('completed');expect(outcome.bounty.award.points).toBe(100);
  expect(outcome.receipt.published_solution).toEqual({note_id:note.id,revision:note.revision,content_sha256:note.content_sha256});
  await as('alice');
  expect(await page.evaluate(async path=>(await fetch(path)).status,notePath)).toBe(200);
});
