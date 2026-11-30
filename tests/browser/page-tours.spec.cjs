const {test,expect,signIn,useDataSaver}=require('./helpers.cjs');

for(const width of [1440,390])test('page tours keep real targets and usable controls at '+width+'px',async({page},testInfo)=>{
 await page.setViewportSize({width,height:900});await useDataSaver(page);await page.goto('/#home');await signIn(page,width===1440?'alice':'bob',{navigate:false});
 const writes=[];page.on('request',r=>{if(r.method()==='POST')writes.push(new URL(r.url()).pathname);});
 const routes=[['schemes','#challenge'],['notes','#notebook'],['bounties','#bounties'],['activity','#activity?kind=notes'],['people','#people'],['about','#about'],['timeline','#notebook?view=timeline'],['map','#challenge?view=map']];
 for(const [name,route] of routes){
  await page.goto('/'+route);await expect(page.locator('#how-it-works')).toBeVisible();await page.locator('#how-it-works').click();
  await expect(page.locator('.orientation-card')).toBeVisible();let index=0;
  if(name==='map')await expect(page.locator('[data-scheme].orientation-target')).toHaveCount(1);
  while(await page.locator('.orientation-card').count()){
   const card=page.locator('.orientation-card');
   await expect.poll(()=>card.evaluate(panel=>{
    const r=panel.getBoundingClientRect(),target=(document.querySelector('.orientation-target')||[...document.querySelectorAll('.nb-map-panel > div:not([hidden])')].find(host=>host.shadowRoot&&!host.closest('[hidden]'))?.shadowRoot?.querySelector('.orientation-target')),b=target?.getBoundingClientRect();
    const controls=[...panel.querySelectorAll('.orientation-controls button')].filter(e=>!e.hidden).map(e=>{const c=e.getBoundingClientRect();return c.top+c.height/2;});
    return {target:!!b&&b.width>0&&b.height>0,panel:r.left>=0&&r.top>=0&&r.right<=innerWidth+.5&&r.bottom<=innerHeight+.5,aligned:Math.max(...controls)-Math.min(...controls)<2,overflow:document.documentElement.scrollWidth>innerWidth};
   })).toEqual({target:true,panel:true,aligned:true,overflow:false});
   const title=await card.locator('h2').textContent();
   if(index===0){
    await page.keyboard.press('Escape');await expect(card).toHaveClass(/is-minimized/);
    await card.getByRole('button',{name:'Continue guide',exact:true}).click();await expect(card).not.toHaveClass(/is-minimized/);await expect(card.locator('h2')).toHaveText(title);
    await card.getByRole('button',{name:'All features',exact:true}).click();await expect(card.locator('h2')).toHaveText('Explore Crucible');
    await card.getByRole('button',{name:'Exit guide',exact:true}).click();await page.locator('#how-it-works').click();await expect(page.locator('.orientation-title')).toHaveText(title);
   }
   if(name==='bounties'&&title==='Boost a bounty')await expect(card).toContainText('monthly bounty allowance');
   await page.screenshot({path:testInfo.outputPath(name+'-'+index+'.png')});
   const last=await card.locator('.guide-next').textContent()==='Finish';
   if(index>0){await card.locator('.guide-back').click();await card.locator('.guide-next').click();await expect(card.locator('h2')).toHaveText(title);}
   await card.locator('.guide-next').click();
   if(last)break;expect(++index).toBeLessThan(8);
  }
  await expect(page.locator('.orientation-tour')).toHaveCount(0);await expect(page.locator('#how-it-works')).toBeFocused();
 }
 expect(writes).toEqual([]);
});

test('weekly challenge is a direct shortcut while Schemes retains its overview',async({page})=>{
 await page.goto('/#home');await signIn(page,'formsdesktop',{navigate:false});await expect(page.locator('.home-weekly-card')).toBeVisible();
 const href=await page.locator('.home-weekly-card').getAttribute('href');await page.locator('.home-weekly-card .weekly-challenge-action').click();await expect(page).toHaveURL(new RegExp(href.replace(/[.*+?^${}()|[\]\\]/g,'\\$&')+'$'));
 await expect(page.locator('#challenge-start-dialog')).toBeHidden();await expect(page.locator('#participation-guide')).toBeHidden();
 await page.goto('/#challenge');await page.locator('.kem-name').first().click();await expect(page).toHaveURL(/#scheme\//);await expect(page.locator('#overview-agent-entry')).toBeEmpty();
});
