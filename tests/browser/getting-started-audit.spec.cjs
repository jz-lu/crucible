const {test,expect,signIn,useDataSaver,holdResponse}=require('./helpers.cjs');

async function contained(page) {
 await expect.poll(()=>page.locator('.orientation-card').evaluate(card=>{
  const r=card.getBoundingClientRect(),h=document.querySelector('.site-header').getBoundingClientRect();
  const visible=selector=>{const b=card.querySelector(selector).getBoundingClientRect();return b.top>=r.top&&b.bottom<=r.bottom+1&&b.left>=r.left&&b.right<=r.right+1;};
  const body=card.querySelector('.orientation-body'),readable=body.clientHeight>=Math.min(body.scrollHeight,2*parseFloat(getComputedStyle(body).lineHeight));
  return r.left>=0&&r.top>=h.bottom&&r.right<=innerWidth+1&&r.bottom<=innerHeight+1&&document.documentElement.scrollWidth<=innerWidth&&readable&&visible('.guide-next')&&visible('.guide-hide')&&visible('.guide-close');
 })).toBe(true);
}

test('a slow map still receives its guide highlight after the initial discovery window',async({page},testInfo)=>{
 await useDataSaver(page);
 const held=await holdResponse(page,url=>url.pathname==='/map/catalogue.js');
 try {
  await page.goto('/#scheme/frodokem/anchor-research-v3');await signIn(page,'formsdesktop',{navigate:false});
  await page.locator('#how-it-works').click();
  const card=page.locator('.orientation-card');
  await card.locator('.orientation-sections').selectOption({label:'All schemes (map)'});
  await held.arrived;await expect(card.locator('.orientation-title')).toHaveText('All schemes (map)');
  // Exercise a real response arriving beyond the controller's eight-second
  // discovery deadline; do not retry navigation or restart the guide.
  await page.waitForTimeout(8250);
  held.release();await held.delivered;
  await expect(page.locator('.nb-map-panel .orientation-target')).toBeVisible();
  await page.screenshot({path:testInfo.outputPath('Slow-map.png')});
 } finally {held.release();await held.remove();}
});

for(const [width,height] of [[1440,900],[390,844],[320,640]])test('empty bounties and keyboard guide controls remain usable at '+width+'px',async({page},testInfo)=>{
 await page.setViewportSize({width,height});await useDataSaver(page);
 await page.goto('/#home');await signIn(page,'formsdesktop',{navigate:false});
 const writes=[];page.on('request',request=>{if(request.method()==='POST')writes.push(new URL(request.url()).pathname);});
 await page.locator('#home-get-started').click();
 const card=page.locator('.orientation-card'),title=card.locator('.orientation-title'),next=card.locator('.guide-next');
 await card.locator('.orientation-sections').selectOption('bounties');
 await expect(next).toBeEnabled();await contained(page);
 await expect(page.locator('.bty-question')).toHaveCount(0);
 for(const heading of ['Boost a bounty','Bounty requirements','Submit a solution','Propose a bounty']){
  await title.focus();await page.keyboard.press('ArrowRight');await expect(title).toHaveText(heading);await contained(page);
  await page.screenshot({path:testInfo.outputPath(heading.replaceAll(' ','-')+'.png')});
 }
 await expect(card).toContainText('For bugs or suggestions, choose Feedback in your account menu.');
 await title.focus();await page.keyboard.press('ArrowLeft');await expect(title).toHaveText('Submit a solution');
 const step=await card.locator('.orientation-progress').textContent();
 await page.keyboard.press('Escape');await expect(card).toHaveClass(/is-minimized/);
 await card.getByRole('button',{name:'Continue guide'}).focus();await page.keyboard.press('Enter');
 await expect(card.locator('.orientation-progress')).toHaveText(step);await contained(page);
 // Reflow the same open step; neither browser zoom nor a short phone window
 // should leave the close/continue/navigation controls clipped.
 for(const viewport of [{width:320,height:568},{width:844,height:390},{width,height}]){
  await page.setViewportSize(viewport);await contained(page);
  await page.screenshot({path:testInfo.outputPath('Resized-'+viewport.width+'x'+viewport.height+'.png')});
 }
 await card.getByRole('button',{name:'Exit guide'}).focus();await page.keyboard.press('Enter');
 await expect(card).toHaveCount(0);await expect(page.locator('#how-it-works')).toBeFocused();
 await page.keyboard.press('Enter');await expect(title).toHaveText('Bounties');
 await page.evaluate(()=>{location.hash='#people';});await expect(card).toHaveCount(0);
 await page.locator('#how-it-works').click();await expect(title).toHaveText('Leaderboard');
 await card.getByRole('button',{name:'Exit guide'}).click();
 expect(writes).toEqual([]);
});
