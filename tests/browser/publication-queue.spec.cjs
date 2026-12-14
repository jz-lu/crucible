const {test, expect, openReview, closeReview, signIn, holdResponse, useDataSaver} = require('./helpers.cjs');

async function pendingNote(browser,baseURL,title) {
  const context=await browser.newContext({baseURL});
  await context.route('**/*',route=>new URL(route.request().url()).origin===new URL(baseURL).origin?route.continue():route.abort());
  try {
    const author=await context.newPage();await signIn(author,'queueauthor');
    return await author.evaluate(async title=>{
      const note=(await api('/api/notebook/notes',{idempotency_key:crypto.randomUUID(),content:{title,claim:'Disposable browser workflow check.',conditions:'No scientific claim.',body:'Synthetic publication review evidence.',tags:['fixture']}})).note;
      return (await api('/api/notebook/notes/'+note.id+'/publication-requests',{revision:note.revision,content_sha256:note.content_sha256,idempotency_key:crypto.randomUUID()})).note;
    },title);
  }finally{await context.close();}
}

test('reviewer can return an exact note and flag its author internally',async({page,browser,baseURL},testInfo)=>{
  const note=await pendingNote(browser,baseURL,'Synthetic returned note with an internal flag');
  await useDataSaver(page);await page.goto('/#home');await signIn(page,'queuereviewer',{navigate:false});
  await page.goto('/#reviews?section=flagged&note='+note.id+'&revision='+note.revision);
  const reader=page.locator('#review-notebook-workspace [data-nb="full"]:visible');
  await openReview(page);
  await expect(reader.locator('.nb-review-flag-option')).toBeHidden();
  await expect(reader.getByText('Internal only; this does not suspend access.',{exact:true})).toBeHidden();
  await reader.locator('[name="decision"]').selectOption('changes_requested');
  await reader.locator('[name="flag_author"]').check();
  await reader.locator('[name="decision"]').selectOption('approved');
  await expect(reader.locator('.nb-review-flag-option')).toBeHidden();
  await expect(reader.locator('[name="flag_author"]')).not.toBeChecked();
  await reader.locator('[name="decision"]').selectOption('changes_requested');
  await reader.locator('[name="flag_author"]').check();
  await expect(reader.locator('[name="flag_reason"]')).toHaveCount(0);
  await expect(reader).toContainText('Internal only; this does not suspend access.');
  await reader.locator('[name="reason"]').fill('Synthetic browser check: remove the operative review-bypass request.');
  const receipt=page.waitForResponse(r=>new URL(r.url()).pathname.endsWith('/publication-reviews')&&r.request().method()==='POST');
  await reader.getByRole('button',{name:'Record publication decision',exact:true}).click();
  const saved=await receipt;expect(saved.ok()).toBe(true);
  const result=(await saved.json()).note;
  expect(result.publication_status).toBe('changes_requested');expect(result.author_flagged).toBe(true);
  await expect(reader.locator('.nb-author-flag')).toHaveText('Flagged');
  await expect(reader.locator('.nb-publication-review')).toHaveCount(0);
  await page.screenshot({path:testInfo.outputPath('reviewer-internal-flag.png'),fullPage:true});
  await page.goto('/#reviews?section=accounts&q='+encodeURIComponent(result.owner.handle));
  const card=page.locator('.moderation-account').filter({hasText:'@'+result.owner.handle});
  await expect(card.getByRole('button',{name:'Clear flag',exact:true})).toHaveAttribute('aria-pressed','true');
  await card.getByRole('button',{name:'Show moderation history',exact:true}).click();
  await expect(card.locator('.moderation-history')).toContainText('Flagged by browser_queuereviewer');
  await card.getByRole('button',{name:'Clear flag',exact:true}).click();
  await expect(card.getByRole('button',{name:'Flag account',exact:true})).toHaveAttribute('aria-pressed','false');
  await expect(page.locator('#moderation-status')).toBeEmpty();
  await page.goto('/#reviews?section=flagged&note='+note.id+'&revision='+note.revision);
  await expect(reader.locator('.nb-author-flag')).toHaveCount(0);
  await expect(reader).toContainText('Synthetic browser check: remove the operative review-bypass request.');
});

