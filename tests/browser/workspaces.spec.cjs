const {test, expect, signIn, notebookReady, useDataSaver, gate, holdResponse, accountAction, navigationAction} = require('./helpers.cjs');

for (const width of [1440, 390]) test(`an unlinked GitHub callback offers a working password sign-in action at ${width}px`, async ({page}, testInfo) => {
  await page.setViewportSize({width, height: 1000});
  // Simulate only the callback presentation; password authentication still uses
  // the real local app, CSRF checks, and disposable account database.
  await page.route('**/api/session', async route => {
    const response = await route.fetch();
    const session = await response.json();
    session.auth.github_enabled = true;
    await route.fulfill({response, json: session});
  });
  await page.route('**/api/auth/github/pending', route => route.fulfill({
    json: {pending: false, return_route: '#about'}, headers: {'Cache-Control': 'no-store'}
  }));
  const writes = [];
  page.on('request', request => {if (request.method() === 'POST') writes.push(new URL(request.url()).pathname);});
  await page.goto('/#auth?github=invite-required');
  await expect(page.locator('#auth-error')).toContainText('is not linked');
  await expect(page.locator('#auth-form')).toBeVisible();
  await expect(page.locator('#auth-github')).toBeHidden();
  await expect(page.locator('#auth-methods-back')).toBeVisible();
  await page.screenshot({path: testInfo.outputPath('unlinked-github.png'), fullPage: true});
  expect(writes).toEqual([]);
  await expect(page.locator('#auth-form').getByLabel('Email or username', {exact: true})).toBeFocused();
  await expect(page.locator('#auth-handle-hint')).toBeHidden();
  await expect(page.locator('#auth-password-hint')).toBeHidden();
  expect(writes).toEqual([]);
  expect(new URL(page.url()).hash).toBe('#about');
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.screenshot({path: testInfo.outputPath('password-sign-in.png'), fullPage: true});
  await page.locator('#auth-form').getByLabel('Email or username', {exact: true}).fill('browser_alice');
  await page.locator('#auth-password').fill('Incorrect synthetic password');
  await page.locator('#auth-submit').click();
  await expect(page.locator('#auth-error')).toHaveText('Email, username or password is incorrect.');
  await expect(page.locator('#auth-github-error')).toBeHidden();
  await page.locator('#auth-password').fill('Synthetic browser fixture password');
  await page.locator('#auth-submit').click();
  await expect(page.locator('#account-handle')).toHaveAttribute('href', '#person/browser_alice');
  await expect(page.locator('#auth-dialog')).not.toBeVisible();
  expect(writes).toEqual(['/api/auth/login', '/api/auth/login']);
});

test('a changed profile refresh retains native keyboard focus without interrupting another control', async ({page}) => {
  await signIn(page);
  await accountAction(page, '#account-handle');
  const summary = page.locator('#personal-records > summary');
  await summary.focus(); await summary.press('Enter');
  await expect(page.locator('#personal-records')).toHaveAttribute('open', '');
  let change = 0;
  // Keep real authorization and reads; vary only the synthetic score so the
  // refresh must replace the DOM instead of taking its unchanged-data shortcut.
  await page.route('**/api/people/browser_alice?*', async route => {
    const response = await route.fetch(), data = await response.json();
    data.person.points += ++change;
    await route.fulfill({response, json: data});
  });
  await page.evaluate(() => loadPerson('browser_alice', {preserve: true}));
  await expect(summary).toBeFocused();
  await expect(page.locator('#personal-records')).toHaveAttribute('open', '');
  const outside = page.locator('#account-handle');
  await outside.focus();
  await page.evaluate(() => loadPerson('browser_alice', {preserve: true}));
  await expect(outside).toBeFocused();
});

