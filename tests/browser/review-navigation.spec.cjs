const {test,expect,signIn,useDataSaver}=require('./helpers.cjs');

async function newNotes(page,count,kind='scheme_admission') {
 return page.evaluate(async({count,kind})=>{
  const notes=[];
  for(let i=0;i<count;i++)notes.push((await api('/api/notebook/notes',{idempotency_key:crypto.randomUUID(),content:{
   title:'Disposable navigation proposal '+String(i+1).padStart(2,'0')+' — an exact, reproducible and carefully bounded comparison',
   claim:'Synthetic interface fixture; no scientific claim.',conditions:'Local disposable data only.',
   body:'## Proposed change\nInspect this exact synthetic version.\n\n## Evidence\nThis is a navigation fixture, not research.',
   tags:['ai-written'],extensions:{note_type:'proposal',proposal_kind:kind}}})).note);
  return notes;
 },{count,kind});
}
async function reviewerContext(browser,baseURL) {
 const context=await browser.newContext({baseURL,viewport:{width:1440,height:900}});
 await context.route('**/*',route=>new URL(route.request().url()).origin===new URL(baseURL).origin?route.continue():route.abort());
 const page=await context.newPage();await signIn(page,'queuereviewer');return {context,page};
}
async function publishForReview(author,reviewer,notes) {
 for(const note of notes){
  await author.evaluate(async note=>api('/api/notebook/notes/'+note.id+'/publication-requests',{
   revision:note.revision,content_sha256:note.content_sha256,idempotency_key:crypto.randomUUID()}),note);
  // The disposable server has no external screening provider. Establish the
  // publication precondition using its real reviewer API, without certifying
  // scientific content or pretending this checks the hosted screening worker.
  await reviewer.evaluate(async note=>api('/api/notebook/notes/'+note.id+'/publication-reviews',{
   revision:note.revision,content_sha256:note.content_sha256,idempotency_key:crypto.randomUUID(),decision:'approved',reason:'Synthetic publication precondition.'}),note);
 }
}

test('saved proposal lists keep expanded items when returning from a note',async({page},testInfo)=>{
 await useDataSaver(page);await signIn(page,'discoverymobile');
 await newNotes(page,27);await page.goto('/#propose');
 const list=page.locator('#proposal-list'),rows=list.locator('.proposal-list-entry');
 await expect(rows).toHaveCount(25);await list.getByRole('button',{name:'Load more proposals',exact:true}).click();
 await expect(rows).toHaveCount(27);
 for(const [width,height] of [[1440,900],[390,844],[320,780]]){
  await page.setViewportSize({width,height});
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
  await rows.last().scrollIntoViewIfNeeded();await page.screenshot({path:testInfo.outputPath('Saved-proposals-'+width+'.png')});
 }
 const title=await rows.last().locator('.proposal-list-name').textContent();
 await rows.last().click();await expect(page.locator('#notebook-workspace .nb-full-title')).toHaveText(title);
 await page.locator('#notebook-workspace').getByRole('button',{name:'← Propose a scheme',exact:true}).click();
 await expect(rows).toHaveCount(27);
});

test('review proposals keep their queue context after bounty and note readers',async({page,browser,baseURL},testInfo)=>{
 test.setTimeout(120000);await useDataSaver(page);await signIn(page,'discoverydesktop');
 const notes=await newNotes(page,27,'general_proposal'),reviewer=await reviewerContext(browser,baseURL);
 try {
  await publishForReview(page,reviewer.page,notes);
  for(const note of notes)await page.evaluate(async note=>api('/api/notebook/research-requests',{
   purpose:'general_proposal',title:note.revisions[0].content.title,question:'Assess this exact synthetic note.',
   sources:[{note_id:note.id,revision:note.revision,content_sha256:note.content_sha256}],idempotency_key:crypto.randomUUID()}),note);
  const bounty=await page.evaluate(async()=>{
   const {policy}=await api('/api/me/bounty-allowance');return (await api('/api/bounties/proposals',{
    terms:{title:'Disposable review-context bounty',summary:'A local navigation fixture.',background_tags:['theory'],scope:4,
     completion_criteria:'Inspect the saved synthetic result.',verification_plan:'Independent inspection of exact evidence.',source_notes:[]},
    policy_id:policy.id,confirm_cost_units:1,idempotency_key:crypto.randomUUID()})).bounty;
  });
  const r=reviewer.page,workspace=r.locator('#review-notebook-workspace');
  await r.goto('/#reviews?section=bounties&bounty='+bounty.id);
  await expect(workspace.locator('.bty-reader-back')).toHaveText('← Bounty reviews');
  await r.locator('#review-nav-proposals').click();
  const list=r.locator('#review-changes-list'),pages=r.locator('#review-changes-pages');
  await expect(list.locator('.proposal-list-entry')).toHaveCount(25);
  await pages.getByRole('button',{name:'Next page',exact:true}).click();await expect(pages).toContainText('Page 2');
  const first=list.locator('.proposal-list-entry').first(),href=await first.getAttribute('href');
  for(const [width,height] of [[1440,900],[390,844],[320,780]]){
   await r.setViewportSize({width,height});expect(await r.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
   await first.scrollIntoViewIfNeeded();await r.screenshot({path:testInfo.outputPath('Review-queue-'+width+'.png')});
  }
  await first.click();await expect(r).toHaveURL(new RegExp(href.replace(/[.*+?^${}()|[\]\\]/g,'\\$&')+'$'));
  await expect(workspace.locator('.bty-reader-back:visible')).toHaveCount(0);
  await expect(workspace.locator('.nb-back:visible')).toHaveText('← Proposals');
  await workspace.locator('[name="assessment-findings"]').fill('Retain this unfinished review while I read the exact source.');
  await workspace.getByRole('link',{name:'Open submitted note',exact:true}).click();
  await expect(r.locator('#notebook-workspace .nb-full-title')).toBeVisible();
  await r.goBack();await expect(workspace.locator('[name="assessment-findings"]')).toHaveValue('Retain this unfinished review while I read the exact source.');
  await workspace.locator('.nb-back:visible').click();
  await expect(pages).toContainText('Page 2');await expect(first).toHaveAttribute('href',href);
 } finally {await reviewer.context.close();}
});