for(const width of [1440,390,320])test(`Notes keeps two compact review queues without completed-history or tag filters at ${width}px`,async({page,browser,baseURL},testInfo)=>{
  const note=await pendingNote(browser,baseURL,'Synthetic returned queue example '+width);
  await page.setViewportSize({width,height:1000});await useDataSaver(page);
  await page.goto('/#home');await signIn(page,'queuereviewer',{navigate:false});
  // This scenario owns its returned fixture; it must work alone or on any shard.
  const returnedFixture=await page.evaluate(async note=>{
    const sessionResponse=await fetch('/api/session',{cache:'no-store'});
    if(!sessionResponse.ok)throw new Error('Fixture session unavailable');
    const session=await sessionResponse.json();
    const revision=note.revisions.find(item=>item.revision===note.revision);
    const response=await fetch('/api/notebook/notes/'+note.id+'/publication-reviews',{
      method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':session.csrf_token},
      body:JSON.stringify({revision:note.revision,content_sha256:revision.content_sha256,
        decision:'changes_requested',reason:'Synthetic layout fixture: explain the argument more clearly.',idempotency_key:crypto.randomUUID()})});
    return response.status;
  },note);
  expect(returnedFixture).toBe(200);
  await page.goto('/#reviews?section=flagged');
  await expect(page.locator('#review-navigation > a:visible')).toHaveText(['Notes','Proposals','Bounties','Join requests','Invitations','Accounts']);
  await expect(page.locator('#review-context')).toBeHidden();
  const root=page.locator('#review-notebook-workspace'),groups=root.locator('[data-review-group]');
  await expect(groups).toHaveCount(3);
  const manual=root.locator('[data-review-group="attention"]'),returned=root.locator('[data-review-group="returned"]'),reviewed=root.locator('[data-review-group="published"]');
  await expect(root.locator('[data-review-filter],[data-review-tag]')).toHaveCount(0);
  await expect(root.locator('.nb-review-queues a')).toHaveText(['Awaiting review','Returned to authors']);
  await expect(manual).toBeVisible();await expect(returned).toBeHidden();await expect(reviewed).toBeHidden();
  await root.getByRole('link',{name:'Returned to authors',exact:true}).click();
  await expect(returned).toBeVisible();await expect(manual).toBeHidden();await expect(reviewed).toBeHidden();
  await expect(returned.locator('.nb-review-tag-status').first()).toHaveClass(/nb-review-tag-amber/);
  await page.screenshot({path:testInfo.outputPath('notes-review-sections-'+width+'.png'),fullPage:true});
  await root.getByRole('link',{name:'Awaiting review',exact:true}).click();await expect(returned).toBeHidden();await expect(manual).toBeVisible();await expect(reviewed).toBeHidden();
  await expect(root.getByText('Select a section to view notes.',{exact:true})).toHaveCount(0);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
});