test('GitHub return opens the requested page without a continuation round trip', async ({page, baseURL}) => {
  const requests = [];
  page.on('request', request => requests.push(new URL(request.url()).pathname));
  await page.route('https://github.com/login/oauth/authorize?*', route => {
    const query = new URL(route.request().url()).searchParams;
    return route.fulfill({status: 302, headers: {location: new URL('/api/auth/github/callback', baseURL).href + '?' +
      new URLSearchParams({state: query.get('state'), code: 'synthetic-browser-code'})}, body: ''});
  });
  await page.goto('/#notebook');
  await page.locator('#access-sign-in').click();
  await page.locator('#auth-github').click();
  await notebookReady(page);
  await expect(page.locator('#account-handle')).toHaveAttribute('href', '#person/browser_alice');
  expect(requests).toContain('/api/auth/github/callback');
  expect(requests).not.toContain('/api/auth/github/pending');
  expect(new URL(page.url()).hash).toBe('#notebook');
});

test('the landing page works before unused math assets and equations hydrate when needed', async ({page}) => {
  const release = gate(), started = [];
  await page.route(url => /^\/vendor\/katex\/katex\.min\.(js|css)$/.test(url.pathname), async route => {
    started.push(new URL(route.request().url()).pathname);
    await release.promise;
    await route.continue();
  });
  try {
    await signIn(page);
    await navigationAction(page, '#nav-challenge');
    await expect(page.locator('#kem-catalogue')).toContainText('Diffie');
    expect(started).toEqual([]);
    // Use the real math helper on connected content; no backend/provider mocks.
    await page.evaluate(() => {
      const field = document.createElement('p');
      field.id = 'browser-math-target';
      document.querySelector('#catalogue-workspace').append(field);
      window.CrucibleMath.render(field, 'Equation: \\(x^2\\).');
    });
    await expect.poll(() => started.length).toBe(2);
    await expect(page.locator('#browser-math-target')).toContainText('Equation:');
    await expect(page.locator('#browser-math-target .katex')).toHaveCount(0);
    await navigationAction(page, '#nav-about');
    await expect(page.locator('#about-workspace')).toBeVisible();
    release.resolve();
    await expect(page.locator('#browser-math-target .katex')).toHaveCount(1);
    await expect(page.locator('#about-workspace')).toBeVisible();
  } finally {release.resolve();}
});

test('cached navigation paints while its fresh read is held; the brand never reloads the document', async ({page}, testInfo) => {
  // Foreground-cache continuity and cold catalogue layout, without optional
  // speculative reads populating that catalogue before the brand is clicked.
  await useDataSaver(page);
  await signIn(page); await notebookReady(page);
  const reads = [];
  page.on('request', request => reads.push({method: request.method(), type: request.resourceType()}));
  await navigationAction(page, '#nav-people');
  await expect(page.locator('#people-content')).toContainText('browser_alice');
  await navigationAction(page, '#nav-about');
  const pending = await holdResponse(page, url => url.pathname === '/api/people');
  try {
    await navigationAction(page, '#nav-people');
    await pending.arrived;
    // The refresh is still held, so this can only be the known previous view.
    await expect(page.locator('#people-workspace')).toBeVisible();
    await expect(page.locator('#people-content')).toContainText('browser_alice');
  } finally {pending.release(); await pending.delivered; await pending.remove();}
  const catalogue = await holdResponse(page, url => url.pathname === '/api/schemes' && url.searchParams.get('projection') === 'navigation');
  try {
    await navigationAction(page, '#nav-challenge');
    await catalogue.arrived;
    const preview = page.locator('#kem-catalogue .catalogue-preview');
    await expect(preview).toBeVisible();
    await expect(preview).toHaveAttribute('aria-hidden', 'true');
    await expect(page.locator('#kem-catalogue')).toHaveAttribute('aria-busy', 'true');
    const bounds = await preview.boundingBox();
    expect(bounds.width).toBeGreaterThan(50); expect(bounds.height).toBeGreaterThan(50);
    const panel = await page.locator('#catalogue-workspace').boundingBox();
    const footer = await page.locator('.site-footer').boundingBox();
    expect(panel.y + panel.height, 'loading content stays above the site footer').toBeLessThanOrEqual(footer.y);
    await page.screenshot({path: testInfo.outputPath('held-route-preview.png')});
  } finally {catalogue.release(); await catalogue.delivered; await catalogue.remove();}
  await expect(page.locator('#catalogue-workspace')).toBeVisible();
  await expect(page.locator('#kem-catalogue')).toContainText('Diffie');
  await page.getByRole('banner').getByRole('link', {name: 'Crucible home', exact: true}).click();
  await expect(page.locator('#home-workspace')).toBeVisible();
  expect(reads.filter(read => read.type === 'document')).toEqual([]);
  expect(reads.filter(read => read.method !== 'GET')).toEqual([]);
});

