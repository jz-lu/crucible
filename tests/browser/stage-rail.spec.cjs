const {test, expect, signIn} = require('./helpers.cjs');

// Both pages use the same native range control and visual record markers.
async function assertSharedLevelControl(page, testInfo, label) {
 const challenge=page.locator('#size-slider');
 const before=await challenge.evaluate(el=>({appearance:getComputedStyle(el).appearance,accent:getComputedStyle(el).accentColor,width:el.getBoundingClientRect().width}));
 const value=await challenge.getAttribute('aria-valuetext'),route=page.url();
 await page.locator('#scheme-back').click();await expect.poll(()=>page.locator('#overview-stage-slider').getAttribute('aria-valuetext').then(text=>(text||'').split(' · ')[0])).toBe(value);
 const overview=await page.locator('#overview-stage-slider').evaluate(el=>({appearance:getComputedStyle(el).appearance,accent:getComputedStyle(el).accentColor,width:el.getBoundingClientRect().width}));
 expect(before.appearance).toBe(overview.appearance);expect(before.accent).toBe(overview.accent);expect(Math.abs(before.width-overview.width)).toBeLessThan(2);
 await page.screenshot({path:testInfo.outputPath(label+'-scheme.png')});await page.goto(route);await expect(challenge).toHaveAttribute('aria-valuetext',value);
}

for (const width of [1440, 390]) {
  test(`exact-profile levels retain their identity with the shared native slider at ${width}px`, async ({page}, testInfo) => {
    await page.setViewportSize({width, height:1000});
    const posts = [];
    page.on('request', request => {if (request.method() === 'POST') posts.push(new URL(request.url()).pathname);});
    // Transform only metadata returned by real authorized fixture GETs. This
    // exercises exact-profile CSS with the portable DH ladder, not Frodo KEM
    // generation, receipt acceptance, or a real recovery claim.
    await page.route('**/api/schemes?*', async route => {
      const response = await route.fetch();
      if (response.status() !== 200) return route.fulfill({response});
      const data = await response.json();
      const decorate = release => {
        if (release.id === 'teaching-dh-kem' && release.version === '4') {
          release.record_inheritance = false;
          for (const profile of release.profiles || []) profile.record_inheritance = false;
          release.recovered_profile_ids = [40, 240].flatMap(start => Array.from({length:20}, (_, i) => 'dh-' + (start + i)));
          release.largest_recovered_profile_id = 'dh-259'; release.next_profile_id = 'dh-20';
        }
        (release.previous_releases || []).forEach(decorate);
      };
      (data.schemes || data.releases || []).forEach(decorate); if (data.scheme) decorate(data.scheme);
      await route.fulfill({response, json:data});
    });
    await page.goto('/#challenge/teaching-dh-kem/4?profile=dh-40&view=leaderboard');
    await signIn(page, 'bob', {navigate:false});
    const slider = page.locator('#size-slider');
    await expect(slider).toHaveValue('20');
    await expect(slider).toHaveAttribute('max', '280');
    await expect(slider).toHaveAttribute('aria-valuetext',/Challenge level 40/);
    await expect(page.locator('#tier-size-jump')).toBeHidden();await expect(page.locator('#challenge-level-markers .is-record')).toContainText('259');
    await assertSharedLevelControl(page,testInfo,'exact-level');
    await slider.evaluate(el=>{el.value='130';el.dispatchEvent(new Event('input',{bubbles:true}));el.dispatchEvent(new Event('change',{bubbles:true}));});
    await expect(slider).toHaveValue('130');await expect(page).toHaveURL(/profile=dh-150&view=challenge/);await expect(slider).toHaveAttribute('aria-valuetext',/Challenge level 150/);
    await page.screenshot({path:testInfo.outputPath('exact-unsolved-level.png'),fullPage:true});
    expect(posts).toEqual(['/api/auth/login']);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  });

  test(`a six-position level control refreshes its record marker without moving the focused selection at ${width}px`, async ({page}, testInfo) => {
    await page.setViewportSize({width, height:1000});
    const posts=[]; let recovered=[20,21,22];
    page.on('request',request=>{if(request.method()==='POST')posts.push(new URL(request.url()).pathname);});
    // Six rendering positions copied from real authorized portable metadata.
    // No ML-KEM generation, receipt acceptance, or production recovery claim.
    await page.route('**/api/schemes?*',async route=>{
      const response=await route.fetch();
      if(response.status()!==200)return route.fulfill({response});
      const data=await response.json();
      const decorate=release=>{
        if(release.id==='teaching-dh-kem'&&release.version==='4'){
          release.record_inheritance=false;
          if(release.profiles)release.profiles=release.profiles.filter(profile=>/^dh-2[0-5]$/.test(profile.id)).map(profile=>{
            const stage=Number(profile.id.slice(3))-19;
            return {...profile,stage_number:stage,instance_size:stage,stage_position:stage,stage_label:'Challenge level '+stage,record_inheritance:false};
          });
          release.default_progression={...release.default_progression,stage_count:6};
          release.recovered_profile_ids=recovered.map(stage=>'dh-'+stage);
          release.largest_recovered_profile_id='dh-'+Math.max(...recovered);
          release.next_profile_id='dh-'+[20,21,22,23,24,25].find(stage=>!recovered.includes(stage));
        }
        (release.previous_releases||[]).forEach(decorate);
      };
      (data.schemes||data.releases||[]).forEach(decorate);if(data.scheme)decorate(data.scheme);
      await route.fulfill({response,json:data});
    });
    await page.goto('/#challenge/teaching-dh-kem/4?profile=dh-25&view=leaderboard');
    await signIn(page,'bob',{navigate:false});
    const slider=page.locator('#size-slider');
    await expect(slider).toHaveValue('5');await expect(slider).toHaveAttribute('max','5');
    await slider.focus();
    await expect(page.locator('#challenge-level-markers .is-record')).toContainText('3');
    const hash=await page.evaluate(()=>location.hash);
    recovered=[20,21,22,23];await page.evaluate(()=>refreshProfiles({background:true}));
    await expect(slider).toBeFocused();await expect(slider).toHaveValue('5');expect(await page.evaluate(()=>location.hash)).toBe(hash);
    await expect(page.locator('#challenge-level-markers .is-record')).toContainText('4');
    recovered=[20,22];await page.evaluate(()=>refreshProfiles({background:true}));
    await expect(page.locator('#challenge-level-markers .is-record')).toContainText('3');await expect(slider).toHaveValue('5');
    await assertSharedLevelControl(page,testInfo,'six-levels');
    expect(posts).toEqual(['/api/auth/login']);
  });
}