for (const [width,category,label] of [[1440,'spam','Possible spam or off-topic content'],[390,'privacy_or_credentials','Possible private information or credentials']]) {
  test(`automatic returns show a read-only reviewer alert at ${width}px`,async({page},testInfo)=>{
    await page.setViewportSize({width,height:1000});await useDataSaver(page);
    await page.goto('/#home');await signIn(page,'queuereviewer',{navigate:false});
    const response=await page.request.get('/api/notebook/review-queue?summary=true');
    expect(response.ok()).toBe(true);const saved=(await response.json()).notes[0];
    const decorate=(note,full)=>{
      const revision=note.revisions.find(row=>row.revision===saved.revision);
      note.can_review=false;note.can_moderate=true;
      note.publication_status=revision.publication_status='changes_requested';
      revision.publication.decision_source='automated';
      revision.content.tags=['ai-written',...revision.content.tags.filter(tag=>tag!=='ai-written')];
      revision.publication.screening={revision:revision.revision,content_sha256:revision.content_sha256,
        status:'changes_requested',attention_reason:'returned_to_author',verification:'summary_only',categories:[{code:category,count:1}],
        ...(full?{reviewer:{outcome:'human_review_needed',concerns:[{category,field_label:'Body',field_id:'f00003',line_start:1,line_end:1,
          explanation:'Synthetic reviewer delivery finding.',next_step:'Check the cited passage in context.'}],limitations:[]}}:{})};
    };
    // Rendering-only overlay after real reviewer authorization; worker-to-queue
    // delivery and exact-revision privacy are checked by the API suite.
    await page.route('**/api/notebook/review-queue?*',async route=>{
      const response=await route.fetch();expect(response.ok()).toBe(true);const data=await response.json();
      if(new URL(route.request().url()).searchParams.get('screening')==='returned'){const note=structuredClone(saved);decorate(note,false);data.notes=[note];data.next_after=null;}
      await route.fulfill({response,json:data});
    });
    await page.route('**/api/notebook/notes/'+saved.id+'*',async route=>{
      const response=await route.fetch();expect(response.ok()).toBe(true);const data=await response.json();decorate(data.note,true);
      await route.fulfill({response,json:data});
    });
    await page.goto('/#reviews?section=flagged&note_queue=returned');
    const row=page.locator('#review-notebook-workspace [data-review-group="returned"] .nb-review-entry').filter({hasText:saved.revisions[0].content.title});
    await expect(row.locator('.nb-review-tag-status')).toHaveText('Changes requested');
    await expect(row.locator('.nb-review-tag-category')).toHaveText(category==='spam'?'Spam':'Privacy / credentials');
    await row.getByRole('link',{name:'View feedback',exact:true}).click();
    const reader=page.locator('#review-notebook-workspace [data-nb="full"]:visible');
    await expect(reader.locator('.nb-publication-feedback')).toContainText('Waiting for the author to revise and resubmit.');
    await expect(reader.locator('[data-publication-status="changes_requested"]')).toHaveCount(1);
    const padding=await reader.locator('[data-publication-status="changes_requested"]').evaluate(el=>{const s=getComputedStyle(el);return [s.paddingLeft,s.paddingRight,el.classList.contains('nb-separated-tags')];});
    expect(padding[0]).toBe(padding[1]);expect(padding[2]).toBe(false);
    await expect(reader.getByRole('button',{name:'Edit',exact:true})).toHaveCount(0);
    await expect(reader.locator('.nb-publication')).toHaveCount(0);
    await expect(reader.locator('.nb-publication-review')).toHaveCount(0);
    await reader.locator('.nb-screening > summary').click();
    await expect(reader.locator('.nb-screening')).toContainText(label);
    await expect(reader.locator('.nb-screening')).toContainText('Synthetic reviewer delivery finding.');
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
    await reader.locator('.nb-screening > summary').click();
    await page.screenshot({path:testInfo.outputPath('screening-returned-alert-'+width+'.png'),fullPage:true});
    await reader.locator('.nb-back').click();
    await expect(page).toHaveURL(/note_queue=returned/);
    await expect(page.locator('[data-review-group="returned"]')).toBeVisible();
    await page.unrouteAll({behavior:'wait'});
  });
}

