const {test,expect,signIn,useDataSaver,navigationAction}=require('./helpers.cjs');
const id='aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa';
const terms={title:'Synthetic featured bounty',summary:'Disposable UI verification, not research.',background_tags:['Verification'],scope:3,completion_criteria:'Verify the actual workflow.',verification_plan:'Compare the isolated test result.',source_notes:[]};
const policy={id:'synthetic-ui-policy',status:'ready',monthly_units:10,proposal_cost_units:1,boost_cost_units:1,proposal_reward_points:100,points_per_boost:100};
async function bounties(page){
 // Enroll only this disposable display fixture so the live reward tooltip is exercised.
 let enrolled=[];await page.route('**/api/schemes*',async route=>{const response=await route.fetch(),data=await response.json();if(Array.isArray(data.schemes))enrolled=data.schemes.map(row=>({id:row.id,version:String(row.version)}));if(data.recovery_scoring)data.recovery_scoring={...data.recovery_scoring,enrolled_releases:enrolled};await route.fulfill({response,json:data});});
 await page.route(url=>url.pathname.startsWith('/api/bounties')||url.pathname==='/api/me/bounty-allowance',async route=>{
  expect(route.request().method()).toBe('GET');const url=new URL(route.request().url());const session=await route.fetch({url:url.origin+'/api/session'});expect((await session.json()).user).toBeTruthy();
  const closed=url.searchParams.get('status')==='past';const task={...terms,id,terms,sources:[],status:closed?'closed':'open',version:1,revision:1,terms_sha256:'b'.repeat(64),owner:{id:'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',handle:'synthetic_poster'},reward_points:300,pending_claim_count:0,capabilities:{submit:!closed},submissions:[],decisions:[],award:null};
  const body=url.pathname==='/api/me/bounty-allowance'?{allowance:{available_units:10,monthly_units:10,policy_id:policy.id,policy_status:'ready',version:1},policy}:url.pathname==='/api/bounties/'+id?{bounty:task,policy}:{bounties:[task],pagination:{offset:0,limit:Number(url.searchParams.get('limit'))||6,has_more:false},policy};await route.fulfill({response:session,json:body});
 });
}
for(const width of [1440,390])test('featured opportunities, list navigation and status pills work at '+width+'px',async({page,context},testInfo)=>{
 await page.setViewportSize({width,height:900});await page.emulateMedia({reducedMotion:'no-preference',colorScheme:'light'});await useDataSaver(page);await page.addInitScript(()=>{window.homeMotion=[];for(const type of ['animationstart','animationend'])document.addEventListener(type,e=>{
  if(!(e.target.closest?.('#home-title')||e.target.classList?.contains('home-onboarding')||['home-bounties','home-weekly'].includes(e.target.id)))return;
  const animation=e.target.getAnimations().find(a=>a.animationName===e.animationName),timing=animation?.effect?.getComputedTiming();
  window.homeMotion.push({type,name:e.animationName,time:e.timeStamp,target:e.target.id,
   start:typeof animation?.startTime==='number'&&timing?animation.startTime+timing.delay:null,
   end:typeof animation?.startTime==='number'&&timing?animation.startTime+timing.endTime:null});
 });});await bounties(page);await context.grantPermissions(['clipboard-read','clipboard-write']);await page.goto('/#home');await signIn(page,'alice',{navigate:false});
 await expect(page.locator('#home-get-started')).toBeVisible();
 await expect(page.locator('#home-bounties')).toBeVisible();await expect(page.locator('#home-weekly')).toBeVisible();
 // Animation events can be delivered in one frame out of timestamp order.
 // Compare actual Web Animations intervals on their shared document timeline.
 const sequence=await page.evaluate(()=>({
  tagline:homeMotion.find(e=>e.name==='scrutiny-reveal'&&e.type==='animationstart'),
  intro:homeMotion.find(e=>e.name==='home-onboarding-enter'&&e.type==='animationstart'),
  cards:homeMotion.filter(e=>e.name==='home-opportunity-enter'&&e.type==='animationstart'&&['home-bounties','home-weekly'].includes(e.target))}));
 expect(Number.isFinite(sequence.tagline?.end)).toBe(true);expect(Number.isFinite(sequence.intro?.start)).toBe(true);
 expect(sequence.intro.start).toBeGreaterThanOrEqual(sequence.tagline.end);
 expect(sequence.cards).toHaveLength(2);for(const card of sequence.cards){expect(Number.isFinite(card.start)).toBe(true);expect(card.start).toBeGreaterThanOrEqual(sequence.intro.end);}
 await navigationAction(page,'#nav-people');await page.reload();await expect(page.locator('#people-workspace')).toBeVisible();
 await page.locator('#site-brand').click();await expect(page.locator('#home-workspace')).toBeVisible();
 const entranceSelectors=['#home-title .scrutiny-wording','.home-onboarding','#home-bounties','#home-weekly'];
 for(const selector of entranceSelectors)await expect(page.locator(selector)).toHaveCSS('animation-name','none');
 expect(await page.locator('#home-highlights > section').evaluateAll(elements=>elements.map(el=>getComputedStyle(el,'::before').animationName))).toEqual(['none','none']);
 expect(await page.evaluate(()=>homeMotion)).toEqual([]);
 await page.reload();await expect(page.locator('#home-bounties')).toBeVisible();
 for(const [index,name] of ['scrutiny-reveal','home-onboarding-enter','home-opportunity-enter','home-opportunity-enter'].entries())await expect(page.locator(entranceSelectors[index])).toHaveCSS('animation-name',name);
 await navigationAction(page,'#nav-people');await page.locator('#site-brand').click();
 for(const selector of entranceSelectors)await expect(page.locator(selector)).toHaveCSS('animation-name','none');
 const weekly=page.locator('.home-weekly'),base=await weekly.evaluate(el=>getComputedStyle(el).backgroundColor);expect(base).not.toBe(await page.locator('#home-get-started').evaluate(el=>getComputedStyle(el).backgroundColor));const action=weekly.locator('.weekly-challenge-action'),plain=await action.evaluate(el=>getComputedStyle(el).backgroundColor);await weekly.hover();await expect(action).toHaveCSS('background-color',plain);await expect(weekly).toHaveCSS('background-color',base);await expect(weekly).not.toHaveCSS('box-shadow','none');await action.hover();await expect(action).not.toHaveCSS('background-color',plain);
 await expect(page.locator('.weekly-personal-progress')).toContainText('Your best:');await expect(page.locator('.home-community-progress')).toContainText('Record:');const explanation=page.locator('.home-weekly .weekly-reward-caption');await expect(explanation).toHaveCount(1);{await page.mouse.move(1,1);await expect(explanation).toBeHidden();await page.locator('.home-weekly .weekly-points').hover();await expect(explanation).toBeVisible();await expect(explanation).toContainText('Each eligible community-record advance earns 100 points.');await page.mouse.move(1,1);await expect(explanation).toBeHidden();await page.locator('.home-weekly-card').focus();await page.keyboard.press('Tab');await page.keyboard.press('Shift+Tab');await expect(page.locator('.home-weekly-card')).toBeFocused();await expect(explanation).toBeHidden();await page.locator('#home-get-started').focus();await expect(explanation).toBeHidden();}await page.locator('.weekly-challenge-action').click();await expect(page.locator('#challenge-start-dialog')).toBeHidden();await expect(page.locator('#scheme-page-label')).toHaveText('Challenges');await expect(page.locator('#scheme-back')).toHaveClass(/button/);await expect(page.locator('#scheme-back')).toContainText('Scheme overview');await page.locator('#scheme-all').hover();await expect(page.locator('#scheme-all .action-arrow')).toHaveCSS('transform','matrix(1, 0, 0, 1, -4, 0)');await page.locator('#scheme-back').click();await expect(page.locator('#overview-workspace')).toBeVisible();await expect(page.locator('#overview-workspace .overview-heading .scheme-page-label')).toHaveText('Scheme overview');await expect(page.locator('#overview-release')).toBeHidden();await page.locator('#overview-challenges').click();await expect(page.locator('#scheme-page-label')).toHaveText('Challenges');await expect(page.locator('#panel-challenge')).toBeVisible();await page.locator('#site-brand').click();
 await navigationAction(page,'#nav-challenge');const catalogueReward=page.locator('.catalogue-weekly .weekly-points');await catalogueReward.hover();const tooltip=page.locator('.catalogue-weekly .weekly-reward-caption');await expect(tooltip).toBeVisible();
 expect(await tooltip.evaluate(el=>{const r=el.getBoundingClientRect();return el.matches(':popover-open')&&r.left>=0&&r.top>=0&&r.right<=innerWidth&&r.bottom<=innerHeight;})).toBe(true);
 await page.screenshot({path:testInfo.outputPath('weekly-tooltip-'+width+'.png')});await page.keyboard.press('Escape');await expect(tooltip).toBeHidden();
 await navigationAction(page,'#nav-bounties');await page.locator('.bty-card-open').click();await expect(page.locator('.bty-reader-back')).toBeVisible();await page.locator('.bty-reader-back').click();await expect(page.locator('.bty-question')).toBeVisible();
 await page.screenshot({path:testInfo.outputPath('bounties-'+width+'.png'),fullPage:true});
});

