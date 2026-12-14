const {test,expect,accountAction}=require('./helpers.cjs');
const fs=require('node:fs/promises'),path=require('node:path'),crypto=require('node:crypto');

async function verificationCode(email,reference){
  let code;
  await expect.poll(async()=>{
    const files=await fs.readdir(process.env.CRUCIBLE_BROWSER_OUTBOX);
    for(const name of files.filter(x=>x.endsWith('.eml'))){
      const text=await fs.readFile(path.join(process.env.CRUCIBLE_BROWSER_OUTBOX,name),'utf8');
      if(text.includes('To: '+email)&&text.includes(reference))code=text.match(/code is: ([0-9]{8})/)?.[1];
    }
    return Boolean(code);
  }).toBe(true);
  return code;
}
async function begin(page,email){
  await page.goto('/');await page.locator('#access-create-account').click();
  await expect(page.locator('#registration-email')).toBeVisible();
  await expect(page.locator('#registration-password')).toBeHidden();
  await expect(page.locator('#registration-github')).toBeHidden();
  await page.locator('#registration-email').fill(email);
  const sent=page.waitForRequest(request=>new URL(request.url()).pathname==='/api/auth/registration/start'&&request.method()==='POST');
  await page.locator('#registration-send').click();
  await expect(page.locator('#registration-code')).toBeVisible();
  const state=await page.evaluate(()=>fetch('/api/session',{cache:'no-store'}).then(r=>r.json()));
  expect(state.user).toBeNull();expect(state.access.allowed).toBe(false);
  const reference=(await sent).postDataJSON().flow_id.slice(0,8);
  return verificationCode(email,reference);
}
for(const width of [1440,390,320])test('verification before account, resumable code, and returning-user guidance at '+width+'px',async({page},info)=>{
  await page.setViewportSize({width,height:900});
  const suffix=crypto.randomUUID().replaceAll('-','').slice(0,10),email='join_'+suffix+'@example.invalid',handle='join_'+suffix;
  const code=await begin(page,email);
  // The outbox file can appear while WebKit is still reading the delivery
  // status. Exercise resume after the page acknowledges the sent code.
  await expect(page.locator('#registration-status')).toHaveText('Check your inbox and spam folder.');
  await page.reload();await expect(page.locator('#registration-code')).toBeVisible();
  await expect(page.locator('#registration-resend')).toHaveText(/^Resend code \(\d+s\)$/);
  await expect(page.locator('#registration-resend')).toBeDisabled();
  expect(await page.locator('#auth-description').evaluate(element=>element.scrollWidth>element.clientWidth)).toBe(false);
  const codeBox=await page.locator('#registration-code').boundingBox(),continueBox=await page.locator('#registration-verify').boundingBox();
  expect(Math.abs(codeBox.y-continueBox.y)).toBeLessThan(1);
  expect(codeBox.x+codeBox.width).toBeLessThan(continueBox.x);
  const changeBox=await page.locator('#registration-change-email').boundingBox(),signinBox=await page.locator('#registration-signin').boundingBox();
  expect(Math.abs(changeBox.y-signinBox.y)).toBeLessThan(1);
  expect(changeBox.x+changeBox.width).toBeLessThan(signinBox.x);
  expect(signinBox.x-changeBox.x-changeBox.width).toBeLessThanOrEqual(16);
  const resendBox=await page.locator('#registration-resend').boundingBox();
  expect(resendBox.y).toBeGreaterThanOrEqual(changeBox.y+changeBox.height);
  await page.screenshot({path:info.outputPath('check-email-'+width+'.png')});
  await page.locator('#registration-code').fill(code.slice(0,4)+' '+code.slice(4));
  await page.locator('#registration-verify').click();
  await expect(page.locator('#registration-github')).toBeFocused();
  await page.screenshot({path:info.outputPath('verified-methods-'+width+'.png')});
  await page.locator('#registration-password-choice').click();
  await expect(page.locator('#registration-handle')).toBeFocused();
  await expect(page.locator('#auth-description')).toContainText('Email verified');
  const pending=await page.evaluate(()=>fetch('/api/session',{cache:'no-store'}).then(r=>r.json()));expect(pending.user).toBeNull();
  await page.locator('#registration-handle').fill(handle);
  await page.locator('#registration-password').fill('Synthetic complete signup password');
  expect(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth)).toBe(false);
  const alternate=await page.locator('#registration-change-email').boundingBox(),signin=await page.locator('#registration-signin').boundingBox();
  expect(Math.abs(alternate.y-signin.y)).toBeLessThan(1);
  expect(alternate.x+alternate.width).toBeLessThan(signin.x);
  expect(signin.x-alternate.x-alternate.width).toBeLessThanOrEqual(16);
  const show=page.locator('[data-show-password="registration-password"]');
  await show.click();await expect(page.locator('#registration-password')).toHaveAttribute('type','text');
  await show.click();await expect(page.locator('#registration-password')).toHaveAttribute('type','password');
  await page.screenshot({path:info.outputPath('verified-signup-'+width+'.png')});
  await page.locator('#registration-join').click();
  await expect(page.locator('#account-handle')).toHaveAttribute('href','#person/'+handle);
  await expect(page.locator('#auth-dialog')).toBeHidden();
  await accountAction(page,'#logout-button');
  await expect(page.locator('#access-create-account')).toBeVisible();
  const secondCode=await begin(page,email);
  await page.locator('#registration-code').fill(secondCode);
  await page.locator('#registration-verify').click();
  await expect(page.locator('#auth-title')).toHaveText('You already have an account');
  await expect(page.locator('#registration-handle')).toBeHidden();
  await page.locator('#registration-signin').click();
  await expect(page.locator('#auth-title')).toHaveText('Welcome back');
  if(await page.locator('#auth-password-summary').isVisible())await page.locator('#auth-password-summary').click();
  await expect(page.locator('#auth-handle-label')).toHaveText('Email or username');
  await page.locator('#auth-handle').fill(email);
  await page.locator('#auth-password').fill('Synthetic complete signup password');
  await page.locator('#auth-submit').click();
  await expect(page.locator('#auth-dialog')).toBeHidden();
  await expect(page.locator('#account-handle')).toHaveAttribute('href','#person/'+handle);
});

