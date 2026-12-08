const {test,expect,signIn}=require('./helpers.cjs');

for(const width of [1440,390,320])test('synthetic public preview, keyboard navigation, theme and entry at '+width+'px',async({page},info)=>{
  await page.setViewportSize({width,height:900});
  const calls=[],errors=[];
  page.on('request',request=>{if(new URL(request.url()).pathname.startsWith('/api/'))calls.push(request.url());});
  page.on('pageerror',e=>errors.push(e.message));
  await page.goto('/preview');
  await expect(page.locator('#preview-content h1')).toHaveText('Building confidence in cryptography, together.');
  await expect(page.locator('#account-menu')).toHaveCount(0);
  for(const [id,title] of [['nav-challenge','Schemes'],['nav-bounties','Bounties'],['nav-notebook','Notes'],['nav-about','About us'],[width<750?'nav-menu-people':'nav-people','Leaderboard']]){
    if(!await page.locator('#'+id).isVisible())await page.locator('#primary-nav-toggle').click();
    await page.locator('#'+id).click();
    await expect(page.locator('#preview-content h1')).toHaveText(title);
    expect(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth)).toBe(false);
    await page.screenshot({path:info.outputPath(id+'-'+width+'.png')});
  }
  const theme=await page.locator('html').getAttribute('data-theme');
  await page.locator('#theme-toggle').click();
  await expect(page.locator('html')).not.toHaveAttribute('data-theme',theme);
  await page.goto('/preview#reviews');
  await expect(page).toHaveURL(/#home$/);
  await page.evaluate(()=>{const b=document.querySelector('#preview-content button');b.disabled=false;b.click();});
  await page.waitForTimeout(100);
  expect(calls).toEqual([]);expect(errors).toEqual([]);
  await page.locator('.preview-banner-actions').getByRole('link',{name:'Join',exact:true}).click();
  await expect(page.locator('#registration-email')).toBeVisible();
  expect(new URL(page.url()).searchParams.has('entry')).toBe(false);
  await page.goto('/preview#notebook');await page.reload();
  await expect(page.locator('#preview-content h1')).toHaveText('Notes');
  await page.locator('.preview-banner-actions').getByRole('link',{name:'Sign in',exact:true}).click();
  await expect(page.locator('#auth-title')).toHaveText('Welcome back');
});

test('preview does not inherit signed-in data or replace the member session',async({page})=>{
  await signIn(page,'alice');
  const session=await page.evaluate(()=>fetch('/api/session').then(r=>r.json()));
  const calls=[];page.on('request',r=>{if(new URL(r.url()).pathname.startsWith('/api/'))calls.push(r.url());});
  await page.goto('/preview#people');
  await expect(page.locator('#preview-content')).toContainText('Example researcher');
  await expect(page.locator('#preview-content')).not.toContainText('browser_alice');
  expect(calls).toEqual([]);
  await page.locator('.preview-banner-actions').getByRole('link',{name:'Leave preview',exact:true}).click();
  await expect(page.locator('#account-handle')).toBeVisible();
  const after=await page.evaluate(()=>fetch('/api/session').then(r=>r.json()));
  expect(after.user.id).toBe(session.user.id);
});
