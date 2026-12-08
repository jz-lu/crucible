const {test,expect,signIn}=require('./helpers.cjs');

for(const width of [1440,390,320]) test('home explains bounties and challenges without blocking navigation at '+width+'px',async({page},info)=>{
  await page.setViewportSize({width,height:900});
  await page.emulateMedia({reducedMotion:'reduce'});
  await signIn(page);
  await page.goto('/#home');
  const bounty=page.locator('#home-bounties .home-feature-explain');
  const challenge=page.locator('#home-weekly .home-feature-explain');
  const bountyHint=page.locator('#home-bounties-hint');
  const challengeHint=page.locator('#home-challenge-hint');
  await expect(bounty).toBeVisible();
  await bounty.hover();await expect(bountyHint).toBeVisible();
  await expect(bountyHint).toContainText('complete solutions to research tasks');
  await bountyHint.hover();await expect(bountyHint).toBeVisible();
  await page.keyboard.press('Escape');await expect(bountyHint).toBeHidden();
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