test('password fallback after cancelling GitHub survives refresh without saving credentials',async({page,baseURL})=>{
  const suffix=crypto.randomUUID().replaceAll('-','').slice(0,10),email='fallback_'+suffix+'@example.invalid',handle='fallback_'+suffix;
  const code=await begin(page,email);
  await page.locator('#registration-code').fill(code);await page.locator('#registration-verify').click();
  await page.route('https://github.com/login/oauth/authorize**',route=>route.fulfill({status:200,contentType:'text/html',body:'Synthetic provider; no external request.'}));
  await page.locator('#registration-github').click();
  await expect(page).toHaveURL(/^https:\/\/github\.com\/login\/oauth\/authorize\?/);
  const provider=new URL(page.url()),callback=new URL('/api/auth/github/callback',baseURL);
  callback.searchParams.set('state',provider.searchParams.get('state'));callback.searchParams.set('error','access_denied');
  await page.goto(callback.href);
  await expect(page.locator('#registration-error')).toContainText('GitHub was not connected');
  await page.locator('#registration-password-choice').click();
  await page.locator('#registration-handle').fill(handle);
  await page.locator('#registration-password').fill('Synthetic password before refresh');
  await page.reload();
  await expect(page.locator('#registration-password')).toBeVisible();
  await expect(page.locator('#registration-password')).toHaveValue('');
  await expect(page.locator('#auth-description')).toContainText('Email verified: '+email);
  await expect(page.locator('#registration-error')).not.toContainText('Return to the tab');
  await page.locator('#registration-handle').fill(handle);
  await page.locator('#registration-password').fill('Synthetic password after refresh');
  await page.locator('#registration-join').click();
  await expect(page.locator('#account-handle')).toHaveAttribute('href','#person/'+handle);
});

