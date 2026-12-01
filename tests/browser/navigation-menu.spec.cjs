const {test,expect,signIn,navigationAction}=require('./helpers.cjs');

for(const width of [320,390,768,1100,1440])test('navigation stays on one row and offers usable compact choices at '+width+'px',async({page})=>{
 await page.setViewportSize({width,height:900});await page.emulateMedia({reducedMotion:'reduce'});
 await page.goto('/#home');await signIn(page,'alice',{navigate:false});await page.evaluate(()=>document.fonts.ready);
 const layout=await page.evaluate(()=>{
  const center=selector=>{const r=document.querySelector(selector).getBoundingClientRect();return r.top+r.height/2;};
  return {centers:['#site-brand','#account-points','.account-profile-icon','#theme-toggle'].map(center),overflow:document.documentElement.scrollWidth>innerWidth,
   left:document.querySelector('#site-brand').getBoundingClientRect().left,right:document.querySelector('.site-header').getBoundingClientRect().right-document.querySelector('#theme-toggle').getBoundingClientRect().right};
 });
 expect(layout.overflow).toBe(false);expect(Math.max(...layout.centers)-Math.min(...layout.centers)).toBeLessThan(1);
 expect(layout.left).toBeLessThanOrEqual(24);expect(layout.right).toBeLessThanOrEqual(24);
 await expect(page.locator('.site-header #theme-toggle')).toBeVisible();await expect(page.locator('#theme-toggle')).toHaveText('');
 await page.setViewportSize({width,height:600});await page.evaluate(()=>window.scrollTo(0,500));
 expect(await page.evaluate(()=>scrollY)).toBeGreaterThan(0);expect((await page.locator('.site-header').boundingBox()).y).toBe(0);
 const theme=await page.locator('html').getAttribute('data-theme');await page.locator('#theme-toggle').click();await expect(page.locator('html')).toHaveAttribute('data-theme',theme==='dark'?'light':'dark');
 await page.setViewportSize({width,height:900});await page.evaluate(()=>window.scrollTo(0,0));
 const toggle=page.locator('#primary-nav-toggle');
 if(width<=1180){
  await expect(toggle).toBeVisible();await expect(page.locator('#primary-nav-panel')).toBeHidden();
  await toggle.focus();await page.keyboard.press('ArrowDown');await expect(page.locator('#nav-challenge')).toBeFocused();
  await page.keyboard.press('Escape');await expect(toggle).toBeFocused();await expect(toggle).toHaveAttribute('aria-expanded','false');
  await navigationAction(page,'#nav-notebook');await expect(page.locator('#notebook-workspace')).toBeVisible();
  await expect(page.locator('#primary-nav-panel')).toBeHidden();await expect.poll(()=>page.evaluate(()=>scrollY)).toBe(0);
  await navigationAction(page,'#nav-people');await expect(page.locator('#people-workspace')).toBeVisible();
  await toggle.click();await expect(page.locator('#nav-menu-people')).toHaveAttribute('aria-current','page');
  await page.locator('#account-handle').hover();await expect(toggle).toHaveAttribute('aria-expanded','false');
  await page.mouse.move(0,200);await toggle.click();
  await page.setViewportSize({width:1440,height:900});await expect(toggle).toBeHidden();
  await page.setViewportSize({width,height:900});await expect(page.locator('#primary-nav-panel')).toBeHidden();
 }else{
  await expect(toggle).toBeHidden();await expect(page.locator('#nav-challenge')).toBeVisible();await expect(page.locator('#nav-people')).toBeVisible();
 }
});

for(const width of [1440,390])test('opening Home intents does not save a challenge guide at '+width+'px',async({page})=>{
 await page.setViewportSize({width,height:900});await page.emulateMedia({reducedMotion:'reduce'});
 await page.goto('/#home');await signIn(page,'alice',{navigate:false});await page.locator('#home-get-started').click();await expect(page.locator('#getting-started-dialog')).toBeVisible();
 await expect(page.locator('.orientation-card')).toHaveCount(0);await page.locator('#getting-started-dialog [data-close]').click();await page.locator('#site-brand').click();
 await page.reload();await expect(page.locator('#home-get-started')).toBeVisible();await expect(page.locator('#participation-guide')).toBeHidden();
 expect(await page.evaluate(()=>sessionStorage.getItem('crucible-participation-guide-v1'))).toBeNull();
});