test('stage-bar pointer focus never opens points help, including before navigation',async({page})=>{
 await bounties(page);await page.goto('/#home');await signIn(page,'formsdesktop',{navigate:false});
 for(const [route,selector] of [['#home','.home-weekly-card'],['#challenge','.catalogue-weekly-card']]){
  await page.goto('/'+route);const card=page.locator(selector),track=card.locator('.home-stage-track'),tooltip=card.locator('.weekly-reward-caption');
  await expect(track).toBeVisible();await expect(tooltip).toHaveCount(1);await track.scrollIntoViewIfNeeded();
  // Decorative overflow must not turn the card into an internal scroll area.
  // Browser focus/scroll-into-view previously shifted its contents sideways.
  expect(await card.evaluate(el=>{const frame=el.closest('.home-weekly,.catalogue-weekly');frame.scrollLeft=80;frame.scrollTop=80;return {left:frame.scrollLeft,top:frame.scrollTop};})).toEqual({left:0,top:0});
  await card.locator('.weekly-points').hover();await expect(tooltip).toBeVisible();
  await track.hover();await expect(tooltip).toBeHidden();
  await page.evaluate(()=>{window.unexpectedRewardOpens=[];for(const el of document.querySelectorAll('.weekly-reward-caption'))el.addEventListener('beforetoggle',event=>{if(event.newState==='open')window.unexpectedRewardOpens.push(el.id);});});
  const box=await track.boundingBox();await page.mouse.move(box.x+box.width*.3,box.y+box.height/2);const selected=await card.getAttribute('href');
  await page.mouse.down();await expect(card).toBeFocused();await expect(tooltip).toBeHidden();
  await page.mouse.up();await page.waitForURL(url=>url.hash===selected);
  expect(await page.evaluate(()=>window.unexpectedRewardOpens)).toEqual([]);
 }
});

