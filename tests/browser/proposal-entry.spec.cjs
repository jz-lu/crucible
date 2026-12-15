const {test,expect,signIn} = require('./helpers.cjs');
for(const width of [1440,390]) test('the proposal introduction offers its guide and agent handoff at '+width+'px',async({page},testInfo)=>{
  await page.setViewportSize({width,height:900});await page.goto('/#propose');
  await signIn(page,'alice',{navigate:false});
  const writes=[];page.on('request',r=>{if(r.method()==='POST')writes.push(new URL(r.url()).pathname);});
  await expect(page.locator('#proposal-title')).toHaveText('Propose a scheme');
  await expect(page.locator('#proposal-context')).toContainText('submit a saved note for human review');
  await expect(page.getByRole('link',{name:'Read the proposal guide'})).toBeVisible();
  await expect(page.locator('#proposal-write-note')).toBeVisible();
  expect((await page.locator('#proposal-write-note').boundingBox()).height).toBeGreaterThanOrEqual(56);
  await expect(page.locator('#proposal-manual-tools')).toBeHidden();
  for (const selector of ['#proposal-read-guide','#proposal-use-agent']) {
    const bounds = await page.locator(selector).boundingBox();
    expect(bounds.height).toBeGreaterThanOrEqual(44);
    // Removing the decorative arrow intentionally shortened the guide link.
    // Keep the hit target and complete label readable, not its old pixel width.
    expect(bounds.width).toBeGreaterThanOrEqual(44);
    expect(await page.locator(selector).evaluate(el=>el.scrollWidth<=el.clientWidth)).toBe(true);
  }
  await expect(page).toHaveURL(/#propose$/);
  if(width===1440)expect(await page.locator('.proposal-start-panel p:not(.eyebrow)').evaluate(el=>el.getBoundingClientRect().height<=parseFloat(getComputedStyle(el).lineHeight)+1)).toBe(true);
  await expect(page.locator('#how-it-works')).toBeEnabled();
  expect(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth)).toBe(false);
  await page.screenshot({path:testInfo.outputPath('proposal-introduction.png'),fullPage:true});
  await page.getByRole('button',{name:'Work with an agent',exact:true}).click({position:{x:8,y:8}});
  await expect(page.locator('#proposal-agent-instructions')).toBeVisible();
  await expect(page.locator('#proposal-agent-text')).toContainText('Only submit for publication and review when I ask');
  await expect(page.getByRole('button',{name:'Copy prompt',exact:true})).toBeVisible();
  expect(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth)).toBe(false);
  expect(writes).toEqual([]);
  await page.screenshot({path:testInfo.outputPath('proposal-agent.png'),fullPage:true});
  await page.getByRole('link',{name:'Read the proposal guide'}).click();
  const guide=page.locator('#notebook-workspace [data-nb="full"]');
  await expect(guide).toBeVisible();await expect(page).toHaveURL(/#notebook\?note=curated%3Aproposal-advice&from=propose$/);
  await expect(guide.locator('.nb-full-title')).toContainText('Proposal advice');
  await expect(guide).toContainText('Two review levels');
  await expect(guide).toContainText('Publish and submit proposal');
  await expect(guide).toContainText('Once the revision is published');
  await expect(guide.getByRole('link',{name:'Crucible KEM repository'})).toHaveAttribute('href','https://github.com/countableclouds/crucible-kems');
  await expect(guide).not.toContainText('human scheme review can begin while that check is pending');
  await expect(guide).toContainText('Purpose: propose a concrete change');
  expect(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth)).toBe(false);
  expect(writes).toEqual([]);
  await page.screenshot({path:testInfo.outputPath('proposal-guide.png'),fullPage:true});
  await guide.getByRole('button',{name:'← Propose a scheme',exact:true}).click();await expect(page).toHaveURL(/#propose$/);
  await page.locator('#proposal-write-note').click();
  const editor=page.locator('#proposal-note-editor dialog');
  await expect(editor).toHaveAttribute('aria-label','New proposal note');await expect(page).toHaveURL(/#propose$/);
  await editor.getByRole('button',{name:'Cancel',exact:true}).click();await expect(editor).toBeHidden();
  await page.locator('#proposal-write-note').click();await expect(editor).toBeVisible();
  const title='Saved proposal from its page '+width+' '+testInfo.project.name+' '+testInfo.retry;
  await editor.locator('[name="title"]').fill(title);await editor.locator('[name="body"]').fill('Private browser test draft with no cryptographic claim.');
  await editor.getByRole('button',{name:'Save proposal draft',exact:true}).click();await expect(editor).toBeHidden();
  await expect(page).toHaveURL(/#propose$/);await expect(page.locator('#proposal-list')).toContainText(title);
  await page.reload();await expect(page.locator('#proposal-list')).toContainText(title);
  const saved=page.locator('#proposal-list .proposal-list-entry').filter({hasText:title});await expect(saved).toContainText('Draft');
  await saved.click();await expect(guide.locator('.nb-full-title')).toHaveText(title);
  await guide.getByRole('button',{name:'← Propose a scheme',exact:true}).click();await expect(page).toHaveURL(/#propose$/);
});
