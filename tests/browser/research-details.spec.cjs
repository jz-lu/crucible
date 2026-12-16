const {test,expect,signIn,publishOwnNote}=require('./helpers.cjs');
const corpus=require('../../web/map/notes.json');
const {releases}=require('../../crucible/data/scheme_note_bindings.json');

async function readSource(page,link,title,original){
  // A second navigation to the exact same fragment reloads the document in
  // WebKit and can abort the reader's outstanding requests.
  if (new URL(page.url()).hash !== new URL(link,page.url()).hash) await page.goto(link);
  const reader=page.locator('#notebook-workspace [data-nb=full]:visible');
  await expect(reader.locator('.nb-full-title')).toHaveText(title);
  await expect(reader.locator('#nb-readable-view .nb-readable-section').first()).toBeVisible();
  await expect(reader.locator('.exchange-figure')).toHaveCount(0);
  await reader.getByRole('button',{name:'Research details',exact:true}).click();
  const panel=reader.locator('#nb-technical-view');
  const body=panel.locator('.nb-source-text');
  await expect(body).toBeVisible();
  await page.evaluate(()=>document.fonts.ready);
  await expect(panel.locator('.katex,pre,canvas,svg,img')).toHaveCount(0);
  const info=await body.evaluate(el=>{
    const rows=[...el.querySelectorAll(':scope > .nb-passage')];
    const lines=rows.map(n=>n.querySelector('.nb-source-line'));
    const style=getComputedStyle(lines[0]);
    const bad=[];
    rows.forEach((row,i)=>{
      const number=row.querySelector('.nb-source-cite')||row;
      const before=getComputedStyle(number,'::before').content;
      if(row.dataset.markdownStart!==String(i+1)||row.dataset.markdownEnd!==String(i+1)||
         ![String(i+1),'"'+(i+1)+'"','attr(data-markdown-start)','attr(data-line)'].includes(before))bad.push([i+1,before]);
      const ref=row.querySelector('.nb-passage-cite:not([hidden])');
      if(number!==row && number.getBoundingClientRect().right>lines[i].getBoundingClientRect().x+1)bad.push(['number overlap',i+1]);
      if(ref && ref.getBoundingClientRect().x<lines[i].getBoundingClientRect().right-1)bad.push(['overlap',i+1]);
    });
    const range=document.createRange();
    range.setStart(lines[0],0);
    range.setEnd(lines.at(-1),lines.at(-1).childNodes.length);
    const selection=window.getSelection();
    selection.removeAllRanges();selection.addRange(range);
    const copied=selection.toString();
    selection.removeAllRanges();
    return {copied,text:lines.map(n=>n.textContent).join('\n'),font:style.fontFamily,lineHeight:style.lineHeight,
      whiteSpace:style.whiteSpace,viewOverflow:document.documentElement.scrollWidth>innerWidth,
      sourceOverflow:el.scrollWidth>el.clientWidth+1,bad:bad.slice(0,2)};
  });
  expect(info.bad).toEqual([]);
  expect(info.text).toBe(original);
  expect(info.copied).toBe(original);
  expect(info.whiteSpace).toBe('pre-wrap');
  expect(info.viewOverflow||info.sourceOverflow).toBe(false);
  return info;
}

