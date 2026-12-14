const {test, expect, signIn, useDataSaver} = require('./helpers.cjs');

// Exercise the same cold map projection on WebKit, which has no
// Network Information API. Chromium still uses the real saveData property.
async function coldMap(page) {
  if (page.context().browser().browserType().name() === 'webkit') {
    await page.addInitScript(() => {
      if (!navigator.connection) Object.defineProperty(navigator, 'connection', {value:{saveData:true}});
      else Object.defineProperty(navigator.connection, 'saveData', {value:true, configurable:true});
    });
  } else await useDataSaver(page);
}

// A current-release index, separate from the map's historical scoring snapshot.
// Versions are synthetic: these tests never issue a challenge or submit work.
const current = ['ml-kem','frodokem','hqc'];
for (const width of [1440,1000,700,390,320]) test('Regions map labels, categories and stable search at '+width+'px', async ({page},testInfo) => {
  await page.setViewportSize({width,height:900}); await coldMap(page);
  await page.route(url => url.pathname==='/api/schemes' && url.searchParams.get('projection')==='map', route =>
    route.fulfill({json:{projection:'map',schemes:current.map(id=>({id,version:'synthetic-current'}))}}));
  await page.goto('/#challenge?view=map'); await signIn(page,'alice',{navigate:false});
  // The synthetic sign-in button may occupy a point's eventual position at
  // narrow widths. Start the hover assertions with the pointer off the map.
  await page.mouse.move(0,0);
  const board=page.locator('.region-board'); await expect(board).toBeVisible();
  await expect(board.locator('[data-scheme]')).toHaveCount(11);
  for (const id of ['saber','ntru','ntrulpr','bike','rqc'])
    await expect(board.locator('[data-scheme="'+id+'"]')).toHaveCount(0);
  await expect(page.locator('[data-nb="notes-title"]')).toHaveText('All schemes (map)');
  await expect(page.locator('#challenges-only')).toHaveAttribute('aria-pressed','false');
  await expect(board.locator('.has-challenge')).toHaveCount(current.length);
  await expect(board.locator('.has-challenge:not(.show-label)')).toHaveCount(0);
  expect(await board.locator('.show-label').count()).toBeGreaterThan(current.length);
  await expect(board).toHaveClass(/show-connections/);
  await expect(page.locator('#show-connections')).toHaveAttribute('aria-pressed','true');
  const fieldHeights = await board.locator('.region-field').evaluateAll(fields=>fields.map(field=>field.getBoundingClientRect().height));
  expect(Math.max(...fieldHeights)).toBeLessThan(300);
  const options = page.getByRole('group',{name:'Map options'});
  await expect(options.getByRole('button',{name:'Challenges only'})).toBeVisible();
  await expect(options.getByRole('button',{name:'Show connections'})).toBeVisible();
  const geometry = () => board.locator('[data-scheme]').evaluateAll(nodes=>nodes.map(node=>[node.dataset.scheme,node.style.left,node.style.top]));
  const before=await geometry();
  const streamlined=board.locator('[data-scheme="sntrup"]');
  await expect(streamlined.locator('.map-label')).toHaveText('sntrup');
  await expect(streamlined).toHaveAttribute('aria-label',/Streamlined NTRU Prime/);
  const fullName=streamlined.locator('.map-full-name');
  await expect(fullName).toBeHidden();
  await streamlined.hover();
  await expect(fullName).toHaveText('Streamlined NTRU Prime');
  await expect(fullName).toBeVisible();
  const nameBounds=await fullName.boundingBox();
  expect(nameBounds.x).toBeGreaterThanOrEqual(0);
  expect(nameBounds.x+nameBounds.width).toBeLessThanOrEqual(width);
  expect(await geometry()).toEqual(before);
  await fullName.hover();await expect(fullName).toBeVisible();
  await page.keyboard.press('Escape');await expect(fullName).toBeHidden();
  await page.locator('#search').focus();await streamlined.focus();
  await expect(fullName).toBeVisible();
  await page.keyboard.press('Escape');await expect(fullName).toBeHidden();
  for(const query of ['sntrup','Streamlined NTRU Prime','Hamming Quasi-Cyclic','CSIDH','QFESTA','CSSDH']){
    await page.locator('#search').fill(query);
    await expect(page.locator('#map-count')).toHaveText('1 KEM');
  }
  await page.locator('#search').fill('isogeny');
  await expect(page.locator('#map-count')).toHaveText('2 KEMs');
  await page.locator('#search').fill('Saber');
  await expect(page.locator('#map-count')).toHaveText('0 KEMs');
  await expect(board.locator('.show-label')).toHaveCount(0);
  expect(await geometry()).toEqual(before);
  await page.locator('#search').fill('FrodoKEM');
  await expect(page.locator('#map-count')).toHaveText('1 KEM');
  await expect(board.locator('.show-label')).toHaveCount(1);
  expect(await geometry()).toEqual(before);
  await page.locator('#search').fill('');
  const mr39 = board.locator('[data-scheme="mr39"]');
  const codes = board.locator('[data-region="codes"]');
  const headingBox = await codes.locator('.region-heading').boundingBox();
  const candidateMarker = await mr39.locator('.region-marker').boundingBox();
  expect(candidateMarker.y - headingBox.y - headingBox.height).toBeGreaterThanOrEqual(42);
  await mr39.click();
  const details = page.locator('#mobile-details');
  const parameters = details.getByRole('table', {name:'Candidate parameter sets'});
  const toggle = details.locator('.parameter-toggle');
  await expect(toggle).toHaveText('View candidate parameters');
  await expect(details.locator('.map-parameters')).not.toHaveAttribute('open');
  await expect(parameters).toBeHidden();
  const related = details.getByRole('heading', {name:'Related schemes'});
  const actionsBox = await details.locator('.detail-actions').boundingBox();
  const relatedBox = await related.boundingBox();
  expect(relatedBox.y - actionsBox.y - actionsBox.height).toBeGreaterThanOrEqual(16);
  expect((await details.locator('.related-button').boundingBox()).y - relatedBox.y - relatedBox.height).toBeGreaterThanOrEqual(8);
  await toggle.focus();
  await page.keyboard.press('Enter');
  await expect(details.locator('.map-parameters')).toHaveAttribute('open','');
  await expect(parameters.locator('tbody tr')).toHaveCount(10);
  await expect(parameters.locator('tbody tr').last().locator('td')).toHaveText(['81','3201','3360','2','16420','15803']);
  await expect(details.locator('.scheme-action')).toHaveCount(0);
  expect(await details.evaluate(dialog => dialog.scrollWidth <= dialog.clientWidth)).toBe(true);
  await page.keyboard.press('Space');
  await expect(parameters).toBeHidden();
  await expect(board.locator('.connection-line[data-from="mr39"][data-to="hqc"]')).toHaveCount(1);
  const hqcComparison = details.locator('.related-button').filter({hasText:'Hamming Quasi-Cyclic'});
  await expect(hqcComparison).toContainText('Rank weight and Hamming weight');
  await hqcComparison.click();
  await expect(details.locator('.detail-card h2')).toHaveText('Hamming Quasi-Cyclic');
  await expect(details.locator('.related-button strong')).toHaveText(['Classic McEliece']);
  await page.keyboard.press('Escape');
  await mr39.click();
  await expect(details.locator('.map-parameters')).not.toHaveAttribute('open');
  await page.keyboard.press('Escape');
  const overflowing=await board.evaluate(element=>{
    const outside=[];
    for(const field of element.querySelectorAll('.region-field')) {
      const bounds=field.getBoundingClientRect();
      const labels=[...field.querySelectorAll('.show-label .map-label')].map(label=>[label.textContent,label.getBoundingClientRect()]);
      for(const [name,r] of labels) if(r.left<bounds.left-.5||r.right>bounds.right+.5||r.top<bounds.top-.5||r.bottom>bounds.bottom+.5)outside.push(name);
      for(let i=0;i<labels.length;i++) for(let j=i+1;j<labels.length;j++) {
        const a=labels[i][1],b=labels[j][1];if(a.left<b.right&&b.left<a.right&&a.top<b.bottom&&b.top<a.bottom)outside.push(labels[i][0]+' overlaps '+labels[j][0]);
      }
    }
    return outside;
  });
  expect(overflowing).toEqual([]);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth)).toBe(false);
  await page.screenshot({path:testInfo.outputPath('regions.png'),fullPage:true});
  await board.locator('.region-field').first().click({position:{x:5,y:5}});
  await expect(board).not.toHaveClass(/is-expanded/);
  await page.getByRole('button',{name:/Explore Lattices/}).click();
  await expect(board).toHaveClass(/is-expanded/);
  await expect(board.locator('.connection-line')).toHaveCount(0);
  await expect(page.locator('#show-connections')).toBeHidden();
  await expect(board.locator('.map-region')).toHaveCount(1);
  await expect(board.locator('.region-point:not(.show-label)')).toHaveCount(0);
  await expect(board.locator('[data-scheme="sntrup"] .map-label')).toHaveText('Streamlined NTRU Prime');
  await page.screenshot({path:testInfo.outputPath('expanded.png'),fullPage:true});
  await page.keyboard.press('Escape');
  await expect(board).not.toHaveClass(/is-expanded/);
  await expect(page.getByRole('button',{name:/Explore Lattices/})).toBeFocused();
  await page.locator('#challenges-only').click();
  await expect(board.locator('.region-point:visible')).toHaveCount(current.length);
  await expect(mr39).toBeHidden();
  await expect(board.locator('[data-scheme="csidh-kem"]')).toBeHidden();
  await page.locator('#show-connections').click();
  await expect(page.locator('#show-connections')).toHaveAttribute('aria-pressed','false');
  await expect(board).not.toHaveClass(/show-connections/);
  const point=board.locator('[data-scheme="ml-kem"]'); await point.focus();await page.keyboard.press('Enter');
  await expect(page.locator('#mobile-details')).toBeVisible();
  await expect(page.locator('#mobile-details .scheme-action')).toHaveAttribute('href','#scheme/ml-kem/synthetic-current');
  await page.keyboard.press('Escape');await expect(point).toBeFocused();
});

