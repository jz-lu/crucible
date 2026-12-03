const {test,expect,signIn}=require('./helpers.cjs');

for(const width of [1440,390,320])test('guide slide changes have no animations at '+width+'px',async({page})=>{
  test.setTimeout(90000);await page.setViewportSize({width,height:900});await page.emulateMedia({reducedMotion:'no-preference'});
  await page.addInitScript(()=>{
    window.guideScrolls=[];
    for(const method of ['scrollTo','scrollBy']){
      const original=window[method];
      window[method]=function(...args){
        if(document.querySelector('.orientation-card:not(.is-minimized)'))window.guideScrolls.push({method,behavior:args[0]?.behavior});
        return original.apply(this,args);
      };
    }
  });
  await page.goto('/#home');await signIn(page,'formsdesktop',{navigate:false});await page.locator('#home-get-started').click();
  const card=page.locator('.orientation-card'),titles=[];await expect(card).toBeVisible();
  for(let i=0;i<28;i++){
    const title=await card.locator('.orientation-title').textContent();if(titles.at(-1)!==title)titles.push(title);
    await expect(card).toHaveCSS('transition-duration','0s');
    expect(await card.evaluate(el=>el.getAnimations().length)).toBe(0);
    expect(await page.locator('.orientation-tour .guide-overlay').evaluate(el=>el.getAnimations({subtree:true}).length)).toBe(0);
    if(await card.locator('.guide-next').textContent()==='Finish')break;
    await card.locator('.guide-next').click();
  }
  expect(titles).toHaveLength(22);expect(titles).not.toContain('Submit your result');
  await expect(card.locator('.orientation-title')).toHaveText('Propose a bounty');
  expect(await page.evaluate(()=>window.guideScrolls.filter(call=>call.behavior==='smooth'))).toEqual([]);
  await card.locator('.guide-next').click();await expect(page).toHaveURL(/#home$/);
});
