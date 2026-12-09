const {test,expect,signIn,notebookReady,gate}=require('./helpers.cjs');
const {randomUUID}=require('node:crypto');

for(const width of [1440,390,320])test('reviewer flags, suspends and restores a participant at '+width+'px',async({page},info)=>{
  await page.setViewportSize({width,height:1000});await signIn(page,'queuereviewer');
  const origin=new URL(page.url()).origin;
  const context=await page.context().browser().newContext({baseURL:origin,viewport:{width,height:1000},serviceWorkers:'block'});
  const external=[],errors=[];await context.route('**/*',route=>{if(new URL(route.request().url()).origin===origin)return route.continue();external.push(route.request().url());return route.abort();});
  const member=await context.newPage();member.on('pageerror',error=>errors.push(error.message));
  const sessionArrived=gate(),releaseSession=gate(),failures=[];
  let memberId=null,modifiedAccount=false;
  try{
    await signIn(member,'bob');await notebookReady(member,'bob');expect((await member.request.get(origin+'/api/notebook/notes')).status()).toBe(200);
    memberId=(await (await member.request.get(origin+'/api/session')).json()).user.id;
    // Reproduce an in-flight browser access check across suspension. Fetch its
    // real response only after suspension, without racing the shell's reload.
    let heldSession=false;
    await member.route('**/api/session',async route=>{
      if(heldSession)return route.continue();
      heldSession=true;sessionArrived.resolve();await releaseSession.promise;await route.continue();
    });
    await member.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')));await sessionArrived.promise;
    await page.goto('/#reviews?section=accounts&q=browser_bob');
    const card=page.locator('.moderation-account').filter({hasText:'@browser_bob'});
    await expect(card.locator('.moderation-username')).toHaveAttribute('href','#person/browser_bob');
    await expect(card.getByRole('link',{name:'View profile',exact:true})).toHaveCount(0);
    await expect(card.locator('.moderation-badges')).toContainText('Active');await expect(card.locator('.moderation-badges')).not.toContainText('Beta');
    const beforeResponse=await page.request.get(origin+'/api/access/accounts/'+memberId);expect(beforeResponse.status()).toBe(200);
    expect((await beforeResponse.json()).account).toMatchObject({id:memberId,handle:'browser_bob',suspended:false,flagged:false});
    modifiedAccount=true;await card.getByRole('button',{name:'Flag account',exact:true}).click();
    await expect(card.getByRole('button',{name:'Clear flag',exact:true})).toHaveAttribute('aria-pressed','true');
    await expect(page.locator('#moderation-status')).toBeEmpty();
    await expect(card.locator('textarea')).toHaveCount(0);
    const note='Synthetic test suspension';
    expect((await member.request.get(origin+'/api/access/accounts')).status()).toBe(403);
    await card.getByRole('button',{name:'Suspend account',exact:true}).click();await card.getByLabel('Reason for suspension (required)').fill('Synthetic test suspension');
    await card.getByRole('button',{name:'Confirm suspension',exact:true}).click();await expect(card).toContainText('Suspended');
    expect((await page.evaluate(()=>api('/api/people?limit=100&include_records=false'))).people.some(person=>person.handle==='browser_bob')).toBe(false);
    expect((await member.request.get(origin+'/api/notebook/notes')).status()).toBe(401);
    // Access denial deliberately replaces the protected shell. Let that
    // navigation finish before testing a separate participant-initiated reload.
    const deniedShellLoaded=member.waitForEvent('load');releaseSession.resolve();await deniedShellLoaded;
    await expect(member.locator('#access-workspace')).toBeVisible();await expect(member.locator('#account-handle')).toBeHidden();
    await member.reload();await expect(member.locator('#access-workspace')).toBeVisible();await expect(member.locator('#account-handle')).toBeHidden();
    await page.screenshot({path:info.outputPath('suspended-account.png'),fullPage:true});
    await card.getByRole('button',{name:'Restore access',exact:true}).click();await card.getByRole('button',{name:'Confirm restoration',exact:true}).click();
    await expect(page.locator('#moderation-status')).toContainText('Suspension removed');
    expect((await page.evaluate(()=>api('/api/people?limit=100&include_records=false'))).people.some(person=>person.handle==='browser_bob')).toBe(true);
    expect((await member.request.get(origin+'/api/notebook/notes')).status()).toBe(401);
    await signIn(member,'bob');expect((await member.request.get(origin+'/api/notebook/notes')).status()).toBe(200);
    await card.getByRole('button',{name:'Clear flag',exact:true}).click();
    await expect(card.getByRole('button',{name:'Flag account',exact:true})).toHaveAttribute('aria-pressed','false');
    await expect(page.locator('#moderation-status')).toBeEmpty();
    await card.getByRole('button',{name:'Show moderation history',exact:true}).click();await expect(card.locator('.moderation-history')).toContainText(note);
    await expect(card.getByRole('button',{name:'Hide moderation history',exact:true})).toHaveAttribute('aria-expanded','true');
    await card.getByRole('button',{name:'Hide moderation history',exact:true}).click();await expect(card.locator('.moderation-history')).toBeHidden();
    await card.getByRole('button',{name:'Show moderation history',exact:true}).click();await expect(card.locator('.moderation-history')).toBeVisible();
    await page.screenshot({path:info.outputPath('account-history.png'),fullPage:true});
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
    expect(errors).toEqual([]);expect(external).toEqual([]);
  }catch(error){failures.push(error);}
  finally{
    releaseSession.resolve();
    // A failed assertion must not leave this shared synthetic actor suspended
    // or flagged for later journeys. Use the same authorized moderation API.
    try{
      if(modifiedAccount){
        const session=await (await page.request.get(origin+'/api/session')).json();
        const response=await page.request.get(origin+'/api/access/accounts/'+memberId);expect(response.status()).toBe(200);
        const account=(await response.json()).account;expect(account.handle).toBe('browser_bob');
        for(const action of [account.suspended?'restore':null,account.flagged?'clear_flag':null].filter(Boolean)){
          const cleanup=await page.request.post(origin+'/api/access/accounts/'+memberId+'/moderation',{
            headers:{Origin:origin,'x-csrf-token':session.csrf_token},data:{request_id:randomUUID(),action},
          });
          expect(cleanup.status(),'synthetic account cleanup: '+action).toBe(200);
        }
      }
    }catch(error){failures.push(error);}
    try{await context.close();}catch(error){failures.push(error);}
  }
  if(failures.length===1)throw failures[0];
  if(failures.length>1)throw new AggregateError(failures,failures.map(error=>error.stack||String(error)).join('\n\n'));
});