for(const width of [1440,390])test('scheme intent and simple feature help expose proposal notes and points at '+width+'px',async({page})=>{
 await page.setViewportSize({width,height:900});await page.emulateMedia({reducedMotion:'reduce',colorScheme:width===390?'dark':'light'});
 await page.goto('/#home');await signIn(page,'alice',{navigate:false});const writes=[];page.on('request',r=>{if(r.method()==='POST')writes.push(new URL(r.url()).pathname);});
 await page.locator('#home-get-started').click();await page.locator('[data-start-intent=scheme]').click();await expect(page.locator('.nb-dialog')).toHaveAttribute('aria-label','New proposal note');
 await expect(page.locator('.nb-scheme-entry-path')).toBeVisible();await page.locator('.nb-dialog [data-nb=close]').click();await page.goto('/#home');
 await page.locator('#how-it-works').click();await page.locator('.orientation-feature').filter({hasText:'Leaderboard'}).click();await page.locator('#points-help-button').click();
 await expect(page.locator('#points-help-records')).toBeVisible();await page.getByRole('button',{name:'Close points explanation'}).click();
 await page.locator('#account-handle').hover();await expect(page.locator('#account-menu-panel')).toBeVisible();await page.locator('#account-handle').focus();await page.keyboard.press('Enter');await expect(page).toHaveURL(/#person\/browser_alice$/);
 const initial=await page.locator('html').getAttribute('data-theme'),chosen=initial==='dark'?'light':'dark';await page.locator('#theme-toggle').click();await expect(page.locator('html')).toHaveAttribute('data-theme',chosen);await page.reload();await expect(page.locator('html')).toHaveAttribute('data-theme',chosen);
 expect(writes).toEqual([]);
});

for(const width of [1440,390])test('legacy guide brand navigation returns to Home at '+width+'px',async({page})=>{
 await page.setViewportSize({width,height:900});await page.emulateMedia({reducedMotion:'reduce'});
 await page.goto('/#home');await signIn(page,'alice',{navigate:false});await page.goto('/#home?guide=challenge');
 await expect(page.locator('#participation-guide')).toBeVisible();await page.locator('#site-brand .brand-mark').click();
 if(!(await page.locator('#home-workspace').isVisible()))await page.locator('#site-brand .brand-mark').click();
 await expect(page.locator('#home-workspace')).toBeVisible();await expect(page.locator('#participation-guide')).toBeHidden();await expect(page.locator('.guide-overlay:not([hidden])')).toHaveCount(0);
 await page.reload();await expect(page.locator('#home-get-started')).toBeVisible();await expect(page.locator('#participation-guide')).toBeHidden();
 expect(await page.evaluate(()=>sessionStorage.getItem('crucible-participation-guide-v1'))).toBeNull();
});

for(const reduced of [false,true])test('tabs sweep into the right-aligned icon menu with motion '+(reduced?'reduced':'enabled'),async({page},testInfo)=>{
 await page.setViewportSize({width:1220,height:900});await page.emulateMedia({reducedMotion:reduced?'reduce':'no-preference'});await page.goto('/#notebook');await signIn(page,'alice',{navigate:false});await page.evaluate(()=>document.fonts.ready);
 const tab=page.locator('#nav-notebook'),base=await tab.evaluate(el=>getComputedStyle(el).color);await tab.hover();await expect(tab).not.toHaveCSS('color',base);
 await page.mouse.move(3,850);await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
 await page.setViewportSize({width:1170,height:900});const toggle=page.locator('#primary-nav-toggle');await expect(toggle).toBeVisible();await expect(toggle).toHaveText('');
 if(reduced)await expect(page.locator('.navigation-sweep')).toHaveCount(0);else{
  await expect(page.locator('.navigation-sweep')).toHaveCount(1);
  const motion=await page.locator('.navigation-sweep').evaluate(el=>{const a=el.firstElementChild.getAnimations()[0];const frames=a.effect.getKeyframes();for(const child of el.children)for(const animation of child.getAnimations()){animation.pause();animation.currentTime=180;}return {frames,interactive:el.querySelectorAll('a,button').length,hidden:el.getAttribute('aria-hidden'),inert:el.hasAttribute('inert')};});
  expect(motion.interactive).toBe(0);expect(motion.hidden).toBe('true');expect(motion.inert).toBe(true);expect(motion.frames.at(-1).transform).toMatch(/^translate\([\d.]+px/);
  await page.screenshot({path:testInfo.outputPath('navigation-sweep.png')});
 }
 const helpButton=await page.locator('#how-it-works').boundingBox(),points=await page.locator('#account-points').boundingBox();expect(points.x-helpButton.x-helpButton.width).toBeGreaterThan(0);expect(points.x-helpButton.x-helpButton.width).toBeLessThanOrEqual(28);
 await toggle.click();await expect(page.locator('.navigation-sweep')).toHaveCount(0);await expect(page.locator('#primary-nav-panel')).toBeVisible();await page.keyboard.press('Escape');await expect(toggle).toBeFocused();
 await page.locator('#account-handle').hover();await expect(page.locator('#account-menu-panel')).toBeVisible();await expect(page.locator('#account-points-popover')).toHaveCount(0);
 await page.locator('.account-profile-icon').hover();await expect(page.locator('#account-menu-panel')).toBeVisible();await expect(page.locator('#account-menu-panel > button')).toHaveText(['My activity','Sign out']);
 const popup=await page.locator('#account-menu-panel').boundingBox(),control=await page.locator('.account-control').boundingBox();expect(Math.abs(popup.x+popup.width-control.x-control.width)).toBeLessThan(1);
 await page.setViewportSize({width:1220,height:900});await expect(toggle).toBeHidden();await expect(page.locator('#nav-notebook')).toBeVisible();expect(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth)).toBe(false);
});
