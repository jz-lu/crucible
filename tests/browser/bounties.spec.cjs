const {test, expect, openReview, signIn, useDataSaver, holdResponse, navigationAction, gate} = require('./helpers.cjs');

// UI-only synthetic tasks follow the disposable app's real session. This does
// not replace the backend lifecycle tests, publish tasks or award any points.
const id = '11111111-1111-4111-8111-111111111111';
const policy = {id:'synthetic-bounty-policy',status:'ready',monthly_units:10,proposal_cost_units:1,boost_cost_units:1,proposal_reward_points:100,points_per_boost:100};
const terms = {title:'Reproduce a bounded fixture',summary:'A synthetic browser task; no research claim.',background_tags:['theory'],scope:4,completion_criteria:'Produce an exact independent comparison.',verification_plan:'Compare pinned outputs and document disagreements.',source_notes:[]};
const task = {...terms,id,terms,sources:[],status:'open',version:1,revision:1,terms_sha256:'a'.repeat(64),owner:{id:'22222222-2222-4222-8222-222222222222',handle:'fixture_poster'},reward_points:100,pending_claim_count:0,capabilities:{boost:true,submit:true},submissions:[],decisions:[],award:null};
async function fixture(page, {review = false, beforeBoard = null, beforeDetail = null, boostState = 'available', availableUnits = 7} = {}) {
  const reads = [];
  await page.route(url => url.pathname.startsWith('/api/bounties') || url.pathname === '/api/me/bounty-allowance', async route => {
    expect(route.request().method()).toBe('GET');
    const url = new URL(route.request().url()); reads.push(url.pathname + url.search);
    const response = await route.fetch({url: url.origin + '/api/session'});
    const session = await response.json();
    expect(response.status()).toBe(200); expect(session.user).toBeTruthy(); expect(session.access.allowed).toBe(true);
    const item = review ? {...task,status:'pending',capabilities:{review_admission:true}} : boostState === 'available' ? task :
      {...task,capabilities:{...task.capabilities,boost:false},boosted_by_you:boostState === 'boosted'};
    const body = url.pathname === '/api/me/bounty-allowance' ? {allowance:{available_units:availableUnits,monthly_units:10,policy_id:policy.id,policy_status:'ready',version:1},policy} :
      url.pathname === '/api/bounties/' + id ? {bounty:item,policy} : {bounties:[item],pagination:{offset:Number(url.searchParams.get('offset')),limit:6,has_more:false},policy};
    if (url.pathname === '/api/bounties') await beforeBoard?.();
    if (url.pathname === '/api/bounties/' + id) await beforeDetail?.();
    await route.fulfill({response,json:body});
  });
  return reads;
}
test('a late bounty reader cannot close an account menu opened while it loads',async({page})=>{
  const arrived=gate(),release=gate();
  await fixture(page,{beforeDetail:async()=>{arrived.resolve();await release.promise;}});
  try {
    await signIn(page);await navigationAction(page,'#nav-bounties');
    await page.locator('.bty-card-open').click();await arrived.promise;
    await page.locator('#account-handle').focus();await page.keyboard.press('ArrowDown');
    await expect(page.locator('#account-menu-panel')).toBeVisible();
    release.resolve();
    await expect(page.locator('.bty-reader').getByRole('heading',{name:'Completion criteria'})).toBeVisible();
    await expect(page.locator('#account-menu-panel')).toBeVisible();
  } finally {release.resolve();}
});
test('the bounty list is ready before optional graph work and stays visible through revalidation',async({page})=>{
  let refreshing=false;
  const fresh=gate(),arrived=gate();
  const reads=await fixture(page,{beforeBoard:async()=>{if(refreshing){arrived.resolve();await fresh.promise;}}});
  const graph=await holdResponse(page,url=>url.pathname==='/api/protocol/resources');
  let graphArrived=false;void graph.arrived.then(()=>{graphArrived=true;});
  try {
    await page.goto('/#about');await signIn(page,'alice',{navigate:false});await graph.arrived;
    const before=reads.filter(path=>path.startsWith('/api/bounties?')).length;expect(before).toBe(1);
    const first=await page.evaluate(()=>new Promise(resolve=>{
      window.addEventListener('hashchange',()=>requestAnimationFrame(()=>resolve(document.querySelectorAll('.bty-card-open').length)),{once:true});
      location.hash='#bounties';
    }));
    expect(first).toBe(1);expect(reads.filter(path=>path.startsWith('/api/bounties?'))).toHaveLength(before);
    graph.release();await graph.delivered;
    await navigationAction(page,'#nav-about');await page.clock.setFixedTime(Date.now()+11000);
    refreshing=true;
    const delivered=page.waitForResponse(response=>new URL(response.url()).pathname==='/api/bounties');
    try {
      await navigationAction(page,'#nav-bounties');await arrived.promise;
      const card=page.locator('.bty-card-open');await expect(card).toHaveCount(1);await expect(card).toBeVisible();
      const original=await card.elementHandle();await card.focus();fresh.resolve();await delivered;
      await expect(card).toBeFocused();expect(await original.evaluate(element=>element.isConnected)).toBe(true);
    } finally {fresh.resolve();}
  } finally {graph.release();if(graphArrived)await graph.delivered;await graph.remove();}
});

