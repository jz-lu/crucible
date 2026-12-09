const {test, expect, signIn, useDataSaver} = require('./helpers.cjs');

// A current-release index, separate from the map's historical scoring snapshot.
// Versions are synthetic: these tests never issue a challenge or submit work.
const current = ['ml-kem','frodokem','hqc'];
for (const width of [1440,1000,700,390,320]) test('Regions map labels, categories and stable search at '+width+'px', async ({page},testInfo) => {
  await page.setViewportSize({width,height:900}); await useDataSaver(page);
  await page.route(url => url.pathname==='/api/schemes' && url.searchParams.get('projection')==='map', route =>
    route.fulfill({json:{projection:'map',schemes:current.map(id=>({id,version:'synthetic-current'}))}}));
  await page.goto('/#challenge?view=map'); await signIn(page,'alice',{navigate:false});
  // The synthetic sign-in button may occupy a point's eventual position at
  // narrow widths. Start the hover assertions with the pointer off the map.
  await page.mouse.move(0,0);
  const board=page.locator('.region-board'); await expect(board).toBeVisible();
  await expect(board.locator('[data-scheme]')).toHaveCount(9);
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
  for(const query of ['sntrup','Streamlined NTRU Prime','Hamming Quasi-Cyclic']){
    await page.locator('#search').fill(query);
    await expect(page.locator('#map-count')).toHaveText('1 KEM');
  }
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
  const toggle = details.getByRole('button', {name:'View parameters', exact:true});
  await expect(toggle).toHaveAttribute('aria-expanded','false');
  await expect(parameters).toBeHidden();
  const related = details.getByRole('heading', {name:'Related schemes'});
  const actionsBox = await details.locator('.detail-actions').boundingBox();
  const relatedBox = await related.boundingBox();
  expect(relatedBox.y - actionsBox.y - actionsBox.height).toBeGreaterThanOrEqual(16);
  expect((await details.locator('.related-button').boundingBox()).y - relatedBox.y - relatedBox.height).toBeGreaterThanOrEqual(8);
  await toggle.focus();
  await page.keyboard.press('Enter');
  await expect(toggle).toHaveAttribute('aria-expanded','true');
  await expect(parameters.locator('tbody tr')).toHaveCount(10);
  await expect(parameters.locator('tbody tr').last().locator('td')).toHaveText(['81','3201','3360','2','16420','15803']);
  await expect(details.locator('.challenge-action')).toHaveCount(0);
  expect(await details.evaluate(dialog => dialog.scrollWidth <= dialog.clientWidth)).toBe(true);
  await page.keyboard.press('Space');
  await expect(parameters).toBeHidden();
  await expect(board.locator('.connection-line[data-from="mr39"][data-to="hqc"]')).toHaveCount(1);
  const hqcComparison = details.locator('.related-button').filter({hasText:'HQC measures'});
  await expect(hqcComparison).toContainText('binary matrix rank');
  await hqcComparison.click();
  await expect(details.locator('.detail-card h2')).toHaveText('Hamming Quasi-Cyclic');
  await expect(details.locator('.related-button')).toHaveText(['Classic McEliece']);
  await page.keyboard.press('Escape');
  await mr39.click();
  await expect(toggle).toHaveAttribute('aria-expanded','false');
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
  await page.locator('#show-connections').click();
  await expect(page.locator('#show-connections')).toHaveAttribute('aria-pressed','false');
  await expect(board).not.toHaveClass(/show-connections/);
  const point=board.locator('[data-scheme="ml-kem"]'); await point.focus();await page.keyboard.press('Enter');
  await expect(page.locator('#mobile-details')).toBeVisible();
  await expect(page.locator('#mobile-details .challenge-action')).toHaveAttribute('href','#challenge/ml-kem/synthetic-current?view=challenge');
  await page.keyboard.press('Escape');await expect(point).toBeFocused();
});

for (const width of [1440, 390, 320]) test('All schemes map entry explains its scope at '+width+'px', async ({page}) => {
  await page.setViewportSize({width,height:900}); await useDataSaver(page); await signIn(page);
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
  await entry.focus(); await page.keyboard.press('Tab'); await page.keyboard.press('Shift+Tab');
  await expect(entry).toBeFocused(); await expect(hint).toBeVisible();
  await page.keyboard.press('Escape'); await expect(hint).toBeHidden();
  await page.keyboard.press('Enter');
  await expect(page.locator('[data-nb="notes-title"]')).toHaveText('All schemes (map)');
  await expect(page.locator('#challenges-only')).toHaveAttribute('aria-pressed','false');
  await expect(page.locator('#show-connections')).toHaveAttribute('aria-pressed','true');
});
