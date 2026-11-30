const {test,expect,signIn,navigationAction}=require('./helpers.cjs');

for(const width of [1440,390])test('landing entrance plays once and returns settled at '+width+'px',async({page})=>{
 await page.setViewportSize({width,height:1000});await page.emulateMedia({reducedMotion:'no-preference'});
 await page.addInitScript(()=>{
  window.homeEntrances=[];
  window.homeEntranceNames=['scrutiny-reveal','home-onboarding-enter','home-opportunity-enter','home-bounty-glow-in','home-challenge-shimmer-in'];
  document.addEventListener('animationstart',event=>{
   if(event.target.closest('#home-workspace')&&homeEntranceNames.includes(event.animationName))homeEntrances.push(event.animationName);
  });
 });
 await page.goto('/#home');await signIn(page,'alice',{navigate:false});
 await expect(page.locator('.home-weekly-card')).toBeVisible();
 await expect.poll(()=>page.evaluate(()=>homeEntranceNames.every(name=>homeEntrances.includes(name)))).toBe(true);
 await expect.poll(()=>page.evaluate(()=>document.querySelector('#home-workspace').getAnimations({subtree:true}).filter(a=>homeEntranceNames.includes(a.animationName)).every(a=>a.playState==='finished'))).toBe(true);
 const first=await page.evaluate(()=>homeEntrances.slice());
 for(const route of ['#nav-challenge','#nav-about']){
  await navigationAction(page,route);await expect(page.locator('#home-workspace')).toBeHidden();
  await page.locator('#site-brand .brand-wordmark').click();await expect(page.locator('#home-workspace')).toBeVisible();
  const display=await page.evaluate(()=>[...document.querySelectorAll('#home-title .scrutiny-wording,.home-onboarding,.home-highlights > section')].map(el=>{
   const s=getComputedStyle(el);return {animation:s.animationName,opacity:s.opacity,visibility:s.visibility};
  }));
  expect(display.every(row=>row.animation==='none'&&row.opacity==='1'&&row.visibility==='visible')).toBe(true);
  expect(await page.evaluate(()=>homeEntrances)).toEqual(first);
  await expect(page.locator('#home-get-started')).toBeEnabled();
 }
 // A page reload begins a fresh visit. Reduced-motion preferences still win.
 await page.reload();await expect(page.locator('.home-weekly-card')).toBeVisible();
 await expect.poll(()=>page.evaluate(()=>homeEntrances.includes('home-onboarding-enter'))).toBe(true);
 await page.emulateMedia({reducedMotion:'reduce'});
 await expect(page.locator('.home-onboarding')).toHaveCSS('animation-name','none');
 expect(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth)).toBe(false);
});
