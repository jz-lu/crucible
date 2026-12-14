const {test,expect,signIn,useDataSaver}=require('./helpers.cjs');

for (const width of [1440,390]) test('MR39 uses the scheme overview and ten native levels at '+width+'px', async ({page}, testInfo) => {
  await page.setViewportSize({width,height:950});
  await useDataSaver(page);
  await page.goto('/#challenge');
  await signIn(page, 'bob', {navigate:false});
  await page.getByRole('link', {name:'MinRank (MR39)', exact:true}).click();
  await expect(page.locator('#overview-title')).toHaveText('MinRank (MR39)');
  await expect(page.locator('#overview-security-description')).toBeVisible();
  await expect(page.locator('#overview-security-description')).not.toContainText('10 of 16');
  await expect(page.locator('#overview-safety')).toBeHidden();
  await expect(page.locator('#overview-stage-label')).toHaveText('Level 1');
  await expect(page.locator('#overview-stage-native')).toContainText('9');
  await expect(page.locator('#overview-stage-help')).not.toContainText('side lengths');
  await expect(page.locator('#overview-security-assumptions .overview-assumption-box')).toHaveCount(2);
  const slider = page.locator('#overview-stage-slider');
  await slider.focus();
  await slider.press('End');
  await expect(page.locator('#overview-stage-label')).toHaveText('Level 10');
  await expect(page.locator('#overview-stage-native')).toContainText('81');
  await expect(page.locator('#overview-challenges')).toHaveAttribute('href', /profile=mr39-m81/);
  await page.locator('#overview-construction > summary').click();
  await expect(page.locator('#overview-exchange-steps > li')).toHaveCount(3);
  await expect(page.locator('#overview-agreement-description')).toContainText('rank at most 16');
  await expect(page.locator('#overview-security-assumptions .overview-assumption-box')).toHaveCount(2);
  await page.evaluate(() => {document.activeElement?.blur(); window.scrollTo(0,0);});
  await page.screenshot({path:testInfo.outputPath('minrank-overview.png'), fullPage:true});
  await page.locator('#overview-security-button').click();
  const dialog = page.locator('#scheme-assumptions-dialog');
  await expect(dialog).toBeVisible();
  await expect(dialog).toContainText('Shared column space');
  await expect(dialog).toContainText('Seed expansion');
  await page.screenshot({path:testInfo.outputPath('minrank-security.png')});
  await dialog.getByRole('button', {name:'Close scheme argument'}).click();
  await page.locator('#overview-correctness-button').click();
  await expect(dialog).toBeVisible();
  await expect(dialog).toContainText('Uniform honest randomness');
  await expect(dialog.locator('.scheme-correctness-value')).toContainText('including sampling aborts');
  await expect(dialog.locator('.scheme-correctness-value')).not.toContainText('80*sum');
  const read = dialog.getByRole('link', {name:'Read correctness argument', exact:true});
  await expect(read).toHaveAttribute('href', /note=curated%3Aresearch-mr39&revision=4&sha256=2ed2d77570f417b83db1319e622f3d09b1580ca2e78781fc52d569aa5330e999/);
  await page.screenshot({path:testInfo.outputPath('minrank-correctness.png')});
  await read.click();
  await expect(page.locator('[data-nb="full"] .nb-full-title')).toHaveText('MinRank (MR39)');
});

test('scheme cards open the current scheme overview before any challenge', async ({page}) => {
  await useDataSaver(page);
  await page.goto('/#challenge?view=map');
  // Keep Alice's tour independent of the instance issued here.
  await signIn(page, 'bob', {navigate:false});
  const card = page.locator('#mobile-details');
  const open = card.getByRole('link', {name:'Open scheme', exact:true});
  await page.locator('[data-scheme="mr39"]').click();
  await expect(open).toHaveAttribute('href', '#scheme/mr39/mr39-ladder-v1');
  await expect(card.locator('.detail-actions a')).toHaveText(['Open scheme','Read research note']);
  await expect(card.locator('.map-parameters,.parameter-toggle')).toHaveCount(0);
  await expect(card.getByText(/^View (candidate )?parameters$/)).toHaveCount(0);
  await open.click();
  await expect(page.locator('#overview-workspace')).toBeVisible();
  await page.locator('#overview-challenges').click();
  await expect(page.locator('#issue-button')).toBeVisible();
  const issuance = page.waitForResponse(r => new URL(r.url()).pathname === '/api/challenges' &&
    r.request().method() === 'POST');
  await page.locator('#issue-button').click();
  const response = await issuance;
  expect(response.status()).toBe(200);
  expect((await response.json()).challenge.profile_id).toBe('mr39-m9');
  await page.goto('/#challenge?view=map');
  await page.locator('[data-scheme="mr39"]').click();

  // Follow the same comparison link that leads out of the MR39 popup.
  await card.getByRole('button', {name:/Hamming Quasi-Cyclic/}).click();
  for (const [scheme, version] of [
    ['hqc','staged-v51-research-v4'],
    ['classic-mceliece','rate-research-v2'],
    ['frodokem','anchor-research-v3'],
  ]) {
    if (scheme !== 'hqc') {
      await page.goto('/#challenge?view=map');
      await page.locator('[data-scheme="' + scheme + '"]').click();
    }
    await expect(open).toHaveAttribute('href', '#scheme/' + scheme + '/' + version);
    await expect(card.getByText(/^View (candidate )?parameters$/)).toHaveCount(0);
    await expect(card.locator('.challenge-policy summary')).toHaveText('Challenges paused');
    await card.locator('.challenge-policy summary').click();
    await expect(card.locator('.challenge-policy p')).toContainText('Past solves and points are preserved');
    await open.click();
    await expect(page.locator('#overview-workspace')).toBeVisible();
    await expect(page.locator('#overview-safety')).toBeVisible();
    await expect(page.locator('#overview-challenges')).toBeHidden();
    await expect(page.locator('#issue-button')).toBeHidden();
    await page.goto('/#challenge/' + scheme + '/' + version + '?view=challenge');
    await expect(page).toHaveURL(url => url.hash.startsWith('#scheme/' + scheme + '/' + version));
    await expect(page.locator('#workspace')).toBeHidden();
  }
});

