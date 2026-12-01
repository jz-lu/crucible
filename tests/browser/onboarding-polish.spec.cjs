const {test,expect,signIn,useDataSaver}=require('./helpers.cjs');
const panel=page=>page.locator('.orientation-card');
const next=page=>panel(page).locator('.guide-next');

for(const width of [1440,390,320])test('clear defaults, shared views and page-specific help at '+width+'px',async({page},testInfo)=>{
 await page.setViewportSize({width,height:1000});await page.emulateMedia({reducedMotion:'reduce'});await useDataSaver(page);await page.goto('/#home');await signIn(page,'discoverydesktop',{navigate:false});
 await page.locator('#how-it-works').click();await expect(panel(page)).toHaveClass(/is-overview/);
 const bounds=await panel(page).evaluate(el=>{const r=el.getBoundingClientRect(),s=getComputedStyle(el);return {fits:r.left>=0&&r.right<=innerWidth&&r.top>=0&&r.bottom<=innerHeight,padding:parseFloat(s.paddingLeft)};});expect(bounds.fits).toBe(true);expect(bounds.padding).toBeGreaterThanOrEqual(22);
 await page.screenshot({path:testInfo.outputPath('home-help.png')});await panel(page).locator('.guide-close').click();
 await page.locator('#home-get-started').click();await expect(page.locator('#getting-started-dialog')).toContainText('Have an idea or problem?');await page.locator('[data-start-intent=challenge]').click();
 await next(page).click();await next(page).click();await expect(page.locator('#kem-catalogue .kem-name').first()).toHaveClass(/orientation-target/);await expect(next(page)).toBeEnabled();await next(page).click();
 await expect(panel(page).locator('h2')).toHaveText('Choose a challenge level');await expect(panel(page).locator('.orientation-body')).toHaveText('Start at the marked level, or move the slider to choose another.');
 await expect(page.locator('#overview-level-markers .is-start')).toBeVisible();await expect(page.locator('#overview-stage-native')).toBeHidden();await expect(page.locator('#overview-stage-slider')).toHaveValue('0');
 await expect(page.locator('#header-countdown')).toBeVisible();await expect(page.locator('#round-status-bar')).toHaveText(/^[0-5][0-9]:[0-5][0-9]$/);
 const clock=await page.locator('#header-countdown').evaluate(el=>({inHeader:!!el.closest('.site-header'),top:el.getBoundingClientRect().top,bottom:el.getBoundingClientRect().bottom,headerBottom:el.closest('.site-header').getBoundingClientRect().bottom,beforeLeaderboard:!!(el.closest('.account-actions').querySelector('#round-status-bar').compareDocumentPosition(document.querySelector('#nav-people'))&Node.DOCUMENT_POSITION_FOLLOWING)}));expect(clock.inHeader).toBe(true);expect(clock.bottom).toBeLessThanOrEqual(clock.headerBottom);expect(clock.beforeLeaderboard).toBe(true);
 await page.screenshot({path:testInfo.outputPath('recommended-level.png')});await panel(page).locator('.guide-close').click();
 const placement=await page.locator('#overview-stage-control').evaluate(el=>{const parent=el.parentElement,chart=parent.querySelector('#overview-security-chart');return {inAnalysis:parent.classList.contains('overview-security-analysis'),width:el.getBoundingClientRect().width,chartWidth:chart.getBoundingClientRect().width,actionInside:!!el.querySelector('#overview-challenges')};});expect(placement.inAnalysis).toBe(true);expect(placement.actionInside).toBe(true);expect(Math.abs(placement.width-placement.chartWidth)).toBeLessThan(2);
 const before=await page.locator('#overview-title').evaluate(el=>({x:el.getBoundingClientRect().left,font:getComputedStyle(el).fontSize}));
 await page.locator('#overview-challenges').click();await expect(page.locator('#size-slider')).toBeVisible();await expect(page.locator('#tier-size-jump')).toBeHidden();await expect(page.locator('#tier-size-rail')).toBeHidden();await expect(page.locator('#challenge-level-markers .is-start')).toBeVisible();
 const schemeWidth=placement.width;const challengeWidth=await page.locator('#challenge-level-control').evaluate(el=>el.getBoundingClientRect().width);expect(Math.abs(schemeWidth-challengeWidth)).toBeLessThan(2);
 const after=await page.locator('#scheme-title').evaluate(el=>({x:el.getBoundingClientRect().left,font:getComputedStyle(el).fontSize}));expect(after).toEqual(before);
 await page.locator('#how-it-works').click();await expect(panel(page)).not.toHaveClass(/is-overview/);await expect(panel(page).locator('h2')).toHaveText('The challenge page');
 await page.locator('#scheme-back').click();await page.locator('#how-it-works').click();await expect(panel(page).locator('h2')).toHaveText('Establishing a shared secret');await expect(panel(page)).not.toHaveClass(/is-overview/);
 await panel(page).locator('.guide-close').click();await page.evaluate(()=>announceNewRound());await expect(page.locator('#round-announcement')).toBeVisible();
 expect(await page.locator('#round-status-bar').evaluate(el=>el.getBoundingClientRect().top)).toBeLessThan(130);
 await page.screenshot({path:testInfo.outputPath('shared-heading-and-clock.png')});expect(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth)).toBe(false);
});