test('scheme notes and member drafts present the same numbered Markdown source',async({page})=>{
  test.setTimeout(120000);
  await signIn(page,'queueauthor');
  const selections=new Map(releases.map(x=>[x.scheme_id,x.note]));
  for(const [scheme,pin] of selections){
    const raw=corpus.notes.find(n=>'curated:'+n.id===pin.id).revisions.find(r=>r.revision===pin.revision);
    const content={title:'Member rendering of '+scheme,kind:'research-note',tags:['ai-written'],
      claim:'A local typography check.',conditions:'Synthetic reader only.',
      body:raw.body,sections:[{id:'opening',title:'Introduction',body:'An ordinary explanation.'}]};
    const draft=await page.evaluate(async content=>
      (await api('/api/notebook/notes',{content,idempotency_key:crypto.randomUUID()})).note,content);
    const curated='/#notebook?'+new URLSearchParams({note:pin.id,revision:String(pin.revision),sha256:pin.content_sha256});
    const member='/#notebook?note='+draft.id;
    for(const width of [1440,390,320]){
      await page.setViewportSize({width,height:870});
      const original=await readSource(page,curated,raw.title,raw.body);
      await expect(page.locator('#nb-technical-view .nb-source-cite').first()).toBeVisible();
      const copy=await readSource(page,member,content.title,raw.body);
      expect(copy,scheme+' at '+width).toEqual(original);
      await expect(page.locator('#nb-technical-view .nb-source-cite,#nb-technical-view .nb-passage-cite:visible')).toHaveCount(0);
    }
  }
});
test('source lines and headings give precise citations only after publication',async({page})=>{
  await page.setViewportSize({width:390,height:870});
  await signIn(page,'numbers');
  const reader=page.locator('#notebook-workspace [data-nb=full]:visible');
  const details=reader.getByRole('button',{name:'Research details',exact:true});
  const panel=reader.locator('#nb-technical-view');
  const dialog=page.locator('#notebook-workspace dialog[data-nb=dialog]');
  for(const withHeading of [true,false]){
    const body=(withHeading?'## Heading':'A line of plain prose.')+'\n\n**A result** with a precise condition.';
    const content={title:withHeading?'Citing a heading':'Citing a paragraph',claim:'A citation example.',
      conditions:'Synthetic data.',body,tags:['fixture'],sections:[{id:'idea',title:'Idea',body:'See the source.'}]};
    const note=await page.evaluate(async content=>(await api('/api/notebook/notes',
      {content,idempotency_key:crypto.randomUUID()})).note,content);
    await page.goto('/#notebook?note='+note.id);
    await details.click();
    await expect(panel.locator('.nb-source-cite,.nb-passage-cite:visible')).toHaveCount(0);
    await publishOwnNote(page,note,'numbers');
    await details.click();
    if(withHeading){
      const cite=panel.locator('.nb-passage-cite:visible');
      await expect(cite).toHaveCount(1);
      await cite.click();
      const markdown=await dialog.locator('[name=statement-link]').inputValue();
      expect(markdown).toMatch(/\]\((loc:|https?:)/);
      await dialog.locator('[data-nb=close]').click();
    }
    const button=panel.getByRole('button',{name:'Cite passage at line 3',exact:true});
    await button.focus();
    await page.keyboard.press('Enter');
    const href=await dialog.locator('[name=citation-link]').inputValue();
    expect(href).toContain('revision=1&sha256='+note.content_sha256+'&location=L3');
    await dialog.locator('[data-nb=close]').click();
    await page.goto(href);
    await expect(panel.locator('.nb-passage-selected')).toHaveAttribute('data-nb-location','L3');
    await expect(panel.locator('.nb-passage-selected .nb-source-line')).toHaveText('**A result** with a precise condition.');
  }
});

test('method note cites the current comparison and exposes its exact numbered source',async({page})=>{
  await signIn(page,'alice');
  const report=require('../../crucible/data/reference_resources/index.json').comparison;
  const latest=corpus.notes.find(n=>n.id==='research-resource-measurement').revisions.at(-1);
  const base='/#notebook?note=curated%3Aresearch-resource-measurement';
  const href=base+'&revision=3&sha256=e92e5b8be75e5fe6abb0dd03a76efd7ceb129fa89a267afc438be57483bf914b';
  const pilot=corpus.notes.find(n=>n.id==='research-resource-measurement').revisions[1];
  const previous=base+'&revision=2&sha256=2315de2598df4c4f52f3a31610955821048b92191e71b34b95b08000974c92c2';
  const reader=page.locator('#notebook-workspace [data-nb=full]:visible');
  for(const width of [1440,390,320]){
    await page.setViewportSize({width,height:870});
    await page.goto(href);
    await expect(reader.locator('.nb-full-title')).toHaveText(latest.title);
    await expect(reader.locator('#nb-readable-view')).toContainText('What crosses the wire?');
    await expect(reader.locator('#nb-readable-view')).toContainText('same reference machine');
    const targets=await reader.locator('.nb-citations .nb-research-sources a').evaluateAll(
      links=>links.map(a=>new URL(a.href).pathname).sort());
    expect(targets).toEqual(report.report_ids.map(id=>'/api/resource-publications/'+id+'/download').sort());
    await readSource(page,href,latest.title,latest.body);
    await readSource(page,previous,pilot.title,pilot.body);
  }
});
