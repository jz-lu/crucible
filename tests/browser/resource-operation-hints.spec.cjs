const {test, expect, signIn} = require('./helpers.cjs');

for (const width of [1440,390]) {
  test(`operation hints close after pointer clicks and retain keyboard access at ${width}px`,async({page,browserName},testInfo)=>{
    await page.setViewportSize({width,height:1000});
    // Enable the current presentation on the portable fixture. Authentication
    // still comes from the real local session; no resource evidence is invented.
    await page.route(url=>['/api/session','/api/auth/login'].includes(url.pathname),async route=>{
      const response=await route.fetch();if(response.status()!==200)return route.fulfill({response});
      const data=await response.json();data.capabilities={...data.capabilities,note_justifications:true};
      return route.fulfill({response,json:data});
    });
    await page.goto('/#scheme/teaching-dh-kem/4');
    await signIn(page,'bob',{navigate:false});
    await expect(page.locator('#overview-resources')).toHaveJSProperty('open',true);
    // This fixture uses an archived release without a measurement report.
    // The loading state has a different height and moves the hover target.
    for (const id of ['public','computation']) {
      await expect(page.locator('#overview-chart-'+id+' .overview-empty-title')).toHaveText('No measurements available in this view');
    }
    const group=page.locator('#overview-chart-computation .resource-operation-options');
    const visibleHints=group.locator('[role=tooltip]:visible');
    for(const name of ['keygen','encapsulate','decapsulate']){
      const button=group.locator(`[data-resource-operation="${name}"]`);
      await button.hover();
      await expect(group.locator('[role=tooltip]:visible')).toHaveCount(1);
      await button.click();
      await expect(button).toHaveAttribute('aria-pressed','true');
      await page.mouse.move(0,0);
      await expect(visibleHints).toHaveCount(0);
      await expect(button).toBeFocused();
    }
    const first=group.locator('[data-resource-operation="keygen"]');
    // Start before this group and reach it with a genuine keyboard action.
    // As in the map journey, Option+Tab includes controls in macOS WebKit.
    const nextKey=browserName==='webkit' && process.platform==='darwin' ? 'Alt+Tab' : 'Tab';
    await page.locator('#overview-resources > summary').focus();
    for(let i=0;i<12 && !await first.evaluate(el=>el===document.activeElement);i++)await page.keyboard.press(nextKey);
    await expect(first).toBeFocused();
    await expect(first.locator('..').getByRole('tooltip')).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(visibleHints).toHaveCount(0);
    await page.keyboard.press(nextKey);
    const second=group.locator('[data-resource-operation="encapsulate"]');
    await expect(second).toBeFocused();
    await expect(second.locator('..').getByRole('tooltip')).toBeVisible();
    await page.keyboard.press('Enter');
    await expect(second).toBeFocused();
    await expect(second.locator('..').getByRole('tooltip')).toBeVisible();
    await page.keyboard.press(nextKey);await page.keyboard.press(nextKey);
    await expect(visibleHints).toHaveCount(0);
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
    await page.screenshot({path:testInfo.outputPath('operation-hints-settled.png'),fullPage:true});
  });
}
