const {test,expect,signIn,useDataSaver,holdResponse}=require('./helpers.cjs');

for (const width of [1440,390,320]) test('scheme help stays on the selected level through Finish at '+width+'px',async({page})=>{
 await page.setViewportSize({width,height:width<600?820:950});
 await page.emulateMedia({reducedMotion:'reduce'});
 await page.goto('/#scheme/frodokem/anchor-research-v3');
 await signIn(page,'alice',{navigate:false});
 const slider=page.locator('#overview-stage-slider');
 await expect(slider).toBeVisible();
 await slider.press('End');
 const profile=await slider.getAttribute('data-profile');
 await expect.poll(()=>new URLSearchParams(new URL(page.url()).hash.split('?')[1]).get('profile')).toBe(profile);
 const route=new URL(page.url()).hash;
 const history=[];
 page.on('framenavigated',frame=>{if(frame===page.mainFrame())history.push(new URL(frame.url()).hash);});
 await page.locator('#how-it-works').click();
 const card=page.locator('.orientation-card'),next=card.locator('.guide-next');
 const sections=card.getByRole('combobox',{name:'Jump to a guide section'});
 await expect(sections.locator('option',{hasText:'All schemes (map)'})).toHaveCount(0);
 for(let i=1;i<=7;i++){
  await expect(card.locator('.orientation-progress')).toHaveText(i+' / 7');
  expect(new URL(page.url()).hash).toBe(route);
  if(i===6)await expect(card.locator('.orientation-title')).toHaveText('How it works');
  if(i===7){
   await expect(page.locator('#overview-challenges')).toHaveClass(/orientation-target/);
   await expect(card.locator('.orientation-body')).not.toContainText('back on');
   await expect(next).toHaveText('Finish');
   await card.locator('.guide-back').click();
   await expect(card.locator('.orientation-progress')).toHaveText('6 / 7');
   await sections.selectOption({label:'Continue with this scheme'});
   await expect(next).toHaveText('Finish');
  }
  await next.click();
 }
 await expect(card).toHaveCount(0);
 await expect(slider).toHaveAttribute('data-profile',profile);
 expect(new URL(page.url()).hash).toBe(route);
 expect(history.filter(hash=>hash!==route)).toEqual([]);
});

