const {test,expect,signIn,useDataSaver}=require('./helpers.cjs');

for(const width of [1440,390])test('account sign-in lands on Home and the hover menu includes My account at '+width+'px',async({page},testInfo)=>{
 await page.setViewportSize({width,height:1000});await useDataSaver(page);
 await page.goto('/#person');await signIn(page,'alice',{navigate:false});
 await expect(page).toHaveURL(/#home$/);await expect(page.locator('#home-workspace')).toBeVisible();
 await page.locator('#account-handle').hover();const menu=page.locator('#account-menu-panel');
 await expect(menu).toBeVisible();await expect(menu.locator('button:visible')).toHaveText(['My activity','My account','Feedback','Sign out']);
 await expect(menu.locator('#review-center-button')).toBeHidden();
 await page.locator('#account-handle').focus();await page.keyboard.press('ArrowDown');await expect(page.locator('#history-button')).toBeFocused();
 await page.keyboard.press('ArrowDown');await expect(page.locator('#account-button')).toBeFocused();
 await page.keyboard.press('Enter');await expect(page).toHaveURL(/#person\/browser_alice$/);await expect(menu).toBeHidden();
 await page.goto('/#scheme/teaching-dh-kem/4');await expect(page.locator('#overview-resources')).toHaveAttribute('open','');
 const resources=page.locator('#overview-resource-charts');
 await expect(resources.locator('[data-overview-metric="ram"]')).toHaveCount(2);
 for(const button of await resources.locator('[data-overview-metric="ram"]').all())await expect(button).toBeVisible();
 for(const button of await resources.locator('[data-overview-metric="quantum"]').all())await expect(button).toBeHidden();
 await resources.scrollIntoViewIfNeeded();expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
 await page.screenshot({path:testInfo.outputPath('resource-model-controls.png'),fullPage:true});
 await page.locator('#overview-resources > summary').click();await expect(page.locator('#overview-resources')).not.toHaveAttribute('open','');
 await page.locator('#overview-stage-slider').focus();await page.keyboard.press('Home');await page.keyboard.press('ArrowRight');
 await expect(page.locator('#overview-resources')).not.toHaveAttribute('open','');
});
