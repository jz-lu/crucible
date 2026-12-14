const {readFileSync} = require('node:fs');
const {resolve} = require('node:path');
const {execFileSync} = require('node:child_process');
const {test, expect, signIn, useDataSaver, accountAction, holdResponse} = require('./helpers.cjs');

// These are real submissions to the isolated, disposable browser server.
// The recovery solver sees only the public download. All prose explicitly
// identifies synthetic test data; no hosted research or accounts are used.
async function startChallenge(page, actor, approach) {
  await useDataSaver(page); await page.goto('/#home'); await signIn(page, actor, {navigate:false});
  if (approach === 'manual') {
    await page.goto('/#challenge/teaching-dh-kem/4?profile=dh-22&view=challenge');
    await page.locator('#issue-button').click();
    await expect(page.locator('#challenge-active')).toBeVisible();
    await expect(page.locator('#manual-tools')).toBeVisible();
    return;
  }
  await page.goto('/#challenge'); await expect(page.locator('.kem-name')).not.toHaveCount(0);
  await page.evaluate(() => {
    const scheme = state.schemes.find(item => item.id === 'teaching-dh-kem');
    askChallengeGuide(document.querySelector('#catalogue-title'), scheme, orderedProfiles(scheme)[0]);
  });
  await page.locator('#challenge-start-guided').click();
  await page.waitForFunction(() => !state.challengeLoading);
  await expect(page.locator('#live-guide-title')).toHaveText('Let’s try a challenge.');
  await page.locator('#participation-guide .button-primary').click();
  await expect(page.locator('#live-guide-title')).toHaveText('Connect your agent.');
}
function recover(publicJSON) {
  return execFileSync(process.env.CRUCIBLE_BROWSER_PYTHON || 'python', ['-B','-c',
    'import json,sys; from scripts.solve_teaching_frontier import recover; print(recover(json.load(sys.stdin)))'],
    {cwd:resolve(__dirname,'../..'),input:publicJSON,encoding:'utf8',timeout:15000}).trim();
}
async function startContribution(page, kind, actor = 'alice') {
  await useDataSaver(page); await page.goto('/#home'); await signIn(page, actor, {navigate:false});
  await page.goto('/#home?guide=tour'); await page.locator('[data-contribution="' + kind + '"]').click();
  if(kind==='note'||kind==='scheme')await page.locator('#participation-guide .button-primary').click();
}
async function writeNote(page, title) {
  const dialog=page.locator('[data-nb="dialog"]:visible'); await expect(dialog).toBeVisible();
  for(const [name,value] of [['title',title],['body','This synthetic note checks the real save and submission workflow. It establishes no mathematical result.']])
    await dialog.locator('[name="'+name+'"]').fill(value);
  await expect(page.locator('#live-guide-title')).toHaveText('Save your private draft.');
  const saved=page.waitForResponse(r=>r.request().method()==='POST'&&new URL(r.url()).pathname==='/api/notebook/notes');
  await page.locator('[data-guide-action="save-note"]').click();const response=await saved;expect(response.status()).toBe(200);
  return (await response.json()).note;
}
async function publishNote(page) {
  await expect(page.locator('#live-guide-title')).toHaveText('Submit your saved note.');
  await page.locator('#participation-guide .button-primary').click();
  await expect(page.locator('.nb-publication-request')).toBeVisible();
  const dialog=page.locator('[data-nb="dialog"]:visible');
  for(const box of await dialog.getByRole('checkbox').all()) if(await box.isVisible())await box.check();
  const sent=page.waitForResponse(r=>r.request().method()==='POST'&&new URL(r.url()).pathname.endsWith('/publication-requests'));
  await expect(page.locator('#participation-guide .button-primary')).toHaveText('Send publish request');
  await page.locator('#participation-guide .button-primary').click();const response=await sent;expect(response.status()).toBe(200);return response.json();
}
for(const width of [1440,390]) test('the manual tools record a verified recovery and durable activity at '+width+'px',async({page},testInfo)=>{
  await page.setViewportSize({width,height:1000});
  await startChallenge(page,width===1440?'queueauthor':'bob','manual');
  const download=page.waitForEvent('download'); await page.locator('#download-button').click();
  const candidate=recover(readFileSync(await(await download).path(),'utf8')); expect(candidate).toMatch(/^[a-f0-9]{64}$/);
  await page.reload(); await expect(page.locator('#manual-tools')).toBeVisible();
  await page.locator('#open-submission').click(); await expect(page.locator('#submission-dialog')).toBeVisible();
  for(const [id,value] of [
    ['candidate',candidate], ['method-name','Synthetic public-input recovery '+width],
    ['method-pseudocode','Baby-step giant-step on the downloaded toy DH inputs, followed by the published transcript KDF. Disposable UI verification.'],
    ['hardware','Disposable CI runner'], ['workers','1'], ['wall-seconds','1'],
    ['precomputation','None'], ['peak-memory','Not measured']
  ]) await page.locator('#'+id).fill(value);
  await page.screenshot({path:testInfo.outputPath('manual-review-'+width+'.png'),fullPage:true});
  const submitted=page.waitForResponse(r=>new URL(r.url()).pathname.endsWith('/submit')&&r.request().method()==='POST');
  const balance=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/me/points');
  await page.locator('#submit-answer').click(); const response=await submitted,body=await response.json();
  expect(response.status()).toBe(200); expect(body.submission.status).toBe('correct'); expect(JSON.stringify(body)).not.toContain(candidate);
  await expect(page).toHaveURL(/view=leaderboard$/);await expect(page.locator('#panel-leaderboard')).toBeVisible();
  const scoreResponse=await balance; expect(scoreResponse.ok()).toBe(true);
  const score=(await scoreResponse.json()).account_points;
  await expect(page.locator('#account-points-value')).toHaveText(score.points.toLocaleString('en-US'));
  await accountAction(page,'#history-button');
  const record=page.locator('#history-content [data-activity-id="'+body.submission.id+'"]');
  await expect(record).toContainText('Recovered');
  await record.locator('[data-submission-id]').click();
  await expect(page.locator('#recovery-title')).toHaveText('Synthetic public-input recovery '+width);
  await expect(page.locator('#recovery-content')).toContainText('Not measured');
  await expect(page.locator('#recovery-content')).not.toContainText(candidate);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth)).toBe(false);
});