test('interrupted Join response retries the same account creation even after its cookie arrives',async({page})=>{
  const suffix=crypto.randomUUID().slice(0,8),email='lost_'+suffix+'@example.invalid';
  const code=await begin(page,email);
  await page.locator('#registration-code').fill(code);await page.locator('#registration-verify').click();
  await page.locator('#registration-password-choice').click();
  await page.locator('#registration-handle').fill('lost_'+suffix);
  await page.locator('#registration-password').fill('Synthetic complete signup password');
  const requests=[];let first=true;
  await page.route('**/api/auth/registration/complete',async route=>{
    requests.push(route.request().postDataJSON());
    const response=await route.fetch();
    if(first){first=false;await route.fulfill({response,body:'{'});}
    else await route.fulfill({response});
  });
  await page.locator('#registration-join').click();
  await expect(page.locator('#registration-error')).toContainText('won’t create a duplicate');
  await expect(page.locator('#registration-join')).toHaveText('Retry Join');
  await expect(page.locator('#registration-handle')).toBeDisabled();
  await expect(page.locator('#registration-password')).toBeDisabled();
  await expect(page.locator('#registration-change-email')).toBeDisabled();
  await page.locator('#registration-join').click();
  await expect(page.locator('#account-handle')).toHaveAttribute('href','#person/lost_'+suffix);
  expect(requests).toHaveLength(2);expect(requests[1]).toEqual(requests[0]);
});

test('closing verified signup cancels proof and clears revealed credentials while refresh remains resumable',async({page},info)=>{
  await page.setViewportSize({width:320,height:700});
  const email='cancel_'+crypto.randomUUID().slice(0,8)+'@example.invalid';
  const code=await begin(page,email);
  await page.locator('#registration-code').fill(code);await page.locator('#registration-verify').click();
  await page.locator('#registration-password-choice').click();
  await page.locator('#registration-handle').fill('never_reserved');
  await page.locator('#registration-password').fill('Synthetic abandoned password');
  await page.locator('[data-show-password="registration-password"]').click();
  await expect(page.locator('#registration-password')).toHaveAttribute('type','text');
  const cancelled=page.waitForResponse(response=>new URL(response.url()).pathname==='/api/auth/registration/cancel');
  await page.getByRole('button',{name:'Close sign-in dialog',exact:true}).click();
  expect((await cancelled).status()).toBe(200);
  expect(await page.evaluate(()=>sessionStorage.getItem('crucible.registration.v1'))).toBeNull();
  const nextCode=await begin(page,email);
  await page.locator('#registration-code').fill(nextCode);await page.locator('#registration-verify').click();
  await page.locator('#registration-password-choice').click();
  await expect(page.locator('#registration-password')).toHaveAttribute('type','password');
  await expect(page.locator('#registration-password')).toHaveValue('');
  await expect(page.locator('#registration-handle')).toHaveValue('');
  await page.setViewportSize({width:844,height:390});
  await page.locator('#registration-join').scrollIntoViewIfNeeded();
  const box=await page.locator('#registration-join').boundingBox();
  expect(box.y).toBeGreaterThanOrEqual(0);expect(box.y+box.height).toBeLessThanOrEqual(390);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(844);
  await page.screenshot({path:info.outputPath('short-signup-dialog.png')});
});

