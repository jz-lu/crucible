const {test,expect,signIn,useDataSaver}=require('./helpers.cjs');

for(const [width,height] of [[1440,1000],[1280,720],[390,844],[320,780]]) test('challenge tour retains its view navigation without scrolling its explanation at '+width+'px',async({page},testInfo)=>{
 await page.setViewportSize({width,height});await page.emulateMedia({reducedMotion:'reduce'});await useDataSaver(page);
 await page.goto('/#home');await signIn(page,'discoverydesktop',{navigate:false});
 const card=page.locator('.orientation-card'),title=card.locator('.orientation-title'),next=card.locator('.guide-next'),tabs=page.locator('#workspace > .workspace-tabs');
 await page.locator('#home-get-started').click();await card.locator('.orientation-sections').selectOption('challenges');
 await expect(title).toHaveText('The challenge page');await expect(page.locator('#size-slider')).toBeEnabled();
 await next.click();await expect(title).toHaveText('Choose a level');
 // The clock is ordinary page context, not an overlapping second outline.
 await expect.poll(()=>page.locator('.orientation-tour .guide-ring').getAttribute('d').then(d=>(d.match(/M/g)||[]).length)).toBe(1);
 if(await next.textContent()==='Generate a challenge') {await next.click();await expect(next).toHaveText('Next');}
 const usable=async(view)=>{
  await expect(page.locator('#tab-'+view)).toHaveAttribute('aria-selected','true');
  await expect.poll(()=>page.evaluate(()=>{
   const card=document.querySelector('.orientation-card'),body=card.querySelector('.orientation-body'),tabs=document.querySelector('#workspace > .workspace-tabs');
   const c=card.getBoundingClientRect(),t=tabs.getBoundingClientRect(),h=document.querySelector('.site-header').getBoundingClientRect();
   const controls=[...tabs.querySelectorAll('button')];
   const unobscured=controls.every(button=>{
    const b=button.getBoundingClientRect(),hit=document.elementFromPoint((b.left+b.right)/2,(b.top+b.bottom)/2);
    return (c.right<=b.left || c.left>=b.right || c.bottom<=b.top || c.top>=b.bottom) && button.contains(hit);
   });
   // Context is ordinary page flow. The guide may fit above or beside the
   // tabs; both controls must remain visible and receive pointer events.
   return body.scrollHeight<=body.clientHeight+1 && card.scrollHeight<=card.clientHeight+1 &&
    t.top>=h.bottom && t.bottom<=innerHeight && unobscured && c.top>=h.bottom && c.bottom<=innerHeight &&
    document.documentElement.scrollWidth<=innerWidth;
  })).toBe(true);
  // A scroll/layout notification must not collapse the prose or hide Next.
  const before=await card.boundingBox();await card.locator('.orientation-body').evaluate(el=>el.dispatchEvent(new Event('scroll',{bubbles:true})));
  const after=await card.boundingBox();expect(Math.abs(after.x-before.x)+Math.abs(after.y-before.y)).toBeLessThan(1);
  await expect(next).toBeInViewport();
  await page.screenshot({path:testInfo.outputPath(view+'-context.png')});
 };
 await next.click();await expect(title).toHaveText('Work on the challenge');await usable('challenge');
 await card.locator('.guide-back').click();await expect(title).toHaveText('Choose a level');await expect(tabs).not.toHaveClass(/orientation-context/);
 await next.click();await expect(title).toHaveText('Work on the challenge');await usable('challenge');
 await next.click();await expect(title).toHaveText('Recovery records');await usable('leaderboard');
 await card.getByRole('button',{name:'Hide guide',exact:true}).click();await expect(tabs).not.toHaveClass(/orientation-context/);
 await card.getByRole('button',{name:'Continue guide',exact:true}).click();await usable('leaderboard');
 await card.locator('.guide-close').click();await expect(tabs).not.toHaveClass(/orientation-context/);
});