test('the agent guide notices a real result submitted by a separate worker',async({page,context})=>{
  await context.grantPermissions(['clipboard-read','clipboard-write']);
  await startChallenge(page,'alice','agent');
  await page.locator('#participation-guide .guide-next').click();await expect(page.locator('#participation-guide')).toBeHidden();
  expect(await page.evaluate(()=>navigator.clipboard.readText())).toContain('get --challenge-id');
  const downloaded=await page.request.get(await page.locator('#download-button').getAttribute('href'));expect(downloaded.ok()).toBe(true);
  const publicJSON=await downloaded.text(),challenge=JSON.parse(publicJSON).challenge,candidate=recover(publicJSON);
  const csrf=await page.evaluate(()=>state.csrf),origin=new URL(page.url()).origin,headers={'Origin':origin,'X-CSRF-Token':csrf};
  const method=await page.request.post('/api/methods',{headers,data:{name:'Synthetic separate worker',pseudocode:'Public-input toy DH solver; disposable guide-poll verification.'}});
  expect(method.ok()).toBe(true);const methodId=(await method.json()).method.id;
  const response=await page.request.post('/api/challenges/'+challenge.id+'/submit',{headers,data:{candidate,method_id:methodId,
    compute:{hardware:'Disposable CI runner',workers:1,wall_seconds:1,precomputation:'None',peak_memory:'Not measured'},idempotency_key:crypto.randomUUID()}});
  expect(response.ok()).toBe(true);expect((await response.json()).submission.status).toBe('correct');
  await expect(page).toHaveURL(/view=leaderboard$/,{timeout:15000});await expect(page.locator('#panel-leaderboard')).toBeVisible();
  await expect(page.locator('#participation-guide')).toBeHidden();
});

