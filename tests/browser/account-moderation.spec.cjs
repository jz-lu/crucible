const {test,expect,signIn}=require('./helpers.cjs');

for(const width of [1440,390])test('reviewer flags, suspends and restores a participant at '+width+'px',async({page},info)=>{
  await page.setViewportSize({width,height:1000});await signIn(page,'queuereviewer');
  const origin=new URL(page.url()).origin;
  const context=await page.context().browser().newContext({baseURL:origin,viewport:{width,height:1000},serviceWorkers:'block'});
  const external=[],errors=[];await context.route('**/*',route=>{if(new URL(route.request().url()).origin===origin)return route.continue();external.push(route.request().url());return route.abort();});
  const member=await context.newPage();member.on('pageerror',error=>errors.push(error.message));
  try{
    await signIn(member,'bob');expect((await member.request.get(origin+'/api/notebook/notes')).status()).toBe(200);
    await page.goto('/#invitations?tab=accounts&q=browser_bob');
    const card=page.locator('.moderation-account').filter({hasText:'@browser_bob'});
    await card.getByRole('button',{name:'Flag account',exact:true}).click();
    const note='Private concern '+width+' <script>shown as text</script>';
    await card.getByLabel('Reviewer note (required)').fill(note);await card.getByRole('button',{name:'Save flag',exact:true}).click();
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
    await card.getByRole('button',{name:'Moderation history',exact:true}).click();await expect(card.locator('.moderation-history')).toContainText(note);
    await page.screenshot({path:info.outputPath('account-history.png'),fullPage:true});
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
    expect(errors).toEqual([]);expect(external).toEqual([]);
  }finally{await context.close();}
});
