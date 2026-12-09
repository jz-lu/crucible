const {test, expect, signIn, useDataSaver, gate, holdResponse, accountAction, navigationAction} = require('./helpers.cjs');

const history = page => page.locator('#activity-workspace');
const historyContent = page => page.locator('#history-content');
const activityRefresh = page => page.locator('#refresh-activity');

async function startAtAbout(page) {
  // These cases establish cold geometry then exercise foreground-cache reuse.
  // Fully warmed People/history behavior has separate normal-preference cases.
  await useDataSaver(page);
  await page.goto('/#about');
  await signIn(page, 'alice', {navigate: false});
  await expect(page.locator('#about-workspace')).toBeVisible();
}

async function noVisibleLoading(page, selector) {
  expect(await page.locator(selector).evaluate(root => [...root.querySelectorAll('[role=status],.loading-state,.loader')]
    .filter(element => {
      const style = getComputedStyle(element), box = element.getBoundingClientRect();
      return box.width > 2 && box.height > 2 && style.visibility !== 'hidden' && style.clipPath === 'none' &&
        !element.closest('[hidden]') && (element.matches('.loader') || (/loading/i.test(element.textContent) &&
        !element.querySelector('.sr-only')));
    }).length)).toBe(0);
}

function sameRect(actual, expected, label) {
  for (const key of ['x', 'y', 'width', 'height']) {
    expect(Math.abs(actual[key] - expected[key]), label + ' ' + key).toBeLessThanOrEqual(1);
  }
}

async function peopleGeometry(page) {
  return page.locator('#people-workspace').evaluate(root => {
    const rect = element => {const b = element.getBoundingClientRect(); return {x:b.x, y:b.y, width:b.width, height:b.height};};
    const table = root.querySelector('.people-table');
    return {title:rect(root.querySelector('h1')), refresh:rect(root.querySelector('#refresh-people')),
      header:rect(table.tHead), columns:[...table.tHead.rows[0].cells].map(rect),
      firstRow:rect(table.tBodies[0].rows[0]), overflow:document.documentElement.scrollWidth > innerWidth};
  });
}

async function historyGeometry(page) {
  return history(page).evaluate(root => {
    const rect = element => {const b = element.getBoundingClientRect(); return {x:b.x, y:b.y, width:b.width, height:b.height};};
    return {title:rect(root.querySelector('h1')), refresh:rect(root.querySelector('#refresh-activity')),
      overflow:document.documentElement.scrollWidth > innerWidth};
  });
}

// Render-only rows exercise page layout without solving or submitting any
// challenge. Every history read first goes through the real fixture's access
// checks; denied responses are never changed into successful fixture data.
async function historyFixture(page, count = 30) {
  const rows = Array.from({length:count}, (_, index) => ({id:'browser-layout-' + index,
    scheme_id:'teaching-dh-kem', scheme_name:'Finite-field Diffie–Hellman', scheme_version:'4', profile_id:'tier-1', instance_size:1,
    method_name:'Synthetic layout method ' + index, received_at:1700000000 - index,
    status:index % 2 ? 'incorrect' : 'correct'}));
  const fixture = {rows, reads:0, next:null, failNext:false};
  fixture.holdNext = () => {
    const arrived = gate(), release = gate(), delivered = gate();
    const pending = {arrived:arrived.promise, delivered:delivered.promise, release:release.resolve,
      arrive:arrived.resolve, released:release.promise, deliver:delivered.resolve};
    fixture.next = pending; return pending;
  };
  await page.route('**/api/me/submissions*', async route => {
    fixture.reads++;
    const pending = fixture.next, all = fixture.rows.slice(), fail = fixture.failNext;
    const url = new URL(route.request().url()), after = url.searchParams.get('after');
    const offset = after ? all.findIndex(row=>row.id===after)+1 : 0, limit = Number(url.searchParams.get('limit') || 50);
    const selected = all.slice(offset,offset+limit), next_after = offset+limit < all.length ? selected.at(-1).id : null;
    fixture.next = null; fixture.failNext = false;
    try {
      // Synthetic row IDs are not stored cursors. Authorize each request using
      // the real first-page endpoint; cursor isolation is tested against actual
      // database rows in test_submission_history.py, not fabricated here.
      const authorized = new URL(url); authorized.searchParams.delete('after');
      const response = await route.fetch({url: authorized.href});
      if (response.status() !== 200) return await route.fulfill({response});
      if (fail) return await route.fulfill({response,status:503,json:{detail:'Synthetic temporary history failure.'}});
      const data = await response.json();
      if (pending) {pending.arrive(); await pending.released;}
      await route.fulfill({response, json:{...data, submissions:selected,next_after}});
    } finally {pending?.deliver();}
  });
  return fixture;
}