for (const width of [1440, 390, 320]) test('CSIDH map citations, parameters and keyboard at '+width+'px', async ({page}, testInfo) => {
  await page.setViewportSize({width,height:width > 600 ? 940 : 820});
  await page.goto('/#challenge?view=map'); await signIn(page,'alice',{navigate:false});
  const point = page.locator('.region-board [data-scheme="csidh-kem"]');
  await expect(point).toBeVisible();
  await expect(point).not.toHaveClass(/has-challenge/);
  await point.focus(); await page.keyboard.press('Enter');
  const details = page.locator('#mobile-details');
  await expect(details.locator('.detail-card h2')).toHaveText('CSIDH-KEM');
  await expect(details.locator('.map-credits')).toContainText('Proposed by christine');
  await expect(details.locator('.map-credits')).toContainText('Reference code by jzlu');
  await expect(details.locator('.scheme-action,.challenge-policy')).toHaveCount(0);
  const read = details.getByRole('link',{name:'Read research note'});
  await expect(read).toHaveAttribute('href',/^#notebook\?note=curated%3Aresearch-csidh-kem&revision=4&sha256=010490f9c81f6a9913efbeb9c588168b367de233bc35cc6907fdfb9522f8d3d3$/);
  await expect(details.getByRole('link',{name:'christine'})).toHaveAttribute('href',/1bf126fd-f268-4511-a551-12a71e9ef087&revision=2&sha256=[a-f0-9]{64}$/);
  await page.screenshot({path:testInfo.outputPath('csidh-card.png')});
  await expect(details.locator('.parameter-toggle')).toHaveText('View candidate parameters');
  await expect(details.getByText('View parameters', {exact:true})).toHaveCount(0);
  await details.locator('.parameter-toggle').click();
  const rows=details.getByRole('table',{name:'Proposed parameter sets'}).locator('tbody tr');
  await expect(rows).toHaveCount(10);
  await expect(rows.first().locator('td')).toHaveText(['11','44','6','6']);
  await expect(rows.last().locator('td')).toHaveText(['74','511','64','64']);
  await page.screenshot({path:testInfo.outputPath('csidh-parameters.png')});
  await details.locator('.parameter-toggle').click();
  await details.locator('.map-review summary').click();
  const refs=details.locator('.map-review a');
  await expect(refs).toHaveCount(2);
  await expect(refs.first()).toHaveAttribute('href', /6e79f9a7-9669-48da-b1f5-4a5ddb1e8a09&revision=2&sha256=[a-f0-9]{64}$/);
  await expect(refs.last()).toHaveAttribute('href', /49606b55-8b8b-4b2f-9cdf-cb6856c8869f&revision=4&sha256=[a-f0-9]{64}$/);
  expect(await details.evaluate(dialog => dialog.scrollWidth <= dialog.clientWidth)).toBe(true);
  await page.screenshot({path:testInfo.outputPath('csidh-notes.png')});
  await details.locator('.related-button').filter({hasText:'Acting on curves or on points'}).click();
  await expect(details.locator('.detail-card h2')).not.toHaveText('CSIDH-KEM');
  await page.keyboard.press('Escape'); await expect(point).toBeFocused();
  await point.click(); await read.click();
  const reader = page.locator('[data-nb="full"]');
  await expect(reader.locator('.nb-full-title')).toHaveText('CSIDH-KEM');
  await expect(reader.locator('#nb-readable-view')).toContainText('Two paths to the same curve');
  await expect(reader.locator('#nb-readable-view .exchange-figure')).toHaveCount(0);
  await expect(reader.locator('#nb-readable-view')).toContainText('same moves in opposite orders');
  await expect(reader.locator('#nb-readable-view')).toContainText('One rule applied to two curves');
  await expect(reader.locator('#nb-readable-view')).toContainText('three corners of a square');
  await expect(reader.locator('#nb-readable-view .katex-display').first()).toBeVisible();
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
  await reader.getByRole('button',{name:'Research details',exact:true}).click();
  const source=reader.locator('#nb-technical-view .nb-source-text');
  await expect(source).toContainText('The two coefficients');
  await expect(source.locator('.nb-source-line').first()).toContainText('## Construction');
  await expect(source.locator('.katex')).toHaveCount(0);
  await expect(reader.locator('.katex-error')).toHaveCount(0);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
  // A permanent citation uses the original line anchor in this revision.
  const exact=new URL(page.url());
  await page.goto(exact.href+'&location=L1');
  await expect(reader.locator('.nb-passage-selected')).toHaveAttribute('data-nb-location','L1');
  await expect(reader.locator('.nb-passage-selected')).toContainText('Construction');
  await expect(reader.locator('.nb-error:visible')).toHaveCount(0);
});

for (const width of [1440, 390, 320]) test('All schemes map entry explains its scope at '+width+'px', async ({page}) => {
  await page.setViewportSize({width,height:900}); await coldMap(page); await signIn(page);
  await page.goto('/#challenge');
  const entry=page.getByRole('button',{name:'All schemes (map)',exact:true});
  const hint=page.locator('#scheme-map-hint');
  await expect(entry).toBeVisible(); await expect(hint).toBeHidden();
  await entry.hover(); await expect(hint).toBeVisible();
  await expect(entry).toHaveAccessibleDescription('Includes schemes without numerical challenges.');
  const box=await hint.boundingBox();
  expect(box.x).toBeGreaterThanOrEqual(0); expect(box.x+box.width).toBeLessThanOrEqual(width);
  // The passive tooltip must stay readable under the pointer without
  // intercepting clicks on another action beneath it.
  await page.mouse.move(box.x+box.width/2,box.y+box.height/2); await expect(hint).toBeVisible();
  expect(await hint.evaluate(element=>getComputedStyle(element).pointerEvents)).toBe('none');
  await page.keyboard.press('Escape'); await expect(hint).toBeHidden();
  await page.mouse.move(0,0);
  // WebKit on macOS uses Option+Tab to include buttons in the focus order.
  const modifier = page.context().browser().browserType().name()==='webkit' && process.platform==='darwin' ? 'Alt+' : '';
  await entry.focus(); await page.keyboard.press(modifier+'Tab');
  await expect(entry).not.toBeFocused();
  await page.keyboard.press('Shift+'+modifier+'Tab');
  await expect(entry).toBeFocused(); await expect(hint).toBeVisible();
  await page.keyboard.press('Escape'); await expect(hint).toBeHidden();
  await page.keyboard.press('Enter');
  await expect(page.locator('[data-nb="notes-title"]')).toHaveText('All schemes (map)');
  await expect(page.locator('#challenges-only')).toHaveAttribute('aria-pressed','false');
  await expect(page.locator('#show-connections')).toHaveAttribute('aria-pressed','true');
});

for (const width of [1440, 390, 320]) test('QFESTA retains its sources and readable math at '+width+'px', async ({page}) => {
  await page.setViewportSize({width,height:width > 600 ? 940 : 820});
  await page.goto('/#challenge?view=map');
  await signIn(page,'alice',{navigate:false});
  const point=page.locator('.region-board [data-scheme="qfesta-kem"]');
  const card=page.locator('#mobile-details');
  await point.focus(); await page.keyboard.press('Enter');
  await expect(card.locator('.detail-card h2')).toHaveText('QFESTA Split');
  await expect(card.locator('.scheme-action,.challenge-policy')).toHaveCount(0);
  await expect(card.locator('.map-credits')).toContainText('Reference code by countableclouds');
  await expect(card.getByRole('link',{name:'jzlu'})).toHaveAttribute('href',/cb419553-1da8-45ee-b469-0c416f90acdb&revision=3&sha256=[a-f0-9]{64}$/);
  await expect(card.locator('.parameter-toggle')).toHaveCount(0);
  await card.locator('.map-review summary').click();
  await expect(card.locator('.map-review a')).toHaveAttribute('href',/070dcc3d-047a-4ac0-ad59-49339f267a76&revision=10&sha256=[a-f0-9]{64}$/);
  expect(await card.evaluate(e=>e.scrollWidth<=e.clientWidth)).toBe(true);
  await card.locator('.related-button').click();
  await expect(card.locator('.detail-card h2')).toHaveText('CSIDH-KEM');
  await page.keyboard.press('Escape'); await expect(point).toBeFocused();
  await point.click(); await card.getByRole('link',{name:'Read research note'}).click();
  const reader=page.locator('[data-nb="full"]');
  await expect(reader.locator('.nb-full-title')).toHaveText('QFESTA Split');
  await expect(reader.locator('#nb-readable-view')).toContainText('How Alice reads the number');
  await expect(reader.locator('#nb-readable-view')).toContainText('remaining 33 searches');
  await expect(reader.locator('#nb-readable-view')).toContainText('Which points are public?');
  await expect(reader.locator('#nb-readable-view')).toContainText('all four masked points');
  await expect(reader.locator('#nb-readable-view')).toContainText('the ciphertext omits the map');
  await expect(reader.locator('#nb-readable-view .exchange-figure')).toHaveCount(0);
  await expect(reader.locator('#nb-readable-view .katex-display').first()).toBeVisible();
  await expect(reader.locator('#nb-readable-view')).toContainText('two curves and their four marks');
  await reader.getByRole('button',{name:'Research details',exact:true}).click();
  const source=reader.locator('#nb-technical-view .nb-source-text');
  await expect(source).toContainText('When a product appears early');
  await expect(source.locator('.nb-source-line').first()).toContainText('## Construction');
  await expect(source.locator('.katex')).toHaveCount(0);
  await expect(reader.locator('.katex-error')).toHaveCount(0);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
});
