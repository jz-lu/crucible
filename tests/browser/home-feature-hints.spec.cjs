const {test,expect,signIn,useDataSaver}=require('./helpers.cjs');

for(const width of [1440,390,320]) test('home explains bounties and challenges without blocking navigation at '+width+'px',async({page},info)=>{
  await page.setViewportSize({width,height:900});
  await page.emulateMedia({reducedMotion:'reduce'});
  await signIn(page);
  await page.goto('/#home');
  const bounty=page.locator('.home-propose-bounty');
  const challenge=page.locator('#home-weekly .home-feature-explain');
  const bountyHint=page.locator('#home-propose-bounty-hint');
  const challengeHint=page.locator('#home-challenge-hint');
  await expect(bounty).toBeVisible();
  await bounty.hover();await expect(bountyHint).toBeVisible();
  await expect(bountyHint).toHaveText('Bounties offer points for solving real research tasks.');
  // Leaving the original trigger closes synchronously, including a move
  // toward the description. There is no hover persistence or delayed timer.
  expect(await bounty.evaluate(anchor=>{
    anchor.dispatchEvent(new PointerEvent('pointerleave',{pointerType:'mouse'}));
    return document.querySelector('#home-propose-bounty-hint').matches(':popover-open');
  })).toBe(false);
  await page.mouse.move(0,0);await bounty.hover();await expect(bountyHint).toBeVisible();
  await page.keyboard.press('Escape');await expect(bountyHint).toBeHidden();
  await page.locator('#home-bounties-title').hover();
  await expect(page.locator('#home-bounties-hint')).toHaveCount(0);
  await expect(page.locator('.home-feature-hint:popover-open')).toHaveCount(0);
  await challenge.hover();await expect(challengeHint).toBeVisible();
  await expect(challenge).toHaveCSS('cursor','default');
  await page.evaluate(()=>window.dispatchEvent(new Event('scroll')));
  await expect(challengeHint).toBeVisible();
  await page.locator('#home-weekly .weekly-challenge-action').hover();await expect(challengeHint).toBeHidden();
  await challenge.focus();await expect(challengeHint).toBeVisible();
  await expect(challengeHint).toContainText('recover a secret key');
  await expect(bountyHint).toBeHidden();
  const bounds=await challengeHint.boundingBox();
  expect(bounds.x).toBeGreaterThanOrEqual(0);expect(bounds.x+bounds.width).toBeLessThanOrEqual(width);
  expect(bounds.y).toBeGreaterThanOrEqual(0);expect(bounds.y+bounds.height).toBeLessThanOrEqual(900);
  await page.screenshot({path:info.outputPath('challenge-explanation-'+width+'.png')});
  await page.keyboard.press('Escape');await expect(challengeHint).toBeHidden();
  // Tapping a title explicitly opens the explanation. Ordinary links still
  // navigate on their first click; leaving the route cannot strand a popover.
  await challenge.click();await expect(challengeHint).toBeVisible();
  await page.locator('.home-weekly-card').click();
  await expect(page).toHaveURL(/#challenge\/frodokem/);
  await expect(challengeHint).toBeHidden();
  await page.goto('/#home');
  const propose=page.locator('.home-propose-bounty');
  await propose.focus();await expect(page.locator('#home-propose-bounty-hint')).toBeVisible();
  await propose.click();await expect(page).toHaveURL(/#bounties\?compose=bounty/);
  await expect(page.locator('#home-propose-bounty-hint')).toBeHidden();
});

for(const width of [1440,320]) test('bounty read errors recover without writes at '+width+'px',async({page},info)=>{
  await page.setViewportSize({width,height:900});
  await page.emulateMedia({reducedMotion:'reduce'});
  await useDataSaver(page);
  let unavailable=true;
  const methods=[];
  await page.route(url=>url.pathname==='/api/bounties'||url.pathname==='/api/me/bounty-allowance',route=>{
    methods.push(route.request().method());
    return unavailable ? route.fulfill({status:503,json:{detail:'The monthly bounty allowance policy is unavailable.'}}) : route.fallback();
  });
  await signIn(page);
  await page.goto('/#home');
  const featured=page.locator('#home-bounty-list');
  await expect(featured.getByRole('button',{name:'Try again',exact:true})).toBeVisible();
  await page.screenshot({path:info.outputPath('home-bounty-retry-'+width+'.png')});
  unavailable=false;
  await featured.getByRole('button',{name:'Try again',exact:true}).click();
  await expect(featured).toHaveAttribute('aria-busy','false');
  await expect(featured).not.toContainText('unavailable');
  await expect(featured.getByRole('button',{name:'Try again',exact:true})).toHaveCount(0);

  unavailable=true;
  await page.goto('/#bounties');await page.reload();
  const workspace=page.locator('[data-bounty-workspace]'),allowance=workspace.locator('.bty-allowance');
  await expect(allowance).toContainText('Monthly bounty allowance');
  await expect(allowance).toContainText('Unavailable');
  await expect(workspace.locator('.bty-read-error')).toContainText('Bounties are temporarily unavailable. Please try again.');
  await expect(workspace).not.toContainText('The monthly bounty allowance policy is unavailable.');
  await page.screenshot({path:info.outputPath('bounty-allowance-retry-'+width+'.png')});
  unavailable=false;
  await allowance.getByRole('button',{name:'Retry loading bounty allowance',exact:true}).click();
  await expect(allowance).toContainText('10 of 10 remaining');
  await expect(allowance).not.toContainText('Unavailable');
  await workspace.locator('.bty-read-error').getByRole('button',{name:'Try again',exact:true}).click();
  await expect(workspace.locator('.bty-read-error')).toHaveCount(0);
  expect(methods.length).toBeGreaterThan(3);
  expect(methods.every(method=>method==='GET')).toBe(true);
});
