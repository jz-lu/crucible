const {readFileSync} = require('node:fs');
const {resolve} = require('node:path');
const {execFileSync} = require('node:child_process');
const {test,expect,signIn,navigationAction,holdResponse,useDataSaver} = require('./helpers.cjs');

test('finishing a cold scheme overview preserves an opened mobile navigation menu',async({page})=>{
  await page.setViewportSize({width:390,height:900});await useDataSaver(page);
  await page.goto('/#home');await signIn(page,'bulkdesktop',{navigate:false});
  const release=await holdResponse(page,url=>url.pathname==='/api/schemes' && url.searchParams.get('projection')==='release' && url.searchParams.get('scheme_id')==='frodokem');
  try {
    await page.locator('#home-get-started').click();
    const card=page.locator('.orientation-card');
    await card.locator('.orientation-sections').selectOption('scheme');await release.arrived;
    await card.getByRole('button',{name:'Hide guide',exact:true}).click();
    await page.locator('#primary-nav-toggle').click();
    await expect(page.locator('#primary-nav-toggle')).toHaveAttribute('aria-expanded','true');
    await page.locator('#nav-notebook').focus();
    release.release();await release.delivered;
    await expect(page.locator('#overview-title')).toHaveText('FrodoKEM');
    await expect(page.locator('#primary-nav-toggle')).toHaveAttribute('aria-expanded','true');
    await expect(page.locator('#nav-notebook')).toBeFocused();
    await page.keyboard.press('Enter');await expect(page).toHaveURL(/#notebook$/);
  } finally { release.release();await release.remove(); }
});

for (const width of [1440,390]) test('page help restarts locally, supports keys and lets its box move at '+width+'px',async({page})=>{
  await page.setViewportSize({width,height:900});await page.emulateMedia({reducedMotion:'reduce'});
  await page.goto('/#home');await signIn(page,'bulkdesktop',{navigate:false});
  await page.locator('#home-get-started').click();
  const card=page.locator('.orientation-card'),title=card.locator('.orientation-title');
  await card.locator('.orientation-sections').selectOption('scheme');await expect(title).toHaveText('Establishing a shared secret');
  await card.getByRole('button',{name:'Hide guide',exact:true}).click();
  await navigationAction(page,'#nav-notebook');await page.locator('#how-it-works').click();
  await expect(title).toHaveText('Notes');await expect(page).toHaveURL(/#notebook$/);
  await title.focus();await page.keyboard.press('ArrowRight');await expect(title).toHaveText('Add a note');
  await page.keyboard.press('ArrowLeft');await expect(title).toHaveText('Notes');
  await expect(card.getByRole('button',{name:'Move guide',exact:true})).toHaveCount(0);
  const before=await card.boundingBox(),text=await card.locator('.orientation-body p').first().boundingBox();
  const delta=before.y<450?44:-44,start={x:text.x+18,y:text.y+15};
  await page.mouse.move(start.x,start.y);await page.mouse.down();await page.mouse.move(start.x,start.y+delta,{steps:5});await page.mouse.up();
  await expect(title).toHaveText('Notes');
  await expect.poll(async()=>Math.abs((await card.boundingBox()).y-before.y)).toBeGreaterThan(30);
  // Native buttons still activate; their pointer events must not start a drag.
  await card.locator('.guide-next').click();await expect(title).toHaveText('Add a note');
  await card.getByRole('button',{name:'Exit guide',exact:true}).click();
});

test('a submitted agent handoff opens its Record tab while the user is on Notes',async({page,context})=>{
  await context.grantPermissions(['clipboard-read','clipboard-write']);
  await page.goto('/#home');await signIn(page,'bulkdesktop',{navigate:false});
  await page.goto('/#challenge/teaching-dh-kem/4?profile=dh-20&view=challenge');
  await page.locator('#issue-button').click();await expect(page.locator('#challenge-active')).toBeVisible();
  await expect(page.locator('#challenge-agent-workflow')).toContainText('Work and submit with an agent');
  await expect(page.locator('#manual-tools')).toContainText('Work and submit manually');
  await page.locator('#copy-challenge-agent').click();
  await expect(page.locator('#copy-challenge-agent')).toHaveText('Copied');
  await expect(page.locator('#agent-instructions')).toBeHidden();
  const prompt=await page.evaluate(()=>navigator.clipboard.readText());expect(prompt).toContain('Read receipt.json');
  await expect(page.locator('#manual-tools')).toBeVisible();
  const downloaded=page.waitForEvent('download');await page.locator('#download-button').click();
  const raw=readFileSync(await(await downloaded).path(),'utf8');const challengeId=JSON.parse(raw).challenge.id;
  const candidate=execFileSync(process.env.CRUCIBLE_BROWSER_PYTHON||'python',['-B','-c','import json,sys; from scripts.solve_teaching_frontier import recover; print(recover(json.load(sys.stdin)))'],{cwd:resolve(__dirname,'../..'),input:raw,encoding:'utf8',timeout:15000}).trim();
  await page.locator('#site-brand').click();await page.locator('#home-get-started').click();
  const card=page.locator('.orientation-card');await card.locator('.orientation-sections').selectOption('notes');
  // A separate client can submit without calling the UI's API helper or notifying it.
  const result=await page.evaluate(async({challengeId,candidate})=>{
    const headers={'Content-Type':'application/json','X-CSRF-Token':state.csrf};
    const method=await(await fetch('/api/methods',{method:'POST',headers,body:JSON.stringify({name:'Synthetic external recovery',pseudocode:'Baby-step giant-step on the downloaded toy public DH instance.'})})).json();
    const response=await fetch('/api/challenges/'+challengeId+'/submit',{method:'POST',headers,body:JSON.stringify({candidate,method_id:method.method.id,idempotency_key:crypto.randomUUID(),compute:{hardware:'Disposable browser fixture',workers:1,wall_seconds:1,precomputation:'None',peak_memory:'Not measured',notes:'Synthetic UI check, not a benchmark.'}})});
    return {status:response.status,body:await response.json()};
  },{challengeId,candidate});
  expect(result.status).toBe(200);expect(result.body.submission.status).toBe('correct');
  await expect(page.locator('#challenge-celebration')).toBeVisible();await expect(page.locator('#challenge-celebration')).toContainText('Congratulations');
  await expect(page).toHaveURL(/#challenge\/finite-field-dh\/4\?profile=dh-20&view=leaderboard$/);await expect(page.locator('#panel-leaderboard')).toBeVisible();await expect(page.locator('#tier-record')).toHaveAttribute('data-state','solved');
  // The portable old DH release is unscored. A correct answer alone cannot animate points.
  await expect(page.locator('#account-points-value')).toHaveText('0');await expect(page.locator('.points-increase')).toHaveCount(0);
});

for(const [width,actor,level,correct] of [[1440,'alice',22,true],[390,'bob',23,false]])test('a manual submission opens the exact Record tab at '+width+'px',async({page})=>{
  await page.setViewportSize({width,height:1000});await signIn(page,actor);
  await page.goto('/#challenge/teaching-dh-kem/4?profile=dh-'+level+'&view=challenge');
  await page.locator('#issue-button').click();await expect(page.locator('#challenge-active')).toBeVisible();
  const id=await page.evaluate(()=>state.challenge.id),downloaded=await page.request.get('/api/challenges/'+id+'/download');
  expect(downloaded.ok()).toBe(true);
  let candidate=execFileSync(process.env.CRUCIBLE_BROWSER_PYTHON||'python',['-B','-c','import json,sys; from scripts.solve_teaching_frontier import recover; print(recover(json.load(sys.stdin)))'],{cwd:resolve(__dirname,'../..'),input:await downloaded.text(),encoding:'utf8',timeout:15000}).trim();
  if(!correct)candidate=(parseInt(candidate[0],16)^1).toString(16)+candidate.slice(1);
  await page.locator('#open-submission').click();const dialog=page.locator('#submission-dialog');await expect(dialog).toBeVisible();
  await page.locator('#candidate').fill(candidate);await page.locator('#method-select').selectOption('new');
  for(const [field,value] of Object.entries({'method-name':'Synthetic manual recovery '+width,'method-pseudocode':'Use the local public-input teaching BSGS solver. UI integration test only.',hardware:'Disposable local browser fixture',workers:'1','wall-seconds':'1',precomputation:'None','peak-memory':'Not measured','ai-model':'None'}))await page.locator('#'+field).fill(value);
  await page.locator('#submit-answer').click();await expect(dialog).toBeHidden();
  await expect(page).toHaveURL(new RegExp('#challenge/finite-field-dh/4\\?profile=dh-'+level+'&view=leaderboard$'));
  await expect(page.locator('#tab-leaderboard')).toHaveAttribute('aria-selected','true');
  await expect(page.locator('#tier-record')).toHaveAttribute('data-state',correct?'solved':'unsolved');
});

test('the header animates one confirmed points increase without replay on a matching refresh',async({page})=>{
  let points=0;
  await page.route('**/api/me/points',async route=>{
    const response=await route.fetch(),body=await response.json();body.account_points.points=points;await route.fulfill({response,json:body});
  });
  await page.goto('/#home');await signIn(page,'bulkmobile',{navigate:false});
  await expect(page.locator('#account-points-value')).toHaveText('0');await expect(page.locator('.points-increase')).toHaveCount(0);
  points=100;await page.evaluate(()=>loadAccountPoints({refresh:true}));
  await expect(page.locator('#account-points-value')).toHaveText('100');await expect(page.locator('.points-increase')).toHaveText('+100');
  await expect(page.locator('.points-increase')).toHaveCount(0);
  await page.evaluate(()=>loadAccountPoints({refresh:true}));await expect(page.locator('.points-increase')).toHaveCount(0);
});