test('weekly card focus and clicks navigate without opening reward help',async({page})=>{
 await bounties(page);await page.goto('/#home');await signIn(page,'alice',{navigate:false});
 for(const route of ['#home','#challenge']) for(const target of ['h3','.weekly-challenge-action','.weekly-points']) {
  await page.goto('/'+route);const card=page.locator(route==='#home'?'.home-weekly-card':'.catalogue-weekly-card');
  const tooltip=card.locator('.weekly-reward-caption');await expect(tooltip).toHaveCount(1);
  await card.focus();await expect(tooltip).toBeHidden();
  const destination=await card.getAttribute('href');
  await card.locator(target).click();await page.waitForURL(url=>url.hash===destination);
  await expect(page.locator('#challenge-start-dialog')).toBeHidden();
  await expect(page.locator('.weekly-reward-caption:popover-open')).toHaveCount(0);
 }
});

test('Leaderboard retains points help outside the account menu',async({page})=>{
 await page.goto('/#people');await signIn(page,'bob',{navigate:false});
 await page.getByRole('button',{name:'How points work',exact:true}).click();
 await expect(page.locator('#points-help-dialog')).toBeVisible();await page.getByRole('button',{name:'Close points explanation'}).click();
 await page.locator('#account-handle').hover();await expect(page.locator('#account-points-popover')).toHaveCount(0);await expect(page.locator('#account-menu-panel')).toBeVisible();
 await page.locator('.account-profile-icon').hover();await expect(page.locator('#account-menu-panel > button:visible')).toHaveText(['My activity','My account','Feedback','Sign out']);
});

