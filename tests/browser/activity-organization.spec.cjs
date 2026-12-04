const {test,expect,signIn,useDataSaver}=require('./helpers.cjs');

for(const width of [1440,390])test('scheme proposal drafts appear under Schemes activity at '+width+'px',async({page})=>{
 await page.setViewportSize({width,height:1000});await useDataSaver(page);
 await page.goto('/#propose');await signIn(page,width===1440?'formsdesktop':'formsmobile',{navigate:false});
 await page.locator('#proposal-write-note').click();
 const dialog=page.locator('#proposal-note-editor dialog[data-nb="dialog"]'),title='Scheme activity organization '+width;
 await dialog.locator('[name="title"]').fill(title);await dialog.locator('[name="body"]').fill('A private proposal draft for the local browser check.');
 await dialog.getByRole('button',{name:'Save proposal draft',exact:true}).click();await expect(dialog).toBeHidden();
 await expect(page.locator('#proposal-list')).toContainText(title);
 await page.goto('/#activity?kind=notes');await expect(page.locator('#activity-notes')).toHaveAttribute('aria-busy','false');
 await expect(page.locator('#activity-notes')).not.toContainText(title);
 await page.locator('#activity-tab-schemes').click();
 const proposals=page.locator('#activity-proposals');await expect(proposals).toContainText(title);
 await expect(proposals).toContainText('Proposed scheme');await expect(proposals).toContainText('Private');
 await expect(page.locator('#activity-schemes-section')).toContainText('Challenge attempts');
 expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
 await proposals.getByRole('link').filter({hasText:title}).click();await expect(page.locator('.nb-full-title')).toHaveText(title);
});

test('resizing and an interrupted anonymous refresh do not show a false landing-page outage',async({page})=>{
 await page.goto('/#home');await expect(page.locator('#access-sign-in')).toBeVisible();
 await page.setViewportSize({width:800,height:700});
 await page.route('**/api/session',route=>route.abort('aborted'));
 await page.evaluate(()=>synchronizeSession());await expect(page.locator('#global-message')).toBeHidden();
 await expect(page.locator('#access-sign-in')).toBeVisible();
 await page.unroute('**/api/session');await page.evaluate(()=>synchronizeSession());
 await expect(page.locator('#global-message')).toBeHidden();
});