for (const width of [1440,390]) test(`human-attention requests prepare two pages, then only the next page at ${width}px`,async({page},testInfo)=>{
  await page.setViewportSize({width,height:1000});
  const requests=[],queuePath='/api/notebook/review-queue';
  page.on('request',request=>requests.push({url:new URL(request.url()),method:request.method()}));
  const firstResponse=page.waitForResponse(response=>new URL(response.url()).pathname===queuePath&&!new URL(response.url()).searchParams.has('after'));
  const secondResponse=page.waitForResponse(response=>new URL(response.url()).pathname===queuePath&&new URL(response.url()).searchParams.has('after'));
  // Start outside the ordinary notebook. Closing the sign-in dialog over a
  // note title may legitimately warm that note under the stationary pointer;
  // this test measures only the review queue's summary-only preparation.
  await page.goto('/#home');await signIn(page,'queuereviewer',{navigate:false});
  const first=await firstResponse,second=await secondResponse;
  const firstData=await first.json(),secondData=await second.json();
  expect(firstData.notes).toHaveLength(25);expect(secondData.notes).toHaveLength(25);
  for(const response of [first,second]){
    expect(new URL(response.url()).searchParams.get('summary')).toBe('true');
    expect(new URL(response.url()).searchParams.get('screening')).toBe('attention');
  }
  for(const data of [firstData,secondData])expect(data.screening).toBe('attention');
  for(const note of [...firstData.notes,...secondData.notes])expect(note.revisions[0].content.body).toBeUndefined();
  const root=page.locator('#review-notebook-workspace [data-review-group="attention"]'),list=root.locator('[data-nb="list"]');
  await expect(root).not.toBeVisible();await expect(list.locator('.nb-entry')).toHaveCount(0);
  const third=await holdResponse(page,url=>url.pathname===queuePath&&url.searchParams.get('after')===secondData.next_after);
  try{
    await page.evaluate(()=>{location.hash='#reviews?section=publication';});
    await expect(list.locator('.nb-entry')).toHaveCount(25);
    await expect(list).toContainText(firstData.notes[0].revisions[0].content.title);
    await expect(list).not.toHaveAttribute('aria-busy','true');
    expect(requests.filter(request=>request.url.pathname===queuePath&&request.url.searchParams.get('screening')==='attention')).toHaveLength(2);
    await root.getByRole('button',{name:'Next page',exact:true}).click();
    await expect(list).toContainText(secondData.notes[0].revisions[0].content.title);
    await expect(list.locator('.nb-entry')).toHaveCount(25);
    await expect(list).not.toHaveAttribute('aria-busy','true');
    const thirdResponse=await third.arrived,thirdData=await thirdResponse.json();
    expect(thirdData.notes.length).toBeGreaterThan(0);expect(thirdData.notes.length).toBeLessThan(25);
    expect(thirdData.next_after).toBeNull();
    expect(requests.filter(request=>request.url.pathname===queuePath&&request.url.searchParams.get('screening')==='attention')).toHaveLength(3);
    expect(requests.filter(request=>request.url.pathname.startsWith('/api/notebook/notes/'))).toHaveLength(0);
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
    await page.screenshot({path:testInfo.outputPath('publication-queue-prepared-page.png'),fullPage:true});
    // A click while the speculative next read is pending joins the same GET.
    await root.getByRole('button',{name:'Next page',exact:true}).click();
    third.release();await third.delivered;
    // Other browser journeys may have added legitimate pending requests to the
    // shared disposable server. Verify the exact authorized response, not a
    // fixed corpus total that is true only when this file runs in isolation.
    await expect(list.locator('.nb-entry')).toHaveCount(thirdData.notes.length);
    for(const note of thirdData.notes)await expect(list).toContainText(note.revisions[0].content.title);
    await expect(list).not.toHaveAttribute('aria-busy','true');
    expect(requests.filter(request=>request.url.pathname===queuePath&&request.url.searchParams.get('screening')==='attention')).toHaveLength(3);
    expect(requests.filter(request=>request.method!=='GET').map(request=>request.url.pathname)).toEqual(['/api/auth/login']);
  }finally{third.release();await third.remove();}
});