test('a map arriving during a guide click cannot move Finish away from the pointer',async({page})=>{
 await useDataSaver(page);
 const held=await holdResponse(page,url=>url.pathname==='/map/catalogue.js');
 try {
  await page.goto('/#challenge');await signIn(page,'alice',{navigate:false});
  await page.locator('#scheme-map-button').click();
  await expect(page).toHaveURL(/#challenge\?view=map/);
  await page.locator('#how-it-works').click();
  const card=page.locator('.orientation-card'),next=card.locator('.guide-next');
  await expect(next).toHaveText('Finish');
  await expect(card.locator('.orientation-title')).toHaveText('All schemes (map)');
  await held.arrived;await next.hover();
  const before=await next.boundingBox();await page.mouse.down();
  held.release();await held.delivered;
  await expect(page.locator('.nb-map-panel .orientation-target')).toBeVisible();
  const after=await next.boundingBox();
  expect(Math.abs(after.x-before.x)).toBeLessThan(1);
  expect(Math.abs(after.y-before.y)).toBeLessThan(1);
  await page.mouse.up();
  await expect(card).toHaveCount(0);
  await expect(page).toHaveURL(/#challenge\?view=map/);
 } finally {held.release();await held.remove();}
});

// Read-only synthetic bounty, confined to this disposable browser test. The
// walkthrough must never create a task, spend allowance or submit a solution.
async function tourBounty(page) {
 const id='11111111-1111-4111-8111-111111111111',policy={id:'tour-policy',status:'ready',monthly_units:10,proposal_cost_units:1,boost_cost_units:1,proposal_reward_points:100,points_per_boost:100};
 const terms={title:'Compare a bounded result',summary:'Synthetic tour fixture.',background_tags:['theory'],scope:4,completion_criteria:'Supply an independent comparison.',verification_plan:'Check exact outputs.',source_notes:[]};
 const task={...terms,id,terms,sources:[],status:'open',version:1,revision:1,terms_sha256:'a'.repeat(64),owner:{id:'22222222-2222-4222-8222-222222222222',handle:'fixture_poster'},reward_points:100,pending_claim_count:0,capabilities:{boost:true,submit:true},submissions:[],decisions:[],award:null};
 await page.route(url=>url.pathname.startsWith('/api/bounties')||url.pathname==='/api/me/bounty-allowance',async route=>{
  expect(route.request().method()).toBe('GET');const url=new URL(route.request().url());
  const response=await route.fetch({url:url.origin+'/api/session'});expect((await response.json()).access.allowed).toBe(true);
  const body=url.pathname==='/api/me/bounty-allowance'?{allowance:{available_units:7,monthly_units:10,policy_id:policy.id,policy_status:'ready',version:1},policy}:
   url.pathname==='/api/bounties/'+id?{bounty:task,policy}:{bounties:[task],pagination:{offset:0,limit:6,has_more:false},policy};
  await route.fulfill({response,json:body});
 });
}

test('the bounty introduction waits for its lazy board before spotlighting Boost',async({page})=>{
 await tourBounty(page);await page.setViewportSize({width:320,height:900});await useDataSaver(page);
 const held=await holdResponse(page,url=>url.pathname==='/notebook/bounties.js');
 try{
  await page.goto('/#home');await signIn(page,'formsdesktop',{navigate:false});await page.locator('#home-get-started').click();
  const card=page.locator('.orientation-card'),next=card.locator('.guide-next');
  await card.locator('.orientation-sections').selectOption('bounties');await held.arrived;
  await expect(card.locator('.orientation-title')).toHaveText('Bounties');await expect(next).toBeDisabled();
  held.release();await held.delivered;await expect(next).toBeEnabled();await next.click();
  await expect(card.locator('.orientation-progress')).toHaveText('19 / 22');await expect(page).toHaveURL(/#bounties$/);
  const boost=page.locator('[data-guide-boost]:visible').first();await expect(boost).toHaveClass(/orientation-target/);
  await expect.poll(()=>boost.evaluate(el=>{const t=el.getBoundingClientRect(),c=document.querySelector('.orientation-card').getBoundingClientRect(),h=document.querySelector('.site-header').getBoundingClientRect();return t.top>=h.bottom&&t.bottom<=innerHeight&&(t.right<=c.left||t.left>=c.right||t.bottom<=c.top||t.top>=c.bottom);})).toBe(true);
 }finally{held.release();await held.remove();}
});

test('visible bounty steps preserve a manually chosen viewport in both directions',async({page},testInfo)=>{
 await tourBounty(page);await useDataSaver(page);await page.setViewportSize({width:1440,height:1000});
 await page.goto('/#bounties?bounty=11111111-1111-4111-8111-111111111111');await signIn(page,'formsdesktop',{navigate:false});
 await page.locator('#how-it-works').click();
 const card=page.locator('.orientation-card'),title=card.locator('.orientation-title');
 await expect(title).toHaveText('Bounty requirements');
 // Leave realistic scroll room below the short synthetic task so an actual
 // reader-chosen offset, rather than the browser's zero clamp, is tested.
 await page.evaluate(()=>{document.querySelector('main').style.paddingBottom='400px';window.scrollTo({top:40,behavior:'instant'});});
 await expect.poll(()=>page.evaluate(()=>scrollY)).toBe(40);
 for(const button of ['.guide-next','.guide-back','.guide-next','.guide-back']){
  const target=button==='.guide-next'?'[data-bounty-submit]':'[data-bounty-requirements]';
  await expect(page.locator(target)).toBeInViewport({ratio:1});
  await card.locator(button).click();
  await expect(title).toHaveText(button==='.guide-next'?'Submit a solution':'Bounty requirements');
  await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
  expect(await page.evaluate(()=>scrollY)).toBe(40);
 }
 await page.mouse.click(5,120);await expect(card).not.toHaveClass(/is-minimized/);
 await page.screenshot({path:testInfo.outputPath('Bounty-viewport-preserved.png')});
 for(const width of [390,320,1440]){
  await page.setViewportSize({width,height:width===1440?1000:844});
  await expect.poll(()=>card.evaluate(el=>{const r=el.getBoundingClientRect();return r.left>=0&&r.top>=0&&r.right<=innerWidth+1&&r.bottom<=innerHeight+1;})).toBe(true);
 }
});

for(const width of [1440,390])test('guide sections can be skipped and revisited without issuing a challenge at '+width+'px',async({page},testInfo)=>{
 await tourBounty(page);await page.setViewportSize({width,height:900});await useDataSaver(page);
 await page.goto('/#home');await signIn(page,'formsdesktop',{navigate:false});
 const writes=[];page.on('request',request=>{if(request.method()==='POST')writes.push(new URL(request.url()).pathname);});
 await page.locator('#home-get-started').click();
 const card=page.locator('.orientation-card'),menu=card.getByRole('combobox',{name:'Jump to a guide section'}),title=card.locator('.orientation-title');
 await menu.selectOption('leaderboard');await expect(title).toHaveText('Leaderboard');await expect(page).toHaveURL(/#people$/);await expect(card.locator('.orientation-progress')).toHaveText('17 / 22');
 await menu.selectOption('proposals');await expect(title).toHaveText('Proposals');await expect(page.locator('.orientation-target')).toHaveCount(0);
 await menu.selectOption('schemes');await expect(title).toHaveText('Schemes');await card.locator('.guide-next').click();await expect(title).toHaveText('Establishing a shared secret');
 await expect(card.locator('.orientation-progress')).toHaveText('3 / 22');
 await menu.selectOption('challenges');await expect(title).toHaveText('The challenge page');await expect(page).toHaveURL(/view=challenge/);
 await menu.selectOption('notes');await expect(title).toHaveText('Notes');await expect(card.locator('.orientation-progress')).toHaveText('13 / 22');
 await menu.selectOption('bounties');await expect(title).toHaveText('Bounties');await expect(card).not.toHaveClass(/is-minimized/);
 await menu.selectOption('leaderboard');await expect(title).toHaveText('Leaderboard');await expect(card.locator('.orientation-progress')).toHaveText('17 / 22');
 await card.locator('.guide-back').click();await expect(title).toHaveText('Proposals');await card.locator('.guide-next').click();await expect(title).toHaveText('Leaderboard');
 await page.waitForTimeout(250);await page.screenshot({path:testInfo.outputPath('Guide-sections.png')});
 await menu.selectOption('bounties');for(let i=0;i<5;i++)await card.locator('.guide-next').click();await expect(card).toHaveCount(0);expect(writes).toEqual([]);
 await page.goto('/#notebook');await page.locator('#how-it-works').click();await menu.selectOption('3');await expect(title).toHaveText('Proposals');
 await menu.selectOption('1');await expect(title).toHaveText('Add a note');await expect(page).toHaveURL(/#notebook$/);expect(writes).toEqual([]);
});

for(const [width,height] of [[1440,1000],[390,844],[320,780]])test('the introductory tour uses the fixed Frodo example and preserves its controls at '+width+'px',async({page},testInfo)=>{
 test.setTimeout(75000);await tourBounty(page);
 await page.setViewportSize({width,height});await page.emulateMedia({reducedMotion:'reduce'});await useDataSaver(page);
 await page.goto('/#home');await signIn(page,'discoverydesktop',{navigate:false});
 const writes=[];page.on('request',r=>{if(r.method()==='POST')writes.push(new URL(r.url()).pathname);});
 const card=page.locator('.orientation-card'),next=card.locator('.guide-next'),title=card.locator('.orientation-title');
 await page.locator('#home-get-started').click();await expect(title).toHaveText('Welcome to Crucible');await expect(page).toHaveURL(/#home$/);
 await expect.poll(()=>card.locator('.orientation-body').evaluate(body=>body.scrollHeight<=body.clientHeight+1)).toBe(true);
 await card.getByRole('button',{name:'Connect it to Crucible',exact:true}).click();await expect(card).toHaveClass(/is-minimized/);
 await expect(page.locator('#home-agent-entry .agent-workflow-panel')).toBeVisible();await expect(page.locator('#home-agent-entry pre')).toContainText('Help me understand how Crucible works');
 const promptClearOfHeader=()=>page.locator('#home-agent-entry .agent-workflow-panel').evaluate(el=>{
  const r=el.getBoundingClientRect(),h=document.querySelector('.site-header').getBoundingClientRect();
  return r.top>=h.bottom&&r.bottom<=innerHeight-15;
 });
 await expect.poll(promptClearOfHeader).toBe(true);
 await page.screenshot({path:testInfo.outputPath('Agent-prompt-clear-of-header.png')});
 if(width===320){
  await page.setViewportSize({width:844,height:390});await expect.poll(promptClearOfHeader).toBe(true);
  await page.screenshot({path:testInfo.outputPath('Agent-prompt-short-viewport.png')});
  await page.setViewportSize({width,height});await expect.poll(promptClearOfHeader).toBe(true);
 }
 await page.locator('#home-agent-entry [aria-label="Close agent prompt"]').click();await card.getByRole('button',{name:'Continue guide',exact:true}).click();await expect(title).toHaveText('Welcome to Crucible');
 await expect(page.locator('html')).toHaveCSS('overscroll-behavior-y','none');
 await page.evaluate(()=>window.scrollTo({top:0,behavior:'instant'}));await page.mouse.move(4,4);await page.mouse.wheel(0,-1200);
 await expect.poll(()=>page.evaluate(()=>{
  const expected=guideRectangle(document.querySelector('#home-title')),ring=document.querySelector('.orientation-tour .guide-ring').getBoundingClientRect();
  return window.scrollY===0&&Math.abs(ring.top-expected.top)<1&&Math.abs(ring.height-expected.height)<1;
 })).toBe(true);
 await next.click();await expect(title).toHaveText('Schemes');await expect(next).toBeEnabled();
 await next.click();await expect(title).toHaveText('Establishing a shared secret');
 expect(new URL(page.url()).hash).toMatch(/^#scheme\/frodokem\//);
 if(width===1440){
  await expect.poll(()=>page.evaluate(()=>scrollY)).toBe(0);
  await expect(page.locator('#overview-title')).toBeInViewport({ratio:1});
 }
 await page.screenshot({path:testInfo.outputPath('Establishing-a-shared-secret.png')});
 await expect(card.locator('strong')).toHaveText(['public key','private key','shared secret','ciphertext']);
 await page.keyboard.press('Escape');await expect(card).toHaveClass(/is-minimized/);await card.getByRole('button',{name:'Continue guide',exact:true}).click();
 await expect(title).toHaveText('Establishing a shared secret');
 const sectionTitles=['Parameters and levels','Reading the security graph','Security assumptions','Resource estimates','How it works'];
 let selected;
 for(const [index,name] of sectionTitles.entries()){
  await next.click();await expect(title).toHaveText(name);await expect(card.locator('.orientation-progress')).toHaveText((index+4)+' / 22');
  await expect.poll(()=>card.evaluate(el=>{const r=el.getBoundingClientRect();return r.left>=0&&r.top>=0&&r.right<=innerWidth+1&&r.bottom<=innerHeight+1&&document.documentElement.scrollWidth<=innerWidth;})).toBe(true);
  if(index===0){
   // The guide can describe a loading page; focus() alone does not wait for
   // its hidden slider to become usable. Wait for the actual control first.
   const slider=page.locator('#overview-stage-slider');await expect(slider).toBeVisible();await expect(slider).toBeEnabled();
   await slider.focus();await page.keyboard.press('Home');await page.keyboard.press('ArrowRight');selected=await slider.inputValue();expect(Number(selected)).toBeGreaterThan(0);
   // The outline must keep following the panel after the initial target lookup
   // has stopped, including native details toggles and changes to long values.
   if(width===1440)await page.waitForTimeout(8250);
   const matchesPanel=()=>page.evaluate(()=>{
    const panel=document.querySelector('#overview-stage-control').getBoundingClientRect(),ring=document.querySelector('.orientation-tour .guide-ring').getBoundingClientRect();
    return Math.abs(ring.height-panel.height-10)<1&&Math.abs(ring.top-panel.top+5)<1;
   });
   const toggleAtNextPaint=()=>page.evaluate(()=>{
    document.querySelector('.overview-stage-parameters summary').click();
    return new Promise(resolve=>requestAnimationFrame(()=>{
     const panel=document.querySelector('#overview-stage-control').getBoundingClientRect(),ring=document.querySelector('.orientation-tour .guide-ring').getBoundingClientRect();
     resolve(Math.abs(ring.height-panel.height-10)<1&&Math.abs(ring.top-panel.top+5)<1);
    }));
   });
   expect(await toggleAtNextPaint()).toBe(true);
   await slider.focus();await page.keyboard.press('End');await expect.poll(matchesPanel).toBe(true);
   await page.keyboard.press('Home');await page.keyboard.press('ArrowRight');await expect.poll(matchesPanel).toBe(true);
   expect(await toggleAtNextPaint()).toBe(true);
   await expect(card.locator('.orientation-body')).toContainText('different parameters into levels');
   const previousScroll=await page.evaluate(()=>window.scrollY);
   const beforeScroll=await card.boundingBox();
   await page.evaluate(()=>{
    const element=document.querySelector('#overview-stage-control'),target=element.getBoundingClientRect(),header=document.querySelector('.site-header').getBoundingClientRect();
    window.scrollBy({top:target.top-header.bottom+24,behavior:'instant'});
    // Deliver a layout notification before the browser's deferred scroll event.
    // The explanation must keep its old position in either callback order.
    element.classList.toggle('synthetic-scroll-notification');
   });
   await expect.poll(()=>page.evaluate(()=>{
    const overlay=document.querySelector('.orientation-tour .guide-overlay'),clip=overlay.querySelector('.guide-visible-area'),header=document.querySelector('.site-header').getBoundingClientRect(),target=document.querySelector('#overview-stage-control').getBoundingClientRect();
    const reference='url(#'+clip.parentElement.id+')';
    return target.top<header.bottom&&Math.abs(Number(clip.getAttribute('y'))-header.bottom)<1&&['cutouts','ring','lead','arrow'].every(name=>overlay.querySelector('.guide-'+name).getAttribute('clip-path')===reference);
   })).toBe(true);
   await expect.poll(async()=>{const after=await card.boundingBox();return Math.abs(after.x-beforeScroll.x)<1&&Math.abs(after.y-beforeScroll.y)<1;}).toBe(true);
   await page.screenshot({path:testInfo.outputPath('Highlight-behind-header.png')});
   await page.evaluate(()=>{const target=document.querySelector('#overview-stage-control').getBoundingClientRect(),header=document.querySelector('.site-header').getBoundingClientRect();window.scrollBy({top:target.bottom-header.bottom+12,behavior:'instant'});});
   await expect(page.locator('.orientation-tour .guide-lead')).toHaveAttribute('d','');
   await page.evaluate(top=>window.scrollTo({top,behavior:'instant'}),previousScroll);
   const currentProfile=await slider.getAttribute('data-profile');
   await card.getByRole('button',{name:'Hide guide',exact:true}).click();
   const originalRoute=page.url();
   expect(new URLSearchParams(new URL(originalRoute).hash.split('?')[1]).get('profile')).toBe(currentProfile);
   await expect(page.locator('html')).toHaveCSS('overscroll-behavior-y','auto');
   await page.locator('#site-brand .brand-wordmark').click();await expect(page).toHaveURL(/#home$/);
   await card.getByRole('button',{name:'Continue guide',exact:true}).click();await expect(page).toHaveURL(originalRoute);
   await expect(title).toHaveText('Parameters and levels');await expect(slider).toHaveValue(selected);
   if(width===1440){
    const onLeft=()=>page.evaluate(()=>document.querySelector('.orientation-card').getBoundingClientRect().right<=document.querySelector('#overview-stage-control').getBoundingClientRect().left);
    await expect.poll(onLeft).toBe(true);
    for(const viewport of [{width:1200,height:833},{width:960,height:667},{width,height}]){await page.setViewportSize(viewport);await expect.poll(onLeft).toBe(true);await expect.poll(matchesPanel).toBe(true);}
   }
  }
  if(index===1){
   await card.locator('.guide-back').click();await expect(page.locator('#overview-stage-slider')).toHaveValue(selected);await next.click();
   const quantum=page.locator('#overview-security-chart [data-overview-metric="quantum"]');
   if(await quantum.isVisible()){await quantum.click();await expect(card.locator('.orientation-body')).toContainText('do not yet have a numerical quantum estimate');await expect(card.locator('.orientation-body')).toContainText('an empty chart does not mean zero security');}
   else await expect(quantum).toBeDisabled();
   await page.locator('#overview-security-chart [data-overview-metric="ram"]').click();await expect(card.locator('.orientation-body')).toContainText('stated RAM model');
   await expect(card.locator('.orientation-body')).toContainText('The red vertical line marks the highest level');
   await expect(card.locator('.orientation-body')).toContainText('based on the attacks analyzed on Crucible');
  }
  if(index===2)await expect(card.getByRole('link',{name:'How they’re used',exact:true})).toHaveAttribute('href',/^#/);
  if(index===3){
   await expect(page.locator('#overview-resources')).toHaveAttribute('open','');
   await page.locator('#overview-size-tab-cipher').click();await expect(page.locator('#overview-size-tab-cipher')).toHaveAttribute('aria-selected','true');await expect(card).not.toHaveClass(/is-minimized/);
  }
  if(index===4)await expect.poll(()=>card.evaluate(panel=>{
   const p=panel.getBoundingClientRect(),t=document.querySelector('#overview-construction > summary').getBoundingClientRect();
   return Math.min(p.right,t.right)<=Math.max(p.left,t.left)||Math.min(p.bottom,t.bottom)<=Math.max(p.top,t.top);
  })).toBe(true);
  if(index===4)await expect.poll(()=>page.evaluate(()=>{
   const section=document.querySelector('#overview-construction'),summary=section.querySelector('summary'),box=summary.getBoundingClientRect(),ring=document.querySelector('.orientation-tour .guide-ring').getBoundingClientRect();
   return section.open&&summary.classList.contains('orientation-target')&&Math.abs(ring.height-box.height-10)<1&&Math.abs(ring.top-box.top+5)<1;
  })).toBe(true);
  await page.screenshot({path:testInfo.outputPath(name.replaceAll(' ','-')+'.png')});
 }
 const overview=page.url(),profile=await page.evaluate(()=>new URLSearchParams(location.hash.split('?')[1]).get('profile'));
 await expect(next).toHaveText('View challenges');await next.click();await expect(title).toHaveText('The challenge page');
 await expect.poll(()=>page.evaluate(()=>scrollY)).toBe(0);await expect(page.locator('#scheme-title')).toBeInViewport({ratio:1});
 await page.screenshot({path:testInfo.outputPath('The-challenge-page.png')});
 await expect(card).toContainText('The goal is to break the highest level you can');
 expect(await page.evaluate(()=>new URLSearchParams(location.hash.split('?')[1]).get('profile'))).toBe(profile);
 expect(writes).toEqual([]);
 await next.click();await expect(title).toHaveText('Choose a level');await expect(card).toContainText('until the end of the current hour');
 await page.screenshot({path:testInfo.outputPath('Choose-a-level.png')});
 const stageSlider=page.locator('#size-slider');await stageSlider.focus();await page.keyboard.press('ArrowRight');
 await page.waitForFunction(()=>profileId()===profileId(sliderProfile())&&!state.challengeLoading);const challengeRoute=page.url();
 if(!await page.locator('#challenge-active').isVisible()){
  await expect(next).toHaveText('Generate a challenge');await expect(next).toBeEnabled();
  if(width===1440)await page.waitForTimeout(8250);
  await next.click();await expect(next).toHaveText('Next');await expect(next).toBeEnabled();
  await expect(title).toHaveText('Choose a level');
 }
 expect(writes.filter(path=>path!=='/api/challenges')).toEqual([]);expect(writes.length).toBeLessThanOrEqual(1);
 const issued=await page.evaluate(()=>state.challenge.id),writeCount=writes.length;
 await expect(card).toContainText('Start with a lower level');
 await expect(card).toContainText('you don’t need to solve earlier levels');
 await expect(card).toContainText('Go to next unsolved level');
 await expect(card).toContainText('new highest level to earn 100 points');
 await next.click();await expect(title).toHaveText('Work on the challenge');await expect(page.locator('#manual-tools')).toBeVisible();
 if(width===1440)await expect.poll(()=>card.evaluate(panel=>{
  const p=panel.getBoundingClientRect();return ['#challenge-agent-workflow','#manual-tools'].every(selector=>{
   const r=document.querySelector(selector).getBoundingClientRect();return Math.min(p.right,r.right)<=Math.max(p.left,r.left)||Math.min(p.bottom,r.bottom)<=Math.max(p.top,r.top);
  });
 })).toBe(true);
 await page.screenshot({path:testInfo.outputPath('Work-on-the-challenge.png')});
 await page.locator('#use-agent').click();await expect(page.locator('#agent-instructions')).toBeVisible();
 await expect(page.locator('#agent-instructions-text')).toContainText(issued);await page.locator('#close-agent-instructions').click();await expect(card).not.toHaveClass(/is-minimized/);
 const [download]=await Promise.all([page.waitForEvent('download'),page.locator('#download-button').click()]);expect(download.suggestedFilename()).toMatch(/\.json$/);
 await expect(card).toContainText('You can continue the tour while it works.');
 await expect(card).toContainText('Work and submit manually');
 await expect.poll(()=>page.locator('.orientation-tour .guide-ring').getAttribute('d').then(d=>(d.match(/M/g)||[]).length)).toBe(3);
 await page.locator('#open-submission').click();await expect(page.locator('#submission-dialog')).toBeVisible();
 await expect(page.locator('#candidate')).toHaveValue('');await page.locator('#submission-dialog [data-close]').click();await expect(card).not.toHaveClass(/is-minimized/);
 await next.click();await expect(title).toHaveText('Recovery records');await expect(page.locator('#panel-leaderboard')).toBeVisible();
 await expect(card.locator('.orientation-progress')).toHaveText('12 / 22');
 await expect(card).toContainText('100 points');await expect(page.locator('#account-points')).toBeVisible();
 await expect.poll(()=>page.locator('.orientation-tour .guide-ring').getAttribute('d').then(d=>(d.match(/M/g)||[]).length)).toBe(3);
  // The points and profile form one pill. A ring around only its points span
  // crosses the internal divider instead of following the actual control.
  await expect.poll(()=>page.evaluate(()=>{
   const ring=document.querySelector('.orientation-tour .guide-ring').getAttribute('d');
   return ring.includes(roundedGuideRectangle(guideRectangle(document.querySelector('#account-handle')))) &&
    !ring.includes(roundedGuideRectangle(guideRectangle(document.querySelector('#account-points'))));
  })).toBe(true);
 await card.locator('.guide-back').click();await expect(page).toHaveURL(challengeRoute);await expect(title).toHaveText('Work on the challenge');await next.click();
 await page.screenshot({path:testInfo.outputPath('Recovery-records.png')});
 const records=page.url();let bountyRoute;
 for(const [index,name] of ['Notes','Add a note','Publish a note','Proposals','Leaderboard','Bounties','Boost a bounty','Bounty requirements','Submit a solution','Propose a bounty'].entries()){
  await next.click();await expect(title).toHaveText(name);await expect(card.locator('.orientation-progress')).toHaveText((13+index)+' / 22');
  await expect.poll(()=>card.evaluate((el,noTarget)=>{const r=el.getBoundingClientRect(),t=document.querySelector('.orientation-target')?.getBoundingClientRect();return (noTarget?!t:!!t&&t.width>0&&t.height>0)&&r.left>=0&&r.top>=0&&r.right<=innerWidth+1&&r.bottom<=innerHeight+1&&document.documentElement.scrollWidth<=innerWidth;},name==='Proposals')).toBe(true);
  if(name==='Add a note'){
   await page.locator('#notebook-workspace [data-nb="new"]').click();await expect(page.locator('#notebook-workspace dialog[data-nb="dialog"]')).toBeVisible();
   await page.locator('#notebook-workspace [data-nb="close"]').click();await expect(card).not.toHaveClass(/is-minimized/);
  }
  if(name==='Publish a note'){
   await page.locator('#notebook-workspace [data-nb="publish-all"]').click();await expect(page.locator('#notebook-workspace dialog[data-nb="dialog"]')).toBeVisible();
   await page.locator('#notebook-workspace [data-nb="close"]').click();await expect(card).not.toHaveClass(/is-minimized/);
  }
  if(name==='Proposals'){
   await expect(card).toContainText('Publishing it lets others read and discuss the idea.');
   await expect(card).not.toContainText('approval alone earns no points');
   await page.locator('#notebook-workspace .nb-visibility-filter select').selectOption('proposals');await expect(title).toHaveText(name);
  }
  if(name==='Boost a bounty'){
   await expect(card).toContainText('100 points');await expect(card).toContainText('10 per month');
   await expect(page).toHaveURL(/#bounties$/);
   const boost=page.locator('[data-guide-boost]:visible').first();await expect(boost).toHaveClass(/orientation-target/);await expect(boost).toBeInViewport({ratio:1});
   await expect.poll(()=>boost.evaluate(el=>{const r=el.getBoundingClientRect(),p=document.querySelector('.orientation-card').getBoundingClientRect(),h=document.querySelector('.site-header').getBoundingClientRect();return r.top>=h.bottom&&r.bottom<=innerHeight&&(r.right<=p.left||r.left>=p.right||r.bottom<=p.top||r.top>=p.bottom);})).toBe(true);
   await boost.click();const confirmation=page.getByRole('dialog',{name:'Boost bounty',exact:true});await expect(confirmation.getByRole('heading',{name:'Confirm bounty boost',exact:true})).toBeVisible();await confirmation.getByRole('button',{name:'Cancel',exact:true}).click();await expect(confirmation).toBeHidden();await expect(page).toHaveURL(/#bounties$/);
  }
  if(name==='Bounty requirements'){
   await expect(page.locator('.bty-detail-heading h1')).toHaveText('Compare a bounded result');bountyRoute=page.url();
   await expect(page.locator('[data-bounty-requirements]')).toHaveClass(/orientation-target/);await expect(page.locator('.bty-detail-tabs')).not.toHaveClass(/orientation-target/);
   await expect(page.locator('.bty-detail-tabs')).not.toHaveCSS('position','sticky');
   await page.locator('.bty-detail-tabs').getByRole('button',{name:'Starting notes'}).click();await expect(title).toHaveText(name);
  }
  if(name==='Submit a solution'){
   await expect(page.locator('.bty-detail-tabs')).not.toHaveClass(/orientation-(context|target)/);
   await expect(page.locator('[data-bounty-submit]')).toHaveClass(/orientation-target/);
   await expect.poll(()=>page.locator('.orientation-tour .guide-ring').getAttribute('d').then(d=>(d.match(/M/g)||[]).length)).toBe(1);
   await expect(page).toHaveURL(bountyRoute);await page.locator('[data-bounty-submit]').click();await expect(page.locator('.bty-contribution-form')).toBeVisible();await expect(title).toHaveText(name);
  }
  if(name==='Leaderboard'){
   await expect(page).toHaveURL(/#people$/);await expect(card).toContainText('receiving upvotes on your notes');
   await card.getByRole('button',{name:'How points work',exact:true}).click();await expect(page.locator('#points-help-dialog')).toBeVisible();
   await page.locator('#points-help-dialog [data-close]').click();await card.getByRole('button',{name:'Continue guide',exact:true}).click();await expect(title).toHaveText(name);
  }
  await page.waitForTimeout(250);await page.screenshot({path:testInfo.outputPath(name.replaceAll(' ','-')+'.png')});
 }
 await expect(next).toHaveText('Finish');await next.click();await expect(card).toHaveCount(0);await expect(page).toHaveURL(/#home$/);
 await expect(page.locator('html')).toHaveCSS('overscroll-behavior-y','auto');
 for(const [route,steps] of [['/#notebook',4],['/#bounties',3],[bountyRoute,2],['/#bounties?compose=bounty',1]]){
  await page.goto(route);await page.locator('#how-it-works').click();await expect(card.locator('.orientation-progress')).toHaveText('1 / '+steps);
  for(let step=0;step<steps;step++)await next.click();await expect(card).toHaveCount(0);expect(new URL(page.url()).hash).toBe(route.slice(route.indexOf('#')));
 }
 await page.goto(records);await page.locator('#how-it-works').click();await expect(title).toHaveText('Recovery records');await expect(next).toHaveText('Finish');await next.click();await expect(page).toHaveURL(records);
 await page.goto(challengeRoute);await page.locator('#how-it-works').click();await expect(title).toHaveText('The challenge page');await expect(card.locator('.orientation-progress')).toHaveText('1 / 3');
 for(let step=0;step<3;step++)await next.click();await expect(card).toHaveCount(0);await expect(page).toHaveURL(challengeRoute);
 await page.goto(overview);const finished=page.url();
 await page.locator('#how-it-works').click();await expect(title).toHaveText('Establishing a shared secret');await expect(card.locator('.orientation-progress')).toHaveText('1 / 7');await expect(page.locator('#overview-stage-slider')).toHaveValue(selected);
 for(let step=0;step<7;step++)await next.click();await expect(card).toHaveCount(0);await expect(page).toHaveURL(finished);
 expect(writes).toHaveLength(writeCount);
});

test('tour actions keep the final level of a fast slider change',async({page})=>{
 await page.goto('/#scheme/frodokem/anchor-research-v3');
 await signIn(page,'alice',{navigate:false});
 await expect(page.locator('#overview-stage-slider')).toBeVisible();
 await page.locator('#how-it-works').click();
 const guide=page.locator('.orientation-card');
 await guide.locator('.guide-next').click();
 await expect(guide.locator('.orientation-title')).toHaveText('Parameters and levels');
 // Reproduce two changes within the history write throttle, then leave the
 // step in the very same task. Waiting for the final URL masks the race.
 for(const [action,level] of [['Next',5],['Hide guide',8]]){
  const result=await page.evaluate(({action,level})=>{
   const input=document.querySelector('#overview-stage-slider');
   for(const value of [79,0,level]){
    input.value=String(value);
    for(const type of ['input','change'])input.dispatchEvent(new Event(type,{bubbles:true}));
   }
   const chosen=input.dataset.profile;
   const selector=action==='Next'?'.guide-next':'[aria-label="Hide guide"]';
   document.querySelector('.orientation-card '+selector).click();
   return {chosen,saved:new URLSearchParams(location.hash.split('?')[1]).get('profile')};
  },{action,level});
  expect(result.saved).toBe(result.chosen);
  if(action==='Next'){
   await guide.locator('.guide-back').click();
  }else{
   await page.locator('#site-brand .brand-wordmark').click();
   await expect(page).toHaveURL(/#home$/);
   await guide.getByRole('button',{name:'Continue guide',exact:true}).click();
  }
  await expect(guide.locator('.orientation-title')).toHaveText('Parameters and levels');
  await expect(page.locator('#overview-stage-slider')).toHaveValue(String(level));
  await expect(page.locator('#overview-stage-slider')).toHaveAttribute('data-profile',result.chosen);
 }
});
