const {test,expect,signIn,useDataSaver,navigationAction}=require('./helpers.cjs');
const next=page=>page.locator('#participation-guide .guide-next').click();
const back=page=>page.locator('#participation-guide .guide-back').click();
const title=(page,text)=>expect(page.locator('#live-guide-title')).toHaveText(text);
async function start(page,actor){
 await useDataSaver(page);await page.goto('/#home');await signIn(page,actor,{navigate:false});await enter(page);
}
async function enter(page){
 // Exercise the challenge coach independently of the read-only site tour.
 await page.goto('/#challenge');await expect(page.locator('.kem-name')).not.toHaveCount(0);
 await page.evaluate(()=>{const scheme=state.schemes.find(item=>item.id==='teaching-dh-kem');askChallengeGuide(document.querySelector('#catalogue-title'),scheme,orderedProfiles(scheme)[0]);});
 await page.locator('#challenge-start-guided').click();
 await page.waitForFunction(()=>!state.challengeLoading);await title(page,'Let’s try a challenge.');
}
async function geometry(page,label,testInfo){
 await expect(page.locator('#participation-guide')).not.toHaveClass(/is-inline/);
 await expect.poll(()=>page.locator('#participation-guide').evaluate(panel=>{
  const r=panel.getBoundingClientRect(),header=document.querySelector('.site-header').getBoundingClientRect();
  const element=document.querySelector('.guide-target');
  let target=element.getBoundingClientRect();
  // Headings highlight their text, not the blank remainder of their column.
  // Measure that visible content independently of the placement implementation.
  if(element.matches('h1,h2,h3,h4,p')){
   const range=document.createRange();range.selectNodeContents(element);target=range.getBoundingClientRect();
  }
  return {visible:r.top>=header.bottom-1&&r.bottom<=innerHeight+1,overflow:document.documentElement.scrollWidth>innerWidth,veil:!!document.querySelector('#guide-slot .guide-overlay:not([hidden])'),overlap:Math.min(r.right,target.right)>Math.max(r.left,target.left)&&Math.min(r.bottom,target.bottom)>Math.max(r.top,target.top),targetVisible:target.top>=header.bottom&&target.bottom<=innerHeight};
 })).toEqual({visible:true,overflow:false,veil:true,overlap:false,targetVisible:true});
 if(testInfo)await page.screenshot({path:testInfo.outputPath(label+'.png')});
}
for(const [width,actor] of [[1440,'alice'],[390,'bob'],[320,'formsdesktop']])test('agent-first guide is reversible, unobstructed and restarts without reissuing at '+width+'px',async({page,context},testInfo)=>{
 await page.setViewportSize({width,height:900});await page.emulateMedia({reducedMotion:'no-preference',colorScheme:width===390?'dark':'light'});await context.grantPermissions(['clipboard-read','clipboard-write']);await start(page,actor);
 // Earlier clipboard checks can already own this round's instance. The guide
 // must reuse that exact instance, or issue exactly once when none exists.
 const initialChallenge=await page.evaluate(()=>state.challenge?.id||null),expectedIssues=initialChallenge?0:1;
 const posts=[];page.on('request',r=>{if(r.method()==='POST')posts.push(new URL(r.url()).pathname);});
 await geometry(page,'first',testInfo);await back(page);await expect(page).toHaveURL(/#home$/);expect(posts).toEqual([]);
 await enter(page);await next(page);await title(page,'Connect your agent.');const id=await page.evaluate(()=>state.challenge.id);expect(posts.filter(p=>p.startsWith('/api/challenges'))).toHaveLength(expectedIssues);if(initialChallenge)expect(id).toBe(initialChallenge);
 await page.locator('#participation-guide').getByRole('button',{name:'View prompt',exact:true}).click();await expect(page.locator('#agent-instructions')).toBeVisible();expect(await page.locator('#agent-instructions').evaluate(el=>{const r=el.getBoundingClientRect();return el.matches(':popover-open')&&r.top>=0&&r.left>=0&&r.bottom<=innerHeight&&r.right<=innerWidth;})).toBe(true);await page.screenshot({path:testInfo.outputPath('view-prompt.png')});await page.keyboard.press('Escape');await expect(page.locator('#agent-instructions')).toBeHidden();
 await page.locator('#participation-guide').getByRole('button',{name:'View prompt',exact:true}).click();await page.mouse.click(2,2);await expect(page.locator('#agent-instructions')).toBeHidden();
 await geometry(page,'connect',testInfo);await expect(page.locator('#manual-tools')).toBeHidden();await expect(page.getByRole('button',{name:'Use my own tools',exact:true})).toHaveCount(0);
 await back(page);await title(page,'Let’s try a challenge.');await geometry(page,'existing-instance',testInfo);await next(page);await title(page,'Connect your agent.');
 await page.locator('#participation-guide .guide-hide').click();await expect(page.locator('#participation-guide')).toHaveClass(/is-minimized/);await page.reload();await expect(page.locator('#participation-guide')).toHaveClass(/is-minimized/);await page.getByRole('button',{name:'Continue guide',exact:true}).click();await title(page,'Connect your agent.');
 const originalRoute=page.url();await navigationAction(page,'#nav-bounties');await expect(page).toHaveURL(/#bounties$/);await expect(page.locator('#participation-guide')).toBeHidden();await page.goto(originalRoute);await page.getByRole('button',{name:'Continue guide',exact:true}).click();await title(page,'Connect your agent.');
 await next(page);await expect(page.locator('#participation-guide')).toBeHidden();await expect(page.locator('#agent-instructions')).toBeHidden();await expect(page.locator('#challenge-description')).toHaveText('Your result will appear here when your agent submits.');await expect(page.locator('#use-agent')).toBeFocused();
 expect(await page.evaluate(()=>navigator.clipboard.readText())).toContain("get --challenge-id '"+id+"'");await page.screenshot({path:testInfo.outputPath('handoff-complete.png')});
 await page.reload();await expect(page.locator('#use-agent')).toBeVisible();await expect(page.locator('#participation-guide')).toBeHidden();expect(await page.evaluate(()=>sessionStorage.getItem('crucible-participation-guide-v1'))).toBeNull();
 await page.locator('#site-brand .brand-wordmark').click();await page.locator('#home-get-started').click();await expect(page.locator('.orientation-title')).toHaveText('Welcome to Crucible');await expect(page.locator('.orientation-progress')).toHaveText('1 / 22');expect(posts.filter(p=>p.startsWith('/api/challenges'))).toHaveLength(expectedIssues);expect(posts.some(p=>p.endsWith('/submit'))).toBe(false);
});
test('blocked clipboard offers a real fallback without claiming that the prompt was copied',async({page},testInfo)=>{
 await start(page,'discoverydesktop');await next(page);await title(page,'Connect your agent.');await page.evaluate(()=>{navigator.clipboard.writeText=async()=>{throw Error('Synthetic denied clipboard');};});await next(page);await title(page,'Copy the prompt manually.');await expect(page.locator('#agent-copy-status')).toBeVisible();expect(await page.evaluate(()=>liveGuide.toolsReady)).not.toBe(true);await page.keyboard.press('Escape');await geometry(page,'clipboard-blocked',testInfo);
 await next(page);expect(await page.evaluate(()=>String(getSelection()))).toContain('get --challenge-id');await page.keyboard.press('Escape');await page.locator('#participation-guide').getByRole('button',{name:'I copied it',exact:true}).click();await expect(page.locator('#participation-guide')).toBeHidden();await expect(page.locator('#challenge-description')).toHaveText('Your result will appear here when your agent submits.');
});
test('a pending agent copy does not steal focus from another control',async({page})=>{
 await start(page,'alice');await next(page);await title(page,'Connect your agent.');
 await page.evaluate(()=>{navigator.clipboard.writeText=()=>new Promise(resolve=>{window.finishTestCopy=resolve;});});
 await next(page);await expect(page.locator('#participation-guide .guide-next')).toBeDisabled();
 await page.locator('#scheme-all').focus();await page.evaluate(()=>window.finishTestCopy());
 await expect(page.locator('#participation-guide')).toBeHidden();await expect(page.locator('#scheme-all')).toBeFocused();
});
test('an approved agent submits and the visible challenge updates even after closing the guide',async({page,context})=>{
 await context.grantPermissions(['clipboard-read','clipboard-write']);await start(page,'formsmobile');await next(page);await title(page,'Connect your agent.');const challenge=await page.evaluate(()=>({id:state.challenge.id,route:location.hash}));await next(page);await expect(page.locator('#participation-guide')).toBeHidden();
 const response=await page.request.post('/api/agent/connect/start',{data:{label:'Disposable journey agent',scopes:['challenges:read','methods:write','submissions:write','points:read']}});expect(response.ok()).toBe(true);const pending=await response.json();
 await page.goto('/#connect?code='+encodeURIComponent(pending.user_code));await expect(page.locator('[data-agent-decision=approve]')).toBeVisible();
 await expect(page.locator('.agent-scope-list')).toContainText('Read your current point total');
 const before=await page.request.post('/api/agent/connect/poll',{data:{device_code:pending.device_code}});expect((await before.json()).access_token).toBeUndefined();
 await page.locator('[data-agent-decision=approve]').click();await expect(page.locator('#connect-content')).toContainText('Connection approved');
 const accepted=await page.request.post('/api/agent/connect/poll',{data:{device_code:pending.device_code}});const authorization=await accepted.json();expect(authorization.status).toBe('authorized');expect(typeof authorization.access_token).toBe('string');expect(await page.locator('body').textContent()).not.toContain(authorization.access_token);
 const {request}=require('playwright/test'),{spawnSync}=require('node:child_process'),{resolve}=require('node:path'),{randomUUID}=require('node:crypto');
 const agent=await request.newContext({baseURL:new URL(page.url()).origin,extraHTTPHeaders:{Authorization:'Bearer '+authorization.access_token}});
 try {
  const downloaded=await agent.get('/api/challenges/'+challenge.id+'/download');expect(downloaded.ok()).toBe(true);
  const solved=spawnSync(process.env.CRUCIBLE_BROWSER_PYTHON||'python',['-c','import json,sys; from scripts.solve_teaching_frontier import recover; print(recover(json.load(sys.stdin)))'],{cwd:resolve(__dirname,'../..'),input:await downloaded.text(),encoding:'utf8',timeout:10000});expect(solved.status).toBe(0);
  const method=await agent.post('/api/methods',{data:{name:'Disposable public-input browser simulation',pseudocode:'Run the bounded teaching BSGS solver from scripts/solve_teaching_frontier.py on public inputs only.'}});expect(method.ok()).toBe(true);
  await page.goto('/'+challenge.route);await expect(page.locator('#challenge-status')).toHaveText('Open');await expect(page.locator('#participation-guide')).toBeHidden();
  const submitted=await agent.post('/api/challenges/'+challenge.id+'/submit',{data:{candidate:solved.stdout.trim(),method_id:(await method.json()).method.id,compute:{hardware:'Disposable local test runner',workers:1,wall_seconds:1,precomputation:'None',peak_memory:'Not measured',notes:'UI integration test only; no benchmark claim.'},idempotency_key:randomUUID()}});expect(submitted.ok()).toBe(true);expect((await submitted.json()).submission.status).toBe('correct');
  await expect(page).toHaveURL(challenge.route.replace('view=challenge','view=leaderboard'),{timeout:12000});await expect(page.locator('#panel-leaderboard')).toBeVisible();await expect(page.locator('#tier-record')).toHaveAttribute('data-state','solved');
  const points=await agent.get('/api/me/points');expect(points.ok()).toBe(true);
  const browserPoints=await page.request.get('/api/me/points');expect(browserPoints.ok()).toBe(true);
  expect((await points.json()).account_points).toEqual((await browserPoints.json()).account_points);
 } finally {await agent.dispose();}
 const headers=await page.evaluate(()=>({'Origin':location.origin,'X-CSRF-Token':state.csrf}));const revoked=await page.request.post('/api/agent/tokens/'+authorization.token.id+'/revoke',{headers,data:{}});expect(revoked.ok()).toBe(true);
});
