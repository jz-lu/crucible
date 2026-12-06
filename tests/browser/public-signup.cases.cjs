const {test, expect, signIn} = require('./helpers.cjs');
const {readdirSync, readFileSync} = require('node:fs');
const {join} = require('node:path');
const outbox = () => process.env.CRUCIBLE_BROWSER_OUTBOX;

for (const width of [1440,390,320]) test('public Join verifies a new participant at '+width+'px', async ({page},testInfo) => {
  await page.setViewportSize({width,height:900});
  await page.goto('/#home');
  await expect(page.locator('#access-title')).toHaveText('Open beta');
  await expect(page).toHaveTitle('Open beta — Crucible');
  await expect(page.locator('#access-request-join')).toBeHidden();
  await expect(page.locator('#access-create-account')).toHaveText('Join');
  await expect(page.locator('.primary-nav')).toBeHidden();
  await expect(page.locator('#access-workspace')).toHaveCSS('opacity','1');
  await page.screenshot({path:testInfo.outputPath('public-join-'+width+'.png'),fullPage:true});
  await page.locator('#access-create-account').click();
  await expect(page.locator('#auth-signup-form')).toBeVisible();
  const recipient = 'public-'+width+'@example.invalid';
  await page.locator('#auth-signup-email').fill(recipient);
  await page.locator('#auth-signup-submit').click();
  await expect(page.locator('#auth-title')).toHaveText('Create an account');
  await page.locator('#auth-password-summary').click();
  await page.locator('#auth-handle').fill('public_signup_'+width);
  await page.locator('#auth-password').fill('Synthetic public signup password');
  const before = new Set(readdirSync(outbox()));
  await page.locator('#auth-submit').click();
  await expect(page.locator('#auth-title')).toHaveText('Verify your email');
  const delivered = () => readdirSync(outbox()).filter(name=>name.endsWith('.eml')&&!before.has(name))
    .map(name=>readFileSync(join(outbox(),name),'utf8')).find(mail=>mail.includes(recipient));
  await expect.poll(delivered).toBeTruthy();
  await expect(page.locator('.primary-nav')).toBeHidden();
  await page.screenshot({path:testInfo.outputPath('public-verification-'+width+'.png'),fullPage:true});
  await page.locator('#access-code').fill(delivered().match(/verification code is:\s*(\d{8})/)[1]);
  await page.locator('#access-code-form button[type=submit]').click();
  await expect(page.locator('#auth-title')).toHaveText("You're in.");
  await page.locator('#auth-enter').click();
  await expect(page.locator('#home-workspace')).toBeVisible();
  await expect(page.locator('#account-handle')).toHaveAttribute('href','#person/public_signup_'+width);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
  const current = await page.evaluate(async()=> (await fetch('/api/session',{cache:'no-store'})).json());
  expect(current.access.allowed).toBe(true);
  expect(current.capabilities.manage_beta_access).toBe(false);
  expect(current.capabilities.review_protocol_proposals).toBe(false);
});

test('old request links offer Join and existing members can still sign in', async ({page}) => {
  await page.goto('/#request-to-join');
  await expect(page.locator('#auth-signup-form')).toBeVisible();
  await expect(page.locator('#join-request-dialog')).toBeHidden();
  await page.locator('#auth-dialog [data-close]').click();
  await expect(page.locator('#auth-dialog')).toBeHidden();
  await signIn(page,'alice');
  await expect(page.locator('#account-handle')).toHaveAttribute('href','#person/browser_alice');
  await expect(page.locator('#access-workspace')).toBeHidden();
});