for(const width of [1440,390])test('the note guide keeps a press across editor loading at '+width+'px',async({page})=>{
  await page.setViewportSize({width,height:1000});
  await useDataSaver(page);
  const notebook=await holdResponse(page,url=>url.pathname==='/notebook/notebook.js');
  try {
    await page.goto('/#home');
    await signIn(page,'alice',{navigate:false});
    const writes=[];
    page.on('request',request=>{if(request.method()==='POST')writes.push(new URL(request.url()).pathname);});
    await page.goto('/#home?guide=tour');
    await page.locator('[data-contribution="note"]').click();
    await notebook.arrived;
    const action=page.locator('#participation-guide .button-primary');
    await expect(action).toHaveText('Open the editor');
    await expect(action).toBeVisible();
    const box=await action.boundingBox();
    await page.mouse.move(box.x+box.width/2,box.y+box.height/2);
    await page.mouse.down();
    notebook.release();
    await notebook.delivered;
    await expect(page.locator('#notebook-workspace [data-nb="new"].guide-target')).toBeEnabled();
    await page.mouse.up();
    await expect(page.locator('#notebook-workspace [data-nb="dialog"]:visible')).toHaveCount(1);
    await expect(page.locator('#live-guide-title')).toHaveText('Give your idea a title.');
    expect(writes).toEqual([]);
  } finally {
    notebook.release();
    await notebook.delivered;
    await notebook.remove();
  }
});

for(const width of [1440,390])test('the note guide follows a real private save through publication submission at '+width+'px',async({page},testInfo)=>{
  await page.setViewportSize({width,height:1000});await startContribution(page,'note');
  const note=await writeNote(page,'Synthetic guided note '+width);expect(note.publication_status).toBe('private');
  await expect(page.locator('#participation-guide')).not.toContainText('Submission recorded');
  const result=await publishNote(page);expect(result.note.id).toBe(note.id);
  await expect(page.locator('#live-guide-title')).toHaveText('Publication request recorded.');
  await page.screenshot({path:testInfo.outputPath('note-submitted-'+width+'.png'),fullPage:true});
  expect(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth)).toBe(false);
});

