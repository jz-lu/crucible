const {test,expect,signIn}=require('./helpers.cjs');

async function openFeedback(page){
 await page.locator('#account-handle').hover();
 await page.locator('#feedback-button').click();
 await expect(page.locator('#feedback-dialog')).toBeVisible();
}

for(const width of [1440,390])test('feedback preserves drafts on dismissal and sends once at '+width+'px',async({page})=>{
 await page.setViewportSize({width,height:900});await page.goto('/#about');await signIn(page,'alice',{navigate:false});
 await openFeedback(page);await page.locator('#feedback-message').fill('The graph legend could be clearer.');
 await page.keyboard.press('Escape');await expect(page.locator('#feedback-dialog')).toBeHidden();
 await expect(page.locator('#account-menu-panel')).toBeHidden();
 await expect(page.locator('#account-handle')).toBeFocused();
 await openFeedback(page);await expect(page.locator('#feedback-message')).toHaveValue('The graph legend could be clearer.');
 await page.mouse.click(2,2);await expect(page.locator('#feedback-dialog')).toBeHidden();
 await expect(page.locator('#account-menu-panel')).toBeHidden();
 await openFeedback(page);
 let release;const held=new Promise(resolve=>{release=resolve;});const writes=[];
 await page.route('**/api/feedback',async route=>{writes.push(route.request().postDataJSON());await held;await route.fulfill({json:{status:'sent'}});});
 await page.locator('#feedback-send').click();await expect(page.locator('#feedback-send')).toBeDisabled();
 await page.locator('#feedback-form').evaluate(form=>form.dispatchEvent(new Event('submit',{bubbles:true,cancelable:true})));
 release();await expect(page.locator('#feedback-status')).toContainText('has been sent');
 expect(writes).toEqual([{message:'The graph legend could be clearer.'}]);await expect(page.locator('#feedback-send')).toBeHidden();
 expect(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth)).toBe(false);
 await page.locator('#feedback-cancel').click();await expect(page.locator('#account-menu-panel')).toBeHidden();
 await openFeedback(page);await expect(page.locator('#feedback-message')).toHaveValue('');
});

test('failed feedback stays editable and is not retried automatically',async({page})=>{
 await page.goto('/#about');await signIn(page,'alice',{navigate:false});await openFeedback(page);
 let writes=0;await page.route('**/api/feedback',route=>{writes++;return route.abort();});
 await page.locator('#feedback-message').fill('Keep this report when delivery fails.');await page.locator('#feedback-send').click();
 await expect(page.locator('#feedback-error')).toContainText("couldn't confirm delivery");
 await expect(page.locator('#feedback-message')).toBeEnabled();await expect(page.locator('#feedback-message')).toHaveValue('Keep this report when delivery fails.');
 expect(writes).toBe(1);await page.keyboard.press('Escape');await openFeedback(page);
 await expect(page.locator('#feedback-message')).toHaveValue('Keep this report when delivery fails.');
 await page.keyboard.press('Escape');await page.locator('#account-handle').hover();await page.locator('#logout-button').click();
 await expect(page.locator('#feedback-message')).toHaveValue('');
});
