const {test, expect, signIn, holdResponse, navigationAction} = require('./helpers.cjs');

test('scheme record to ready challenge and manual tools is one complete usable journey', async ({page}) => {
  const failures = [];
  page.on('response', response => {
    const path = new URL(response.url()).pathname;
    if (/^\/api\/(leaderboard|challenges|targets)/.test(path) && response.status() >= 400) {
      failures.push({path, status: response.status()});
    }
  });
  await signIn(page, 'bob');
  await navigationAction(page, '#nav-challenge');
  await expect(page.locator('#kem-catalogue')).toContainText('Diffie');
  await page.locator('#kem-catalogue .kem-name[href*="frodokem"]').click();
  await expect(page.locator('#overview-workspace')).toBeVisible();
  await page.locator('#overview-challenges').click();
  if(await page.locator('#issue-button').isVisible())await page.locator('#issue-button').click();
  await expect(page.locator('#challenge-active')).toBeVisible();
  await expect(page.locator('#use-agent')).toBeEnabled();
  await page.locator('#use-agent').click();
  await expect(page.locator('#agent-instructions')).toBeVisible();
  await expect(page.locator('#agent-instructions-text')).not.toBeEmpty();
  await page.locator('#close-agent-instructions').click();
  await expect(page.locator('#manual-tools')).toBeVisible();
  const download = page.waitForEvent('download');
  await page.locator('#download-button').click();
  expect((await download).suggestedFilename()).toMatch(/\.json$/);
  await page.setViewportSize({width: 390, height: 1000});
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.locator('#open-submission').click();
  await expect(page.locator('#submission-dialog')).toBeVisible();
  await expect(page.locator('#candidate')).toBeEnabled();
  const candidate = '00'.repeat(Number(await page.locator('#candidate').getAttribute('maxlength')) / 2);
  expect(candidate.length).toBeGreaterThan(0);
  await page.locator('#candidate').fill(candidate);
  await page.locator('#method-name').fill('Unsent fixture method');
  await page.keyboard.press('Escape');
  await expect(page.locator('#submission-dialog')).toBeHidden();
  await page.locator('#open-submission').click();
  await expect(page.locator('#submission-dialog')).toBeVisible();
  await expect(page.locator('#candidate')).toHaveValue(candidate);
  await expect(page.locator('#method-name')).toHaveValue('Unsent fixture method');
  await page.keyboard.press('Escape');
  await expect(page.locator('#submission-dialog')).toBeHidden();
  await expect(page.locator('#open-submission')).toBeFocused();
  await page.locator('#tab-leaderboard').click();
  const takeOn=page.locator('#tab-challenge');
  await expect(takeOn).toBeVisible();
  const fresh = await holdResponse(page, url => url.pathname === '/api/challenges');
  try {
    await takeOn.click(); await fresh.arrived;
    await navigationAction(page, '#nav-about', {focus:true});
    fresh.release(); await fresh.delivered;
    await expect(page.locator('#challenge-active')).toBeVisible();
    await expect(page.locator('#nav-about')).toBeFocused();
  } finally {fresh.release(); await fresh.delivered; await fresh.remove();}
  expect(failures).toEqual([]);
});

test('a maximum-length unbroken tag wraps without clipping in mobile previews, readers and filters', async ({page}) => {
  await page.setViewportSize({width: 390, height: 1000});
  await signIn(page, 'bob');
  const tag = 'T'.repeat(100), title = 'Long tag browser fixture';
  const id = await page.evaluate(async ({tag, title}) => {
    const result = await api('/api/notebook/notes', {idempotency_key: crypto.randomUUID(),
      content: {title, claim: 'Synthetic browser summary.', conditions: 'Disposable fixture only.',
        body: 'Synthetic browser body.', tags: [tag]}});
    return result.note.id;
  }, {tag, title});
  await page.evaluate(id => {window.location.hash = '#notebook?note=' + id;}, id);
  const reader = page.locator('[data-nb="full"]');
  await expect(reader.locator('.nb-full-title')).toHaveText(title);
  await expect(reader.locator('.nb-reader-tags .nb-tag').filter({hasText:tag})).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.getByRole('button', {name: '← Notes', exact: true}).click();
  await page.goto('/#notebook?tag='+encodeURIComponent(tag));
  await expect(page.locator('#nb-note-list .nb-entry').filter({hasText:title})).toBeVisible();
  const filterChip = page.locator('[data-nb="filter"] .nb-tag');
  await expect(filterChip).toContainText(tag);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  expect(await filterChip.evaluate(element => element.scrollWidth <= element.clientWidth)).toBe(true);
  await filterChip.click();
  await expect(page.locator('[data-nb="filter"] .nb-tag')).toHaveCount(0);
});
