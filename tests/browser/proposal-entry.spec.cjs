const {test,expect,signIn} = require('./helpers.cjs');
for(const width of [1440,390]) test('the proposal entry exposes its agent handoff at '+width+'px',async({page},testInfo)=>{
  await page.setViewportSize({width,height:900});await page.goto('/#propose');
  await signIn(page,'alice',{navigate:false});
  const writes=[];page.on('request',r=>{if(r.method()==='POST')writes.push(new URL(r.url()).pathname);});
  await expect(page.locator('#proposal-title')).toHaveText('Propose a scheme');
  await expect(page.locator('#how-it-works')).toBeDisabled();
  await page.getByRole('button',{name:'Work with an agent',exact:true}).click();
  await expect(page.locator('#proposal-agent-instructions')).toBeVisible();
  await expect(page.locator('#proposal-agent-text')).toContainText('Only when I ask you to submit');
  await expect(page.getByRole('button',{name:'Copy prompt',exact:true})).toBeVisible();
  expect(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth)).toBe(false);
  expect(writes).toEqual([]);
  await page.screenshot({path:testInfo.outputPath('proposal-agent.png'),fullPage:true});
});
