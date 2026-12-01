const {test,expect,signIn,useDataSaver}=require('./helpers.cjs');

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


const card = page => page.locator('.orientation-card');
const title = page => card(page).locator('.orientation-title');
const next = page => card(page).locator('.guide-next');
async function beginChallenge(page, actor, {newRecord=false}={}) {
 await useDataSaver(page);await page.goto('/#home');await signIn(page,actor,{navigate:false});
 await page.locator('#home-get-started').click();await page.locator('[data-start-intent=challenge]').click();await expect(title(page)).toHaveText('Welcome to Crucible');
 await next(page).click();await expect(title(page)).toHaveText('What are cryptographic schemes?');await next(page).click();await expect(title(page)).toHaveText('Choose a scheme');
 await expect(page.locator('#kem-catalogue .kem-name').first()).toHaveClass(/orientation-target/);
 await page.locator('.kem-name').first().click();await expect(title(page)).toHaveText('Choose a challenge level');
 await expect(page.locator('#overview-level-record')).toBeVisible();await page.locator('#overview-level-markers .is-start').click();
 if(newRecord)await page.locator('#overview-stage-slider').evaluate(el=>{const scheme=selectedScheme(),profiles=overviewProfiles(scheme),largest=profiles.findIndex(p=>profileId(p)===scheme.largest_recovered_profile_id);el.value=String(largest+1);el.dispatchEvent(new Event('input',{bubbles:true}));el.dispatchEvent(new Event('change',{bubbles:true}));});
 await next(page).click();await expect(title(page)).toHaveText('Generate your challenge');
 if(await next(page).textContent()==='Generate a challenge')await next(page).click();
 await expect(next(page)).toHaveText('Next');await next(page).click();await expect(title(page)).toHaveText('Copy the agent prompt');
 return page.evaluate(()=>({id:state.challenge.id,route:location.hash}));
}
async function connectAgent(page, context) {
 const response=await page.request.post('/api/agent/connect/start',{data:{label:'Disposable guide agent',scopes:['challenges:read','methods:write','submissions:write']}});expect(response.ok()).toBe(true);
 const pending=await response.json(),approval=await context.newPage();
 await approval.goto(new URL('/#connect?code='+pending.user_code,page.url()).href);
 await approval.locator('[data-agent-decision=approve]').click();await expect(approval.locator('#connect-content')).toContainText('Connection approved');await approval.close();
 const accepted=await page.request.post('/api/agent/connect/poll',{data:{device_code:pending.device_code}}),authorization=await accepted.json();expect(authorization.status).toBe('authorized');return authorization;
}
async function submitWithCLI(page, context, challenge) {
 const {spawnSync}=require('node:child_process'),{resolve,join}=require('node:path'),{mkdtempSync,realpathSync,writeFileSync,readFileSync,rmSync}=require('node:fs'),{tmpdir}=require('node:os');
 const auth=await connectAgent(page,context),origin=new URL(page.url()).origin,folder=realpathSync(mkdtempSync(join(tmpdir(),'crucible-guide-agent-'))),config=join(folder,'config.json'),workspace=join(folder,'attack'),python=process.env.CRUCIBLE_BROWSER_PYTHON||'python';
 writeFileSync(config,JSON.stringify({format:'crucible-client-config-v1',servers:{[origin]:{access_token:auth.access_token,expires_at:auth.expires_at}}}),{mode:0o600});
 const cli=(...args)=>{const result=spawnSync(python,['-B',resolve(__dirname,'../../scripts/crucible_cli.py'),'--server',origin,'--config',config,'--json',...args],{encoding:'utf8',timeout:15000});expect(result.status,result.stderr||result.stdout).toBe(0);return JSON.parse(result.stdout);};
 try {
  expect(cli('get','--challenge-id',challenge.id,'--path',workspace).submitted).toBe(false);
  const source=readFileSync(resolve(__dirname,'../../scripts/solve_teaching_frontier.py'),'utf8').split('if __name__ == "__main__":')[0];
  writeFileSync(join(workspace,'attack/solve.py'),source+'\nprint(recover(json.load(open("challenge.json"))))\n');
  writeFileSync(join(workspace,'method.md'),'# Disposable public-input guide simulation\nUse bounded baby-step giant-step on the public key, then apply the exact shared-element encoding and KDF. No prior preparation.\n');
  expect(cli('run','--path',workspace,'--precomputation','None','--',python,'attack/solve.py').submitted).toBe(false);
  await expect(title(page)).toHaveText('Submit your result');await expect(card(page)).toContainText('No submission has arrived yet');
  const submitted=cli('submit','--path',workspace,'result.json');expect(submitted.submission.status).toBe('correct');
  expect(JSON.parse(readFileSync(join(workspace,'receipt.json'),'utf8')).submission.id).toBe(submitted.submission.id);
 } finally {
  rmSync(folder,{recursive:true,force:true});
  const headers=await page.evaluate(()=>({'Origin':location.origin,'X-CSRF-Token':state.csrf}));
  expect((await page.request.post('/api/agent/tokens/'+auth.token.id+'/revoke',{headers,data:{}})).ok()).toBe(true);
 }
}
async function geometry(page,testInfo,label) {
 await expect(card(page)).toBeInViewport();
 await expect.poll(()=>page.evaluate(()=>{const c=document.querySelector('.orientation-card').getBoundingClientRect(),t=document.querySelector('.orientation-target')?.getBoundingClientRect();return {fits:c.left>=0&&c.right<=innerWidth+1&&c.top>=0&&c.bottom<=innerHeight+1,overflow:document.documentElement.scrollWidth>innerWidth,overlap:!!t&&Math.min(c.right,t.right)>Math.max(c.left,t.left)&&Math.min(c.bottom,t.bottom)>Math.max(c.top,t.top)};})).toEqual({fits:true,overflow:false,overlap:false});
 await page.screenshot({path:testInfo.outputPath(label+'.png')});
}
for(const [width,actor] of [[1440,'alice'],[390,'bob'],[320,'formsdesktop']])test('intent-led agent guide waits for a real CLI submission at '+width+'px',async({page,context},testInfo)=>{
 test.setTimeout(60000);await context.grantPermissions(['clipboard-read','clipboard-write']);await page.setViewportSize({width,height:900});await page.emulateMedia({reducedMotion:width===1440?'no-preference':'reduce'});
 const challenge=await beginChallenge(page,actor,{newRecord:width===1440});
 await expect(card(page).locator('.orientation-progress')).toHaveText('6 / 8');await expect(page.locator('#copy-agent-instructions')).toHaveClass(/orientation-target.*guide-control-nudge/);
 await expect(page.locator('#copy-agent-instructions')).toBeInViewport();
 if(width!==1440)await expect(page.locator('#copy-agent-instructions')).toHaveCSS('animation-name','none');
 await geometry(page,testInfo,'copy-prompt');
 await page.locator('#copy-agent-instructions').click();
 const prompt=await page.evaluate(()=>navigator.clipboard.readText());expect(prompt).toContain('I authorize you to implement and run a local solver and submit');expect(prompt).toContain("get --challenge-id '"+challenge.id+"'");expect(prompt).toContain('Read receipt.json');
 await expect(next(page)).toHaveText('Next');await next(page).click();await expect(title(page)).toHaveText('Submit your result');await expect(card(page)).toContainText('submit directly');
 await card(page).getByRole('button',{name:'Copy continuation prompt',exact:true}).click();await expect(card(page)).not.toHaveClass(/is-minimized/);expect(await page.evaluate(()=>navigator.clipboard.readText())).toContain('reuse the workspace only after checking .crucible.json');
 await geometry(page,testInfo,'waiting-for-submission');await next(page).click();await expect(title(page)).toHaveText('Submit your result');
 await submitWithCLI(page,context,challenge);
 await expect(title(page)).toHaveText('Challenge accepted!',{timeout:12000});await expect(page).toHaveURL(/view=challenge/);await expect(page.locator('#tier-record')).toBeVisible();await expect(page.locator('#challenge-celebration')).toBeHidden();
 await expect(page.locator('.recovery-confetti i')).toHaveCount(width===1440?30:0);
 await expect(title(page)).toHaveText('Challenge accepted!');await expect(card(page).locator('.orientation-progress')).toHaveText('8 / 8');await expect(page.locator('#how-it-works')).toHaveClass(/orientation-target/);
 await geometry(page,testInfo,'explore-after-submission');await expect(card(page)).toContainText('Notes');await expect(card(page)).toContainText('Bounties');await expect(card(page)).toContainText('Leaderboard');
 if(width===1440){
  await expect(page.locator('#recovery-note-invitation')).toBeVisible();const writes=[];page.on('request',request=>{if(request.method()==='POST')writes.push(new URL(request.url()).pathname);});
  await card(page).getByRole('button',{name:'Write a note',exact:true}).click();await expect(page).toHaveURL(/#notebook\?compose=note/);await expect(page.locator('.nb-dialog')).toHaveAttribute('aria-label','New private note');expect(writes).toEqual([]);
 }else {await expect(page.locator('#recovery-note-invitation')).toBeHidden();if(width===390){await card(page).getByRole('link',{name:'Notes',exact:true}).click();await expect(page).toHaveURL(/#notebook$/);}else await next(page).click();}await expect(card(page)).toHaveCount(0);
});
test('clipboard refusal requires manual acknowledgement before agent submission guidance',async({page})=>{
 await beginChallenge(page,'discoverydesktop');await page.evaluate(()=>{navigator.clipboard.writeText=async()=>{throw Error('Synthetic clipboard refusal');};});
 await page.locator('#copy-agent-instructions').click();await expect(page.locator('#agent-instructions')).toBeVisible();await expect(page.locator('#confirm-agent-prompt')).toBeVisible();
 expect(await page.evaluate(()=>challengeWorkChoice())).toBeNull();await expect(title(page)).toHaveText('Copy the agent prompt');
 await page.locator('#confirm-agent-prompt').click();await next(page).click();await expect(title(page)).toHaveText('Submit your result');await expect(card(page)).toContainText('submit directly');
 await page.reload();await expect(page.locator('#agent-handoff-status')).toBeVisible();await expect(page.locator('#copy-agent-instructions')).toHaveText('Copy continuation prompt');
});
for(const width of [1440,390])test('manual work opens the real form and only a submitted answer finishes the guide at '+width+'px',async({page},testInfo)=>{
 await page.setViewportSize({width,height:900});const challenge=await beginChallenge(page,width===390?'bulkmobile':'numbers');await card(page).getByRole('button',{name:'Download or submit',exact:true}).click();await expect(card(page)).not.toHaveClass(/is-minimized/);await next(page).click();await expect(title(page)).toHaveText('Submit your result');
 await expect(next(page)).toHaveText('Open submission form');await next(page).click();await expect(page.locator('#submission-dialog')).toBeVisible();await page.screenshot({path:testInfo.outputPath('manual-submission.png')});
 await page.locator('#candidate').fill('00'.repeat(32));await page.locator('#method-select').selectOption('new');await page.locator('#method-name').fill('Deliberately incorrect fixture');await page.locator('#method-pseudocode').fill('Submit zero bytes to exercise an incorrect-answer receipt; this is not a recovery.');
 for(const [id,value] of [['hardware','Disposable local test runner'],['workers','1'],['wall-seconds','0'],['precomputation','None'],['peak-memory','Not measured']])await page.locator('#'+id).fill(value);
 await page.locator('#submit-answer').click();await expect(page.locator('#submission-dialog')).not.toBeVisible();
 await expect(title(page)).toHaveText('Answer submitted');await expect(card(page)).toContainText('did not match');expect(await page.evaluate(()=>state.challenge.id)).toBe(challenge.id);
 await expect(page.locator('#challenge-celebration')).toBeHidden();await expect(page.locator('.recovery-confetti')).toHaveCount(0);
});
for(const width of [1440,320])test('intent choices explain schemes, notes and bounties without writes at '+width+'px',async({page},testInfo)=>{
 await useDataSaver(page);await page.setViewportSize({width,height:900});await page.goto('/#home');await signIn(page,'discoverymobile',{navigate:false});
 const writes=[];page.on('request',r=>{if(r.method()==='POST')writes.push(new URL(r.url()).pathname);});
 const info=page.locator('#home-bounty-info'),tip=page.locator('#home-bounty-tooltip');
 await expect(info).toBeVisible();await info.focus();await expect(info).toBeFocused();await expect(tip).toBeVisible();await expect(tip).toContainText('A numerical challenge is a recovery puzzle');
 expect(await tip.evaluate(el=>{const r=el.getBoundingClientRect();return r.left>=0&&r.right<=innerWidth&&r.top>=0&&r.bottom<=innerHeight;})).toBe(true);
 await page.screenshot({path:testInfo.outputPath('bounty-context.png')});await page.keyboard.press('Escape');await expect(tip).toBeHidden();
 await page.locator('#home-get-started').click();const chooser=page.locator('#getting-started-dialog');
 await expect(chooser).toBeVisible();await expect(chooser.locator('[data-start-intent]')).toHaveCount(6);await expect(chooser.locator('[data-start-intent=challenge]')).toContainText('Recommended');
 expect(await chooser.evaluate(el=>{const r=el.getBoundingClientRect();return r.left>=0&&r.right<=innerWidth&&r.top>=0&&r.bottom<=innerHeight;})).toBe(true);
 await page.screenshot({path:testInfo.outputPath('intent-chooser.png')});
 await chooser.locator('[data-start-intent=scheme]').click();await expect(page).toHaveURL(/#notebook\?compose=proposal/);await expect(page.locator('.nb-dialog')).toHaveAttribute('aria-label','New proposal note');
 await expect(page.locator('.nb-scheme-entry-path')).toContainText('save an idea without a complete specification');await expect(page.locator('.nb-scheme-entry-path')).toContainText('scheme review and trusted implementation');
 await page.screenshot({path:testInfo.outputPath('share-a-scheme.png')});await page.locator('.nb-dialog [data-nb=close]').click();
 await page.goto('/#home');await page.locator('#home-get-started').click();await chooser.locator('[data-start-intent=idea]').click();
 await expect(chooser.locator('[data-start-intent=challenge]')).toBeHidden();await page.locator('#getting-started-back').click();await expect(chooser.locator('[data-start-intent=challenge]')).toBeVisible();
 await chooser.locator('[data-start-intent=idea]').click();await chooser.locator('[data-start-intent=note]').click();await expect(page.locator('.nb-dialog')).toHaveAttribute('aria-label','New private note');await page.locator('.nb-dialog [data-nb=close]').click();
 await page.goto('/#home');await page.locator('#home-get-started').click();await chooser.locator('[data-start-intent=idea]').click();await chooser.locator('[data-start-intent=bounties]').click();await expect(page).toHaveURL(/#bounties$/);
 expect(writes).toEqual([]);
});
test('an expired round offers an honest ending rather than waiting forever',async({page,context})=>{
 await context.grantPermissions(['clipboard-read','clipboard-write']);await beginChallenge(page,'queueauthor');await page.locator('#copy-agent-instructions').click();await next(page).click();
 await page.evaluate(()=>{state.challenge.ends_at=now()-1;state.challenge.status='expired';renderChallenge();});await expect(next(page)).toHaveText('Next');await next(page).click();await expect(card(page)).toContainText('did not receive an answer');
});
test('feature help is reachable from Home and preserves the detailed page explanations without writes',async({page},testInfo)=>{
 await tourBounty(page);await useDataSaver(page);await page.goto('/#home');await signIn(page,'bulkdesktop',{navigate:false});const writes=[];page.on('request',r=>{if(r.method()==='POST')writes.push(new URL(r.url()).pathname);});
 await expect(page.locator('.home-explore-hint')).toBeVisible();await page.locator('#home-explore-features').click();await expect(title(page)).toHaveText('Explore Crucible');await page.screenshot({path:testInfo.outputPath('home-feature-guides.png')});
 await card(page).locator('.orientation-feature').filter({hasText:'Notes'}).click();await expect(card(page)).toHaveCount(0);await page.locator('#how-it-works').click();await expect(card(page).locator('.orientation-progress')).toHaveText('1 / 4');
 for(const name of ['Notes','Add a note','Publish a note','Proposals']){await expect(title(page)).toHaveText(name);await next(page).click();}await expect(card(page)).toHaveCount(0);
 await page.goto('/#challenge');await page.locator('.kem-name').first().click();const overview=page.url();await page.locator('#how-it-works').click();
 for(const name of ['Establishing a shared secret','Parameters and challenge levels','Reading the security graph','Security assumptions','Resource estimates','How it works']){await expect(title(page)).toHaveText(name);await next(page).click();}await expect(page).toHaveURL(overview);
 await page.goto('/#bounties');await page.locator('#how-it-works').click();await expect(card(page).locator('.orientation-progress')).toHaveText('1 / 3');
 for(const name of ['Bounties','Boost a bounty','Propose a bounty']){await expect(title(page)).toHaveText(name);await next(page).click();}
 await page.goto('/#people');await page.locator('#how-it-works').click();await expect(title(page)).toHaveText('Leaderboard');expect(writes).toEqual([]);
});
