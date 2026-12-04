const {test,expect,signIn,navigationAction,holdResponse}=require('./helpers.cjs');

for(const width of [1440,390])test('account menu dismisses outside, after navigation, and after a dialog at '+width+'px',async({page})=>{
 await page.setViewportSize({width,height:900});await page.goto('/#home');await signIn(page,'alice',{navigate:false});
 const handle=page.locator('#account-handle'),panel=page.locator('#account-menu-panel');
 await page.mouse.move(2,850);await handle.hover();await expect(panel).toBeVisible();
 await page.mouse.click(8,850);await expect(panel).toBeHidden();
 await handle.click();await expect(page).toHaveURL(/#person\/browser_alice$/);
 await handle.click(); // Same-route activation can leave pointer focus on the trigger.
 await page.mouse.move(2,850);await handle.hover();await expect(panel).toBeVisible();
 await page.mouse.move(2,850);await expect(panel).toBeHidden();
 // Keyboard users can explicitly open again without losing their place.
 await handle.focus();await page.keyboard.press('ArrowDown');await expect(panel).toBeVisible();
 await expect(panel.locator('button').first()).toBeFocused();
 await page.keyboard.press('Escape');await expect(panel).toBeHidden();await expect(handle).toBeFocused();
 await page.keyboard.press('ArrowDown');await page.locator('#feedback-button').focus();await page.keyboard.press('Enter');
 await expect(page.locator('#feedback-dialog')).toBeVisible();await expect(panel).toBeHidden();
 await page.keyboard.press('Escape');await expect(page.locator('#feedback-dialog')).toBeHidden();
 await expect(panel).toBeHidden();await expect(handle).toBeFocused();
 await page.keyboard.press('ArrowDown');await expect(panel).toBeVisible();
 // An outside widget may consume its own click; dismissal still happens.
 await page.locator('#theme-toggle').evaluate(element=>element.addEventListener('click',event=>event.stopPropagation(),{once:true}));
 await page.locator('#theme-toggle').click();await expect(panel).toBeHidden();
});

for(const width of [1440,390])test('note and bounty suggestions stay dismissed after late responses at '+width+'px',async({page})=>{
 await page.setViewportSize({width,height:900});await signIn(page);
 await page.locator('[data-nb="new"]').click();
 const dialog=page.locator('#notebook-workspace dialog[data-nb="dialog"]');
 const tags=dialog.getByRole('combobox',{name:'Tags',exact:true});
 const pendingTags=await holdResponse(page,url=>url.pathname==='/api/notebook/tags'&&url.searchParams.get('q')==='dismiss-check');
 try{
  await tags.fill('dismiss-check');await pendingTags.arrived;
  await expect(tags).toHaveAttribute('aria-expanded','true');
  await dialog.locator('[name="title"]').click();await expect(tags).toHaveAttribute('aria-expanded','false');
  pendingTags.release();await pendingTags.delivered;
  await expect(dialog.locator('.nb-tag-dropdown')).toBeHidden();
 }finally{pendingTags.release();await pendingTags.remove();}
 await tags.fill('');await dialog.getByRole('button',{name:'Cancel',exact:true}).click();
 await expect(dialog).toBeHidden();
 await navigationAction(page,'#nav-bounties');
 const bounties=page.locator('[data-nb="bounties"]:visible');
 await bounties.getByRole('button',{name:'Propose a bounty',exact:true}).click();
 const notes=bounties.getByRole('combobox',{name:'Source-note citations'});
 const pendingNotes=await holdResponse(page,url=>url.pathname==='/api/notebook/notes'&&url.searchParams.get('q')==='dismiss-check');
 try{
  await notes.fill('dismiss-check');await pendingNotes.arrived;
  await expect(notes).toHaveAttribute('aria-expanded','true');
  await bounties.getByLabel('The task',{exact:true}).click();await expect(notes).toHaveAttribute('aria-expanded','false');
  pendingNotes.release();await pendingNotes.delivered;
  await expect(bounties.locator('.bty-note-dropdown')).toBeHidden();
 }finally{pendingNotes.release();await pendingNotes.remove();}
 await notes.click();await expect(notes).toHaveAttribute('aria-expanded','true');
 await page.keyboard.press('Escape');await expect(notes).toHaveAttribute('aria-expanded','false');
 await notes.click();await expect(notes).toHaveAttribute('aria-expanded','true');
 await bounties.getByLabel('The task',{exact:true}).focus();await expect(notes).toHaveAttribute('aria-expanded','false');
});

test('compact navigation dismisses on outside pointer and focus departure',async({page})=>{
 await page.setViewportSize({width:390,height:900});await page.goto('/#home');await signIn(page,'alice',{navigate:false});
 const toggle=page.locator('#primary-nav-toggle'),panel=page.locator('#primary-nav-panel');
 await toggle.click();await expect(panel).toBeVisible();
 await page.mouse.click(8,850);await expect(panel).toBeHidden();
 await toggle.focus();await page.keyboard.press('ArrowDown');await expect(panel).toBeVisible();
 await page.locator('#theme-toggle').focus();await expect(panel).toBeHidden();
 await toggle.click();await page.keyboard.press('Escape');await expect(panel).toBeHidden();await expect(toggle).toBeFocused();
});
