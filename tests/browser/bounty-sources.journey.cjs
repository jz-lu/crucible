const {test, expect, signIn, navigationAction, accountAction} = require('./helpers.cjs');

test('a bounty draft preserves the exact curated revision chosen in the source picker', async ({page}) => {
  await signIn(page, 'queueauthor');
  await page.goto('/#bounties?compose=bounty');
  const panel = page.locator('[data-nb="bounties"]:visible');
  await panel.getByLabel('The task', {exact:true}).fill('Synthetic curated citation');
  await panel.getByLabel('A short description', {exact:true}).fill('Check an exact public source pin.');
  await panel.getByLabel('What counts as completion?', {exact:true}).fill('Save the current revision.');
  await panel.getByLabel('How will it be verified?', {exact:true}).fill('Compare the saved citation to the search result.');
  const search = panel.getByRole('combobox', {name:'Source-note citations'});
  const result = page.waitForResponse(r => {
    const url = new URL(r.url());
    return url.pathname === '/api/notebook/notes' && url.searchParams.get('q') === 'QFESTA Split';
  });
  await search.fill('QFESTA Split');
  const note = (await (await result).json()).notes.find(n => n.id === 'curated:research-qfesta-i');
  expect(note.publication_status).toBe('curated');
  const option = panel.getByRole('option', {name:/QFESTA Split, revision/});
  await expect(option).toBeEnabled();
  await expect(option).toContainText('Revision ' + note.revision);
  await option.click();
  await search.press('Escape');
  const saved = page.waitForResponse(r => r.request().method() === 'POST' && new URL(r.url()).pathname === '/api/bounties');
  await panel.getByRole('button', {name:'Save draft', exact:true}).click();
  const {bounty} = await (await saved).json();
  expect(bounty.status).toBe('draft');
  expect(bounty.terms.source_notes).toEqual([{note_id:note.id, revision:note.revision, content_sha256:note.content_sha256}]);
});