test('proposal guide waits for Next or Enter and visits optional fields',async({page},testInfo)=>{
 await page.setViewportSize({width:1440,height:1000});await useDataSaver(page);await page.goto('/#home');await signIn(page,'discoverymobile',{navigate:false});await page.locator('#home-get-started').click();await page.locator('[data-start-intent=scheme]').click();
 const title=page.locator('#live-guide-title'),guide=page.locator('#participation-guide'),dialog=page.locator('.nb-dialog');
 await expect(title).toHaveText('Give your idea a title.');await dialog.locator('[name=title]').fill('A first scheme idea');await expect(title).toHaveText('Give your idea a title.');await expect(dialog.locator('[name=title]')).toBeFocused();
 await dialog.locator('[name=title]').press('Enter');await expect(title).toHaveText('Write up your work.');await dialog.locator('[name=body]').fill('An initial construction with explicit open questions.');await expect(title).toHaveText('Write up your work.');
 await dialog.locator('[name=body]').press('Control+Enter');await expect(title).toHaveText('Summary (optional)');await expect(dialog.locator('[name=claim]')).toBeVisible();
 for(const expected of ['Conditions & scope (optional)','Tags (optional)','Evidence description (optional)','Authorship (optional)','References (optional)','Scheme specification (optional for a draft)','Save your private draft.']){
  await guide.locator('.guide-next').click();await expect(title).toHaveText(expected);
 }
 await guide.locator('.guide-back').click();await expect(title).toHaveText('Scheme specification (optional for a draft)');await page.screenshot({path:testInfo.outputPath('optional-proposal-fields.png')});
});

test('Getting started always reopens the initial menu after a submenu or a guide',async({page})=>{
 await useDataSaver(page);await page.goto('/#home');await signIn(page,'bulkmobile',{navigate:false});
 await page.locator('#home-get-started').click();await page.locator('[data-start-intent=idea]').click();await expect(page.locator('#getting-started-research')).toBeVisible();
 await page.locator('#getting-started-dialog [data-close]').click();await page.locator('#home-get-started').click();await expect(page.locator('#getting-started-intents')).toBeVisible();await expect(page.locator('#getting-started-research')).toBeHidden();
 await page.locator('[data-start-intent=challenge]').click();await next(page).click();await expect(panel(page).locator('h2')).toHaveText('What are cryptographic schemes?');
 await panel(page).locator('.guide-close').click();await page.locator('.site-header .brand').click();await page.locator('#home-get-started').click();await expect(page.locator('#getting-started-intents')).toBeVisible();await expect(page.locator('#getting-started-research')).toBeHidden();await expect(panel(page)).toHaveCount(0);
});