test('reviewer-only access has three tabs and no admin queue or moderation authority',async({page})=>{
  await signIn(page,'reviewonly');await page.goto('/#reviews?section=flagged');
  await expect(page.locator('#review-navigation a:visible')).toHaveText(['Notes','Proposals','Bounties']);
  await expect(page.locator('#review-account-back')).toHaveCount(0);
  const session=await (await page.request.get('/api/session')).json();
  expect(session.capabilities.review_protocol_proposals).toBe(true);
  expect(session.capabilities.manage_beta_access).toBe(false);
  for(const path of ['/api/access/accounts','/api/access/invitations','/api/access/join-requests'])expect((await page.request.get(path)).status()).toBe(403);
  await page.goto('/#reviews?section=accounts');await expect(page.locator('#moderation-accounts-panel')).toBeHidden();
  await expect(page.locator('#review-access-message')).toBeVisible();
});

for(const width of [1440,390,320])test('Review center title aligns with Schemes and Bounties at '+width+'px',async({page},info)=>{
  await page.setViewportSize({width,height:1000});await signIn(page,'queuereviewer');
  await page.goto('/#reviews?section=accounts');await expect(page.locator('#review-title')).toBeVisible();
  const review=await page.locator('#review-title').boundingBox();
  const selected=page.locator('#moderation-accounts-tab');
  expect(await selected.evaluate(el=>getComputedStyle(el).backgroundColor)).toBe('rgba(0, 0, 0, 0)');
  expect(await selected.evaluate(el=>getComputedStyle(el).borderBottomColor)).not.toBe('rgba(0, 0, 0, 0)');
  await page.screenshot({path:info.outputPath('review-center-heading.png'),fullPage:true});
  await page.goto('/#challenge');await expect(page.locator('#catalogue-title')).toBeVisible();
  const schemes=await page.locator('#catalogue-title').boundingBox();
  expect(Math.abs(review.x-schemes.x)).toBeLessThan(1);expect(Math.abs(review.y-schemes.y)).toBeLessThan(1);
  // The inert loading frame deliberately shares the heading's layout. Measure
  // the mounted workspace, whose heading survives the completed lazy mount.
  await page.goto('/#bounties');const heading=page.locator('#notebook-workspace [data-bounty-workspace] .bty-title-row > h1');await expect(heading).toBeVisible();
  const bounties=await heading.boundingBox();
  expect(Math.abs(review.x-bounties.x)).toBeLessThan(1);expect(Math.abs(review.y-bounties.y)).toBeLessThan(1);
});
for(const width of [1440,390,320])test('Accounts lists ten per page with Search next to username at '+width+'px',async({page},info)=>{
  await page.setViewportSize({width,height:1000});await signIn(page,'queuereviewer');await page.goto('/#reviews?section=accounts');
  await expect(page.locator('.moderation-account')).toHaveCount(10);await expect(page.locator('#moderation-page')).toContainText('Page 1 of');
  const input=await page.locator('#moderation-search').boundingBox(),button=await page.locator('#moderation-search-form').getByRole('button',{name:'Search',exact:true}).boundingBox();
  expect(button.x).toBeGreaterThanOrEqual(input.x+input.width);expect(Math.abs(button.y+button.height/2-input.y-input.height/2)).toBeLessThan(1);
  const first=await page.locator('.moderation-username').first().textContent();await page.locator('#moderation-next').click();
  await expect(page.locator('#moderation-page')).toContainText('Page 2 of');expect(await page.locator('.moderation-account').count()).toBeLessThanOrEqual(10);
  await page.locator('#moderation-previous').click();await expect(page.locator('#moderation-page')).toContainText('Page 1 of');
  await expect(page.locator('.moderation-username').first()).toHaveText(first);await expect(page.locator('.moderation-badge.is-beta')).toHaveCount(0);
  await page.screenshot({path:info.outputPath('account-pagination.png'),fullPage:true});
});
