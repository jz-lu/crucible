const {test,expect,signIn,useDataSaver, navigationAction} = require('./helpers.cjs');

for (const width of [1440,390]) test(`retired seeds stay unavailable while developed notes and historical evidence remain readable at ${width}px`,async({page},testInfo)=>{
  await page.setViewportSize({width,height:1000}); await useDataSaver(page); await signIn(page);
  await page.goto('/#notebook?tag=guide');
  await expect(page.locator('#nb-note-list .nb-entry')).toHaveCount(0);
  await page.goto('/#notebook?note=curated:research-ml-kem');
  const reader=page.locator('[data-nb="full"]');
  await expect(reader.getByRole('heading',{name:'ML-KEM',exact:true})).toBeVisible();
  await expect(reader.locator('#nb-readable-view')).not.toContainText('](#');
  await expect(reader.getByRole('link',{name:'[mlkem] NIST FIPS 203 · ML-KEM',exact:true})).toHaveAttribute('href','https://csrc.nist.gov/pubs/fips/203/final');
  await expect(reader.locator('.nb-research-sources')).not.toContainText('{"title":');
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
  await page.screenshot({path:testInfo.outputPath('developed-note-'+width+'.png'),fullPage:true});
  // This archived display record is still an exact graph-evidence source. It
  // is distinct from the unused starter and landscape descriptions retired below.
  await page.goto('/#notebook?note=curated:display-evidence-teaching-dh-kem-7&revision=3&sha256=cec22ec5c6dc184c6899dcc488e3133c616c528aafc3101bdcbffcfc6b0abe2f');
  await expect(reader.getByRole('heading',{name:'Finite-field DH: agreement and the recovery problem',exact:true})).toBeVisible();
  await expect(reader).toContainText('Archived from the featured collection');
  await expect(reader.getByRole('button',{name:'Human Explanation',exact:true})).toHaveAttribute('aria-pressed','true');
  await expect(reader.locator('#nb-readable-view')).toBeVisible();
  for(const id of ['launch-start-here','landscape-hqc']){
    await page.goto('/#notebook?note=curated:'+id+'&revision=1');
    await expect(reader.locator('.nb-error')).toHaveText('The note could not be loaded.');
    await expect(reader.locator('.nb-full-title')).toHaveCount(0);
    await expect(reader).not.toContainText('Archived from the featured collection');
  }
});

for (const width of [1440,390]) test(`note votes fit beside titles and publication age remains in the reader at ${width}px`,async({page},testInfo)=>{
  await page.setViewportSize({width,height:1000});await useDataSaver(page);
  await signIn(page,width===1440?'discoverydesktop':'discoverymobile');
  const saved=await page.evaluate(async()=> (await api('/api/notebook/notes',{
    idempotency_key:crypto.randomUUID(),content:{title:'A long research note title that wraps naturally alongside vote totals and publication age',
      claim:'Display-only browser fixture.',conditions:'Synthetic layout evidence.',body:'No research claims.',tags:['fixture']}
  })).note);
  const timestamp=Math.floor(Date.now()/1000)-3660;
  // The real authorized note body is unchanged. Public metadata is a layout
  // fixture; backend discovery tests cover actual votes and publication rules.
  await page.route('**/api/notebook/notes**',async route=>{
    if(route.request().method()!=='GET')return route.fallback();
    const response=await route.fetch();if(response.status()!==200)return route.fulfill({response});
    const data=await response.json();
    for(const note of data.notes || (data.note?[data.note]:[])) if(note.id===saved.id){
      note.published_at=timestamp;note.rating={score:4,raters:4,upvotes:4,double_upvotes:0};
    }
    await route.fulfill({response,json:data});
  });
  await page.locator('.brand').first().click();await navigationAction(page, '#nav-notebook');
  const row=page.locator('.nb-entry').filter({has:page.getByRole('link',{name:new RegExp('A long research note title')})});
  await expect(row.locator('.nb-note-votes')).toHaveText('4');
  const bounds=await row.evaluate(element=>{
    const title=element.querySelector('h2').getBoundingClientRect(),votes=element.querySelector('.nb-row-votes').getBoundingClientRect();
    return {titleLeft:title.left,titleRight:title.right,votesRight:votes.right,rowRight:element.getBoundingClientRect().right};
  });
  expect(bounds.votesRight).toBeLessThanOrEqual(bounds.titleLeft);expect(bounds.titleRight).toBeLessThanOrEqual(bounds.rowRight);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth)).toBe(false);
  await page.screenshot({path:testInfo.outputPath('note-votes-'+width+'.png'),fullPage:true});
  await row.locator('.nb-title').click();
  await expect(page.locator('[data-nb="full"] .nb-note-votes')).toHaveText('4');
  await expect(page.locator('[data-nb="full"] time')).toHaveAttribute('title',/^Published /);
  await expect(page.locator('[data-nb="full"] time')).toHaveAttribute('datetime',new Date(timestamp*1000).toISOString());
});
