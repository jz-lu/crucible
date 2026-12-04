const {test,expect,signIn}=require('./helpers.cjs');

for(const width of [1440,390])test('reviewer flags, suspends and restores a participant at '+width+'px',async({page},info)=>{
  await page.setViewportSize({width,height:1000});await signIn(page,'queuereviewer');
  const origin=new URL(page.url()).origin;
  const context=await page.context().browser().newContext({baseURL:origin,viewport:{width,height:1000},serviceWorkers:'block'});
  const external=[],errors=[];await context.route('**/*',route=>{if(new URL(route.request().url()).origin===origin)return route.continue();external.push(route.request().url());return route.abort();});
  const member=await context.newPage();member.on('pageerror',error=>errors.push(error.message));
  try{
    await signIn(member,'bob');expect((await member.request.get(origin+'/api/notebook/notes')).status()).toBe(200);
    await page.goto('/#reviews?section=accounts&q=browser_bob');
    const card=page.locator('.moderation-account').filter({hasText:'@browser_bob'});
    await expect(card.locator('.moderation-username')).toHaveAttribute('href','#person/browser_bob');
    await expect(card.getByRole('link',{name:'View profile',exact:true})).toHaveCount(0);
    await expect(card.locator('.moderation-badges')).toContainText('Active');await expect(card.locator('.moderation-badges')).not.toContainText('Beta');
    await card.getByRole('button',{name:'Flag account',exact:true}).click();
    const note='Private concern '+width+' <script>shown as text</script>';
    await card.getByLabel('Admin note (required)').fill(note);await card.getByRole('button',{name:'Save flag',exact:true}).click();
    await expect(card).toContainText(note);expect(await (await member.request.get(origin+'/api/people/browser_bob')).text()).not.toContain(note);
    expect((await member.request.get(origin+'/api/access/accounts')).status()).toBe(403);
    await card.getByRole('button',{name:'Suspend account',exact:true}).click();await card.getByLabel('Reason for suspension (required)').fill('Synthetic test suspension');
    await card.getByRole('button',{name:'Confirm suspension',exact:true}).click();await expect(card).toContainText('Suspended');
    expect((await member.request.get(origin+'/api/notebook/notes')).status()).toBe(401);
    await member.reload();await expect(member.locator('#access-workspace')).toBeVisible();await expect(member.locator('#account-handle')).toBeHidden();
    await page.screenshot({path:info.outputPath('suspended-account.png'),fullPage:true});
    await card.getByRole('button',{name:'Restore access',exact:true}).click();await card.getByRole('button',{name:'Confirm restoration',exact:true}).click();
    await expect(page.locator('#moderation-status')).toContainText('Suspension removed');
    expect((await member.request.get(origin+'/api/notebook/notes')).status()).toBe(401);
    await signIn(member,'bob');expect((await member.request.get(origin+'/api/notebook/notes')).status()).toBe(200);
    await card.getByRole('button',{name:'Clear flag',exact:true}).click();await card.locator('.moderation-action-form').getByRole('button',{name:'Clear flag',exact:true}).click();
    await expect(page.locator('#moderation-status')).toContainText('Flag cleared');
    await card.getByRole('button',{name:'Show moderation history',exact:true}).click();await expect(card.locator('.moderation-history')).toContainText(note);
    await expect(card.getByRole('button',{name:'Hide moderation history',exact:true})).toHaveAttribute('aria-expanded','true');
    await card.getByRole('button',{name:'Hide moderation history',exact:true}).click();await expect(card.locator('.moderation-history')).toBeHidden();
    await card.getByRole('button',{name:'Show moderation history',exact:true}).click();await expect(card.locator('.moderation-history')).toBeVisible();
    await page.screenshot({path:info.outputPath('account-history.png'),fullPage:true});
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
    expect(errors).toEqual([]);expect(external).toEqual([]);
  }finally{await context.close();}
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

for(const width of [1440,390])test('Review center title aligns with Schemes and Bounties at '+width+'px',async({page},info)=>{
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
  await page.goto('/#bounties');const heading=page.locator('#notebook-workspace .nb-bounties-panel .bty-title-row > h1');await expect(heading).toBeVisible();
  const bounties=await heading.boundingBox();
  expect(Math.abs(review.x-bounties.x)).toBeLessThan(1);expect(Math.abs(review.y-bounties.y)).toBeLessThan(1);
});
for(const width of [1440,390])test('Accounts lists ten per page with Search next to username at '+width+'px',async({page},info)=>{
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
