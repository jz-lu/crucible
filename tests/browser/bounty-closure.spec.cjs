const {test, expect, signIn, accountAction} = require('./helpers.cjs');

for (const width of [1440,390,320]) test(`reviewer closes an obsolete bounty with a public reason (${width}px)`,async({page},info)=>{
  test.setTimeout(90000); await page.setViewportSize({width,height:950});
  const errors=[];page.on('pageerror',error=>errors.push(error.message));
  const panel=()=>page.locator('[data-nb="bounties"]:visible');
  async function as(actor){
    if(await page.locator('#account-menu').isVisible())await accountAction(page,'#logout-button');
    await signIn(page,actor);
  }
  await as('queueauthor');
  const id=await page.evaluate(async width=>{
    const value=await api('/api/bounties/proposals',{idempotency_key:crypto.randomUUID(),
      policy_id:(await api('/api/me/bounty-allowance')).policy.id,confirm_cost_units:1,
      terms:{title:'Synthetic obsolete task '+width,summary:'Disposable closure workflow.',background_tags:[],scope:3,
        completion_criteria:'The originally requested result.',verification_plan:'Review the exact published evidence.',source_notes:[]}});
    return value.bounty.id;
  },width);
  await as('queuereviewer');
  await page.evaluate(async id=>{
    const {bounty}=await api('/api/bounties/'+id);
    await api('/api/bounties/'+id+'/admission-decisions',{expected_version:bounty.version,terms_sha256:bounty.terms_sha256,
      idempotency_key:crypto.randomUUID(),decision:'approved',reason:'Private admission review, not the closure reason.',
      checks:{scope:true,verification:true,duplicates:true,ownership:true}});
  },id);
  await page.goto('/#reviews?section=bounties');
  await panel().getByRole('link',{name:'Active bounties',exact:true}).click();
  const row=panel().locator('[data-bounty="'+id+'"]');await expect(row).toBeVisible();await row.click();
  await panel().getByRole('button',{name:'Close bounty',exact:true}).click();
  await expect(panel().getByLabel('Public reason for closing',{exact:true})).toBeVisible();
  await panel().getByLabel('Public reason for closing',{exact:true}).fill('The requested result was independently published, so this bounty no longer offers points.');
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
  await page.screenshot({path:info.outputPath('closure-confirmation.png'),fullPage:true});
  const receipt=page.waitForResponse(response=>new URL(response.url()).pathname==='/api/bounties/'+id+'/closures'&&response.request().method()==='POST');
  await panel().getByRole('button',{name:'Confirm closure',exact:true}).click();
  const response=await receipt;expect(response.status()).toBe(200);
  const result=await response.json();expect(result.bounty.status).toBe('closed');expect(result.bounty.award).toBeNull();
  await expect(panel().locator('.bty-closure')).toContainText('The requested result was independently published');
  await as('bob');await page.goto('/#bounties?status=past');
  await expect(panel().locator('[data-bounty="'+id+'"]')).toContainText('Closed');
  await panel().locator('[data-bounty="'+id+'"] '+'.bty-next-step').click();
  await expect(panel().locator('.bty-closure')).toContainText('no longer offers points');
  await expect(panel()).not.toContainText('Private admission review');
  for(const name of ['Close bounty','Submit a solution','Boost this bounty'])await expect(panel().getByRole('button',{name,exact:true})).toHaveCount(0);
  await page.screenshot({path:info.outputPath('closed-public-bounty.png'),fullPage:true});
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
  await panel().getByRole('button',{name:'← Past bounties',exact:true}).click();
  await panel().getByRole('button',{name:'Active bounties',exact:true}).click();
  await expect(panel().locator('[data-bounty="'+id+'"]')).toHaveCount(0);
  expect(errors).toEqual([]);
});