for(const width of [1440,390])test('email-first GitHub signup can add password sign-in to the same account at '+width+'px',async({page,baseURL},info)=>{
  await page.setViewportSize({width,height:900});
  if(width===390)await page.emulateMedia({colorScheme:'dark'});
  const suffix=String(crypto.randomInt(10000000,99999999)),email='github_'+suffix+'@example.invalid',handle='github_'+suffix;
  const code=await begin(page,email);
  await page.locator('#registration-code').fill(code);await page.locator('#registration-verify').click();
  await expect(page.locator('#registration-github')).toBeVisible();
  await expect(page.locator('#registration-password-choice')).toBeVisible();
  await expect(page.locator('#registration-handle')).toBeHidden();
  await page.screenshot({path:info.outputPath('email-first-methods-'+width+'.png')});
  await page.route('https://github.com/login/oauth/authorize**',route=>route.fulfill({status:200,contentType:'text/html',body:'Synthetic provider; no external request.'}));
  async function returnFromProvider(){
    await expect(page).toHaveURL(/^https:\/\/github\.com\/login\/oauth\/authorize\?/);
    const provider=new URL(page.url());expect(provider.searchParams.get('scope')).toBe('');
    const callback=new URL('/api/auth/github/callback',baseURL);
    callback.searchParams.set('state',provider.searchParams.get('state'));callback.searchParams.set('code','synthetic-new-'+suffix);
    await page.goto(callback.href);
  }
  await page.locator('#registration-github').click();await returnFromProvider();
  await expect(page.locator('#registration-handle')).toBeVisible();
  await expect(page.locator('#registration-password')).toBeHidden();
  await expect(page.locator('#auth-description')).toContainText(email);
  await page.locator('#registration-handle').fill(handle);await page.locator('#registration-join').click();
  await expect(page.locator('#account-handle')).toHaveAttribute('href','#person/'+handle);
  const original=await page.evaluate(()=>fetch('/api/session').then(r=>r.json()));
  expect(original.auth.github_linked).toBe(true);expect(original.auth.password_enabled).toBe(false);
  await page.locator('#account-handle').click();await page.locator('#account-sign-in > summary').click();
  await expect(page.locator('#account-password')).toHaveText('Add password');await page.locator('#account-password').click();
  await expect(page.locator('#password-reset-handle')).toHaveValue(handle);
  await page.locator('#password-reset-request-submit').click();await expect(page.locator('#auth-title')).toHaveText('Check your inbox');
  let reset;
  await expect.poll(async()=>{
    for(const name of (await fs.readdir(process.env.CRUCIBLE_BROWSER_OUTBOX)).filter(name=>name.endsWith('.eml'))){
      const text=(await fs.readFile(path.join(process.env.CRUCIBLE_BROWSER_OUTBOX,name),'utf8')).replace(/=\r?\n/g,'').replace(/=3D/g,'=');
      if(text.includes('To: '+email))reset=text.match(/http:\/\/127\.0\.0\.1:\d+\/#reset-password\?token=[A-Za-z0-9_-]{43}/)?.[0]||reset;
    }
    return Boolean(reset);
  }).toBe(true);
  expect(new URL(reset).origin).toBe(new URL(baseURL).origin);await page.goto(reset);
  await page.locator('#password-reset-new').fill('Synthetic additional account password');
  await page.locator('#password-reset-confirm').fill('Synthetic additional account password');
  await page.locator('#password-reset-submit').click();await page.locator('#auth-reset-complete-signin').click();
  if(await page.locator('#auth-password-summary').isVisible())await page.locator('#auth-password-summary').click();
  await page.locator('#auth-handle').fill(email);await page.locator('#auth-password').fill('Synthetic additional account password');
  await page.locator('#auth-submit').click();await expect(page.locator('#auth-dialog')).toBeHidden();
  const passwordSession=await page.evaluate(()=>fetch('/api/session').then(r=>r.json()));
  expect(passwordSession.user.id).toBe(original.user.id);expect(passwordSession.auth.github_linked).toBe(true);expect(passwordSession.auth.password_enabled).toBe(true);
  await accountAction(page,'#logout-button');await page.locator('#access-sign-in').click();await page.locator('#auth-github').click();
  await returnFromProvider();await expect(page.locator('#account-handle')).toHaveAttribute('href','#person/'+handle);
  const githubSession=await page.evaluate(()=>fetch('/api/session').then(r=>r.json()));expect(githubSession.user.id).toBe(original.user.id);
});
