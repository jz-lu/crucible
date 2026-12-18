const {test,expect,signIn,useDataSaver}=require('./helpers.cjs');

const rect=(page,selector)=>page.locator(selector).evaluate(el=>{
 const r=el.getBoundingClientRect();return {x:r.x,y:r.y+scrollY,right:r.right,bottom:r.bottom+scrollY,width:r.width,height:r.height};
});

for(const [width,actor,level] of [[1440,'bulkdesktop',45],[390,'bulkmobile',46],[320,'pagingwarm',47]])test('scheme and challenge frames align and instance status uses the action position at '+width+'px',async({page},testInfo)=>{
 await page.setViewportSize({width,height:1000});await useDataSaver(page);await signIn(page,actor);
 const overview='/#scheme/teaching-dh-kem/4?profile=dh-'+level,challenge=overview.replace('#scheme/','#challenge/')+'&view=challenge';
 await page.goto(overview);await expect(page.locator('#overview-title')).toHaveText('Finite-field Diffie–Hellman');
 const scheme={title:await rect(page,'#overview-title'),action:await rect(page,'#overview-challenges'),back:await rect(page,'#overview-workspace .scheme-breadcrumbs')};
 await page.screenshot({path:testInfo.outputPath('overview-aligned.png')});
 await page.goto(challenge);await expect(page.locator('#issue-button')).toBeVisible();await expect(page.locator('#issue-button')).toBeEnabled();
 const current={title:await rect(page,'#scheme-title'),action:await rect(page,'#scheme-back'),back:await rect(page,'#workspace .scheme-breadcrumbs')};
 for(const key of ['x','y'])expect(Math.abs(scheme.title[key]-current.title[key]),'title '+key).toBeLessThan(1);
 expect(Math.abs(scheme.action.right-current.action.right),'action right').toBeLessThan(1);
 if(width===1440)expect(Math.abs(scheme.action.y-current.action.y),'action top').toBeLessThan(1);
 expect(Math.abs(scheme.action.height-current.action.height),'action height').toBeLessThan(1);
 for(const key of ['x','y','right'])expect(Math.abs(scheme.back[key]-current.back[key]),'breadcrumb '+key).toBeLessThan(1);
 await expect(page.locator('#scheme-back .back-arrow')).toHaveText('←');
 await expect(page.locator('#scheme-clock .round-time')).toHaveText('Round resets in');
 const bar=await rect(page,'#tier-size-rail'),clock=await rect(page,'#scheme-clock');
 expect(clock.right).toBeLessThan(current.action.x);expect(bar.y).toBeGreaterThan(current.action.bottom);
 expect(Math.abs(bar.right-current.action.right)).toBeLessThan(1);
 const reference=await rect(page,'#profile-note'),slider=await rect(page,'#tier-size-slider');
 expect(reference.y).toBeGreaterThanOrEqual(slider.bottom);expect(Math.abs(reference.x-bar.x)).toBeLessThan(1);
 await expect(page.locator('#tier-size-jump')).toBeHidden();
 const next=await rect(page,'#advance-size');
 if(width===1440){
  const rules=await rect(page,'#open-challenge-rules');expect(rules.right).toBeLessThan(bar.x);
  expect(Math.abs((rules.y+rules.height/2)-(bar.y+bar.height/2))).toBeLessThan(1);
  expect(bar.x-next.right).toBeGreaterThanOrEqual(8);
  expect(bar.x-next.right).toBeLessThanOrEqual(16);
  expect(Math.abs((next.y+next.height/2)-(bar.y+bar.height/2))).toBeLessThan(1);
 }else{
  expect(next.y).toBeGreaterThanOrEqual(slider.bottom);
  expect(next.y-slider.bottom).toBeLessThanOrEqual(8);
  expect(Math.abs(next.x-slider.x)).toBeLessThan(1);
  expect(Math.abs(next.right-slider.right)).toBeLessThan(1);
  expect(reference.y).toBeGreaterThanOrEqual(next.bottom);
 }
 const empty=await rect(page,'#challenge-empty');
 const generate=await rect(page,'#issue-button');
 await page.locator('#issue-button').click();await expect(page.locator('#challenge-description')).toBeVisible();await expect(page.locator('#challenge-description')).toHaveText('Your instance is ready.');
 const status=await rect(page,'#challenge-description');expect(Math.abs(status.right-generate.right)).toBeLessThan(1);
 const started=await rect(page,'.challenge-top');expect(Math.abs(started.height-empty.height)).toBeLessThan(1);
 expect(Math.abs((status.y+status.height/2)-(generate.y+generate.height/2))).toBeLessThan(1);
 await expect(page.locator('#challenge-round')).toBeHidden();
 await expect(page.locator('#challenge-started-title')).toHaveText('Challenge started');
 await expect(page.locator('.challenge-task')).toHaveText('Recover the full shared key.');
 await expect(page.locator('.challenge-task')).toHaveCSS('font-weight','400');
 await expect(page.locator('.challenge-top #challenge-issued')).toContainText('UTC');
 const agent=await rect(page,'#challenge-agent-workflow'),manual=await rect(page,'#manual-tools');
 expect(Math.abs(agent.width-manual.width)).toBeLessThan(1);
 expect(await page.locator('#challenge-description').evaluate(el=>getComputedStyle(el).fontSize)).toBe(await page.locator('#issue-button').evaluate(el=>getComputedStyle(el).fontSize));
 expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
 await page.screenshot({path:testInfo.outputPath('challenge-aligned.png')});
 await page.locator('#scheme-back').click();await expect(page).toHaveURL(overview.replace('teaching-dh-kem','finite-field-dh'));await expect(page.locator('#overview-title')).toBeVisible();
});

