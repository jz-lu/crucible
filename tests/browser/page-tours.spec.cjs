const {test,expect,signIn,useDataSaver}=require('./helpers.cjs');

for(const width of [1440,390])test('an account dropdown covers intersecting highlights without dismissing the guide at '+width+'px',async({page},testInfo)=>{
 await page.setViewportSize({width,height:1000});await page.emulateMedia({reducedMotion:'reduce'});await useDataSaver(page);
 await page.goto('/#challenge');await signIn(page,'alice',{navigate:false});await page.locator('.kem-name').first().click();await expect(page.locator('#overview-stage-control')).toBeVisible();
 const account=page.locator('#account-handle'),menu=page.locator('#account-menu-panel');
 await account.hover();await expect(menu).toBeVisible();
 const menuBox=await menu.boundingBox(),clip={x:Math.ceil(menuBox.x)+10,y:Math.ceil(menuBox.y)+10,width:Math.floor(menuBox.width)-20,height:Math.floor(menuBox.height)-20};
 // Compare the menu's opaque interior with and without the tour. Its content
 // must not inherit the spotlight's bright patch or have an outline drawn on it.
 const cleanMenu=await page.screenshot({clip});await page.mouse.move(4,700);await expect(menu).toBeHidden();
 await page.locator('#how-it-works').click();const card=page.locator('.orientation-card');await card.locator('.orientation-sections').selectOption('1');
 await expect(page.locator('#overview-stage-control')).toHaveClass(/orientation-target/);
 await account.hover();await expect(menu).toBeVisible();await expect(card).not.toHaveClass(/is-minimized/);
 // Allow the new step's initial reveal to finish before scrolling by hand.
 await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
 await page.evaluate(top=>{const target=document.querySelector('#overview-stage-control').getBoundingClientRect();window.scrollBy({top:target.top-top-30,behavior:'instant'});},menuBox.y);
 await expect.poll(()=>page.evaluate(()=>{const target=document.querySelector('#overview-stage-control').getBoundingClientRect(),menu=document.querySelector('#account-menu-panel').getBoundingClientRect();return target.left<menu.right&&target.right>menu.left&&target.top>menu.top&&target.top<menu.bottom;})).toBe(true);
 const before=await card.boundingBox();expect(await page.screenshot({clip})).toEqual(cleanMenu);
 await page.screenshot({path:testInfo.outputPath('Dropdown-above-highlight.png')});
 await page.keyboard.press('Escape');await expect(menu).toBeHidden();await expect(card).not.toHaveClass(/is-minimized/);await expect(card.locator('.orientation-title')).toHaveText('Parameters and levels');
 const after=await card.boundingBox();expect(Math.abs(after.x-before.x)+Math.abs(after.y-before.y)).toBeLessThan(1);
 await page.keyboard.press('ArrowDown');await expect(page.locator('#history-button')).toBeFocused();await page.keyboard.press('Enter');await expect(page).toHaveURL(/#activity/);
});

for(const width of [1440,390])test('page tours keep real targets and usable controls at '+width+'px',async({page},testInfo)=>{
 await page.setViewportSize({width,height:900});await useDataSaver(page);await page.goto('/#home');await signIn(page,width===1440?'alice':'bob',{navigate:false});
 const writes=[];page.on('request',r=>{if(r.method()==='POST')writes.push(new URL(r.url()).pathname);});
 const routes=[['home','#home'],['schemes','#challenge'],['notes','#notebook'],['bounties','#bounties'],['activity','#activity?kind=notes'],['people','#people'],['about','#about'],['timeline','#notebook?view=timeline'],['map','#challenge?view=map']];
 for(const [name,route] of routes){
  // Sign-in leaves us on Home. Reloading that same URL cancels pending
  // home requests in WebKit before the tour assertions begin.
  if(name==='home')await expect(page).toHaveURL(/#home$/);
  else await page.goto('/'+route);
  if(['home','about'].includes(name)){await expect(page.locator('#how-it-works')).toBeHidden();await expect(page.locator('.orientation-card')).toHaveCount(0);continue;}
  await expect(page.locator('#how-it-works')).toBeVisible();await page.locator('#how-it-works').click();
  await expect(page.locator('.orientation-card')).toBeVisible();let index=0;
  if(name==='map')await expect(page.locator('[data-scheme].orientation-target')).toHaveCount(1);
  while(await page.locator('.orientation-card').count()){
   const card=page.locator('.orientation-card'),title=await card.locator('h2').textContent();
   await expect(page.locator('.orientation-tour').evaluate(dialog=>dialog.matches(':modal'))).resolves.toBe(false);
   await expect(page.locator('.orientation-tour')).toHaveCSS('overscroll-behavior-y','auto');
   await expect.poll(()=>card.evaluate((panel,noTarget)=>{
    const r=panel.getBoundingClientRect(),target=(document.querySelector('.orientation-target')||[...document.querySelectorAll('.nb-map-panel > div:not([hidden])')].find(host=>host.shadowRoot&&!host.closest('[hidden]'))?.shadowRoot?.querySelector('.orientation-target')),b=target?.getBoundingClientRect();
    const controls=[...panel.querySelectorAll('.orientation-controls button')].filter(e=>!e.hidden).map(e=>{const c=e.getBoundingClientRect();return c.top+c.height/2;});
    return {target:noTarget?!b:!!b&&b.width>0&&b.height>0,panel:r.left>=0&&r.top>=0&&r.right<=innerWidth+.5&&r.bottom<=innerHeight+.5,aligned:Math.max(...controls)-Math.min(...controls)<2,overflow:document.documentElement.scrollWidth>innerWidth};
   },title==='Proposals')).toEqual({target:true,panel:true,aligned:true,overflow:false});
   if(index===0){
    await page.keyboard.press('Escape');await expect(card).toHaveClass(/is-minimized/);
    await card.getByRole('button',{name:'Continue guide',exact:true}).click();await expect(card).not.toHaveClass(/is-minimized/);await expect(card.locator('h2')).toHaveText(title);
    await expect(card.getByRole('button',{name:'All features',exact:true})).toHaveCount(0);
    await card.getByRole('button',{name:'Exit guide',exact:true}).click();await page.locator('#how-it-works').click();await expect(page.locator('.orientation-title')).toHaveText(title);
    if(name==='people'){
     const before=await card.boundingBox();
     await page.evaluate(()=>window.scrollTo({top:0,behavior:'instant'}));await page.mouse.move(4,850);await page.mouse.wheel(0,200);
     await expect.poll(()=>page.evaluate(()=>window.scrollY)).toBeGreaterThan(0);
     await expect.poll(()=>card.evaluate(panel=>{const r=panel.getBoundingClientRect(),t=document.querySelector('.orientation-target')?.getBoundingClientRect();return r.left>=0&&r.top>=0&&r.right<=innerWidth+1&&r.bottom<=innerHeight+1&&(!t||Math.min(r.right,t.right)<=Math.max(r.left,t.left)||Math.min(r.bottom,t.bottom)<=Math.max(r.top,t.top));})).toBe(true);
     await page.evaluate(()=>window.scrollTo({top:0,behavior:'instant'}));await card.locator('.orientation-body').hover();await page.mouse.wheel(0,200);
     // A compact mobile card scrolls its explanation before the document.
     await expect.poll(()=>card.locator('.orientation-body').evaluate(body=>scrollY+body.scrollTop)).toBeGreaterThan(0);
    }
   }
   if(name==='bounties'&&title==='Boost a bounty')await expect(card).toContainText('Boosts and new bounty proposals share an allowance of 10 per month.');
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
