const {test,expect,signIn,holdResponse}=require('./helpers.cjs');

async function nav(page,id){
  if(!await page.locator('#'+id).isVisible())await page.locator('#primary-nav-toggle').click();
  return page.locator('#'+id).click();
}
async function exit(page,name){
  // Entry links use the same compact navigation as the other top tabs.
  if(!await page.locator('[data-preview-exit]:visible').filter({hasText:new RegExp('^'+name+'$')}).count())await page.locator('#primary-nav-toggle').click();
  return page.locator('[data-preview-exit]:visible').filter({hasText:new RegExp('^'+name+'$')}).click();
}
for(const width of [1440,1280,390,320])test('current public preview, action notice and entry at '+width+'px',async({page},info)=>{
  await page.setViewportSize({width,height:900});
  const calls=[],writes=[];
  page.on('request',request=>{if(new URL(request.url()).pathname.startsWith('/api/'))calls.push(new URL(request.url()).pathname);if(request.method()!=='GET')writes.push(request.method()+' '+request.url());});
  const dataRead=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/preview');
  await page.goto('/preview');
  const response=await dataRead;expect(response.status()).toBe(200);const data=await response.json();
  expect(response.request().headers().cookie).toBeUndefined();
  await expect(page.locator('#preview-content h1')).toHaveText('Build new cryptography.');
  await expect(page.locator('#home-bounty-list')).toHaveAttribute('aria-busy','false');
  await expect(page.locator('.home-onboarding')).toHaveCSS('opacity','1');
  await expect(page.locator('#home-weekly')).toHaveCSS('visibility','visible');
  expect(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth)).toBe(false);
  await expect(page.locator('#account-menu')).toHaveCount(0);
  await expect(page.locator('#preview-content')).not.toContainText('example content');
  if(data.top_bounties.length)await expect(page.locator('.home-bounty h3')).toHaveText(data.top_bounties.map(b=>b.title));
  await page.screenshot({path:info.outputPath('home-'+width+'.png'),fullPage:true});
  await page.getByRole('button',{name:'Getting started',exact:true}).click();
  await expect(page.locator('#preview-notice')).toContainText('This is only a preview.');
  expect(new URL(page.url()).pathname).toBe('/preview');
  for(const [id,title] of [['nav-challenge','Schemes'],['nav-bounties','Bounties'],['nav-notebook','Notes'],['nav-about','About us']]){
    await nav(page,id);await expect(page.locator('#preview-content h1')).toHaveText(title);
    expect(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth)).toBe(false);
    await page.screenshot({path:info.outputPath(id+'-'+width+'.png'),fullPage:true});
    const control=page.locator('#preview-content').locator('button:visible,a:visible').first();
    if(await control.count()){
      const before=page.url();await control.focus();await page.keyboard.press('Enter');
      await expect(page.locator('#preview-notice')).toBeVisible();expect(page.url()).toBe(before);
    }
  }
  await nav(page,width<=1180?'nav-menu-people':'nav-people');
  await expect(page.locator('#preview-content h1')).toHaveText('Leaderboard');
  await expect(page.locator('#people-content')).toHaveAttribute('aria-busy','false');
  await page.locator('.person-link').first().click();
  await expect(page.locator('#preview-notice')).toBeVisible();
  const theme=await page.locator('html').getAttribute('data-theme');await page.locator('#theme-toggle').click();
  await expect(page.locator('html')).not.toHaveAttribute('data-theme',theme);
  expect(calls).toEqual(['/api/preview','/api/preview/people']);expect(writes).toEqual([]);
  await exit(page,'Join');await expect(page.locator('#registration-email')).toBeVisible();
  await page.goto('/preview#notebook');await expect(page.locator('#preview-note-list')).toHaveAttribute('aria-busy','false');
  await exit(page,'Sign in');await expect(page.locator('#auth-title')).toHaveText('Welcome back');
});

const familyHint=icon=>icon.evaluate(el=>{
  const content=getComputedStyle(el,'::after').content;
  // Firefox reports the CSS attr() expression for generated content.
  return content==='attr(aria-label)'?el.getAttribute('aria-label'):content;
});

