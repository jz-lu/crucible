const {test,expect,accountAction}=require('./helpers.cjs');
const fs=require('node:fs'),path=require('node:path'),zlib=require('node:zlib'),crypto=require('node:crypto');
const fixtures=path.resolve(__dirname,'../fixtures/registration_rollout');
const manifest=JSON.parse(fs.readFileSync(path.join(fixtures,'manifest.json')));
function retained(name){
  const bytes=zlib.gunzipSync(fs.readFileSync(path.join(fixtures,name+'.gz')));
  expect(crypto.createHash('sha256').update(bytes).digest('hex')).toBe(manifest.files[name]);
  return bytes.toString();
}

for(const shell of ['bridge','final'])for(const script of ['bridge','final']){
  test(`${shell} shell with ${script} script supports sign-in, profile and sign-out`,async({page})=>{
    if(shell==='bridge')await page.route(/\/\?(?:.*)?$|\/$/,async route=>{
      if(route.request().resourceType()!=='document')return route.fallback();
      const response=await route.fetch();
      await route.fulfill({response,body:retained('index.html')});
    });
    if(script==='bridge')await page.route(/\/app\.js(?:\?.*)?$/,route=>route.fulfill({
      status:200,contentType:'text/javascript',body:retained('app.js')}));
    await page.goto('/#home');
    await page.locator('#access-sign-in').click();
    if(await page.locator('#auth-password-summary').isVisible())await page.locator('#auth-password-summary').click();
    await page.locator('#auth-handle').fill('browser_alice');
    await page.locator('#auth-password').fill('Synthetic browser fixture password');
    await page.locator('#auth-submit').click();
    await expect(page.locator('#auth-dialog')).toBeHidden();
    await expect(page.locator('#account-handle')).toHaveAttribute('href','#person/browser_alice');
    await page.locator('#account-handle').click();
    await expect(page.locator('#profile-account')).toBeVisible();
    await accountAction(page,'#logout-button');
    await expect(page.locator('#access-sign-in')).toBeVisible();
  });
}

for(const advertised of [false,true])test('GitHub callback resumes bound signup with advertising '+advertised,async({page})=>{
  const flow={flow_id:crypto.randomUUID(),binding:'a'.repeat(43),token:'synthetic_admission',method:'github'};
  await page.addInitScript(value=>sessionStorage.setItem('crucible.registration.v1',JSON.stringify(value)),flow);
  await page.route('**/api/session',async route=>{
    const response=await route.fetch(),data=await response.json();
    data.auth.registration_flow=advertised;data.auth.github_enabled=true;
    await route.fulfill({response,json:data});
  });
  await page.route('**/api/auth/github/pending',route=>route.fulfill({json:{registration_flow:flow.flow_id,return_route:'#home'}}));
  const status={state:'email',method:'github',github_login:'synthetic_github',expires_at:Date.now()/1000+600};
  let starts=0;
  page.on('request',request=>{if(new URL(request.url()).pathname==='/api/auth/registration/start')starts++;});
  await page.route('**/api/auth/registration/status',route=>{
    expect(route.request().postDataJSON()).toEqual({flow_id:flow.flow_id,binding:flow.binding});
    return route.fulfill({json:status});
  });
  await page.route('**/api/auth/registration/email',route=>{
    expect(route.request().postDataJSON()).toMatchObject({flow_id:flow.flow_id,binding:flow.binding,email:'resume@example.invalid'});
    return route.fulfill({json:{...status,state:'verify',email:'resume@example.invalid',delivery:'accepted',code_expires_at:status.expires_at}});
  });
  await page.goto('/#auth?github=finish-signup');
  await expect(page.locator('#auth-description')).toContainText('GitHub connected as synthetic_github');
  await expect(page.locator('#registration-email')).toBeVisible();
  await page.locator('#registration-email').fill('resume@example.invalid');
  await page.locator('#registration-send').click();
  await expect(page.locator('#registration-code')).toBeVisible();
  expect(starts).toBe(0);
  await page.route('**/api/auth/registration/cancel',route=>route.fulfill({json:{state:'cancelled'}}));
});
