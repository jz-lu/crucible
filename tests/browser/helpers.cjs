const {test: base, expect} = require('playwright/test');
const fixtureOrigins = new WeakMap();

const test = base.extend({
  page: async ({page, baseURL}, use) => {
    const fixtureOrigin = new URL(baseURL).origin;
    if (!/^http:\/\/127\.0\.0\.1:\d+$/.test(fixtureOrigin)) throw new Error('Browser fixtures require an owned loopback origin.');
    fixtureOrigins.set(page, fixtureOrigin);
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    // Tests only talk to their owned loopback app. Unexpected third-party
    // traffic is a failure, not a dependency on production/provider services.
    const external = [];
    await page.context().route('**/*', route => {
      const url = new URL(route.request().url());
      if (url.origin === fixtureOrigin) return route.fallback();
      external.push(url.origin); return route.abort();
    });
    await use(page);
    expect(errors, 'uncaught browser errors').toEqual([]);
    expect(external, 'unexpected external requests').toEqual([]);
  },
});

async function signIn(page, actor = 'alice', {navigate = true} = {}) {
  if (navigate) await page.goto('/#notebook');
  await page.locator('#access-sign-in').click();
  if (await page.locator('#auth-password-summary').isVisible()) await page.locator('#auth-password-summary').click();
  await expect(page.locator('#auth-form')).toBeVisible();
  await expect(page.locator('#auth-github')).toBeHidden();
  await page.locator('#auth-form').getByLabel('Email or username', {exact: true}).fill('browser_' + actor);
  await page.locator('#auth-form').getByLabel('Password', {exact: true}).fill('Synthetic browser fixture password');
  await page.locator('#auth-submit').click();
  await expect(page.locator('#account-handle')).toHaveAttribute('href', '#person/browser_' + actor);
  await expect(page.locator('#auth-dialog')).not.toBeVisible();
}

async function notebookReady(page, actor = 'alice') {
  await expect(page.locator('#nb-note-list')).toBeVisible();
  await expect(page.locator('#nb-note-list')).toContainText(actor[0].toUpperCase() + actor.slice(1) + ' browser-only private note');
}

// A citation fixture must be genuinely published by a separate configured
// reviewer. Never make a private note look public by rewriting API responses.
async function publishOwnNote(page, note, actor) {
  await page.evaluate(async saved => {
    await api('/api/notebook/notes/' + saved.id + '/publication-requests', {
      revision:saved.revision, content_sha256:saved.content_sha256, idempotency_key:crypto.randomUUID()});
  }, note);
  await accountAction(page, '#logout-button');
  await expect(page.locator('#access-sign-in')).toBeVisible();
  await signIn(page, 'queuereviewer');
  await page.evaluate(async saved => {
    await api('/api/notebook/notes/' + saved.id + '/publication-reviews', {
      revision:saved.revision, content_sha256:saved.content_sha256, idempotency_key:crypto.randomUUID(),
      decision:'approved', reason:'Synthetic browser publication fixture.'});
  }, note);
  await accountAction(page, '#logout-button');
  await expect(page.locator('#access-sign-in')).toBeVisible();
  await signIn(page, actor);
  await page.goto('/#notebook?' + new URLSearchParams({note:note.id, revision:String(note.revision), sha256:note.content_sha256}));
}

// Explicit browser preference for cold/paginated fallback tests only. Call
// before navigation; ordinary tests retain the real enabled warmup behavior.
async function useDataSaver(page) {
  const engine = page.context().browser().browserType().name();
  await page.addInitScript(browserName => {
    // WebKit lacks the connection API. Give only explicit data-saver
    // fixtures the same opt-out, retaining the native Chromium assertion.
    if (browserName === 'webkit' && !navigator.connection) {
      Object.defineProperty(navigator, 'connection', {configurable: true, value: {saveData: true}});
      return;
    }
    if (!navigator.connection) throw new Error('Chromium connection preference unavailable.');
    Object.defineProperty(navigator.connection, 'saveData', {configurable: true, value: true});
  }, engine);
}

function gate() {
  let resolve;
  const promise = new Promise(done => {resolve = done;});
  return {promise, resolve};
}

// Hold a real response after the server has authorized/read it. This creates
// a deterministic race without fake payloads or time-based speed assertions.
async function holdResponse(page, predicate) {
  const fixtureOrigin = fixtureOrigins.get(page);
  const arrived = gate(), release = gate(), delivered = gate();
  let held = false;
  const matcher = url => url.origin === fixtureOrigin && predicate(url);
  await page.route(matcher, async route => {
    if (held) return route.fallback();
    held = true;
    try {
      const response = await route.fetch();
      arrived.resolve(response);
      await release.promise;
      await route.fulfill({response});
    } finally {delivered.resolve();}
  });
  return {arrived: arrived.promise, delivered: delivered.promise, release: () => release.resolve(),
    remove: () => page.unroute(matcher)};
}

// Exercise ordinary navigation directly; guides must not consume the click.
async function accountAction(page, selector) {
  if (selector === '#account-handle') return page.locator(selector).click();
  // Keep this shared helper on one input method: a pointer can close a menu
  // that was already open only because the previous action left it hovered.
  await page.locator('#account-handle').focus();await page.keyboard.press('ArrowDown');
  await expect(page.locator('#account-menu-panel')).toBeVisible();
  await page.locator(selector).focus();await page.keyboard.press('Enter');
}
async function navigationAction(page, selector, {focus = false} = {}) {
  let control = page.locator(selector);
  if (!(await control.isVisible())) {
    const toggle = page.locator('#primary-nav-toggle');
    if (await toggle.isVisible()) {
      if (await toggle.getAttribute('aria-expanded') !== 'true') await toggle.click();
      if (selector === '#nav-people') control = page.locator('#nav-menu-people');
    }
  }
  if (focus) await control.focus();
  else {await control.click();await expect(control).toHaveAttribute('aria-current','page');}
}

async function openReview(page) {
  const pane = page.locator('.review-pane:visible');
  await expect(pane).toHaveCount(1);
  const toggle = pane.locator('.review-pane-toggle');
  if (await toggle.isVisible() && await toggle.getAttribute('aria-expanded') === 'false') {
    await toggle.click();
  }
  await expect(pane.locator('.review-pane-fields')).toBeVisible();
  return pane;
}

async function closeReview(page) {
  const toggle = page.locator('.review-pane:visible .review-pane-toggle');
  if (await toggle.isVisible() && await toggle.getAttribute('aria-expanded') === 'true') {
    await toggle.click();
  }
}

module.exports = {test, expect, openReview, closeReview, signIn, notebookReady, publishOwnNote, useDataSaver, gate, holdResponse, accountAction, navigationAction};