for (const width of [1440, 390]) {
  test('Leaderboard keeps its ' + width + 'px table geometry and warm focus while reads are held', async ({page}, testInfo) => {
    await page.setViewportSize({width, height:1000}); await startAtAbout(page);
    const pending = await holdResponse(page, url => url.pathname === '/api/people');
    let before;
    try {
      await navigationAction(page, '#nav-people'); await pending.arrived;
      await expect(page.locator('#people-content .people-preview')).toBeVisible();
      await expect(page.locator('#people-content .people-preview')).toHaveAttribute('aria-hidden', 'true');
      await expect(page.locator('#people-content .people-preview a,#people-content .people-preview button')).toHaveCount(0);
      await noVisibleLoading(page, '#people-workspace');
      before = await peopleGeometry(page);
      await page.screenshot({path:testInfo.outputPath('leaderboard-cold-' + width + '.png')});
      expect(before.overflow).toBe(false);
    } finally {pending.release(); await pending.delivered; await pending.remove();}
    await expect(page.locator('#people-content')).toContainText('browser_alice');
    await expect(page.locator('#people-content .people-preview')).toHaveCount(0);
    const after = await peopleGeometry(page);
    await page.screenshot({path:testInfo.outputPath('leaderboard-settled-' + width + '.png')});
    for (const key of ['title','refresh','header','firstRow']) sameRect(after[key], before[key], key);
    expect(after.columns).toHaveLength(before.columns.length);
    after.columns.forEach((column, index) => sameRect(column, before.columns[index], 'column ' + index));
    expect(after.overflow).toBe(false);

    const row = await page.locator('#people-content .person-link').filter({hasText:'browser_alice'}).elementHandle();
    await navigationAction(page, '#nav-about');
    const fresh = await holdResponse(page, url => url.pathname === '/api/people');
    try {
      await navigationAction(page, '#nav-people'); await fresh.arrived;
      expect(await row.evaluate(element => element.isConnected)).toBe(true);
      await page.locator('#people-content .person-link').filter({hasText:'browser_alice'}).focus();
      await noVisibleLoading(page, '#people-workspace');
      fresh.release(); await fresh.delivered;
      await expect(page.locator('#refresh-people')).toBeEnabled();
      expect(await row.evaluate(element => element.isConnected && document.activeElement === element)).toBe(true);
    } finally {fresh.release(); await fresh.delivered; await fresh.remove();}

    // Real authorization/read, with only a synthetic score changed so this
    // refresh must repaint rows instead of taking the unchanged-data shortcut.
    const changed = gate(), ready = gate(), delivered = gate();
    const matcher = url => url.pathname === '/api/people';
    await page.route(matcher, async route => {
      try {
        const response = await route.fetch(); expect(response.status()).toBe(200);
        const data = await response.json();
        data.people = data.people.map(person => ({...person, points:person.points + 1}));
        ready.resolve(); await changed.promise; await route.fulfill({response,json:data});
      } finally {delivered.resolve();}
    });
    try {
      await page.locator('#refresh-people').click(); await ready.promise;
      expect(await row.evaluate(element => element.isConnected)).toBe(true);
      await page.locator('#people-content .person-link').filter({hasText:'browser_alice'}).focus();
      changed.resolve(); await delivered.promise;
      await expect(page.locator('#refresh-people')).toBeEnabled();
      expect(await row.evaluate(element => element.isConnected)).toBe(false);
      await expect(page.locator('#people-content .person-link').filter({hasText:'browser_alice'})).toBeFocused();
    } finally {changed.resolve(); await delivered.promise; await page.unroute(matcher);}
  });

  test('My activity keeps its ' + width + 'px heading and page layout through cold, cached, many and empty results', async ({page}, testInfo) => {
    await page.setViewportSize({width,height:1000}); await startAtAbout(page);
    const fixture = await historyFixture(page), pending = fixture.holdNext();
    let before;
    try {
      await accountAction(page, '#history-button'); await pending.arrived;
      await expect(page).toHaveURL(/#activity$/);
      await expect(page.locator('#history-content .history-preview')).toBeVisible();
      await noVisibleLoading(page, '#activity-workspace');
      before = await historyGeometry(page);
      expect(before.overflow).toBe(false);
      await page.screenshot({path:testInfo.outputPath('activity-cold-' + width + '.png')});
    } finally {pending.release(); await pending.delivered;}
    await expect(historyContent(page).locator('.activity-item')).toHaveCount(25);
    await expect(historyContent(page).locator('.history-item-title').first()).toHaveText('Finite-field Diffie–Hellman (Level 1)');
    await expect(page.locator('#activity-notes')).not.toHaveAttribute('aria-busy','true');
    const many = await historyGeometry(page);
    for (const key of ['title','refresh']) sameRect(many[key],before[key],key);
    expect(many.overflow).toBe(false);
    expect(await historyContent(page).evaluate(element => getComputedStyle(element).overflowY)).toBe('visible');
    await page.screenshot({path:testInfo.outputPath('activity-many-' + width + '.png'),fullPage:true});
    await expect(history(page).locator('.activity-tabs button')).toHaveText(['Schemes','Bounties','Notes']);
    await expect(page.locator('#activity-frame')).toBeHidden();
    fixture.rows=[];await navigationAction(page, '#nav-about');const empty=fixture.holdNext();
    try {
      await accountAction(page, '#history-button');await empty.arrived;
      await expect(historyContent(page).locator('.activity-item')).toHaveCount(25);
      empty.release();await empty.delivered;
      await expect(historyContent(page)).toContainText('No submissions yet.');
      const after=await historyGeometry(page);for(const key of ['title','refresh'])sameRect(after[key],before[key],key);
    } finally {empty.release();await empty.delivered;}
    await page.reload();await expect(history(page)).toBeVisible();
    await expect(page.locator('#activity-title')).toHaveText('My activity');
    await expect(historyContent(page)).toContainText('No submissions yet.');
  });

  test('activity pagination starts at the top of its '+width+'px viewport and cached page while short final pages shrink',async({page},testInfo)=>{
    await page.setViewportSize({width,height:850});await startAtAbout(page);const fixture=await historyFixture(page,52);
    await accountAction(page, '#history-button');await expect(historyContent(page).locator('.activity-item')).toHaveCount(25);
    await page.locator('#activity-pagination').scrollIntoViewIfNeeded();
    const before=await page.evaluate(()=>scrollY), initialHeight=await historyContent(page).evaluate(el=>el.getBoundingClientRect().height);
    const pending=fixture.holdNext();
    try {
      await page.locator('#activity-next').click();await pending.arrived;
      await expect(historyContent(page).locator('.history-preview')).toBeVisible();
      expect(await page.evaluate(()=>scrollY)).toBe(0);
      pending.release();await pending.delivered;await expect(historyContent(page).locator('.activity-item')).toHaveCount(25);
      expect(await page.evaluate(()=>scrollY)).toBe(0);
      await expect(page.locator('#activity-page-select')).toHaveValue('1');
    } finally {pending.release();await pending.delivered;}
    const again=fixture.holdNext();
    try {
      await page.locator('#activity-previous').click();await again.arrived;
      await expect(historyContent(page).locator('.activity-item')).toHaveCount(25);
      await expect(historyContent(page).locator('.history-preview')).toHaveCount(0);
      expect(await page.evaluate(()=>scrollY)).toBe(0);
    } finally {again.release();await again.delivered;}
    await expect(page.locator('#refresh-activity')).toBeEnabled();
    await page.locator('#activity-page-select').selectOption('1');await expect(page.locator('#refresh-activity')).toBeEnabled();
    await page.locator('#activity-next').click();await expect(historyContent(page).locator('.activity-item')).toHaveCount(2);
    expect(await historyContent(page).evaluate(el=>el.getBoundingClientRect().height)).toBeLessThan(initialHeight/4);
    expect(await historyContent(page).evaluate(el=>el.style.minHeight)).toBe('');
    await expect(page.locator('#activity-next')).toBeDisabled();
    await page.screenshot({path:testInfo.outputPath('activity-final-page-'+width+'.png'),fullPage:true});
    const reads=fixture.reads;await navigationAction(page, '#nav-about');await accountAction(page, '#history-button');
    await expect(page.locator('#activity-page-select')).toHaveValue('2');await expect(historyContent(page).locator('.activity-item')).toHaveCount(2);
    await expect.poll(()=>fixture.reads).toBe(reads+1);
    await expect(page.locator('#refresh-activity')).toBeEnabled();
  });

  test('populated activity includes attacks, proposed schemes and bounty participation at ' + width + 'px',async({page},testInfo)=>{
    await page.setViewportSize({width,height:1000});await startAtAbout(page);await historyFixture(page,2);
    const session=await (await page.request.get('/api/session')).json();
    await page.route('**/api/notebook/notes?*',async route=>{
      const url=new URL(route.request().url());if(url.searchParams.get('scope')!=='mine')return route.fallback();
      const response=await route.fetch();if(response.status()!==200)return route.fulfill({response});
      const make=(id,title,tags)=>({id,revision:1,created_at:1700000000,publication_status:'private',revisions:[{revision:1,created_at:1700000000,content:{title,tags}}]});
      await route.fulfill({response,json:{notes:url.searchParams.get('activity')==='scheme_proposals'?
        [make('fixture-proposal','A proposed construction for review',['scheme-description','proposal'])]:
        [make('fixture-attack','Investigating a reduced parameter attack',['attack-analysis'])],next_after:null}});
    });
    await page.route('**/api/bounties?*',async route=>{
      const url=new URL(route.request().url());if(url.searchParams.get('status')!=='mine')return route.fallback();
      const response=await route.fetch();if(response.status()!==200)return route.fulfill({response});
      await route.fulfill({response,json:{bounties:[{id:'fixture-own',title:'Document the scheme assumptions',status:'pending',owner:session.user,created_at:1700000000},{id:'fixture-contribution',title:'Reproduce the reference analysis',status:'open',owner:{id:'other'},created_at:1700000000,your_submission:{id:'fixture-solution',claim:'solution',status:'declined',created_at:1700000001,note_title:'Reference analysis evidence'}}],pagination:{offset:0,limit:25,has_more:false}}});
    });
    await accountAction(page, '#history-button');
    await expect(page.locator('#activity-proposals .activity-scheme-tag')).toHaveText('Proposed scheme');
    await expect(page.locator('#activity-proposals')).toContainText('A proposed construction for review');
    await page.locator('#activity-tab-notes').click();
    await expect(page.locator('#activity-notes')).not.toContainText('Proposed scheme');await expect(page.locator('#activity-notes')).toContainText('Attack');
    await expect(page.locator('#activity-notes .activity-scheme-tag')).toHaveCount(0);
    await page.locator('#activity-tab-bounties').click();
    await expect(page.locator('#activity-bounties')).toContainText('Proposed by you');
    const solution=page.locator('#activity-bounties [data-activity-id="fixture-contribution"]');
    await expect(solution).toContainText('You submitted a solution');
    await expect(solution).toContainText('Not accepted');
    await expect(solution).not.toContainText('Active');
    await expect(solution.getByRole('link')).toHaveAttribute('href',/#bounties\?status=solutions&bounty=fixture-contribution&detail=contributions$/);
    expect(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth)).toBe(false);
    await page.screenshot({path:testInfo.outputPath('activity-populated-'+width+'.png'),fullPage:true});
  });

  test('activity and leaderboard titles match Schemes, Bounties and Notes at ' + width + 'px',async({page})=>{
    await page.setViewportSize({width,height:1000});await startAtAbout(page);
    const styles=[];
    for(const [button,selector] of [['#nav-challenge','#catalogue-title'],['#nav-bounties','[data-bounty-workspace] .bty-title-row h1'],['#nav-notebook','#notebook-workspace .nb-title-row h1'],['#nav-people','#people-title'],['#history-button','#activity-title']]){
      if(button==='#history-button')await accountAction(page,button);else await navigationAction(page,button);const heading=page.locator(selector);await expect(heading).toBeVisible();
      // Resolve and measure in one browser turn. A visible loading-frame node
      // can be replaced before an ElementHandle is evaluated by the driver.
      let measured;
      await expect.poll(async()=>{
        measured=await heading.evaluateAll(elements=>{
          if(elements.length!==1)return null;
          const element=elements[0],height=element.getBoundingClientRect().height,style=getComputedStyle(element);
          if(!element.isConnected||element.closest('[hidden],[inert]')||!height||!style.fontFamily)return null;
          return {family:style.fontFamily,size:style.fontSize,weight:style.fontWeight,line:style.lineHeight,spacing:style.letterSpacing,height};
        });
        return measured;
      },{message:'Measure the attached live heading: '+selector}).not.toBeNull();
      styles.push(measured);
    }
    for(const style of styles.slice(1))expect(style).toEqual(styles[0]);
  });
}

test('a full note reader returns to the same activity page and scroll position',async({page})=>{
  await page.setViewportSize({width:390,height:850});await startAtAbout(page);
  // Earlier journeys deliberately save proposals. Use the Notes collection,
  // not an arbitrary latest owned item that this page correctly filters out.
  const sourceData=await(await page.request.get('/api/notebook/notes?scope=mine&summary=true&limit=25&activity=notes')).json();
  const source=sourceData.notes.find(note=>note.owner?.handle==='browser_alice');expect(source).toBeTruthy();
  const readCounts=[];page.on('request',request=>readCounts.push(new URL(request.url()).pathname));
  await page.route(url=>url.pathname==='/api/notebook/notes'&&url.searchParams.get('scope')==='mine'&&url.searchParams.get('activity')==='notes',async route=>{
    const url=new URL(route.request().url()),second=url.searchParams.has('after');url.searchParams.delete('after');
    const response=await route.fetch({url:url.href});if(response.status()!==200)return route.fulfill({response});
    const data=await response.json();
    const notes=Array.from({length:25},(_,i)=>second&&i===15?source:{...source,id:'summary-'+Number(second)+'-'+i,
      revisions:source.revisions.map(revision=>({...revision,content:{...revision.content,title:'Activity summary '+Number(second)+'-'+i}}))});
    await route.fulfill({response,json:{...data,notes,next_after:second?null:'second-page'}});
  });
  try {
    await accountAction(page, '#history-button');await page.locator('#activity-tab-notes').click();
    await expect(page.locator('#activity-notes .activity-item')).toHaveCount(25);await page.locator('#activity-next').click();
    await expect(page.locator('#activity-page-select')).toHaveValue('1');
    const row=page.locator('#activity-notes .activity-item').nth(15);
    await row.locator('.activity-toggle').scrollIntoViewIfNeeded();const before=await page.evaluate(()=>scrollY);
    await row.locator('.activity-toggle').click();await expect(page.locator('#notebook-workspace .nb-full-title')).toBeVisible();
    expect(readCounts.filter(path=>path==='/api/notebook/notes/'+source.id).length).toBeGreaterThan(0);
    await page.evaluate(()=>window.addEventListener('popstate',()=>{
      window.activityAtTraversal={visible:!document.querySelector('#activity-workspace').hidden,
        maximum:Math.max(0,document.documentElement.scrollHeight-innerHeight)};
    },{once:true}));
    await page.goBack();await expect(page.locator('#activity-workspace')).toBeVisible();
    const traversal=await page.evaluate(()=>window.activityAtTraversal);
    expect(traversal.visible,'Activity is rendered before native scroll restoration').toBe(true);
    expect(traversal.maximum).toBeGreaterThanOrEqual(before);
    await expect(page.locator('#activity-page-select')).toHaveValue('1');
    await expect.poll(async()=>Math.abs(await page.evaluate(()=>scrollY)-before)).toBeLessThanOrEqual(2);
    await page.goForward();await expect(page.locator('#notebook-workspace .nb-full-title')).toBeVisible();
    await page.goBack();await expect(page.locator('#activity-page-select')).toHaveValue('1');
    await expect.poll(async()=>Math.abs(await page.evaluate(()=>scrollY)-before)).toBeLessThanOrEqual(2);
  } finally {
    // Back paints its cached page immediately, before the fresh read completes.
    // Finish that intercepted read before Playwright disposes its response.
    await page.unrouteAll({behavior:'wait'});
  }
});

test('submission details return to activity and late reads cannot restore a departed page',async({page})=>{
  await startAtAbout(page);const fixture=await historyFixture(page,1);
  await page.route('**/api/submissions/browser-layout-0',async route=>{
    const response=await route.fetch();expect(response.status()).toBe(404);
    await route.fulfill({response,status:200,json:{submission:{...fixture.rows[0],handle:'browser_alice',elapsed_seconds:1,
      method:{name:'Synthetic detail fixture',pseudocode:'Display-only fixture; no attack executed.'},compute:{}}}});
  });
  await accountAction(page, '#history-button');const entry=historyContent(page).locator('.activity-item').first();await expect(entry).toBeVisible();
  const row=entry.locator('.activity-toggle');
  await row.click();await expect(page.locator('#recovery-title')).toHaveText('Synthetic detail fixture');
  await page.keyboard.press('Escape');await expect(row).toBeFocused();await expect(history(page)).toBeVisible();
  fixture.rows=[{...fixture.rows[0],scheme_name:'Updated synthetic scheme'}];
  const refreshed=fixture.holdNext();
  try {
    await activityRefresh(page).click();await refreshed.arrived;await row.click();
    const close=page.locator('#recovery-dialog [data-close]');await close.focus();
    refreshed.release();await refreshed.delivered;
    await expect(historyContent(page).locator('.activity-toggle')).toContainText('Updated synthetic scheme');await expect(close).toBeFocused();
    await page.keyboard.press('Escape');await expect(row).toBeFocused();
  } finally {refreshed.release();await refreshed.delivered;}
  await navigationAction(page, '#nav-about');const pending=fixture.holdNext();
  try {
    await accountAction(page, '#history-button');await pending.arrived;await navigationAction(page, '#nav-about');
    const before=await historyContent(page).textContent();fixture.rows=[];
    pending.release();await pending.delivered;await expect(history(page)).toBeHidden();await expect(historyContent(page)).toHaveText(before);
  } finally {pending.release();await pending.delivered;}
  await page.goBack();await expect(history(page)).toBeVisible();await expect(historyContent(page)).toContainText('No submissions yet.');
});

test('revoked access clears every activity section and retires pending reads',async({page,context})=>{
  await startAtAbout(page);const fixture=await historyFixture(page,1);await accountAction(page, '#history-button');
  await expect(historyContent(page).locator('.activity-item')).toHaveCount(1);
  const pending=fixture.holdNext();
  try {
    await activityRefresh(page).click();await pending.arrived;
    await context.addCookies([{name:'crucible_session',value:'synthetic-revoked-browser-cookie',url:'http://127.0.0.1:8029',sameSite:'Strict'}]);
    await page.locator('#nav-people').click();await expect(page.locator('#access-workspace')).toBeVisible();
    pending.release();await pending.delivered;
    for(const selector of ['#history-content','#activity-bounties','#activity-notes'])await expect(page.locator(selector)).toBeEmpty();
    await expect(history(page)).toBeHidden();await expect(page.locator('#history-button')).toBeHidden();
  } finally {pending.release();await pending.delivered;}
});

test('a legacy-server record reserves its heading without an interim label before the real result', async ({page}) => {
  // Rolling upgrades/old servers omit the snapshot. Exercise the retained
  // individual-read fallback, rather than expecting that read on new servers.
  await page.route('**/api/schemes?*', async route => {
    const response = await route.fetch();
    if (response.status() !== 200) return route.fulfill({response});
    const data = await response.json();
    const strip = release => {delete release.recovery_summary; (release.previous_releases || []).forEach(strip);};
    (data.schemes || []).forEach(strip); if (data.scheme) strip(data.scheme);
    await route.fulfill({response,json:data});
  });
  await startAtAbout(page);
  const pending = await holdResponse(page, url => url.pathname === '/api/leaderboard');
  const writes = [];
  page.on('request', request => {
    if (new URL(request.url()).pathname.startsWith('/api/') && !['GET','HEAD'].includes(request.method())) writes.push(request.method());
  });
  const title = page.locator('#leaderboard-title'), refresh = page.locator('#refresh-leaderboard');
  let header, control;
  try {
    // Use a level above the real recoveries made by earlier shard scenarios.
    await page.evaluate(() => {location.hash = '#challenge/teaching-dh-kem/4?profile=dh-40&view=leaderboard';});
    await pending.arrived;
    await expect(page.locator('#panel-leaderboard')).toBeVisible();
    await expect(title).toBeEmpty();
    await expect(title).toBeHidden();
    await expect(page.locator('#tier-record')).not.toContainText('Recovery record');
    await noVisibleLoading(page, '#tier-record');
    await expect(refresh).toBeDisabled();
    header = await page.locator('.tier-record-heading').boundingBox(); control = await refresh.boundingBox();
    expect(header.height).toBeGreaterThan(20);
    await navigationAction(page, '#nav-about', {focus:true});
  } finally {pending.release(); await pending.delivered; await pending.remove();}
  await expect(title).toHaveText('Unsolved');
  await expect(page.getByRole('link', {name:'Take on this level',exact:true})).toBeVisible();
  await expect(refresh).toBeEnabled();
  sameRect(await page.locator('.tier-record-heading').boundingBox(), header, 'record header');
  sameRect(await refresh.boundingBox(), control, 'record refresh');
  await expect(page.locator('#nav-about')).toBeFocused();
  expect(writes).toEqual([]);
});