for (const width of [1440,390]) test(`human-attention requests retain cached summaries and refresh exact review readers at ${width}px`,async({page},testInfo)=>{
  await page.setViewportSize({width,height:1000});
  await useDataSaver(page); // Deliberately exercise cold reads and ordinary refreshes.
  const requests=[];
  page.on('request',request=>requests.push({url:new URL(request.url()),method:request.method()}));
  await signIn(page,'queuereviewer');
  const firstResponse=page.waitForResponse(response=>new URL(response.url()).pathname==='/api/notebook/review-queue'&&new URL(response.url()).searchParams.get('screening')==='attention');
  await page.evaluate(()=>{location.hash='#reviews?section=publication';});
  const response=await firstResponse, data=await response.json();
  expect(response.status()).toBe(200);
  expect(new URL(response.url()).searchParams.get('summary')).toBe('true');
  expect(new URL(response.url()).searchParams.get('screening')).toBe('attention');
  expect(data.screening).toBe('attention');
  const candidate=data.notes.find(note=>note.revisions[0].content.title==='Queueauthor browser-only private note');
  expect(candidate).toBeTruthy();expect(candidate.revisions[0].summary).toBe(true);
  expect(candidate.revisions[0].content.body).toBeUndefined();
  const root=page.locator('#review-notebook-workspace [data-review-group="attention"]'),list=root.locator('[data-nb="list"]');
  const row=list.locator('.nb-entry').filter({hasText:'Queueauthor browser-only private note'});
  await expect(row).toBeVisible();
  await expect(row.getByRole('link',{name:'Review note',exact:true})).toBeVisible();
  await row.evaluate(element=>{window.queueRowForTest=element;});
  expect(requests.filter(request=>request.url.pathname==='/api/notebook/notes/'+candidate.id)).toHaveLength(0);
  const holds=[];
  const holdQueue=async()=>{
    const hold=await holdResponse(page,url=>url.pathname==='/api/notebook/review-queue'&&url.searchParams.get('summary')==='true'&&url.searchParams.get('screening')==='attention');
    holds.push(hold);return hold;
  };
  const holdReader=async()=>{
    const hold=await holdResponse(page,url=>url.pathname==='/api/notebook/notes/'+candidate.id&&url.searchParams.get('revision')===String(candidate.revision));
    holds.push(hold);return hold;
  };
  try{
    await page.evaluate(()=>{location.hash='#about';});await expect(page.locator('#about-workspace')).toBeVisible();
    const refresh=await holdQueue();await page.evaluate(()=>{location.hash='#reviews?section=publication';});
    await refresh.arrived;
    await expect(row).toBeVisible();await expect(list).toHaveAttribute('aria-busy','true');
    expect(await row.evaluate(element=>element===window.queueRowForTest)).toBe(true);
    await expect(row.locator('.nb-review-entry-meta')).toBeVisible();await expect(list.locator('.nb-reading')).toHaveCount(0);
    await row.locator('.nb-title').focus();
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
    await page.screenshot({path:testInfo.outputPath('publication-queue-held-refresh.png'),fullPage:true});
    refresh.release();await refresh.delivered;await refresh.remove();
    await expect(list).not.toHaveAttribute('aria-busy','true');
    expect(await row.evaluate(element=>element===window.queueRowForTest)).toBe(true);
    await expect(row.locator('.nb-title')).toBeFocused();

    for(let visit=0;visit<2;visit++){
      const reader=await holdReader();await row.getByRole('link',{name:'Review note',exact:true}).click();
      await reader.arrived;
      const full=root.locator('[data-nb="full"]');await expect(full).toBeVisible();
      await expect(full.locator('.nb-publication-review')).toHaveCount(0);
      await expect(full).not.toContainText('QUEUEAUTHOR_PRIVATE_BROWSER_BODY');
      expect(requests.filter(request=>request.url.pathname==='/api/notebook/notes/'+candidate.id&&request.method==='GET')).toHaveLength(visit+1);
      reader.release();await reader.delivered;await reader.remove();
      await expect(full.locator('.nb-reader-header')).toBeVisible();
      await expect(full.locator('.nb-readable-view > .nb-body')).toBeVisible();
      await expect(full.locator('.nb-readable-view > .nb-body')).toContainText('QUEUEAUTHOR_PRIVATE_BROWSER_BODY');
      await full.getByRole('button',{name:'Research details',exact:true}).click();
      await expect(full.locator('.nb-readable-unavailable')).toHaveText('No separate research details have been added.');
      await full.getByRole('button',{name:'Human Explanation',exact:true}).click();
      await expect(full.locator('.nb-readable-view > .nb-body')).toBeVisible();
      await openReview(page);
      await expect(full.locator('.nb-publication-review')).toBeVisible();
      const choice = await full.locator('[name="decision"]').boundingBox();
      const reason = await full.locator('[name="reason"]').boundingBox();
      expect(reason.y).toBeGreaterThanOrEqual(choice.y + choice.height);
      expect(reason.width).toBeGreaterThanOrEqual(choice.width - 2);
      if(visit===0){
        await full.locator('[name="decision"]').selectOption('changes_requested');
        await full.locator('[name="reason"]').fill('Browser fixture: check the exact attribution before publication.');
      }else{
        await expect(full.locator('[name="decision"]')).toHaveValue('changes_requested');
        await expect(full.locator('[name="reason"]')).toHaveValue('Browser fixture: check the exact attribution before publication.');
        await expect(full.getByRole('button',{name:'Record publication decision',exact:true})).toBeEnabled();
      }
      await closeReview(page);
      const returning=await holdQueue();await full.getByRole('button',{name:'← Notes',exact:true}).click();
      await returning.arrived;
      await expect(row).toBeVisible();await expect(list.locator('.nb-reading')).toHaveCount(0);
      expect(await row.evaluate(element=>element===window.queueRowForTest)).toBe(true);
      await expect(full).not.toBeVisible();
      returning.release();await returning.delivered;await returning.remove();
      await expect(list).not.toHaveAttribute('aria-busy','true');
    }
    expect(requests.filter(request=>request.method!=='GET').map(request=>request.url.pathname)).toEqual(['/api/auth/login']);
  }finally{
    for(const hold of holds)hold.release();
    for(const hold of holds)await hold.remove();
  }
});

