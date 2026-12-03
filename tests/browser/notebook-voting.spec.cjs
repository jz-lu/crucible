const {test,expect,signIn,useDataSaver,holdResponse} = require('./helpers.cjs');

for (const width of [1440,390]) test(`vote and undo stay responsive across delayed real receipts at ${width}px`,async({page},testInfo)=>{
  await page.setViewportSize({width,height:1000});await useDataSaver(page);
  await signIn(page,width===1440?'discoverydesktop':'discoverymobile');
  await page.goto('/#notebook?note=curated:research-finite-field-dh');
  const control=page.locator('[data-nb="full"] .nb-vote-control');
  await expect(control).toBeVisible();await expect(control).toHaveAttribute('aria-pressed','false');
  const baseline=Number(await control.locator('.nb-vote-total').innerText());
  const writes=[];let reads=0;
  const observe=request=>{
    if(!new URL(request.url()).pathname.endsWith('/rating'))return;
    if(request.method()==='POST')writes.push(request.postDataJSON());else reads++;
  };
  page.on('request',observe);
  const held=await holdResponse(page,url=>url.pathname.endsWith('/rating'));
  try {
    await control.click();await held.arrived;
    await expect(control).toHaveAttribute('aria-pressed','true');await expect(control).toBeEnabled();
    await expect(control.locator('.nb-vote-total')).toHaveText(String(baseline+1));
    await control.click();
    await expect(control).toHaveAttribute('aria-pressed','false');
    await expect(control.locator('.nb-vote-total')).toHaveText(String(baseline));
    expect(writes).toHaveLength(1);expect(reads).toBe(0);
    await page.screenshot({path:testInfo.outputPath('vote-undo-pending-'+width+'.png')});
    const removal=page.waitForResponse(response=>new URL(response.url()).pathname.endsWith('/rating')&&
      response.request().method()==='POST'&&response.request().postDataJSON().value===0);
    held.release();await held.delivered;
    const response=await removal;expect(response.status()).toBe(200);
    const receipt=await response.json();expect(receipt.rating.your_rating.value).toBe(0);
    expect(writes.map(({value,expected_version})=>[value,expected_version])).toEqual([[1,0],[0,1]]);
    expect(reads).toBe(0);
    await expect(control).toBeEnabled();await expect(control).toHaveAttribute('aria-pressed','false');
    await page.reload();await expect(control).toBeVisible();
    await expect(control).toHaveAttribute('aria-pressed','false');
    await expect(control.locator('.nb-vote-total')).toHaveText(String(baseline));
  } finally {
    held.release();await held.remove();page.off('request',observe);
  }
});
