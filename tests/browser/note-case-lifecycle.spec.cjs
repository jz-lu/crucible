const {test, expect, openReview, signIn} = require('./helpers.cjs');

for (const width of [1440,390,320]) test(`proposal edits, acceptance and history keep exact public versions at ${width}px`, async ({page,browser,baseURL}, testInfo) => {
  await page.setViewportSize({width,height:1000}); await signIn(page,'alice');
  const context=await browser.newContext({baseURL,viewport:{width,height:1000}});
  await context.route('**/*', route => new URL(route.request().url()).origin===new URL(baseURL).origin ? route.continue() : route.abort());
  try {
    const reviewer=await context.newPage();await signIn(reviewer,'queuereviewer');
    const first=await page.evaluate(async()=>{
      const note=(await api('/api/notebook/notes',{idempotency_key:crypto.randomUUID(),content:{
        title:'Revision history for a small proposal',body:'First public plan.',claim:'',conditions:'',tags:['ai-written'],
        extensions:{note_type:'proposal',proposal_kind:'general_proposal'}}})).note;
      return (await api('/api/notebook/notes/'+note.id+'/publish-and-submit',{
        revision:note.revision,content_sha256:note.content_sha256,idempotency_key:crypto.randomUUID()})).note;
    });
    const publish=note=>reviewer.evaluate(async n=>api('/api/notebook/notes/'+n.id+'/publication-reviews',{
      revision:n.revision,content_sha256:n.content_sha256,idempotency_key:crypto.randomUUID(),decision:'approved',reason:'Synthetic publication screen.'}),note);
    await publish(first);
    const oldId=first.revisions.at(-1).requests[0].id;
    await reviewer.evaluate(async id=>{
      const packet=(await api('/api/notebook/research-requests/'+id)).request;
      await api('/api/notebook/research-requests/'+id+'/assessments',{
        packet_sha256:packet.packet_sha256,idempotency_key:crypto.randomUUID(),outcome:'changes_requested',
        checks:{sources:'not_checked',mathematics:'not_checked',reproduction:'not_checked'},
        findings:'Clarify the plan before implementation.',limitations:'Synthetic workflow check.'});
    },oldId);
    await page.goto('/#notebook?note='+first.id);
    const reader=page.locator('#notebook-workspace [data-nb="full"]'), dialog=page.locator('#notebook-workspace dialog[data-nb="dialog"]');
    await reader.getByRole('button',{name:'Reviews',exact:true}).click();
    await page.screenshot({path:testInfo.outputPath('author-changes-requested.png'),fullPage:true});
    await reader.getByRole('link',{name:'Review & feedback',exact:true}).click();
    await expect(page.locator('#notebook-workspace')).toContainText('Clarify the plan before implementation.');
    await page.screenshot({path:testInfo.outputPath('author-review-feedback.png'),fullPage:true});
    await page.goBack();await expect(reader.locator('.nb-full-title')).toHaveText('Revision history for a small proposal');
    const saveDraft=async text=>{
      await reader.getByRole('button',{name:'Edit',exact:true}).click();
      await expect(dialog.locator('[name="proposal"], [name="proposal-scheme"]')).toHaveCount(0);
      await dialog.locator('[name="body"]').fill(text);
      const saved=page.waitForResponse(r=>r.request().method()==='POST'&&new URL(r.url()).pathname==='/api/notebook/notes/'+first.id+'/revisions');
      await dialog.getByRole('button',{name:'Save proposal draft',exact:true}).click();
      const response=await saved;expect(response.status()).toBe(200);await expect(dialog).toBeHidden();return(await response.json()).note;
    };
    const second=await saveDraft('Second public plan, with the requested clarification.');
    await reader.getByRole('button',{name:'Publish and submit proposal',exact:true}).click();
    const submitted=page.waitForResponse(r=>r.request().method()==='POST'&&new URL(r.url()).pathname==='/api/notebook/notes/'+first.id+'/publish-and-submit');
    await dialog.getByRole('button',{name:'Publish and submit proposal',exact:true}).click();
    const response=await submitted;expect(response.status()).toBe(200);
    const current=(await response.json()).note, newId=current.revisions.at(-1).requests[0].id;
    expect(newId).not.toBe(oldId);await publish(second);await page.reload();
    await saveDraft('Private idea saved while the reviewer is deciding.');
    await reviewer.goto('/#reviews?section=proposals&research_request='+newId);
    const review=reviewer.locator('#review-notebook-workspace');
    await openReview(reviewer);
    await review.locator('[name="assessment-findings"]').fill('Accept the clarified second plan.');
    await review.locator('[name="assessment-outcome"]').selectOption('recommend');
    await review.getByRole('button',{name:'Save review',exact:true}).click();
    await expect(review.getByRole('button',{name:'Mark implemented',exact:true})).toBeVisible();
    await page.reload();
    await expect(reader).toContainText('An earlier version of this proposal was accepted.');
    await expect(reader.getByRole('button',{name:'Edit',exact:true})).toHaveCount(0);
    await expect(reader.getByRole('button',{name:'Publish',exact:true})).toHaveCount(0);
    await reader.getByRole('button',{name:'History',exact:true}).click();
    await expect(dialog).toHaveAttribute('aria-label','Version history');
    await expect(dialog.locator('.nb-history-row')).toHaveCount(3);
    await expect(dialog.locator('.nb-history-row').filter({hasText:'Revision 3'})).toContainText('Private');
    await expect(dialog.locator('.nb-history-row').filter({hasText:'Revision 2'})).toContainText('Published');
    expect(await dialog.evaluate(el=>el.scrollWidth<=el.clientWidth)).toBe(true);
    await page.screenshot({path:testInfo.outputPath('exact-version-history.png')});
    await dialog.locator('.nb-history-row').filter({hasText:'Revision 2'}).click();
    await expect(reader).toContainText('Second public plan, with the requested clarification.');
    await expect(reader).not.toContainText('Private idea saved');
    await reader.getByRole('button',{name:'History',exact:true}).click();
    await dialog.locator('.nb-history-row').filter({hasText:'Revision 1'}).click();
    await expect(reader).toContainText('First public plan.');
    const privacy=await reviewer.evaluate(async id=>({
      old:(await fetch('/api/notebook/notes/'+id+'?revision=1',{cache:'no-store',redirect:'error'})).status,
      draft:(await fetch('/api/notebook/notes/'+id+'?revision=3',{cache:'no-store',redirect:'error'})).status}),first.id);
    expect(privacy).toEqual({old:200,draft:404});
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
    await page.screenshot({path:testInfo.outputPath('historical-proposal-reader.png'),fullPage:true});
  } finally {await context.close();}
});
