const {test, expect, signIn, useDataSaver} = require('./helpers.cjs');

for (const [width, actor] of [[1440,'formsdesktop'],[390,'formsmobile']]) test(`ordinary note editing, publication and retraction preserve content at ${width}px`, async ({page},testInfo) => {
  await page.setViewportSize({width,height:900}); await useDataSaver(page); await signIn(page,actor);
  const root=page.locator('#notebook-workspace'), dialog=root.locator('dialog[data-nb="dialog"]');
  const title='A disposable participant journey '+width;
  const body='## A working question\n\nCan a simple note remain easy to read and revise?\n\n## Evidence\n\nThis is a local interface check, not a research result.';
  await root.getByRole('button',{name:'New note',exact:true}).click();
  await dialog.getByLabel('Title',{exact:true}).fill(title); await dialog.getByLabel('Note',{exact:true}).fill(body);
  await dialog.getByLabel('Authorship',{exact:true}).selectOption('ai-written');
  const save=page.waitForResponse(r=>r.request().method()==='POST'&&new URL(r.url()).pathname==='/api/notebook/notes');
  await dialog.getByRole('button',{name:'Save private note',exact:true}).click();
  const saved=(await (await save).json()).note; await expect(dialog).toBeHidden();
  await page.goto('/#notebook?note='+saved.id); const reader=root.locator('[data-nb="full"]');
  await expect(reader.locator('.nb-full-title')).toHaveText(title); await expect(reader.locator('#nb-readable-view')).toContainText('A working question');
  await reader.getByRole('button',{name:'Edit',exact:true}).click(); await page.mouse.click(3,3); await expect(dialog).toBeHidden();
  await reader.getByRole('button',{name:'Edit',exact:true}).click(); await dialog.getByLabel('Note',{exact:true}).fill(body+'\n\nUnsent change.');
  page.once('dialog',d=>d.dismiss()); await page.keyboard.press('Escape'); await expect(dialog).toBeVisible();
  await expect(dialog.getByLabel('Note',{exact:true})).toHaveValue(body+'\n\nUnsent change.');
  page.once('dialog',d=>d.accept()); await dialog.getByRole('button',{name:'Cancel',exact:true}).click(); await expect(dialog).toBeHidden();
  await expect(reader).not.toContainText('Unsent change.');
  await reader.getByRole('button',{name:'Publish',exact:true}).click(); await expect(dialog.getByRole('button',{name:'Send publish request',exact:true})).toBeVisible();
  await page.mouse.click(3,3); await expect(dialog).toBeHidden(); await expect(reader.getByRole('button',{name:'Publish',exact:true})).toBeVisible();
  await reader.getByRole('button',{name:'Publish',exact:true}).click(); await dialog.getByRole('button',{name:'Send publish request',exact:true}).click();
  await expect(dialog).toBeHidden(); await expect(reader.getByRole('button',{name:'Retract',exact:true})).toBeVisible();
  await reader.getByRole('button',{name:'Retract',exact:true}).click(); await dialog.getByRole('button',{name:'Cancel publish request',exact:true}).click();
  await expect(dialog).toBeHidden(); await expect(reader.getByRole('button',{name:'Publish',exact:true})).toBeVisible();
  const after=await page.evaluate(async id=>(await api('/api/notebook/notes/'+id)).note,saved.id);
  expect(after.revisions).toHaveLength(1); expect(after.revisions[0].content.body).toBe(body);
  expect(after.revisions[0].content_sha256).toBe(saved.content_sha256);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
  await page.screenshot({path:testInfo.outputPath('private-after-retraction.png')});
  await reader.getByRole('button',{name:'Edit',exact:true}).click(); await dialog.getByRole('button',{name:'Delete',exact:true}).click();
  await expect(dialog).toContainText('Permanently delete'); await dialog.getByRole('button',{name:'Delete',exact:true}).click(); await expect(dialog).toBeHidden();
  expect(await page.evaluate(async id=>(await fetch('/api/notebook/notes/'+id)).status,saved.id)).toBe(410);
});

test('a real upvote stays consistent between the list and reader and cannot be self-awarded',async({page,browser,baseURL})=>{
 await useDataSaver(page);await signIn(page,'discoverydesktop');
 const saved=await page.evaluate(async()=>{
  const note=(await api('/api/notebook/notes',{idempotency_key:crypto.randomUUID(),content:{title:'A disposable vote continuity check',body:'This synthetic note tests the reader and list, not a research result.',claim:'',conditions:'',tags:[]}})).note;
  await api('/api/notebook/notes/'+note.id+'/publication-requests',{revision:note.revision,content_sha256:note.content_sha256,idempotency_key:crypto.randomUUID()});return note;
 });
 const contexts=[];
 async function as(actor){const c=await browser.newContext({baseURL});contexts.push(c);await c.route('**/*',r=>new URL(r.request().url()).origin===baseURL?r.continue():r.abort());const p=await c.newPage();await useDataSaver(p);await signIn(p,actor);return p;}
 try {
  const reviewer=await as('queuereviewer');await reviewer.evaluate(async saved=>api('/api/notebook/notes/'+saved.id+'/publication-reviews',{revision:saved.revision,content_sha256:saved.content_sha256,decision:'approved',reason:'Disposable browser workflow fixture, with no scientific approval claim.',idempotency_key:crypto.randomUUID()}),saved);
  await page.goto('/#notebook?note='+saved.id);await expect(page.locator('.nb-reader-header .nb-own-votes')).toBeVisible();await expect(page.locator('.nb-reader-header button.nb-note-votes')).toHaveCount(0);
  const voter=await as('bob');await voter.goto('/#notebook?q='+encodeURIComponent('A disposable vote continuity check'));
  const row=voter.locator('.nb-entry').filter({hasText:'A disposable vote continuity check'}),vote=row.locator('.nb-vote-control');
  await expect(vote).toHaveAttribute('aria-pressed','false');await vote.click();await expect(vote).toHaveAttribute('aria-pressed','true');await expect(vote.locator('.nb-vote-total')).toHaveText('1');
  await row.locator('.nb-title').click();const inside=voter.locator('.nb-reader-header .nb-vote-control');await expect(inside).toHaveAttribute('aria-pressed','true');await expect(inside.locator('.nb-vote-total')).toHaveText('1');
  await inside.click();await expect(inside).toHaveAttribute('aria-pressed','false');await expect(inside.locator('.nb-vote-total')).toHaveText('0');
  await voter.goBack();await expect(row.locator('.nb-vote-total')).toHaveText('0');await expect(vote).toHaveAttribute('aria-pressed','false');
 }finally{for(const c of contexts)await c.close();}
});