test('reviewer gets an alert for a real bounty admission request',async({page,browser})=>{
 await useDataSaver(page);await page.goto('/#home');await signIn(page,'queueauthor',{navigate:false});
 const headers=await page.evaluate(()=>({'Origin':location.origin,'X-CSRF-Token':state.csrf}));
 const terms={title:'Disposable reviewer alert check',summary:'Local test only.',background_tags:['Verification'],scope:4,completion_criteria:'Compare the expected output.',verification_plan:'Independent local verification.',source_notes:[]};
 const created=await page.request.post('/api/bounties',{headers,data:{terms,idempotency_key:require('node:crypto').randomUUID()}});expect(created.ok()).toBe(true);const draft=await created.json();
 const submitted=await page.request.post('/api/bounties/'+draft.bounty.id+'/admission-requests',{headers,data:{expected_version:draft.bounty.version,terms_sha256:draft.bounty.terms_sha256,policy_id:draft.policy.id,confirm_cost_units:1,idempotency_key:require('node:crypto').randomUUID()}});expect(submitted.ok()).toBe(true);
 const context=await browser.newContext({viewport:{width:390,height:900}}),review=await context.newPage();try{
  await review.goto(page.url());await signIn(review,'queuereviewer',{navigate:false});await expect(review.locator('#review-alert-button')).toBeVisible();await review.locator('#review-alert-button').click();await expect(review.locator('#review-alert-list')).toContainText('Bounty proposal');await review.locator('#review-alert-list a').filter({hasText:'Bounty proposal'}).first().click();await expect(review).toHaveURL(/#reviews\?section=bounties/);
 }finally{await context.close();}
});

test('an agent submission outside Getting started opens the exact record',async({page,context})=>{
 await useDataSaver(page);await page.goto('/#challenge');await signIn(page,'pagingserver',{navigate:false});
 await page.locator('.kem-name').first().click();await page.locator('#overview-level-markers .is-start').click();await page.locator('#overview-challenges').click();await page.locator('#issue-button').click();
 await expect(page.locator('#challenge-active')).toBeVisible();const challenge=await page.evaluate(()=>({id:state.challenge.id,profile:state.challenge.profile_id}));
 const pending=await(await page.request.post('/api/agent/connect/start',{data:{label:'Disposable independent agent',scopes:['challenges:read','methods:write','submissions:write']}})).json();
 const approval=await context.newPage();await approval.goto(new URL('/#connect?code='+pending.user_code,page.url()).href);await approval.locator('[data-agent-decision=approve]').click();await expect(approval.locator('#connect-content')).toContainText('Connection approved');await approval.close();
 const auth=await(await page.request.post('/api/agent/connect/poll',{data:{device_code:pending.device_code}})).json();
 const {request}=require('playwright/test'),agent=await request.newContext({baseURL:new URL(page.url()).origin,extraHTTPHeaders:{Authorization:'Bearer '+auth.access_token}});
 try {
  const input=await(await agent.get('/api/challenges/'+challenge.id+'/download')).text();
  const {spawnSync}=require('node:child_process');const solved=spawnSync(process.env.CRUCIBLE_BROWSER_PYTHON||'python',['-B','-c','import json,sys; from scripts.solve_teaching_frontier import recover; print(recover(json.load(sys.stdin)))'],{cwd:require('node:path').resolve(__dirname,'../..'),input,encoding:'utf8',timeout:15000});expect(solved.status).toBe(0);
  const method=await(await agent.post('/api/methods',{data:{name:'Disposable standalone recovery check',pseudocode:'Use bounded baby-step giant-step on the public fixture.'}})).json();
  const response=await agent.post('/api/challenges/'+challenge.id+'/submit',{data:{candidate:solved.stdout.trim(),method_id:method.method.id,compute:{hardware:'Local test runner',workers:1,wall_seconds:1,precomputation:'None',peak_memory:'Not measured',notes:'UI check only'},idempotency_key:require('node:crypto').randomUUID()}});expect(response.ok()).toBe(true);
  await expect(page).toHaveURL(new RegExp('profile='+challenge.profile+'&view=challenge'),{timeout:12000});await expect(page.locator('#challenge-celebration')).toContainText('Challenge accepted!');await expect(page.locator('#tier-record')).toBeVisible();await expect(panel(page)).toHaveCount(0);
 } finally { await agent.dispose();const headers=await page.evaluate(()=>({'Origin':location.origin,'X-CSRF-Token':state.csrf}));await page.request.post('/api/agent/tokens/'+auth.token.id+'/revoke',{headers,data:{}}); }
});