async function checkFamilyPointer(page,icon){
  await expect(icon).toHaveCSS('cursor','default');
  const label=await icon.getAttribute('aria-label');
  const clickAndLeave=async()=>{
    await icon.hover();
    await expect.poll(()=>familyHint(icon)).toContain(label);
    await icon.click();
    await expect(icon).toBeFocused();
    await page.mouse.move(4,400);
    await expect.poll(()=>familyHint(icon)).toBe('none');
    await expect(icon).toHaveCSS('outline-style','none');
  };
  await clickAndLeave();
  // Switch to keyboard focus, then click that very same icon.
  await icon.press('Escape');
  await expect(icon).not.toBeFocused();
  await page.keyboard.press('Tab');
  await icon.focus();
  await expect(icon).toHaveCSS('outline-style','solid');
  await expect.poll(()=>familyHint(icon)).toContain(label);
  await clickAndLeave();
}

test('scheme preview keeps unlocked entries together and follows changing availability',async({page})=>{
  let reopened=false;
  await page.route('**/api/preview',async route=>{
    const response=await route.fetch(),data=await response.json();
    const entry=(id,group,locked,participants)=>({...data.schemes[0],id,name:id,group,locked,participants,admitted:!locked,
      largest_recovery:'Level 8',recovered_by:'prior_solver'});
    data.schemes=[entry('FrodoKEM','lattices',true,35),entry('Zeta','codes',false,3),
      entry('Beta','number-theory',!reopened,50),entry('Alpha','isogenies',false,3),
      {...entry('Restricted',null,false,99),admitted:false}];
    await route.fulfill({response,json:data});
  });
  const table=page.locator('#kem-catalogue');
  await page.goto('/preview#challenge');
  await expect(table.locator('.kem-name')).toHaveText(['Alpha','Zeta','Restricted','Beta','FrodoKEM']);
  await expect(table.locator('tbody th')).toHaveCount(0);
  const phi=table.getByRole('img',{name:'Isogeny-based'});
  const gaps=await phi.evaluate(el=>{
    const edge=el.closest('tr').getBoundingClientRect(),box=el.getBoundingClientRect();
    const path=el.querySelector('path').getBoundingClientRect(),label=el.nextElementSibling.getBoundingClientRect();
    return [box.left-edge.left-(label.left-box.right),
      (path.left+path.right-box.left-box.right)/2,(path.top+path.bottom-box.top-box.bottom)/2];
  });
  for(const offset of gaps)expect(Math.abs(offset)).toBeLessThanOrEqual(1);
  const icon=table.getByRole('img',{name:'Lattice-based'});
  await icon.focus();
  await expect(icon).toBeFocused();
  expect(await familyHint(icon)).toContain('Lattice-based');
  await icon.press('Escape');
  await expect(icon).not.toBeFocused();
  await checkFamilyPointer(page,icon);
  await expect(page.locator('#preview-notice')).not.toBeVisible();
  await expect(page).toHaveURL(/#challenge$/);
  await expect(table.locator('.kem-lock')).toHaveCount(2);
  await expect(table.locator('.kem-progress')).toHaveCount(3);
  await expect(table.locator('.kem-first-handle')).toHaveCount(3);
  reopened=true;
  await page.reload();
  await expect(table.locator('.kem-name')).toHaveText(['Beta','Alpha','Zeta','Restricted','FrodoKEM']);
  await expect(table.locator('.kem-lock')).toHaveCount(1);
  await expect(table.locator('.kem-progress')).toHaveCount(4);
  await expect(table.locator('.kem-first-handle')).toHaveCount(4);
});

test('scheme category hints release after a pointer click in the member catalogue',async({page})=>{
  await signIn(page);
  await page.goto('/#challenge');
  await checkFamilyPointer(page,page.locator('#kem-catalogue .kem-family').first());
  await expect(page).toHaveURL(/#challenge$/);
});

test.describe('scheme category hints on touchscreens',()=>{
  test.use({hasTouch:true,viewport:{width:390,height:844}});
  test('tapping shows the label and tapping elsewhere clears it in both catalogues',async({page})=>{
    for(const path of ['/preview#challenge','/#challenge']){
      if(path==='/#challenge')await signIn(page);
      await page.goto(path);
      const icon=page.locator('#kem-catalogue .kem-family').first();
      await icon.tap();
      const label=await icon.getAttribute('aria-label');
      await expect.poll(()=>familyHint(icon)).toContain(label);
      await page.touchscreen.tap(4,400);
      await expect.poll(()=>familyHint(icon)).toBe('none');
      await expect(page).toHaveURL(/#challenge$/);
    }
  });
});

for(const width of [1440,390])test('preview pages and past bounties remain anonymous listings at '+width+'px',async({page},info)=>{
  await page.setViewportSize({width,height:900});
  await page.addInitScript(()=>Object.defineProperty(navigator,'connection',{
    configurable:true,value:{saveData:true}
  }));
  await signIn(page,'alice');
  // Settle the signed-in list before replacing the document. These fixtures
  // fill its first page with public notes, so Alice's older private note is not
  // a readiness marker. Save-Data prevents unrelated background page warmup.
  await expect(page.locator('#nb-note-list').getByRole('heading').first()).toBeVisible();
  await expect(page.locator('#nb-note-list')).not.toHaveAttribute('aria-busy','true');
  const calls=[],writes=[];
  page.on('request',request=>{const path=new URL(request.url()).pathname;if(path.startsWith('/api/'))calls.push(path);if(request.method()!=='GET')writes.push(path);});
  await page.goto('/preview#notebook');
  await expect(page.locator('#preview-note-list')).toHaveAttribute('aria-busy','false');
  const initial=await page.locator('#preview-note-list .nb-title-text').allTextContents();expect(initial).toHaveLength(50);
  async function move(endpoint,direction){
    const reading=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/preview/'+endpoint);
    await page.getByRole('navigation',{name:'Listing pages'}).getByRole('button',{name:direction,exact:true}).click();
    const response=await reading;expect(response.status()).toBe(200);expect(response.request().headers().cookie).toBeUndefined();
    return response.json();
  }
  const notes=await move('notes','Next');
  await expect(page.locator('#preview-note-list .nb-title-text')).toHaveText(notes.items.map(n=>n.title));
  await expect(page.locator('.preview-pagination')).toContainText('Page 2');
  expect(notes.pagination.offset).toBe(50);expect(notes.items.length).toBeGreaterThan(0);
  const route=page.url();await page.locator('#preview-note-list .nb-title').first().click();
  await expect(page.locator('#preview-notice')).toBeVisible();expect(page.url()).toBe(route);
  await move('notes','Previous');await expect(page.locator('#preview-note-list .nb-title-text')).toHaveText(initial);
  await nav(page,width<=1180?'nav-menu-people':'nav-people');
  await expect(page.locator('#people-content')).toHaveAttribute('aria-busy','false');
  const firstPeople=await page.locator('.person-link').allTextContents();expect(firstPeople).toHaveLength(50);
  const secondPeople=await move('people','Next');
  await expect(page.locator('.person-link')).toHaveText(secondPeople.items.map(p=>p.handle));
  expect(secondPeople.items.length).toBeGreaterThan(0);
  await page.locator('.person-link').first().focus();await page.keyboard.press('Enter');
  await expect(page.locator('#preview-notice')).toBeVisible();await expect(page).toHaveURL(/\/preview#people$/);
  await move('people','Previous');await expect(page.locator('.person-link')).toHaveText(firstPeople);
  await page.screenshot({path:info.outputPath('leaderboard-'+width+'.png'),fullPage:true});
  await nav(page,'nav-bounties');
  const pastRead=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/preview/bounties');
  await page.getByRole('button',{name:'Past bounties',exact:true}).click();
  const pastResponse=await pastRead;expect(pastResponse.request().headers().cookie).toBeUndefined();
  const past=await pastResponse.json();
  await expect(page.locator('.bty-question-title')).toHaveText(past.items.map(b=>b.title));
  await expect(page.getByRole('button',{name:'Past bounties',exact:true})).toHaveAttribute('aria-pressed','true');
  const lastPast=await move('bounties','Next');expect(lastPast.items).toHaveLength(1);
  await expect(page.locator('.bty-question-title')).toHaveText(lastPast.items.map(b=>b.title));
  await expect(page.getByRole('button',{name:'Next',exact:true})).toBeDisabled();
  await page.locator('.bty-card-open').first().click();await expect(page.locator('#preview-notice')).toBeVisible();
  await expect(page).toHaveURL(/\/preview#bounties$/);
  await move('bounties','Previous');await expect(page.locator('.bty-question-title')).toHaveText(past.items.map(b=>b.title));
  await page.screenshot({path:info.outputPath('past-bounties-'+width+'.png'),fullPage:true});
  await page.getByRole('button',{name:'Active bounties',exact:true}).click();
  await expect(page.locator('#preview-bounty-list')).toHaveAttribute('aria-busy','false');
  const lastActive=await move('bounties','Next');expect(lastActive.items).toHaveLength(1);
  await expect(page.locator('.bty-question-title')).toHaveText(lastActive.items.map(b=>b.title));
  expect(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth)).toBe(false);
  expect(writes).toEqual([]);
  expect([...new Set(calls)].sort()).toEqual(['/api/preview','/api/preview/bounties','/api/preview/notes','/api/preview/people']);
  await expect(page.locator('#preview-content')).not.toContainText('BODY_NOT_IN_PREVIEW');
});

test('late listing responses cannot switch collections and failed pages can retry',async({page})=>{
  await page.goto('/preview#bounties');await expect(page.locator('#preview-bounty-list')).toHaveAttribute('aria-busy','false');
  const held=await holdResponse(page,url=>url.pathname==='/api/preview/bounties'&&url.searchParams.get('status')==='past');
  await page.getByRole('button',{name:'Past bounties',exact:true}).click();await held.arrived;
  await page.getByRole('button',{name:'Active bounties',exact:true}).click();
  await expect(page.locator('#preview-bounty-list')).toHaveAttribute('aria-busy','false');
  held.release();await held.delivered;await held.remove();
  await expect(page.getByRole('button',{name:'Active bounties',exact:true})).toHaveAttribute('aria-pressed','true');
  await expect(page.locator('.bty-question-title').first()).toContainText('Active preview bounty');
  await page.route('**/api/preview/people?*',route=>route.fulfill({status:503,json:{detail:'Unavailable'}}),{times:1});
  await nav(page,'nav-people');await expect(page.locator('#people-content')).toContainText('temporarily unavailable');
  await page.getByRole('button',{name:'Retry',exact:true}).click();
  await expect(page.locator('.person-link')).toHaveCount(50);
  await expect(page.locator('#people-content')).toHaveAttribute('aria-busy','false');
});

test('preview does not inherit signed-in data or replace the member session',async({page})=>{
  await signIn(page,'alice');
  const session=await page.evaluate(()=>fetch('/api/session').then(r=>r.json()));
  const dataRead=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/preview');
  await page.goto('/preview#notebook');const response=await dataRead;
  expect(response.request().headers().cookie).toBeUndefined();
  await expect(page.locator('#preview-note-list')).toHaveAttribute('aria-busy','false');
  await expect(page.locator('#preview-content')).not.toContainText('Alice browser-only private note');
  await exit(page,'Leave preview');await expect(page.locator('#account-handle')).toBeVisible();
  const after=await page.evaluate(()=>fetch('/api/session').then(r=>r.json()));expect(after.user.id).toBe(session.user.id);
});

test('warming entry links keeps preview anonymous until ordinary navigation',async({page})=>{
  const calls=[];
  page.on('request',request=>{if(new URL(request.url()).pathname.startsWith('/api/'))calls.push(new URL(request.url()).pathname);});
  await page.goto('/preview');
  await expect(page.locator('#home-bounty-list')).toHaveAttribute('aria-busy','false');
  const join=page.locator('[data-preview-exit][href="/?entry=join#home"]:visible');
  await join.focus();await join.hover();
  await expect(page.locator('link[rel=prefetch]')).toHaveCount(1);
  await expect(page.locator('link[rel=prefetch]')).toHaveAttribute('href',new URL('/?entry=join',page.url()).href);
  await nav(page,'nav-about');
  await expect(page.locator('#preview-content h1')).toHaveText('About us');
  expect(calls).toEqual(['/api/preview']);
  await join.click();
  await expect(page.locator('#registration-email')).toBeVisible();
  expect(calls.filter(path=>path==='/api/session')).toHaveLength(1);
  await page.getByRole('button',{name:'Close sign-in dialog',exact:true}).click();
  await expect(page.locator('#auth-dialog')).toBeHidden();
  await expect(page.locator('#access-preview')).toBeVisible();
  await page.locator('#access-preview').focus();
  await expect(page.locator('link[rel=prefetch]')).toHaveAttribute('href',new URL('/preview',page.url()).href);
});

test('preview warming respects reduced data usage',async({page})=>{
  await page.addInitScript(()=>Object.defineProperty(navigator,'connection',{value:{saveData:true},configurable:true}));
  await page.goto('/preview');
  await page.locator('[data-preview-exit][href="/?entry=join#home"]:visible').focus();
  await page.locator('[data-preview-exit][href="/?entry=signin#home"]:visible').hover();
  await expect(page.locator('link[rel=prefetch]')).toHaveCount(0);
  await exit(page,'Join');
  await expect(page.locator('#registration-email')).toBeVisible();
});

test('preview notices remain usable with slow data, route changes and failed reads',async({page})=>{
  let deliver;const held=new Promise(resolve=>deliver=resolve);
  await page.route('**/api/preview',async route=>{await held;await route.fulfill({status:503,contentType:'application/json',body:'{"detail":"Unavailable"}'});});
  await page.goto('/preview');await nav(page,'nav-bounties');
  await page.getByRole('button',{name:'Propose a bounty',exact:true}).click();
  await expect(page.locator('#preview-notice')).toBeVisible();
  await nav(page,'nav-about');
  await page.evaluate(()=>{dispatchEvent(new PageTransitionEvent('pagehide',{persisted:true}));dispatchEvent(new PageTransitionEvent('pageshow',{persisted:true}));});
  deliver();
  await expect(page.locator('#preview-content h1')).toHaveText('About us');
  await nav(page,'nav-notebook');
  await expect(page.locator('#preview-note-list')).toContainText('temporarily unavailable');
  await page.goto('/preview#reviews');await expect(page).toHaveURL(/#home$/);
});

test('preview heading keeps its pointer glow, keyboard focus and reduced-motion behavior',async({page},info)=>{
  await page.emulateMedia({reducedMotion:'no-preference'});await page.goto('/preview');
  const heading=page.locator('#home-title .home-tagline-link');
  const strength=()=>heading.evaluate(element=>Number(element.style.getPropertyValue('--phrase-strength')));
  await heading.hover();await expect.poll(strength).toBeGreaterThan(.98);
  const box=await heading.boundingBox();await page.mouse.move(box.x+box.width*.2,box.y+box.height*.5);
  await expect.poll(()=>heading.evaluate(element=>parseFloat(element.style.getPropertyValue('--phrase-x')))).toBeLessThan(box.width*.3);
  await page.screenshot({path:info.outputPath('preview-heading-glow.png')});
  await page.mouse.move(0,0);await expect.poll(strength).toBe(0);
  await page.evaluate(()=>{dispatchEvent(new PageTransitionEvent('pagehide',{persisted:true}));dispatchEvent(new PageTransitionEvent('pageshow',{persisted:true}));});
  await heading.hover();await expect.poll(strength).toBeGreaterThan(.98);
  await page.mouse.move(0,0);await expect.poll(strength).toBe(0);
  await heading.focus();await expect.poll(strength).toBeGreaterThan(.98);
  await page.keyboard.press('Tab');await expect.poll(strength).toBe(0);
  await nav(page,'nav-notebook');await expect(heading).toHaveCount(0);
  await page.locator('[data-preview-route=home]').click();await heading.hover();await expect.poll(strength).toBeGreaterThan(.98);
  await page.mouse.move(0,0);await expect.poll(strength).toBe(0);
  await page.emulateMedia({reducedMotion:'reduce'});await heading.hover();
  await expect.poll(strength).toBe(1);
  const centered=await heading.evaluate(element=>({x:parseFloat(element.style.getPropertyValue('--phrase-x')),width:element.getBoundingClientRect().width}));
  expect(Math.abs(centered.x-centered.width/2)).toBeLessThan(1);
  await page.mouse.move(0,0);await expect.poll(strength).toBe(0);
});