for(const width of [1440,390])test('ordinary navigation works on its first click during a guide at '+width+'px',async({page})=>{
 await page.setViewportSize({width,height:900});await page.goto('/#home');await signIn(page,'formsdesktop',{navigate:false});await page.goto('/#home?guide=challenge');await expect(page.locator('#live-guide-title')).toHaveText('Choose a scheme.');
 if(width<=1180){await page.locator('#primary-nav-toggle').click();await expect(page.locator('#primary-nav-toggle')).toHaveAttribute('aria-expanded','true');}
 await page.locator('#nav-bounties').click();await expect(page).toHaveURL(/#bounties$/);await expect(page.locator('#participation-guide')).toHaveClass(/is-minimized/);await expect(page.locator('[data-nb=bounties]')).toBeVisible();
});

test('Home connects an agent and proposals open the note composer',async({page,context})=>{
 await page.emulateMedia({reducedMotion:'reduce'});
 await context.grantPermissions(['clipboard-read','clipboard-write']);await page.goto('/#home');await signIn(page,'formsmobile',{navigate:false});
 const root=page.locator('#home-agent-entry .agent-workflow');await root.locator('summary').click();
 await expect(root.locator('pre')).toContainText('understand how Crucible works');
 await root.getByRole('button',{name:'Copy prompt',exact:true}).click();await expect(root.getByRole('button',{name:'Copied',exact:true})).toBeVisible();
 expect(await page.evaluate(()=>navigator.clipboard.readText())).toContain('/api/agent/client');await root.getByRole('button',{name:'Close agent prompt'}).click();
 await navigationAction(page,'#nav-challenge');await page.locator('#propose-scheme-button').click();
 await page.locator('#proposal-write-note').click();
 await expect(page.locator('#proposal-note-editor dialog[data-nb="dialog"]')).toBeVisible();
 await expect(page.locator('#proposal-note-editor dialog[data-nb=dialog]')).toHaveAttribute('aria-label','New proposal note');
 await expect(page.locator('#proposal-note-editor .nb-specification')).toBeVisible();
});

test('shared agent copy falls back honestly and ignores a retired prompt',async({page})=>{
 await page.emulateMedia({reducedMotion:'reduce'});await page.setViewportSize({width:390,height:850});await page.goto('/#home');await signIn(page,'bob',{navigate:false});const root=page.locator('#home-agent-entry .agent-workflow');await root.locator('summary').click();
 await page.evaluate(()=>{navigator.clipboard.writeText=async()=>{throw Error('Synthetic denied clipboard');};});await root.getByRole('button',{name:'Copy prompt',exact:true}).click();await expect(root.locator('[role=status]')).toHaveText('Select the prompt and copy it.');await expect(root.getByRole('button',{name:'Copied',exact:true})).toHaveCount(0);expect(await page.evaluate(()=>String(getSelection()))).toContain('/api/agent/client');
 await page.evaluate(()=>{navigator.clipboard.writeText=()=>new Promise(resolve=>{window.resolveAgentCopy=resolve;});});await root.getByRole('button',{name:'Copy prompt',exact:true}).click();await expect(root.getByRole('button',{name:'Copy prompt',exact:true})).toBeDisabled();await navigationAction(page,'#nav-notebook');await page.evaluate(()=>resolveAgentCopy());await expect(root).toBeHidden();
 await page.locator('#site-brand').click();await expect(page.locator('#home-workspace')).toBeVisible();
 await root.locator('summary').click();await expect(root.getByRole('button',{name:'Copy prompt',exact:true})).toBeEnabled();await expect(root.getByRole('button',{name:'Copied',exact:true})).toHaveCount(0);
 expect(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth)).toBe(false);
});