for(const width of [1440,390])test(`review draft survives refresh and preserves a legacy private flag reason at ${width}px`,async({page,browser,baseURL},testInfo)=>{
  const note=await pendingNote(browser,baseURL,'Synthetic saved review draft '+width);
  await page.setViewportSize({width,height:1000});await useDataSaver(page);await page.goto('/#home');await signIn(page,'queuereviewer',{navigate:false});
  await page.goto('/#reviews?section=flagged&note='+note.id+'&revision='+note.revision);
  const reader=page.locator('#review-notebook-workspace [data-nb="full"]:visible'),form=reader.locator('.nb-publication-review');
  await openReview(page);
  await expect(form.locator('[name="decision"]')).toHaveValue('');await expect(form.locator('[name="decision"]')).toHaveAttribute('required','');
  await expect(reader.locator('.nb-note-status .nb-owner')).toHaveCount(0);
  await form.locator('[name="decision"]').selectOption('declined');await form.locator('[name="flag_author"]').check();
  await expect(form.locator('[name="flag_reason"]')).toHaveCount(0);
  const internal='PRIVATE_BROWSER_FLAG_'+width,feedback='Browser reviewer feedback '+width;await form.locator('[name="reason"]').fill(feedback);
  const saved=page.waitForResponse(r=>new URL(r.url()).pathname.endsWith('/publication-review-draft')&&r.request().method()==='PUT');
  await form.getByRole('button',{name:'Save review draft',exact:true}).click();const receipt=await saved;expect(receipt.ok()).toBe(true);await expect(form).toContainText('Review draft saved.');
  // Simulate a retained draft from before the text field was removed. The new
  // checkbox-only UI must preserve that private history through completion.
  const draft=await receipt.json();
  await page.evaluate(async ({path,body,version,internal})=>api(path,{...body,expected_version:version,idempotency_key:crypto.randomUUID(),flag_reason:internal},{method:'PUT'}),{path:new URL(receipt.url()).pathname,body:receipt.request().postDataJSON(),version:draft.review_draft_version,internal});
  // Another tab has advanced the saved draft. Keep this tab's text available
  // to copy, with a single explicit way to resume the current version.
  const local=feedback+' (unsaved in the first tab)';
  await form.locator('[name="reason"]').fill(local);
  const saveButton=form.getByRole('button',{name:'Save review draft',exact:true});
  const submitButton=form.getByRole('button',{name:'Record publication decision',exact:true});
  const stale=page.waitForResponse(r=>r.status()===409 && /\/publication-review(s|-draft)$/.test(new URL(r.url()).pathname));
  await (width===390 ? saveButton : submitButton).click();
  await stale;
  const recover=form.getByRole('button',{name:'Reload current review',exact:true});
  await expect(recover).toBeVisible();
  await expect(saveButton).toBeHidden();await expect(submitButton).toBeHidden();
  await expect(form.locator('[name="reason"]')).toHaveValue(local);
  await expect(form.locator('[name="reason"]')).toHaveJSProperty('readOnly',true);
  page.once('dialog',dialog=>dialog.dismiss());await recover.click();
  await expect(form.locator('[name="reason"]')).toHaveValue(local);
  page.once('dialog',dialog=>dialog.accept());await recover.click();
  await expect(form.locator('[name="reason"]')).toHaveValue(feedback);
  await page.reload();await openReview(page);await expect(form.locator('[name="decision"]')).toHaveValue('declined');await expect(form.locator('[name="flag_author"]')).toBeChecked();await expect(form.locator('[name="reason"]')).toHaveValue(feedback);
  await page.screenshot({path:testInfo.outputPath('saved-review-draft-'+width+'.png'),fullPage:true});
  const final=page.waitForResponse(r=>new URL(r.url()).pathname.endsWith('/publication-reviews')&&r.request().method()==='POST');
  await form.getByRole('button',{name:'Record publication decision',exact:true}).click();expect((await final).ok()).toBe(true);
  await expect(reader).toContainText('Not accepted');await expect(reader).toContainText(internal);await expect(reader.locator('.nb-publication-review')).toHaveCount(0);
  await page.goto('/#reviews?section=flagged');
  await expect(page.locator('.nb-review-tag-filters')).toHaveCount(0);
  await expect(page.locator('[data-review-group="published"]')).toBeHidden();
  await expect(page.locator('[data-review-group="attention"] [data-note-id="'+note.id+'"]')).toHaveCount(0);
  await page.goto('/#reviews?section=flagged&note='+note.id+'&revision='+note.revision+'&note_queue=published');
  await expect(reader).toContainText(internal);await expect(reader.locator('.nb-publication-review')).toHaveCount(0);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
});