test('the next unsolved level stays near the slider across a tablet resize',async({page})=>{
 await page.setViewportSize({width:834,height:1000});
 await useDataSaver(page);await signIn(page,'bulkdesktop');
 await page.goto('/#challenge/teaching-dh-kem/4?profile=dh-45&view=challenge');
 const jump=page.locator('#advance-size');
 await expect(jump).toBeVisible();
 const target=await page.locator('#advance-size-value').innerText();
 const rail=await rect(page,'#tier-size-rail'),next=await rect(page,'#advance-size');
 expect(rail.x-next.right).toBeGreaterThanOrEqual(8);
 expect(rail.x-next.right).toBeLessThanOrEqual(16);
 await page.setViewportSize({width:800,height:1000});
 const slider=await rect(page,'#tier-size-slider'),stacked=await rect(page,'#advance-size');
 expect(stacked.y).toBeGreaterThanOrEqual(slider.bottom);
 expect(stacked.y-slider.bottom).toBeLessThanOrEqual(8);
 await jump.press('Enter');
 await expect(page.locator('#size-slider-value')).toHaveText(target);
 await expect(jump).toBeHidden();
 const settled=await rect(page,'#tier-size-slider'),hint=await rect(page,'#profile-note');
 expect(Math.abs(settled.y-slider.y)).toBeLessThan(1);
 expect(hint.y-settled.bottom).toBeLessThanOrEqual(9);
});

for(const width of [1440,390])test('Recovered by uses the same username type as Notes at '+width+'px',async({page},testInfo)=>{
 await page.setViewportSize({width,height:1000});await useDataSaver(page);
 // Display-only recovery metadata exercises the catalogue link without a submission.
 await page.route('**/api/schemes?*',async route=>{
  const response=await route.fetch();if(response.status()!==200)return route.fulfill({response});
  const data=await response.json();
  for(const scheme of data.schemes||(data.scheme?[data.scheme]:[]))if(scheme.id==='teaching-dh-kem'){
   const profile=scheme.profiles[0];scheme.largest_recovered_profile_id=profile.id;
   scheme.proposed_by={handle:'browser_alice'};
   scheme.first_recovery={profile_id:profile.id,scheme_version:scheme.version,handle:'browser_numbers',submission_id:'display-only-fixture',received_at:data.server_time};
  }
  return route.fulfill({response,json:data});
 });
 await signIn(page,'numbers');await expect(page.locator('.nb-row-identity .nb-author-link').first()).toBeVisible();
 await page.mouse.move(1,1);
 const style=el=>{const s=getComputedStyle(el);return {font:s.fontFamily,size:s.fontSize,weight:s.fontWeight,lineHeight:s.lineHeight,color:s.color};};
 const noteStyle=await page.locator('.nb-row-identity .nb-author-link').first().evaluate(style);
 await page.goto('/#challenge');const recovered=page.locator('.kem-first-handle').first();await expect(recovered).toBeVisible();await page.mouse.move(1,1);
 expect(await recovered.evaluate(style)).toEqual(noteStyle);await expect(recovered).toHaveText('@browser_numbers');
 await expect(recovered).toHaveAttribute('href','#person/browser_numbers');
 const proposer=page.locator('.kem-proposer-handle').first();
 await expect(proposer).toHaveText('@browser_alice');await expect(proposer).toHaveAttribute('href','#person/browser_alice');
 expect(await proposer.evaluate(style)).toEqual(noteStyle);
 await expect(page.locator('#kem-catalogue .kem-table thead th')).toHaveText(['KEM','Proposed by','Largest recovery','Recovered by','Participants']);
 await page.screenshot({path:testInfo.outputPath('recovered-by-username.png')});
});

test('scheme plots fit after resizing, changing tabs and reopening resources', async ({page}) => {
 await page.setViewportSize({width:1440,height:990});
 await page.goto('/#scheme/teaching-dh-kem/4?profile=dh-35');
 await signIn(page, 'alice', {navigate:false});
 const slider=page.locator('#overview-stage-slider');
 await expect(slider).toHaveAttribute('data-profile','dh-35');
 const resources=page.locator('#overview-resources > summary');
 const fit=async ids=>{
  if (ids.includes('computation')) await expect(page.locator('#overview-resource-intro')).toHaveText(
   'Select a level to compare communication size and computation time.');
  for (const id of ids) {
   const chart=page.locator('#overview-chart-'+id);
   await expect(chart).toBeVisible();
   await expect.poll(()=>chart.evaluate(el=>{
    const svg=el.querySelector('svg.overview-svg');
    return svg && svg.viewBox.baseVal.width===Math.max(220,el.clientWidth);
   })).toBe(true);
  }
  await expect(slider).toHaveAttribute('data-profile','dh-35');
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
 };
 await fit(['public','security','computation']);
 await resources.click();
 await expect(page.locator('#overview-chart-public')).toBeHidden();
 await page.setViewportSize({width:320,height:800});
 await fit(['security']);
 await resources.click();
 await fit(['public','security','computation']);
 await page.locator('#overview-size-tab-cipher').click();
 await fit(['cipher']);
 await page.setViewportSize({width:1000,height:900});
 await fit(['cipher','security','computation']);
 await page.locator('#overview-size-tab-public').click();
 await fit(['public']);
});
