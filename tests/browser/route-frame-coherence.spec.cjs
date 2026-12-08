const {test, expect, signIn, holdResponse: holdHTTP, useDataSaver} = require('./helpers.cjs');

async function holdResponse(page,predicate) {
  let started=false;
  const hold=await holdHTTP(page,url=>{const matches=predicate(url);if(matches)started=true;return matches;});
  return {...hold,async remove(){if(started)await hold.delivered;await hold.remove();}};
}

async function geometry(locator) {
  return locator.evaluate(element => {
    const r = element.getBoundingClientRect(), s = getComputedStyle(element);
    return {x:r.x + scrollX, y:r.y + scrollY, width:r.width, height:r.height, font:s.font};
  });
}

for (const width of [1440,390]) for (const kind of ['schemes','notes','bounties']) {
  test(`activity ${kind} retains its ${width}px selected frame across admission`,async({page},testInfo)=>{
    await page.setViewportSize({width,height:1000});
    await useDataSaver(page); await signIn(page); await page.goto('about:blank');
    const session=await holdResponse(page,u=>u.pathname==='/api/session');
    const data=await holdResponse(page,u=>kind==='schemes'?u.pathname==='/api/me/submissions':
      kind==='notes'?u.pathname==='/api/notebook/notes' && u.searchParams.get('scope')==='mine':u.pathname==='/api/bounties' && u.searchParams.get('status')==='mine');
    const initialRoot=page.locator('#activity-frame'), readyRoot=page.locator('#activity-workspace');
    try {
      await page.goto('/#activity?kind='+kind); await session.arrived;
      const title=await geometry(page.locator('#access-title')), tabs=await geometry(initialRoot.locator('.activity-tabs'));
      const link=kind==='schemes'?null:await geometry(initialRoot.locator('[data-activity-frame-link]'));
      const solutionsLink=kind==='bounties'?await geometry(initialRoot.locator('[data-activity-frame-solutions]')):null;
      await expect(initialRoot.locator('[aria-pressed="true"]')).toHaveText(kind[0].toUpperCase()+kind.slice(1));
      await page.screenshot({path:testInfo.outputPath('session-pending.png'),fullPage:true});
      session.release();await session.delivered;await data.arrived;
      sameBox(await geometry(readyRoot.locator('#activity-title')),title,'activity title');
      sameBox(await geometry(readyRoot.locator('.activity-tabs')),tabs,'activity tabs');
      if(link) sameBox(await geometry(readyRoot.locator(`#activity-${kind}-section .activity-section-heading a`).first()),link,'activity collection link');
      if(solutionsLink) sameBox(await geometry(readyRoot.getByRole('link',{name:'All your solutions',exact:true})),solutionsLink,'activity solutions link');
      await expect(readyRoot.locator('#activity-tab-'+kind)).toHaveAttribute('aria-pressed','true');
      data.release(); await data.delivered;
      const target=readyRoot.locator(kind==='schemes'?'#history-content':'#activity-'+kind);
      await expect(target.locator('.history-preview')).toHaveCount(0);
      sameBox(await geometry(readyRoot.locator('#activity-title')),title,'ready activity title');
      sameBox(await geometry(readyRoot.locator('.activity-tabs')),tabs,'ready activity tabs');
      expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
      await page.screenshot({path:testInfo.outputPath('ready.png'),fullPage:true});
    } finally {for(const h of [session,data])h.release();for(const h of [session,data])await h.remove();}
  });
}

for(const width of [1440,390]) test(`About keeps the same public ${width}px content during admission`,async({page})=>{
  await page.setViewportSize({width,height:1000});await signIn(page);await page.goto('about:blank');
  const session=await holdResponse(page,u=>u.pathname==='/api/session');
  try {
    await page.goto('/#about');await session.arrived;
    const section=page.locator('#about-workspace'), before=await geometry(section), title=await geometry(section.locator('#about-title'));
    await expect(section).toBeVisible();session.release();await session.delivered;
    await expect(page.locator('body')).not.toHaveAttribute('data-access-pending','true');
    sameBox(await geometry(section),before,'about content');sameBox(await geometry(section.locator('#about-title')),title,'about title');
  }finally{session.release();await session.remove();}
});

