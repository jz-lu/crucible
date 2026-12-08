const {test,expect}=require('./helpers.cjs');
const fs=require('node:fs/promises'),path=require('node:path'),crypto=require('node:crypto');

async function codeFor(email){
  let code;
  await expect.poll(async()=>{
    for(const name of (await fs.readdir(process.env.CRUCIBLE_BROWSER_OUTBOX)).filter(name=>name.endsWith('.eml'))){
      const text=await fs.readFile(path.join(process.env.CRUCIBLE_BROWSER_OUTBOX,name),'utf8');
      if(text.includes('To: '+email))code=text.match(/code is: ([0-9]{8})/)?.[1];
    }
    return Boolean(code);
  }).toBe(true);
  return code;
}

test('a delayed delivery poll cannot replace verified signup details',async({page})=>{
  const email='race_'+crypto.randomUUID().slice(0,8)+'@example.invalid';
  let release,held=false;
  const wait=new Promise(resolve=>{release=resolve;});
  await page.route('**/api/auth/registration/status',async route=>{
    const response=await route.fetch();
    if(!held){held=true;await wait;}
    await route.fulfill({response});
  });
  try{
    await page.goto('/');await page.locator('#access-create-account').click();
    await page.locator('#registration-email').fill(email);await page.locator('#registration-send').click();
    await expect(page.locator('#registration-code')).toBeVisible();
    const code=await codeFor(email);await expect.poll(()=>held).toBe(true);
    await page.locator('#registration-code').fill(code);await page.locator('#registration-verify').click();
    await expect(page.locator('#registration-handle')).toBeVisible();
    await page.locator('#registration-handle').fill('preserved_input');
    const pending=page.waitForResponse(response=>new URL(response.url()).pathname==='/api/auth/registration/status');
    release();await (await pending).finished();
    await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
    await expect(page.locator('#registration-handle')).toBeVisible();
    await expect(page.locator('#registration-handle')).toHaveValue('preserved_input');
    await expect(page.locator('#registration-code')).toBeHidden();
  }finally{release();}
});

for(const recovery of ['retry','email'])test('failed GitHub signup can recover through '+recovery,async({page})=>{
  let starts=0;
  await page.route('**/api/auth/github/start',async route=>{
    starts++;
    if(starts===1)await route.fulfill({status:503,contentType:'application/json',body:JSON.stringify({detail:'Synthetic provider unavailable.'})});
    else await route.continue();
  });
  await page.route('https://github.com/login/oauth/authorize**',route=>route.fulfill({status:200,contentType:'text/html',body:'Synthetic provider navigation; no external request.'}));
  await page.goto('/');await page.locator('#access-create-account').click();
  await page.locator('#registration-github').click();
  await expect(page.locator('#registration-error')).toContainText('Synthetic provider unavailable');
  await expect(page.locator('#registration-email')).toBeVisible();
  await expect(page.locator('#registration-github')).toBeEnabled();
  if(recovery==='retry'){
    await page.locator('#registration-github').click();
    await expect(page).toHaveURL(/^https:\/\/github\.com\/login\/oauth\/authorize\?/);
    expect(starts).toBe(2);
  }else{
    const email='fallback_'+crypto.randomUUID().slice(0,8)+'@example.invalid';
    await page.locator('#registration-email').fill(email);await page.locator('#registration-send').click();
    await expect(page.locator('#registration-code')).toBeVisible();
    await page.locator('#registration-code').fill(await codeFor(email));await page.locator('#registration-verify').click();
    await expect(page.locator('#registration-handle')).toBeVisible();
    await expect(page.locator('#registration-password')).toBeVisible();
  }
});
