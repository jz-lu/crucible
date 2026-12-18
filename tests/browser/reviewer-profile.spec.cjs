const {test, expect, signIn, navigationAction, accountAction, holdResponse} = require('./helpers.cjs');

for (const moveFocus of [false, true]) {
  test(`Review Center respects keyboard focus during the first catalogue load (move focus: ${moveFocus})`, async ({page}) => {
    await page.setViewportSize({width:320, height:900});
    const catalogue = await holdResponse(page, url =>
      url.pathname === '/api/schemes' && url.searchParams.get('projection') === 'navigation');
    try {
      await signIn(page, 'queuereviewer');
      await page.goto('/#home');
      await expect(page.locator('#home-workspace')).toBeVisible();
      await accountAction(page, '#review-center-button');
      const loading = page.locator('#route-loading');
      await expect(loading).toBeFocused();
      await expect(loading).toHaveCSS('outline-style', 'none');
      await catalogue.arrived;
      if (moveFocus) await page.locator('#theme-toggle').focus();
      catalogue.release();
      await expect(page.locator('#review-nav-flagged')).toBeVisible();
      await expect(page.locator(moveFocus ? '#theme-toggle' : '#review-workspace')).toBeFocused();
    } finally {
      catalogue.release();
      await catalogue.remove();
    }
  });
}

for (const width of [1440, 390]) {
  test(`Reviewer profile keeps account controls without achievements at ${width}px`, async ({page, browserName}, testInfo) => {
    await page.setViewportSize({width, height:1000});
    await signIn(page, 'queuereviewer');
    await page.goto('/#person/browser_queuereviewer');
    const profile = page.locator('#person-content');
    await expect(profile.locator('.person-role-stat > dd')).toHaveText('Administrator');
    await expect(profile.locator('.person-points-stat,.person-score-breakdown,.person-place-link,.person-proposals-stat,.person-section')).toHaveCount(0);
    await expect(page.locator('#edit-researcher-profile')).toBeVisible();
    await expect(page.locator('#profile-review-link')).toBeVisible();
    await expect(page.locator('#profile-review-link')).toHaveText('Go to review center');
    await expect(page.locator('#profile-review-link')).toHaveJSProperty('tagName','A');
    await expect(page.locator('#profile-review-link')).toHaveClass(/button-primary/);
    await expect(page.locator('#profile-account')).toBeVisible();
    await page.locator('#edit-researcher-profile').click();
    await expect(page.locator('#researcher-position')).toBeEnabled();
    await page.locator('#researcher-display-name').fill('Reviewer Example');
    await page.locator('#researcher-affiliation').fill('Example Institute');
    await page.locator('#save-researcher-profile').click();
    await expect(page.locator('#researcher-profile-status')).toHaveText('Profile saved.');
    await page.locator('#close-researcher-profile').click();
    await expect(page.locator('#researcher-profile-summary')).toContainText('Reviewer Example');
    await expect(page.locator('#researcher-profile-summary')).toContainText('Example Institute');
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.screenshot({path:testInfo.outputPath('reviewer-profile.png'), fullPage:true});
    await page.locator('#profile-review-link').click();
    await expect(page.locator('#review-workspace')).toBeVisible();
    await page.goto('/#home');
    await page.locator('#account-handle').focus();await page.keyboard.press('ArrowDown');
    await expect(page.locator('#review-center-button')).toBeVisible();
    expect(await page.locator('#review-center-button').evaluate(el=>el.nextElementSibling.id)).toBe('logout-button');
    await accountAction(page,'#review-center-button');
    const workspace = page.locator('#review-workspace');
    await expect(workspace).toBeVisible();
    await expect(workspace).toBeFocused();
    await expect(workspace).toHaveCSS('outline-style', 'none');
    const notes = page.locator('#review-nav-flagged');
    // WebKit skips links in its default tab order on macOS.
    if (browserName === 'webkit') await notes.focus();
    else await page.keyboard.press('Tab');
    await expect(notes).toBeFocused();
    await expect(notes).toHaveCSS('outline-style', 'solid');
    await navigationAction(page, '#nav-people');
    await expect(page.locator('#people-content .person-link').first()).toBeVisible();
    await expect(page.locator('#people-content')).not.toContainText('browser_queuereviewer');
  });
  test(`Other participants see reviewer details without owner controls or achievements at ${width}px`, async ({page}) => {
    await page.setViewportSize({width, height:1000});
    await signIn(page);
    await page.goto('/#person/browser_queuereviewer');
    const profile = page.locator('#person-content');
    await expect(profile.locator('.person-role-stat > dd')).toHaveText('Administrator');
    await expect(profile.locator('.person-points-stat,.person-score-breakdown,.person-place-link,.person-proposals-stat,.person-section')).toHaveCount(0);
    await expect(page.locator('#edit-researcher-profile')).toBeHidden();
    await expect(page.locator('#profile-review-link')).toBeHidden();
    await expect(page.locator('#profile-account')).toBeHidden();
    await expect(page.locator('#review-center-button')).toBeHidden();
  });
}
