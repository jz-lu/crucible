const {test,expect,accountAction,signIn}=require('./helpers.cjs');
const fs=require('node:fs/promises'),path=require('node:path'),crypto=require('node:crypto');

async function join(page,handle,email){
  await page.goto('/?entry=join#home');
  await page.locator('#registration-email').fill(email);
  const sent=page.waitForRequest(request=>new URL(request.url()).pathname==='/api/auth/registration/start'&&request.method()==='POST');
  await page.locator('#registration-send').click();
  await expect(page.locator('#registration-code')).toBeVisible();
  const reference=(await sent).postDataJSON().flow_id.slice(0,8);
  let code;
  await expect.poll(async()=>{
    for(const name of (await fs.readdir(process.env.CRUCIBLE_BROWSER_OUTBOX)).filter(x=>x.endsWith('.eml'))){
      const value=await fs.readFile(path.join(process.env.CRUCIBLE_BROWSER_OUTBOX,name),'utf8');
      if(value.includes('To: '+email)&&value.includes(reference))code=value.match(/code is: ([0-9]{8})/)?.[1];
    }
    return Boolean(code);
  }).toBe(true);
  await page.locator('#registration-code').fill(code);await page.locator('#registration-verify').click();
  await page.locator('#registration-password-choice').click();
  await page.locator('#registration-handle').fill(handle);
  await page.locator('#registration-password').fill('Synthetic complete signup password');
  await page.locator('#registration-join').click();
  await expect(page.locator('#account-handle')).toHaveAttribute('href','#person/'+handle);
  return page.evaluate(()=>fetch('/api/session',{cache:'no-store'}).then(r=>r.json()));
}

async function openDeletion(page,handle){
  await accountAction(page,'#account-handle');
  await page.locator('#account-delete-option summary').click();
  await page.locator('#account-delete-open').click();
  await expect(page.locator('#account-delete-dialog')).toBeVisible();
  await expect(page.locator('#account-delete-submit')).toBeDisabled();
  await page.locator('#account-delete-confirmation').fill(handle);
}

for(const width of [1440,390,320])test('delete and reuse an email without inheriting old work at '+width+'px',async({page},info)=>{
  await page.setViewportSize({width,height:900});
  const handle='delete_'+crypto.randomUUID().replaceAll('-','').slice(0,10),email=handle+'@example.invalid';
  const original=await join(page,handle,email);
  await openDeletion(page,handle);
  await expect(page.locator('#account-delete-submit')).toBeEnabled();
  expect(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth)).toBe(false);
  for(const selector of ['#account-delete-close','#account-delete-submit']){
    const box=await page.locator(selector).boundingBox();expect(box.x).toBeGreaterThanOrEqual(0);expect(box.x+box.width).toBeLessThanOrEqual(width);
  }
  await page.screenshot({path:info.outputPath('delete-confirm-'+width+'.png')});
  await page.locator('#account-delete-close').click();
  await expect(page.locator('#account-delete-dialog')).toBeHidden();
  await page.locator('#account-delete-open').click();
  await expect(page.locator('#account-delete-confirmation')).toHaveValue('');
  await page.locator('#account-delete-confirmation').fill(handle);
  await page.locator('#account-delete-submit').click();
  await expect(page.locator('#access-create-account')).toBeVisible();
  await expect(page.locator('#account-handle')).toBeHidden();
  const fresh=await join(page,handle,email);
  expect(fresh.user.id).not.toBe(original.user.id);
  await expect(page.locator('#auth-dialog')).toBeHidden();
});

test('a lost deletion response can confirm the exact receipt without reauthentication or a second deletion',async({page})=>{
  const handle='lostdelete_'+crypto.randomUUID().replaceAll('-','').slice(0,8);
  await join(page,handle,handle+'@example.invalid');
  const requests=[];let first=true;
  await page.route('**/api/auth/account/delete',async route=>{
    requests.push(route.request().postDataJSON());
    const response=await route.fetch();
    if(first){first=false;await route.fulfill({response,body:'{'});}
    else await route.fulfill({response});
  });
  await openDeletion(page,handle);await page.locator('#account-delete-submit').click();
  await expect(page.locator('#account-delete-error')).toContainText('same deletion request');
  await expect(page.locator('#account-delete-confirmation')).toBeDisabled();
  await expect(page.locator('#account-delete-submit')).toHaveText('Check deletion');
  await page.locator('#account-delete-submit').click();
  await expect(page.locator('#access-create-account')).toBeVisible();
  expect(requests).toHaveLength(2);expect(requests[1]).toEqual(requests[0]);
});

test('an administrator deliberately deletes an unused account and releases its email',async({page})=>{
  await page.setViewportSize({width:390,height:900});
  const handle='admindelete_'+crypto.randomUUID().replaceAll('-','').slice(0,8),email=handle+'@example.invalid';
  const previous=await join(page,handle,email);
  await accountAction(page,'#logout-button');
  await signIn(page,'queuereviewer');
  await page.goto('/#reviews?section=accounts&q='+handle);
  const card=page.locator('.moderation-account').filter({hasText:'@'+handle});
  await card.getByRole('button',{name:'Delete account',exact:true}).click();
  await page.locator('#account-delete-confirmation').fill(handle);
  await page.locator('#account-delete-submit').click();
  await expect(page.locator('#account-delete-dialog')).toBeHidden();
  await expect(page.locator('#account-handle')).toHaveAttribute('href','#person/browser_queuereviewer');
  await page.locator('#moderation-search').fill(handle);
  await page.locator('#moderation-search-form').getByRole('button',{name:'Search',exact:true}).click();
  await expect(page.locator('.moderation-account')).toHaveCount(0);
  await accountAction(page,'#logout-button');
  await expect(page.locator('#access-create-account')).toBeVisible();
  const fresh=await join(page,handle,email);
  expect(fresh.user.id).not.toBe(previous.user.id);
});