for(const next of ['continue','close','leave'])test('a cold proposal guide waits for its own editor: '+next,async({page})=>{
  await useDataSaver(page);
  const metadata=await holdResponse(page,url=>url.pathname==='/api/schemes' && url.searchParams.get('projection')==='navigation');
  try {
    await page.goto('/#home');await signIn(page,'formsdesktop',{navigate:false});
    const writes=[];page.on('request',request=>{if(request.method()==='POST')writes.push(new URL(request.url()).pathname);});
    await page.goto('/#home?guide=tour');await page.locator('[data-contribution="scheme"]').click();await metadata.arrived;
    const action=page.locator('#participation-guide .button-primary');
    await expect(page).toHaveURL(/#propose$/);await expect(action).toHaveText('Open the editor');await expect(action).toBeDisabled();
    await action.evaluate(button=>button.click());await expect(page).toHaveURL(/#propose$/);
    await expect(page.locator('[data-nb="dialog"]:visible')).toHaveCount(0);
    if(next==='close')await page.locator('#participation-guide .guide-close').click();
    if(next==='leave')await page.locator('#nav-about').click();
    metadata.release();await metadata.delivered;
    if(next==='continue'){
      await expect(page.locator('#proposal-workspace')).toBeVisible();await expect(action).toBeEnabled();await action.click();
      await expect(page.locator('#proposal-note-editor [data-nb="dialog"]')).toBeVisible();await expect(page).toHaveURL(/#propose$/);
    }else{
      await expect(page.locator(next==='close'?'#proposal-workspace':'#about-workspace')).toBeVisible();
      await expect(page.locator('[data-nb="dialog"]:visible')).toHaveCount(0);
      if(next==='close')await expect(page.locator('#participation-guide')).toBeHidden();
    }
    expect(writes).toEqual([]);
  }finally{metadata.release();await metadata.delivered;await metadata.remove();}
});

test('the scheme guide records one exact submission and waits for publication before review',async({page,browser,baseURL})=>{
  await startContribution(page,'scheme','formsdesktop');const dialog=page.locator('[data-nb="dialog"]:visible');
  const specification=execFileSync(process.env.CRUCIBLE_BROWSER_PYTHON||'python',['-B','-c',
    'import sys,json; sys.path.insert(0,"tests"); from crucible.protocol_specs import builtin_spec; from proposal_fixtures import correctness_review_spec,tier_design; s=builtin_spec("teaching-dh-kem","4"); s["tier_design"]=tier_design(); s=correctness_review_spec(s); s["name"]="Synthetic guided proposal"; print(json.dumps(s))'],
    {cwd:resolve(__dirname,'../..'),encoding:'utf8'});
  await dialog.locator('[name="title"]').fill('Synthetic guided proposal');await dialog.locator('[name="body"]').fill('This fixture reuses the registered toy DH specification to exercise review intake.');
  await expect(page.locator('#live-guide-title')).toHaveText('Attach your scheme specification.');
  await dialog.locator('[name="kem-specification"]').setInputFiles({name:'synthetic-proposal.json',mimeType:'application/json',buffer:Buffer.from(specification)});
  await expect(page.locator('#live-guide-title')).toHaveText('Complete this citation.');
  for(const input of await dialog.locator('.nb-citation-row [aria-required="true"]').all()) {
    if(!(await input.inputValue()).trim())await input.fill('Reference retained from the registered fixture specification; no independent verification is claimed by this synthetic test.');
  }
  for(const input of await dialog.locator('.nb-citation-row input[name$="-url"]').all()) {
    const value=await input.inputValue();if(value.startsWith('/api/protocol/source?'))await input.fill(new URL(value,page.url()).href);
  }
  await expect(page.locator('#live-guide-title')).toHaveText('Save your private draft.');
  const saved=page.waitForResponse(r=>r.request().method()==='POST'&&new URL(r.url()).pathname==='/api/notebook/notes');
  const opening=await holdResponse(page,url=>/^\/api\/notebook\/notes\/[0-9a-f-]{36}$/.test(url.pathname));
  let note;
  try {
    await page.locator('#participation-guide .button-primary').click();note=(await(await saved).json()).note;
    await expect(page).toHaveURL(/#propose$/);
    await expect(page.locator('#proposal-list')).toContainText(note.revisions.at(-1).content.title);
    await expect(page.locator('#live-guide-title')).toHaveText('Publish and submit your proposal.');
    await page.locator('#participation-guide .button-primary').click();
    await opening.arrived;
    await expect(page.locator('#participation-guide .button-primary')).toBeDisabled();
  } finally {opening.release();await opening.delivered;await opening.remove();}
  await expect(page.locator('#participation-guide .button-primary')).toBeEnabled();
  await expect(page.locator('#live-guide-title')).toHaveText('Publish and submit your proposal.');await page.locator('#participation-guide .button-primary').click();
  await expect(page.locator('#live-guide-title')).toHaveText('Publish and submit this proposal.');await expect(page.locator('#participation-guide .button-primary')).toBeEnabled();
  const submitted=page.waitForResponse(r=>r.request().method()==='POST'&&new URL(r.url()).pathname.endsWith('/publish-and-submit'));
  await page.locator('#participation-guide .button-primary').click();const response=await submitted,body=await response.json();
  expect(response.status()).toBe(200);expect(body.note).toMatchObject({id:note.id,revision:note.revision});
  const pinned=body.note.revisions.find(row=>row.revision===note.revision);
  expect(pinned.scheme_review.id).toBeTruthy();expect(pinned.requests[0].review_available).toBe(false);
  await expect(page.locator('#live-guide-title')).toHaveText('Publication and submission requested.');
  await expect(page.locator('#participation-guide')).toContainText('Publication screening comes first.');
  const context=await browser.newContext({baseURL});
  await context.route('**/*',route=>new URL(route.request().url()).origin===new URL(baseURL).origin?route.continue():route.abort());
  try {
    const reviewer=await context.newPage();await signIn(reviewer,'queuereviewer');
    await reviewer.evaluate(async note=>api('/api/notebook/notes/'+note.id+'/publication-reviews',{
      revision:note.revision,content_sha256:note.content_sha256,idempotency_key:crypto.randomUUID(),
      decision:'approved',reason:'Synthetic publication for the guided submission test.'}),note);
    await page.reload();
    const fresh=await page.evaluate(async id=>(await api('/api/notebook/notes/'+id)).note,note.id);
    const reviewed=fresh.revisions.find(row=>row.revision===note.revision);
    expect(reviewed.scheme_review.id).toBe(pinned.scheme_review.id);expect(reviewed.requests[0].review_available).toBe(true);
    await expect(page.locator('#live-guide-title')).toHaveText('Scheme review submission recorded.');
  } finally {await context.close();}
});