test('refreshing a paused scheme keeps the historical leaderboard read-only',async({page})=>{
  await useDataSaver(page);
  const route='#challenge/frodokem/anchor-research-v3?profile=frodo-lwe-v3-tier-1&view=leaderboard';
  await page.goto('/'+route);
  await signIn(page,'bob',{navigate:false});
  await expect(page.locator('#workspace')).toBeVisible();
  const refresh=page.locator('#refresh-leaderboard');
  await expect(refresh).toBeEnabled();
  const response=page.waitForResponse(r=>new URL(r.url()).pathname.startsWith('/api/schemes'));
  await refresh.click();
  await response;
  await expect(refresh).toBeEnabled();
  await expect(page).toHaveURL(url=>url.hash===route);
  await expect(page.locator('#workspace')).toBeVisible();
  await expect(page.locator('#issue-button')).toBeHidden();
  await expect(page.locator('.tier-record-challenge')).toHaveCount(0);
});

for (const width of [1440,390]) test('real locks retain research and the tour selects MinRank at '+width+'px',async({page},testInfo)=>{
  await page.setViewportSize({width,height:950});await useDataSaver(page);
  await page.goto('/#challenge');await signIn(page,'alice',{navigate:false});
  const writes=[];page.on('request',request=>{if(request.method()==='POST'&&new URL(request.url()).pathname==='/api/challenges')writes.push(request);});
  await page.goto('/#scheme/rsa-kem/5');
  await expect(page.locator('#overview-safety')).toBeVisible();
  await expect(page.locator('#overview-safety')).toContainText('protects widely deployed systems');
  await expect(page.locator('#overview-challenges')).toBeHidden();
  await expect(page.locator('#overview-stage-control')).toBeVisible();
  await page.goto('/#challenge/rsa-kem/5?view=challenge');
  await expect(page).toHaveURL(/#scheme\/rsa-kem\/5/);
  await expect(page.locator('#overview-safety')).toBeVisible();
  await expect(page.locator('#workspace')).toBeHidden();
  // The user retained the familiar Level label for parameter navigation. It
  // does not restore challenge issuance, progress or attack-record controls.
  await expect(page.locator('#overview-stage-label')).toHaveText('Level 1');
  await expect(page.locator('#issue-button')).toBeHidden();
  await expect(page.locator('#use-agent')).toBeHidden();
  await page.screenshot({path:testInfo.outputPath('Locked-challenge.png')});
  expect(writes).toEqual([]);
  await page.goto('/#challenge?view=map');
  const map=page.locator('.nb-map-panel');
  const rsa=map.locator('[data-scheme="rsa-kem"]');
  await expect(rsa).toBeVisible();
  const filter=map.getByRole('button',{name:'Challenges only',exact:true});
  await expect(filter).toHaveAttribute('aria-pressed','false');
  await expect(rsa).not.toHaveClass(/has-challenge/);
  await expect(rsa).not.toHaveAccessibleName(/challenge available/);
  await filter.click();await expect(rsa).toBeHidden();
  await expect(map.locator('[data-scheme="mr39"]')).toBeVisible();
  await expect(map.locator('.region-point:visible')).toHaveCount(1);
  await filter.click();await expect(rsa).toBeVisible();
  await rsa.click();
  await expect(map.locator('.challenge-policy summary')).toHaveText('Challenges unavailable');
  await expect(map.locator('.challenge-policy p')).toBeHidden();
  await map.locator('.challenge-policy summary').click();
  await expect(map.locator('.challenge-policy p')).toContainText('widely deployed systems');
  await expect(map.getByRole('link',{name:'Open scheme',exact:true})).toHaveAttribute('href','#scheme/rsa-kem/5');
  await expect(map.locator('.map-parameters,.parameter-toggle')).toHaveCount(0);
  await expect(map.getByText(/^View (candidate )?parameters$/)).toHaveCount(0);
  await expect(map.getByRole('link',{name:'Open challenge',exact:true})).toHaveCount(0);
  await expect(map.getByRole('link',{name:'Read research note',exact:true})).toBeVisible();
  await page.goto('/#home');
  await expect(page.locator('.home-weekly-card')).toHaveAttribute('data-weekly-scheme','mr39');
  await expect(page.locator('.home-weekly-card')).toHaveAttribute('href',/^#challenge\/mr39\/mr39-ladder-v1\?profile=mr39-m9&view=challenge$/);
  await page.locator('#home-get-started').click();
  const tour=page.locator('.orientation-card');
  await tour.locator('.guide-next').click();
  await expect(tour.locator('.orientation-body')).toContainText('MinRank');
  await tour.locator('.guide-next').click();
  await expect(page).toHaveURL(/#scheme\/mr39\/mr39-ladder-v1/);
  await expect(page.locator('#overview-safety')).toBeHidden();
  await expect(page.locator('#overview-challenges')).toBeVisible();
  await tour.getByRole('combobox',{name:'Jump to a guide section'}).selectOption('challenges');
  await expect(page).toHaveURL(/#challenge\/mr39\/mr39-ladder-v1.*view=challenge/);
  await expect(page.locator('#workspace')).toBeVisible();
  await expect(page.locator('#issue-button')).toBeVisible();
  expect(writes).toEqual([]);
  await page.screenshot({path:testInfo.outputPath('Frodo-tour.png')});
});