for (const width of [1440,390]) test(`source notes can be searched and selected as removable ID tags at ${width}px`, async ({page},testInfo) => {
  test.setTimeout(90000);
  const runLabel=width+' '+Date.now();
  await page.setViewportSize({width,height:width === 390 ? 844 : 1000});
  await signIn(page,'numbers');
  const notes = await page.evaluate(async runLabel => {
    const results = [];
    for (const name of ['Alpha','Beta']) {
      const result = await api('/api/notebook/notes',{idempotency_key:crypto.randomUUID(),content:{
        title:`Picker ${runLabel} ${name}`, claim:'Synthetic source-picker verification.',
        conditions:'Disposable local browser fixture.',body:'This is test data, not a research claim.',tags:['fixture']}});
      await api('/api/notebook/notes/'+result.note.id+'/publication-requests',{revision:result.note.revision,content_sha256:result.note.content_sha256,idempotency_key:crypto.randomUUID()});
      results.push({id:result.note.id,number:result.note.number,revision:result.note.revision,content_sha256:result.note.content_sha256,name});
    }
    return results;
  },runLabel);
  async function as(actor) {
    await accountAction(page,'#logout-button');await expect(page.locator('#access-sign-in')).toBeVisible();await signIn(page,actor);
  }
  await as('queuereviewer');
  await page.evaluate(async notes => {
    for(const note of notes)await api('/api/notebook/notes/'+note.id+'/publication-reviews',{revision:note.revision,content_sha256:note.content_sha256,idempotency_key:crypto.randomUUID(),decision:'approved',reason:'Explicitly synthetic source-picker fixture.'});
  },notes);
  await as('numbers');
  const label = note => '#' + String(note.number).padStart(4,'0');
  const panel = () => page.locator('[data-nb="bounties"]:visible');
  await navigationAction(page, '#nav-bounties');
  await expect(panel().getByRole('heading',{name:'Bounties',exact:true,level:1})).toBeVisible();
  await panel().getByRole('button',{name:'Propose a bounty',exact:true}).click();
  for (const [name,value] of [['The task',`Source picker ${width}`],['A short description','A disposable source-picker test.'],
    ['What counts as completion?','Verify the selected exact source pins.'],['How will it be verified?','Inspect this disposable browser receipt.']]) {
    await panel().getByLabel(name,{exact:true}).fill(value);
  }
  const search = panel().getByRole('combobox',{name:'Source-note citations'});
  const options = () => panel().getByRole('listbox',{name:'Source notes'}).getByRole('option');
  await search.click();
  await expect(search).toHaveAttribute('aria-expanded','true');
  await expect(panel().getByRole('listbox',{name:'Source notes'})).toBeVisible();
  await expect(options().first()).toBeVisible();
  await page.screenshot({path:testInfo.outputPath(`source-dropdown-${width}.png`),fullPage:true});
  await search.fill(`Picker ${runLabel} Alpha`);
  const alpha = panel().getByRole('option',{name:new RegExp(`Picker ${runLabel} Alpha`)});
  await expect(alpha).toBeVisible(); await expect(options()).toHaveCount(1);
  await alpha.click();
  const tags = () => panel().getByRole('list',{name:'Selected source notes'});
  await expect(tags()).toContainText(label(notes[0]));
  await search.fill(`Picker ${runLabel} Beta`);
  await expect(panel().getByRole('option',{name:new RegExp(`Picker ${runLabel} Beta`)})).toBeVisible();
  await search.press('ArrowDown'); await search.press('Enter');
  await expect(tags().getByRole('listitem')).toHaveCount(2);
  await expect(tags()).toContainText(label(notes[1]));
  await panel().getByRole('button',{name:`Remove source ${label(notes[0])}, revision ${notes[0].revision}`,exact:true}).click();
  await expect(tags().getByRole('listitem')).toHaveCount(1);
  await search.fill(`Picker ${runLabel} Alpha`); await alpha.click();
  await expect(tags().getByRole('listitem')).toHaveCount(2);
  await search.press('Escape');
  await expect(search).toHaveAttribute('aria-expanded','false');
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.screenshot({path:testInfo.outputPath(`source-tags-${width}.png`),fullPage:true});

  const response = page.waitForResponse(r => new URL(r.url()).pathname === '/api/bounties/proposals' && r.request().method() === 'POST');
  await expect(panel().getByRole('button',{name:'Save private draft',exact:true})).toHaveCount(0);
  await panel().getByRole('button',{name:'Submit for approval',exact:true}).click();
  const saved = await response; expect(saved.status()).toBe(200);
  const receipt = await saved.json(), expected = notes.map(({id,revision,content_sha256}) => ({note_id:id,revision,content_sha256}));
  expect(receipt.bounty.status).toBe('pending');
  expect(receipt.bounty.terms.source_notes.sort((a,b) => a.note_id.localeCompare(b.note_id)))
    .toEqual(expected.sort((a,b) => a.note_id.localeCompare(b.note_id)));
  await panel().getByRole('button',{name:'← Your bounties',exact:true}).click();
  await expect(panel().getByRole('heading',{name:'Bounties',exact:true,level:1})).toBeVisible();
  await expect(panel().getByRole('heading',{name:'Your activity',exact:true})).toHaveCount(0);
  await panel().locator(`[data-bounty="${receipt.bounty.id}"]`).click();
  await as('queuereviewer');
  await page.evaluate(async bounty => api('/api/bounties/'+bounty.id+'/admission-decisions',{
    expected_version:bounty.version,terms_sha256:bounty.terms_sha256,idempotency_key:crypto.randomUUID(),
    decision:'changes_requested',reason:'Synthetic fixture: exercise retained source pins when revising.',
    checks:{scope:false,evidence:false,verification:false,duplicates:false,ownership:false}}),receipt.bounty);
  await as('numbers');await page.goto('/#bounties?status=mine&phase=attention');
  await panel().locator(`[data-bounty="${receipt.bounty.id}"]`).click();
  await expect(panel().locator('.bty-review-feedback')).toHaveCount(0);
  const reviews = panel().getByRole('button',{name:'Reviews',exact:true});
  await expect(reviews.locator('.bty-review-alert')).toBeVisible();
  await page.screenshot({path:testInfo.outputPath(`bounty-review-attention-${width}.png`),fullPage:true});
  await reviews.click();
  await expect(panel().locator('.bty-review-history')).toContainText('Synthetic fixture: exercise retained source pins when revising.');
  await panel().getByRole('button',{name:'Revise proposal',exact:true}).click();
  await expect(tags().getByRole('listitem')).toHaveCount(2);
  await expect(tags()).toContainText(label(notes[0])); await expect(tags()).toContainText(label(notes[1]));
  await panel().getByLabel('A short description',{exact:true}).fill('Revised disposable source-picker test.');
  const revisionResponse=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/bounties/'+receipt.bounty.id+'/proposals'&&r.request().method()==='POST');
  await panel().getByRole('button',{name:'Submit for approval',exact:true}).click();
  const revised=await(await revisionResponse).json();
  expect(revised.bounty.status).toBe('pending');
  expect(revised.bounty.reservation.id).toBe(receipt.bounty.reservation.id);
  await expect(panel().locator('.bty-detail')).toContainText('Awaiting review');
  await expect(panel().locator('.bty-review-alert')).toHaveCount(0);
  await panel().getByRole('button',{name:'Reviews',exact:true}).click();
  await expect(panel().locator('.bty-reader')).toContainText('Synthetic fixture: exercise retained source pins when revising.');
  await page.screenshot({path:testInfo.outputPath(`revision-history-${width}.png`),fullPage:true});
});