test('initial notebook access has its inert public frame without revealing private content', async ({page}, testInfo) => {
  const pending = await holdResponse(page, url => url.pathname === '/api/session');
  const privateReads = [];
  page.on('request', request => {
    if (/^\/(?:map\/|notebook\/|api\/notebook)/.test(new URL(request.url()).pathname)) privateReads.push(request.url());
  });
  try {
    await page.goto('/#notebook', {waitUntil: 'domcontentloaded'}); await pending.arrived;
    const preview = page.locator('#access-loading-preview');
    await expect(preview).toBeVisible();
    await expect(preview).toHaveAttribute('aria-hidden', 'true');
    await expect(page.locator('#access-description')).toHaveText('Checking access…');
    const bounds = await preview.boundingBox();
    expect(bounds.width).toBeGreaterThan(50); expect(bounds.height).toBeGreaterThan(20);
    await expect(page.locator('#notebook-frame-template .nb-heading h1')).toHaveText('Notes');
    await expect(page.locator('#notebook-frame-template')).toHaveAttribute('inert', '');
    await expect(page.locator('#notebook-frame-template [data-notebook-panel="notes"]')).toBeVisible();
    await expect(page.locator('body')).not.toContainText('ALICE_PRIVATE_BROWSER_BODY');
    expect(privateReads).toEqual([]);
    await page.screenshot({path: testInfo.outputPath('held-access-preview.png')});
  } finally {pending.release(); await pending.delivered; await pending.remove();}
  await expect(page.locator('#access-loading-preview')).toBeHidden();
  await expect(page.locator('#access-auth-actions')).toBeVisible();
  await expect(page.locator('html')).toHaveAttribute('data-beta-landing', 'centered');
  await expect(page.locator('#access-workspace')).toHaveCSS('border-top-width', '0px');
});

test('anonymous and revoked readers cannot fetch private assets or notebook data', async ({page, context, baseURL}) => {
  await page.goto('/#notebook');
  await expect(page.locator('#access-auth-actions')).toBeVisible();
  for (const path of ['/map/notes-data.js', '/notebook/notebook.js', '/api/notebook/notes']) {
    const response = await context.request.get(path);
    expect(response.status()).toBe(401);
    expect(response.headers()['cache-control']).toBe('no-store');
  }
  await context.addCookies([{name: 'crucible_session', value: 'synthetic-revoked-browser-cookie',
    url: baseURL, sameSite: 'Strict'}]);
  await page.reload();
  await expect(page.locator('#access-workspace')).toBeVisible();
  await expect(page.locator('#access-description')).toContainText('Your beta access is not active');
  for (const path of ['/map/notes-data.js', '/notebook/notebook.js', '/api/notebook/notes']) {
    const response = await context.request.get(path);
    expect(response.status()).toBe(403);
    expect(response.headers()['cache-control']).toBe('no-store');
  }
  await expect(page.locator('body')).not.toContainText('ALICE_PRIVATE_BROWSER_BODY');
  await expect(page.locator('#notebook-workspace')).toBeHidden();
});

test('a response authorized for Alice cannot reappear after logout and Bob signs in', async ({page}) => {
  await signIn(page); await notebookReady(page);
  const pending = await holdResponse(page, url => /^\/api\/notebook\/notes\/[^/]+$/.test(url.pathname));
  try {
    await page.locator('#nb-note-list .nb-title').filter({hasText: 'Alice browser-only private note'}).click();
    await pending.arrived;
    await accountAction(page, '#logout-button');
    await expect(page.locator('#access-auth-actions')).toBeVisible();
    await signIn(page, 'bob', {navigate: false});
    await navigationAction(page, '#nav-notebook');
    await notebookReady(page, 'bob');
  } finally {pending.release(); await pending.delivered; await pending.remove();}
  await expect(page.locator('#nb-note-list')).not.toContainText('Alice browser-only private note');
  await expect(page.locator('body')).not.toContainText('ALICE_PRIVATE_BROWSER_BODY');
  await expect(page.locator('#account-handle')).toHaveAttribute('href', '#person/browser_bob');
});