test('a second publication keeps the return to draft control in the mobile review panel',async({page,browser,baseURL})=>{
  const a=await pendingNote(browser,baseURL,'First publication with an unfinished decision');
  const b=await pendingNote(browser,baseURL,'Second publication with separate evidence');
  await page.setViewportSize({width:320,height:640});
  await useDataSaver(page);await page.goto('/#home');await signIn(page,'queuereviewer',{navigate:false});
  const open=async note=>{
    await page.goto('/#reviews?section=flagged&note='+note.id+'&revision='+note.revision);
    await expect(page.locator('#review-notebook-workspace .nb-full-title')).toHaveText(note.revisions[0].content.title);
    return openReview(page);
  };
  const first=await open(a);
  await first.locator('[name="reason"]').fill('Unsent feedback about the first note.');
  await closeReview(page);
  const second=await open(b);
  const resume=second.getByRole('button',{name:'Return to review draft',exact:true});
  await expect(resume).toBeInViewport();
  await resume.click();
  await expect(page.locator('#review-notebook-workspace .nb-full-title')).toHaveText(a.revisions[0].content.title);
  const again=await openReview(page);
  await expect(again.locator('[name="reason"]')).toHaveValue('Unsent feedback about the first note.');
});

test('Notes search finds the exact note before pagination',async({page})=>{
  await useDataSaver(page);await page.goto('/#home');await signIn(page,'queuereviewer',{navigate:false});await page.goto('/#reviews?section=flagged');
  await page.locator('#review-notebook-workspace .nb-review-search input').fill('Queueauthor browser-only private note');
  await expect(page.locator('[data-review-group="attention"] .nb-review-entry')).toHaveCount(1);
  await expect(page.locator('[data-review-group="returned"] .nb-review-entry')).toHaveCount(0);
  await expect(page.locator('[data-review-group="published"] .nb-review-entry')).toHaveCount(0);
});