for (const width of [1440, 390]) test(`bounty board, exact detail and proposal retain a compact ${width}px layout`, async ({page}, testInfo) => {
  await page.setViewportSize({width,height:width === 390 ? 844 : 1000}); await useDataSaver(page);
  const reads = await fixture(page);
  await signIn(page); await navigationAction(page, '#nav-bounties');
  const panel = page.locator('[data-nb="bounties"]');
  await expect(page).toHaveURL(/#bounties$/);
  await expect(page.locator('#nav-bounties')).toHaveAttribute('aria-current','page');
  await expect(page.locator('#nav-notebook')).not.toHaveAttribute('aria-current','page');
  if(width>1180){
    await expect(page.locator('.primary-nav button:visible')).toHaveText(['Schemes','Bounties','Notes','About us']);
    const schemesTab = await page.locator('#nav-challenge').boundingBox(), bountyTab = await page.locator('#nav-bounties').boundingBox();
    expect(bountyTab.x).toBeGreaterThan(schemesTab.x); expect(bountyTab.y).toBeCloseTo(schemesTab.y,0);
  }else await expect(page.locator('#primary-nav-toggle')).toBeVisible();
  await expect(page.locator('#notebook-workspace > .nb-heading')).toBeHidden();
  await expect(page.locator('#notebook-workspace > .nb-views')).toBeHidden();
  await expect(page.locator('[data-nb="bounties-view"]')).toHaveCount(0);
  await expect(panel.locator('.bty-question')).toHaveCount(1);
  await expect(panel.locator('.bty-featured-label')).toHaveCount(0);
  await expect(panel.locator('.bty-card-top .bty-points')).toHaveText('100 points');
  const utilities=await panel.locator('.bty-collections').boundingBox(),board=await panel.locator('.bty-grid').boundingBox();
  expect(utilities.y+utilities.height).toBeLessThanOrEqual(board.y);
  await expect(panel.locator('.bty-allowance')).toContainText('7 of 10 remaining');
  await expect(panel.getByRole('heading', {name:'Bounties',exact:true})).toBeVisible();
  await expect(panel.getByRole('searchbox')).toHaveCount(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.screenshot({path:testInfo.outputPath('bounty-board-' + width + '.png'),fullPage:true});
  const before = reads.filter(path => path.startsWith('/api/bounties?')).length;
  await navigationAction(page, '#nav-notebook');
  await expect(page.locator('#notebook-workspace > .nb-views')).toHaveCount(0);
  await navigationAction(page, '#nav-bounties');
  await expect(panel.locator('.bty-question')).toHaveCount(1);
  expect(reads.filter(path => path.startsWith('/api/bounties?')).length).toBe(before);
  await panel.locator('.bty-card-open').click();
  await expect(panel.getByRole('heading',{name:'Completion criteria'})).toBeVisible();
  await expect(panel.getByRole('heading',{name:'How it is verified'})).toBeVisible();
  const boost = panel.getByRole('button',{name:'Boost this bounty',exact:true});
  await boost.focus(); await boost.press('Enter');
  await expect(panel.getByRole('heading',{name:'Confirm bounty boost'})).toBeFocused();
  const confirmation = await panel.locator('.bty-action-panel').boundingBox();
  expect(confirmation.y).toBeGreaterThanOrEqual(0);
  expect(confirmation.y).toBeLessThan(page.viewportSize().height);
  await page.keyboard.press('Tab');
  await expect(panel.getByRole('button',{name:'Cancel',exact:true})).toBeFocused();
  await expect(panel.locator('.bty-action-panel')).toContainText('100 reward points');
  await panel.getByRole('button',{name:'Cancel',exact:true}).click();
  await expect(boost).toBeFocused();
  await panel.getByRole('button',{name:'← Bounties',exact:true}).click();
  await panel.getByRole('button',{name:'Propose a bounty',exact:true}).click();
  await panel.getByLabel('The task',{exact:true}).fill('Unsaved local fixture');
  const agent=panel.locator('[data-bounty-agent]');
  await expect(agent.locator('summary')).toHaveText('Or work with an agent');
  if(width===1440){
    const heading=await panel.locator('.bty-composer-heading h1').boundingBox(),entry=await agent.boundingBox();
    expect(entry.x).toBeGreaterThan(heading.x+heading.width);
  }
  await agent.locator('summary').click();
  await expect(agent).toContainText('prepare and submit this bounty proposal directly');
  await expect(agent.locator('pre')).toContainText('Unsaved local fixture');
  await expect(agent.locator('pre')).toContainText('bounties:spend');
  await expect(agent.locator('pre')).toContainText('bounty request --path');
  await expect(agent.locator('pre')).toContainText('--confirm-allowance COST');
  await page.context().grantPermissions(['clipboard-read','clipboard-write']);
  await agent.getByRole('button',{name:'Copy prompt',exact:true}).click();
  await expect(agent.getByRole('button',{name:'Copied',exact:true})).toBeVisible();
  expect(await page.evaluate(()=>navigator.clipboard.readText())).toContain('Unsaved local fixture');
  await page.screenshot({path:testInfo.outputPath('bounty-proposal-agent-'+width+'.png')});
  await agent.getByRole('button',{name:'Close agent prompt'}).click();
  await navigationAction(page, '#nav-notebook'); await navigationAction(page, '#nav-bounties');
  await expect(panel.locator('.bty-question')).toBeVisible();
  await panel.getByRole('button',{name:'Propose a bounty',exact:true}).click();
  await expect(panel.getByLabel('The task',{exact:true})).toHaveValue('Unsaved local fixture');
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.screenshot({path:testInfo.outputPath('bounty-proposal-' + width + '.png'),fullPage:true});
});

for (const width of [1440,390]) test(`cold bounty navigation reserves only its own ${width}px page before reads finish`, async ({page}) => {
  await page.setViewportSize({width,height:width === 390 ? 844 : 1000}); await useDataSaver(page);
  await signIn(page);
  await expect(page.locator('#nb-note-list')).toContainText('Alice browser-only private note');
  const script = await holdResponse(page,url => url.pathname === '/app.js');
  const session = await holdResponse(page,url => url.pathname === '/api/session');
  const board = await holdResponse(page,url => url.pathname === '/api/bounties');
  let boardStarted = false;
  board.arrived.then(() => { boardStarted = true; });
  const reads = [];
  page.on('request',request => reads.push(new URL(request.url()).pathname));
  try {
    await page.goto('/?bounty-cold=' + width + '#bounties',{waitUntil:'commit'});
    await script.arrived; await session.arrived;
    await expect(page.locator('#nav-bounties')).toHaveAttribute('aria-current','page');
    const frame = page.locator('#notebook-frame-template');
    await expect(frame.locator('.bty-heading')).toBeVisible();
    await expect(frame.locator('.nb-heading')).toBeHidden();
    await expect(frame.locator('.nb-views')).toBeHidden();
    const pendingHeading = await frame.locator('.bty-title-row h1').boundingBox();
    expect(reads.filter(path => path.startsWith('/api/bounties') || path.startsWith('/api/notebook/notes'))).toEqual([]);
    script.release(); session.release(); await board.arrived;
    const panel = page.locator('[data-nb="bounties"]:visible');
    await expect(panel.getByRole('heading',{name:'Bounties',level:1})).toBeVisible();
    const heading = await panel.getByRole('heading',{name:'Bounties',level:1}).boundingBox();
    for (const dimension of ['x','y']) expect(Math.abs(heading[dimension] - pendingHeading[dimension])).toBeLessThan(2);
    await expect(panel).not.toContainText('No active bounties yet.');
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  } finally {
    script.release(); session.release(); board.release();
    await script.delivered; await session.delivered; if (boardStarted) await board.delivered;
    await script.remove(); await session.remove(); await board.remove();
  }
});

test('old bounty deep links select the main tab and preserve the requested collection', async ({page},testInfo) => {
  await useDataSaver(page); await fixture(page); await signIn(page);
  await page.goto('/#notebook?view=bounties&status=mine');
  await expect(page).toHaveURL(/#bounties\?status=mine$/);
  await expect(page.locator('#nav-bounties')).toHaveAttribute('aria-current','page');
  await expect(page.locator('[data-nb="bounties"]:visible .bty-management-row')).toHaveCount(1);
  await page.screenshot({path:testInfo.outputPath('bounty-status-personal.png'),fullPage:true});
});

test('a server-provided unavailable capability hides the main tab and redirects its links to Notes', async ({page}) => {
  await useDataSaver(page); await signIn(page);
  await expect(page.locator('#nb-note-list')).toContainText('Alice browser-only private note');
  // Exercise the explicit server flag used by the pending availability release.
  await page.route(url => url.pathname === '/', async route => {
    const response = await route.fetch();
    await route.fulfill({response,body:(await response.text()).replace('<html','<html data-bounties-enabled="false"')});
  });
  const reads = []; page.on('request',request => reads.push(new URL(request.url()).pathname));
  await page.goto('/?bounty-disabled=1#bounties?status=mine');
  await expect(page).toHaveURL(/#notebook$/);
  await expect(page.locator('#nav-bounties')).toBeHidden();
  await expect(page.locator('#nav-notebook')).toHaveAttribute('aria-current','page');
  await expect(page.locator('#nb-note-list')).toBeVisible();
  expect(reads.filter(path => path.startsWith('/api/bounties') || path === '/api/me/bounty-allowance')).toEqual([]);
});

test('a signed-out main bounty link does not read private tasks', async ({page}) => {
  const reads = []; page.on('request',request => reads.push(new URL(request.url()).pathname));
  await page.goto('/#bounties?status=mine');
  await expect(page.locator('#access-sign-in')).toBeVisible();
  await expect(page.locator('#notebook-workspace')).toBeHidden();
  expect(reads.filter(path => path.startsWith('/api/bounties') || path === '/api/me/bounty-allowance' || path === '/api/notebook/notes')).toEqual([]);
});

for (const width of [1440,390]) test('bounty admission decisions remain in the dedicated reviewer workspace at '+width+'px', async ({page},testInfo) => {
  await page.setViewportSize({width,height:1000});
  await useDataSaver(page); await fixture(page,{review:true});
  await signIn(page,'queuereviewer');
  await page.goto('/#reviews?section=bounties');
  const panel = page.locator('#review-notebook-workspace [data-nb="bounties"]');
  await expect(page.locator('#review-nav-bounties')).toHaveAttribute('aria-current','page');
  await expect(panel.locator('.bty-management-row')).toHaveCount(1);
  await panel.locator('.bty-management-row').click();
  await openReview(page);
  await expect(panel.getByRole('heading',{name:'Admission review'})).toBeVisible();
  await expect(panel.getByLabel('Decision',{exact:true})).toHaveValue('');
  await expect(panel.getByRole('checkbox')).toHaveCount(0);
  await panel.getByLabel('Decision',{exact:true}).selectOption('approved');
  await expect(panel.getByRole('checkbox')).toHaveCount(4);
  await expect(panel.getByRole('button',{name:'Record admission decision'})).toBeVisible();
  await expect(panel.getByRole('button',{name:'Boost this bounty'})).toHaveCount(0);
  await page.screenshot({path:testInfo.outputPath('bounty-review.png'),fullPage:true});
  await panel.locator('.bty-action-panel').screenshot({path:testInfo.outputPath('bounty-review-checklist.png')});
});

for(const width of [1440,390])test('board boost confirmation preserves its page, supports cancellation and restores focus at '+width+'px',async({page})=>{
 await page.setViewportSize({width,height:900});await useDataSaver(page);await fixture(page);await signIn(page);await navigationAction(page,'#nav-bounties');
 const panel=page.locator('[data-nb="bounties"]');await expect(panel.locator('.agent-workflow-toggle')).toHaveCount(0);
 const trigger=panel.getByRole('button',{name:'Boost bounty: '+terms.title,exact:true}),dialog=panel.locator('.bty-boost-dialog');
 const route=page.url();await trigger.focus();await trigger.press('Enter');await expect(dialog).toBeVisible();await expect(dialog.getByRole('heading',{name:'Confirm bounty boost'})).toBeFocused();
 await expect(dialog).toContainText('100 reward points');await expect(page).toHaveURL(route);await dialog.getByRole('button',{name:'Cancel',exact:true}).click();await expect(dialog).toBeHidden();await expect(trigger).toBeFocused();
 await trigger.click();await expect(dialog.getByRole('button',{name:'Confirm boost'})).toBeEnabled();await page.keyboard.press('Escape');await expect(dialog).toBeHidden();await expect(trigger).toBeFocused();
 await trigger.click();await expect(dialog.getByRole('button',{name:'Confirm boost'})).toBeEnabled();await page.mouse.click(4,4);await expect(dialog).toBeHidden();await expect(page).toHaveURL(route);
 expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
});

for(const width of [1440,390])test('unavailable boosts stay compact with a reason on hover at '+width+'px',async({page},testInfo)=>{
 await page.setViewportSize({width,height:900});await useDataSaver(page);
 for(const [boostState,availableUnits,label,reason] of [
  ['own',7,'Boost','You may not boost your own bounty'],
  ['boosted',7,'Boosted','You have already boosted this bounty'],
  ['available',0,'Boost','No monthly bounty allowance remaining.']
 ]){
  await fixture(page,{boostState,availableUnits});
  if(boostState==='own'){await page.goto('/#home');await signIn(page);}
  await page.goto('/?boost-state='+boostState+'#bounties');
  const panel=page.locator('[data-nb="bounties"]'),control=panel.locator('.bty-card-boost');
  await expect(control).toBeDisabled();await expect(control).toHaveAttribute('title',reason);
  if(boostState!=='available')await expect(control).toHaveAccessibleName(label);
  await expect(control).toHaveCSS('opacity','0.55');await expect(control).toHaveCSS('white-space','nowrap');
  await expect(control.locator('.bty-boost-check')).toHaveCount(boostState==='boosted'?1:0);
  const box=await control.boundingBox();expect(box.width).toBeLessThan(115);expect(box.height).toBeLessThan(50);
  await control.hover();await expect(control).toHaveAttribute('title',reason);
  await page.screenshot({path:testInfo.outputPath('compact-boost-'+boostState+'.png')});
  await panel.locator('.bty-card-open').click();
  const detail=panel.locator('.bty-reader .bty-boost-unavailable,.bty-reader [data-boost-task]');
  await expect(detail).toBeDisabled();await expect(detail).toHaveAttribute('title',reason);
  await expect(detail).toHaveCSS('opacity','0.55');
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
 }
});

for (const width of [1440, 390, 320]) test('an unsubmitted bounty draft can be deleted without withdrawal at ' + width + 'px', async ({page}, testInfo) => {
  await page.setViewportSize({width,height:width === 1440 ? 1000 : 844});
  await signIn(page, 'queueauthor'); await navigationAction(page, '#nav-bounties');
  const panel = page.locator('[data-nb="bounties"]:visible');
  await panel.getByRole('button', {name:'Propose a bounty',exact:true}).click();
  for (const [label,value] of [
    ['The task','Disposable private draft ' + width],
    ['A short description','A private interface test, never submitted for review.'],
    ['What counts as completion?','This is only synthetic draft content.'],
    ['How will it be verified?','Delete the private draft and check that it stays deleted.']
  ]) await panel.getByLabel(label,{exact:true}).fill(value);
  const created = page.waitForResponse(r => new URL(r.url()).pathname === '/api/bounties' && r.request().method() === 'POST');
  await panel.getByRole('button',{name:'Save draft',exact:true}).click();
  const response = await created;expect(response.status()).toBe(200);
  const saved = await response.json(), id = saved.bounty.id;
  await expect(panel.getByRole('button',{name:'Withdraw proposal',exact:true})).toHaveCount(0);
  await panel.getByRole('button',{name:'Delete draft',exact:true}).click();
  const confirmation = panel.locator('.bty-action-panel');
  await expect(confirmation).toContainText('Linked notes are kept.');
  await confirmation.getByRole('button',{name:'Cancel',exact:true}).click();
  await expect(panel.getByRole('heading',{name:saved.bounty.title,exact:true})).toBeVisible();
  await panel.getByRole('button',{name:'Delete draft',exact:true}).click();
  await confirmation.getByRole('button',{name:'Delete draft',exact:true}).scrollIntoViewIfNeeded();
  await page.screenshot({path:testInfo.outputPath('Delete-draft-confirmation.png')});
  const isMine = r => new URL(r.url()).pathname === '/api/bounties' && new URL(r.url()).searchParams.get('status') === 'mine';
  const deleted = page.waitForResponse(r => new URL(r.url()).pathname === '/api/bounties/' + id + '/deletions');
  const afterDelete = page.waitForResponse(isMine);
  await confirmation.getByRole('button',{name:'Delete draft',exact:true}).click();
  const receipt = await deleted;expect(receipt.status()).toBe(200);
  expect((await receipt.json()).deleted).toBe(true);
  await expect(page).toHaveURL(/#bounties\?status=mine$/);
  await expect(panel.locator('[data-bounty="' + id + '"]')).toHaveCount(0);
  // The switch back to Your bounties also fetches the list. Read that
  // response before the reload can discard the previous document's body.
  const first = await afterDelete;
  expect(first.status()).toBe(200);
  expect((await first.json()).bounties.some(item=>item.id===id)).toBe(false);
  const reloaded = page.waitForResponse(isMine);
  await page.reload();
  const listing = await reloaded;expect(listing.status()).toBe(200);
  expect((await listing.json()).bounties.some(item=>item.id===id)).toBe(false);
  await expect(panel.getByRole('button',{name:'Your bounties',exact:true})).toHaveAttribute('aria-pressed','true');
  await expect(panel.locator('[data-bounty="' + id + '"]')).toHaveCount(0);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth > innerWidth)).toBe(false);
  await page.screenshot({path:testInfo.outputPath('Your-bounties-after-deletion.png')});
});