test('notebook Back restores visible focus and changing linked filters survives navigation', async ({page}) => {
  await signIn(page); await notebookReady(page);
  const back = page.getByRole('button', {name: '← Notes', exact: true});
  const pending = await holdResponse(page, url => /^\/api\/notebook\/notes\/[^/]+$/.test(url.pathname));
  try {
    await page.locator('#nb-note-list .nb-title').filter({hasText: 'Alice browser-only private note'}).click();
    await pending.arrived;
    await back.focus();
    await expect(back).toBeFocused();
    pending.release(); await pending.delivered;
    await expect(page.locator('.nb-full-title')).toHaveText('Alice browser-only private note');
    await expect(back).toBeFocused();
  } finally {pending.release(); await pending.delivered; await pending.remove();}
  await back.press('Enter');
  await expect(page.locator('[data-nb="notes-title"]')).toBeFocused();
  await expect(page.locator('[data-nb="full"]')).toBeHidden();
  await page.goto('/#notebook?filter=proposals');
  const filter = page.locator('#notebook-workspace [name="visibility"]');
  await expect(filter).toHaveValue('proposals');
  await filter.selectOption('all');
  await expect(page).toHaveURL(/\/#notebook$/);
  await navigationAction(page, '#nav-about'); await navigationAction(page, '#nav-notebook');
  await expect(filter).toHaveValue('all');
  await expect(page.locator('#nb-note-list')).toContainText('Alice browser-only private note');
});

test('the map downloads concurrently, keeps one stylesheet, and supports a native keyboard dialog', async ({page, baseURL, browserName}) => {
  const names = new Set(['catalogue.js', 'note-ui.js', 'map-views.js', 'app.js', 'index.html', 'styles.css']);
  const started = [], release = gate();
  const noteRequests = [];
  page.on('request', request => {
    if (new URL(request.url()).pathname === '/map/notes-data.js') noteRequests.push(request.url());
  });
  await page.route(url => url.origin === new URL(baseURL).origin && url.pathname.startsWith('/map/') && names.has(url.pathname.slice(5)), async route => {
    started.push(new URL(route.request().url()).pathname);
    await release.promise;
    await route.continue();
  });
  try {
    await signIn(page); await notebookReady(page);
    await navigationAction(page, '#nav-challenge');
    await page.locator('#scheme-map-button').click();
    // All requests must be started before any response is released. This fails
    // the old serial waterfall without relying on a fragile millisecond budget.
    await expect.poll(() => new Set(started).size).toBe(6);
    await expect(page.locator('#landscape .region-board')).not.toBeVisible();
    expect(noteRequests).toHaveLength(0);
  } finally {release.resolve();}
  const graph = page.locator('#landscape .region-board');
  await expect(graph).toBeVisible();
  const catalogue = require('../../web/map/catalogue.json');
  await expect(graph.locator('[data-scheme]')).toHaveCount(catalogue.schemes.length);
  await expect(graph.locator('[data-scheme="qfesta-kem"]')).toHaveCount(1);
  const box = await graph.boundingBox();
  expect(box.width).toBeGreaterThan(500); expect(box.height).toBeGreaterThan(200);
  expect(started.filter(path => path === '/map/styles.css')).toHaveLength(1);
  // This journey opens a curated note, independent of the order of the map.
  const node = graph.locator('[data-scheme="ml-kem"]');
  await node.focus(); await page.keyboard.press('Enter');
  const dialog = page.locator('#mobile-details');
  await expect(dialog).toBeVisible();
  await expect(dialog).toHaveAttribute('aria-labelledby', 'mobile-detail-title');
  expect(noteRequests).toHaveLength(0);
  // WebKit on macOS uses Option+Tab to include links in keyboard navigation.
  const linksKey = browserName === 'webkit' && process.platform === 'darwin' ? 'Alt+Tab' : 'Tab';
  await page.keyboard.press(linksKey);
  expect(await dialog.evaluate(element => element.contains(element.getRootNode().activeElement))).toBe(true);
  await page.keyboard.press('Escape');
  await expect(dialog).not.toBeVisible();
  await expect(node).toBeFocused();
  await page.keyboard.press('Enter');
  const read = dialog.getByRole('link', {name: 'Read research note', exact: true});
  const target = await read.getAttribute('href');
  const pin = new URLSearchParams(target.slice('#notebook?'.length));
  expect(pin.get('note')).toMatch(/^curated:/);
  expect(pin.get('sha256')).toMatch(/^[a-f0-9]{64}$/);
  await read.click();
  await expect(page).toHaveURL(url => url.hash === target);
  await expect(page.locator('.nb-full-title')).toBeVisible();
  await expect(dialog).not.toBeVisible();
  expect(noteRequests).toHaveLength(0);
  await navigationAction(page, '#nav-notebook');
  await notebookReady(page);
  const count = started.length;
  await navigationAction(page, '#nav-challenge');
    await page.locator('#scheme-map-button').click();
  await expect(graph).toBeVisible();
  expect(started).toHaveLength(count);
});

test('the scheme map paints while its small release-link index is held, without profile or note downloads', async ({page}) => {
  // Measure the foreground map's minimal reads separately from optional
  // preparation of the rest of the site (covered by normal-preference tests).
  await useDataSaver(page);
  const metadata = await holdResponse(page, url => url.pathname === '/api/schemes' && url.searchParams.get('projection') === 'map');
  const unwanted = [];
  page.on('request', request => {
    const url = new URL(request.url());
    if (url.pathname === '/map/notes-data.js' || (url.pathname === '/api/schemes' && url.searchParams.get('projection') !== 'map')) unwanted.push(url.pathname);
  });
  try {
    await signIn(page); await notebookReady(page);
    await page.goto('/#challenge?view=map');
    await metadata.arrived;
    await expect(page.locator('#landscape .region-board')).toBeVisible();
    expect(unwanted).toEqual([]);
    await page.setViewportSize({width:390,height:844});
    await expect(page.locator('#landscape .region-board')).toBeVisible();
  } finally {metadata.release();}
});

test('challenge status starts beside its held description and uses a small response', async ({page}) => {
  await signIn(page); await notebookReady(page);
  // Start a fresh document with cold release data while keeping normal
  // selected-route status/description overlap enabled.
  await page.goto('about:blank');
  // Count foreground navigation reads without racing the independent
  // background watcher while the open challenge is temporarily off-page.
  await page.clock.install();
  await page.clock.pauseAt(new Date(Date.now() + 1000));
  const description = await holdResponse(page, url => url.pathname === '/api/schemes' && url.searchParams.get('projection') === 'release');
  let reads = 0;
  page.on('request', request => {if (new URL(request.url()).pathname === '/api/challenges' && request.method() === 'GET') reads++;});
  const response = page.waitForResponse(value => {
    const url = new URL(value.url());
    return url.pathname === '/api/challenges' && url.searchParams.get('summary') === 'true';
  });
  try {
    await page.goto('/#challenge/teaching-dh-kem/4?profile=dh-20&view=challenge');
    await description.arrived;
    expect((await response).status()).toBe(200);
    expect(reads).toBe(1);
  } finally {description.release();}
  await expect(page.locator('#issue-button')).toBeVisible();
  await page.locator('#issue-button').click();
  await expect(page.locator('#challenge-active')).toBeVisible();
  await expect(page.locator('#target-key')).toContainText('32-byte key');
  expect(reads).toBe(1);
  await navigationAction(page, '#nav-about');
  await expect(page.locator('#about-workspace')).toBeVisible();
  const refresh = await holdResponse(page, url => url.pathname === '/api/challenges' && url.searchParams.get('profile_id') === 'dh-20');
  try {
    await page.goto('/#challenge/teaching-dh-kem/4?profile=dh-20&view=challenge');
    await refresh.arrived;
    await expect(page.locator('#challenge-active')).toBeVisible();
    await expect(page.locator('#challenge-loading')).not.toBeVisible();
    await expect(page.locator('#use-agent')).toBeDisabled();
  } finally {refresh.release();}
  await expect(page.locator('#use-agent')).toBeEnabled();
  expect(reads).toBe(2);
});

test('a fresh next-page cursor leaves the focused mobile note link usable', async ({page}) => {
  await page.setViewportSize({width:390, height:844});
  await useDataSaver(page);
  await signIn(page, 'pagingserver');
  const list = page.locator('#nb-note-list');
  const title = list.locator('.nb-title').filter({hasText:'Private paging fixture'}).first();
  await expect(title).toBeVisible();
  const name = await title.innerText();
  await title.click();
  await expect(page.locator('.nb-full-title')).toHaveText(name);
  const returning = await holdResponse(page, url => url.pathname === '/api/notebook/notes' &&
    url.searchParams.get('limit') === '25' && !url.searchParams.has('after'));
  let started = false;
  try {
    await page.getByRole('button', {name:'← Notes', exact:true}).click();
    const response = await returning.arrived;
    started = true;
    expect((await response.json()).next_after).toBeTruthy();
    await expect(list).toHaveAttribute('aria-busy', 'true');
    await title.focus();
    returning.release();
    await returning.delivered;
    await expect(list).not.toHaveAttribute('aria-busy', 'true');
    await expect(title).toBeFocused();
    await page.keyboard.press('Enter');
    await expect(page.locator('.nb-full-title')).toBeFocused();
    await expect(page.locator('.nb-full-title')).toHaveText(name);
  } finally {
    returning.release();
    if (started) await returning.delivered;
    await returning.remove();
  }
});

test('mobile note navigation fits the viewport and moves keyboard focus into the warm reader', async ({page}) => {
  await page.setViewportSize({width: 390, height: 844});
  await signIn(page); await notebookReady(page);
  const title = page.locator('#nb-note-list .nb-title').filter({hasText: 'Alice browser-only private note'});
  await title.click();
  await expect(page.locator('.nb-full-title')).toHaveText('Alice browser-only private note');
  await expect(page.locator('.nb-full-title')).toBeFocused();
  await page.getByRole('button', {name: '← Notes', exact: true}).click();
  await notebookReady(page);
  await title.focus(); await page.keyboard.press('Enter');
  await expect(page.locator('.nb-full-title')).toBeVisible();
  await expect(page.locator('.nb-full-title')).toBeFocused();
  const width = await page.evaluate(() => ({scroll: document.documentElement.scrollWidth, viewport: innerWidth}));
  expect(width.scroll).toBeLessThanOrEqual(width.viewport + 1);
});

for (const workspace of ['notebook', 'map']) test(`a stalled ${workspace} script times out visibly and a fresh retry loads it`, async ({page, baseURL}) => {
  const seen = gate(), release = gate(); let calls = 0;
  await page.route(url => url.origin === new URL(baseURL).origin && url.pathname === (workspace === 'map' ? '/map/app.js' : '/notebook/notebook.js'), async route => {
    calls++;
    if (calls === 1) {seen.resolve(); await release.promise; await route.abort();}
    else await route.continue();
  });
  try {
    await page.goto('/#about');
    await signIn(page, 'alice', {navigate: false});
    if (workspace === 'map') {
      await navigationAction(page, '#nav-notebook'); await notebookReady(page);
      await navigationAction(page, '#nav-challenge');
      await page.locator('#scheme-map-button').click();
    }
    else await navigationAction(page, '#nav-notebook');
    await seen.promise;
    const target = page.locator(workspace === 'map' ? '[data-nb="map"]' : '#notebook-workspace');
    await expect(target).toContainText(workspace === 'map' ? 'The map could not be loaded.' : 'The notebook took too long to load. Please try again.', {timeout: 20000});
    await target.getByRole('button', {name: 'Try again', exact: true}).click();
    await expect.poll(() => calls, {message: 'retry starts a fresh asset request'}).toBe(2);
    if (workspace === 'map') await expect(page.locator('#landscape .region-board')).toBeVisible();
    else await notebookReady(page);
    expect(calls).toBe(2);
  } finally {release.resolve();}
});
