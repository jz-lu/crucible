const {test,expect,signIn} = require('./helpers.cjs');
for(const width of [1440,390]) test('the proposal introduction offers its guide and agent handoff at '+width+'px',async({page},testInfo)=>{
  await page.setViewportSize({width,height:900});await page.goto('/#propose');
  await signIn(page,'alice',{navigate:false});
  const writes=[];page.on('request',r=>{if(r.method()==='POST')writes.push(new URL(r.url()).pathname);});
  await expect(page.locator('#proposal-title')).toHaveText('Propose a scheme');
  await expect(page.locator('#proposal-context')).toContainText('submit a saved note for human review');
  await expect(page.getByRole('link',{name:'Read the proposal guide'})).toBeVisible();
  await expect(page.locator('#proposal-manual-tools')).toBeHidden();
  for (const selector of ['#proposal-read-guide','#proposal-use-agent']) {
    const bounds = await page.locator(selector).boundingBox();
    expect(bounds.height).toBeGreaterThanOrEqual(44);
    expect(bounds.width).toBeGreaterThan(250);
  }
  await expect(page).toHaveURL(/#propose$/);
  await expect(page.locator('#how-it-works')).toBeDisabled();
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
  await expect(page.locator('.nb-full-title')).toContainText('Proposal advice');
  await expect(page.getByRole('heading',{name:/What you are proposing$/})).toBeVisible();
  await expect(page.getByRole('heading',{name:/What happens after submission$/})).toBeVisible();
  await expect(page.locator('[data-nb="full"]')).not.toContainText('Archived from the featured collection');
  expect(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth)).toBe(false);
  expect(writes).toEqual([]);
  await page.screenshot({path:testInfo.outputPath('proposal-guide.png'),fullPage:true});
});