for(const width of [1440,390]) test(`scheme overview keeps its current ${width}px outline through catalogue reads`,async({page},testInfo)=>{
  await page.setViewportSize({width,height:1000});await useDataSaver(page);await signIn(page);await page.goto('about:blank');
  const session=await holdResponse(page,u=>u.pathname==='/api/session');
  const catalogue=await holdResponse(page,u=>u.pathname==='/api/schemes' && u.searchParams.get('projection')==='navigation');
  const release=await holdResponse(page,u=>u.pathname==='/api/schemes' && u.searchParams.get('projection')==='release');
  const initial=page.locator('[data-pending-layout="chart"]');
  try {
    await page.goto('/#scheme/teaching-dh-kem/4');await session.arrived;
    await expect(initial).toBeVisible();await expect(initial).toHaveAttribute('inert','');
    await expect(initial.locator('.pending-chart-card')).toHaveCount(1);
    await expect(initial.locator('.overview-disclosure').first()).toHaveJSProperty('open',true);
    await expect(initial.locator('.overview-resource-charts .overview-card')).toHaveCount(2);
    const outline=await geometry(initial), back=await geometry(initial.locator('.scheme-back'));
    const question=await geometry(initial.locator('.overview-security-intro'));
    const labels=await initial.locator('.overview-disclosure summary').allTextContents();
    await page.screenshot({path:testInfo.outputPath('session-pending.png'),fullPage:true});
    session.release();await session.delivered;await catalogue.arrived;
    const pending=page.locator('#route-loading .overview-frame');
    await expect(pending).toBeVisible();
    sameBox(await geometry(pending),outline,'scheme outline');
    sameBox(await geometry(pending.locator('.scheme-back')),back,'scheme parent');
    sameBox(await geometry(pending.locator('.overview-security-intro')),question,'scheme question');
    catalogue.release();await catalogue.delivered;await release.arrived;
    await expect(pending).toBeVisible();
    release.release();await release.delivered;
    const ready=page.locator('#overview-workspace');await expect(ready).toBeVisible();
    sameBox(await geometry(ready.locator('.scheme-back')),back,'ready scheme parent');
    expect(await ready.locator('#overview-resources>summary,#overview-construction>summary').allTextContents()).toEqual(labels);
    await expect(ready.locator('#overview-resources')).toHaveJSProperty('open',true);
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
    await page.screenshot({path:testInfo.outputPath('ready.png'),fullPage:true});
  }finally{for(const h of [session,catalogue,release])h.release();for(const h of [session,catalogue,release])await h.remove();}
});
function sameBox(actual, expected, label, dimensions = ['x','y','width','height']) {
  for (const key of dimensions) expect(Math.abs(actual[key] - expected[key]), `${label}: ${key}`).toBeLessThanOrEqual(1);
  expect(actual.font, `${label}: font`).toBe(expected.font);
}
async function controls(root) {
  return root.locator('button, input, select').evaluateAll(elements => elements
    .filter(e => e.getClientRects().length && getComputedStyle(e).visibility !== 'hidden')
    .map(e => ({text:e.tagName === 'SELECT' ? e.selectedOptions[0]?.textContent : e.textContent,
      placeholder:e.getAttribute('placeholder'), pressed:e.getAttribute('aria-pressed')})));
}

for (const width of [1440, 390]) for (const status of ['open','mine','solutions','past']) {
  test(`bounties ${status} keeps its selected ${width}px collection through reload`, async ({page}, testInfo) => {
    await page.setViewportSize({width,height:1000});
    await useDataSaver(page); await signIn(page); await page.goto('about:blank');
    const session = await holdResponse(page, u => u.pathname === '/api/session');
    const script = await holdResponse(page, u => u.pathname === '/notebook/bounties.js');
    const data = await holdResponse(page, u => u.pathname === '/api/bounties' && u.searchParams.get('status') === (status==='solutions'?'mine':status) && (status!=='solutions'||u.searchParams.get('participation')==='solutions'));
    const frame = page.locator('#notebook-frame-template [data-notebook-panel="bounties"]');
    const panel = page.locator('#notebook-workspace [data-nb="bounties"]');
    const query = new URLSearchParams({status, ...(status === 'mine' ? {phase:'draft'} : status==='solutions'?{phase:'pending'}:{sort:'points-low'})});
    try {
      await page.goto('/#bounties?' + query); await session.arrived;
      await expect(frame.locator('.bty-collections')).toBeVisible();
      const initial = {};
      for (const selector of ['.bty-heading','.bty-collections','.bty-list-heading']) initial[selector] = await geometry(frame.locator(selector));
      const copy = await controls(frame);
      const label={open:'Active bounties',mine:'Your bounties',solutions:'Your solutions',past:'Past bounties'}[status];
      expect(copy.some(c => c.text === label && c.pressed === 'true')).toBe(true);
      await expect(frame.locator('.bty-count')).toHaveText(label);
      expect(await frame.locator('button,select').evaluateAll(es => es.every(e => e.disabled))).toBe(true);
      await page.screenshot({path:testInfo.outputPath('session-pending.png'),fullPage:true});
      session.release(); await session.delivered; await script.arrived;
      for (const selector of Object.keys(initial)) sameBox(await geometry(panel.locator(selector)),initial[selector], 'script pending ' + selector);
      expect(await controls(panel)).toEqual(copy);
      script.release(); await script.delivered; await data.arrived;
      for (const selector of Object.keys(initial)) sameBox(await geometry(panel.locator(selector)),initial[selector], 'data pending ' + selector);
      // The real controller owns permissions now; the public frame never did.
      data.release(); await data.delivered;
      await expect(panel.locator('.bty-pending')).toHaveCount(0);
      for (const selector of Object.keys(initial)) sameBox(await geometry(panel.locator(selector)),initial[selector], 'ready ' + selector);
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
      await page.screenshot({path:testInfo.outputPath('ready.png'),fullPage:true});
    } finally {
      for (const hold of [session,script,data]) hold.release();
      for (const hold of [session,script,data]) await hold.remove();
    }
  });
}
