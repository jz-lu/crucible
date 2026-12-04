const {test,expect,signIn,useDataSaver}=require('./helpers.cjs');

for (const width of [1440,390]) test('readable DH routes preserve old links and Back at '+width+'px',async({page})=>{
  await page.setViewportSize({width,height:950}); await useDataSaver(page);
  const ids=[];
  page.on('request',request=>{
    const url=new URL(request.url());
    if(url.pathname==='/api/schemes' && url.searchParams.has('scheme_id')) ids.push(url.searchParams.get('scheme_id'));
  });
  await page.goto('/#scheme/teaching-dh-kem/7?section=how-it-works');
  await signIn(page,'alice',{navigate:false});
  await expect(page).toHaveURL(/#scheme\/finite-field-dh\/7\?section=how-it-works$/);
  await expect(page.locator('#overview-workspace')).toBeVisible();
  await page.getByRole('link',{name:'How the security assumptions are used',exact:true}).click();
  await page.getByRole('dialog',{name:'How the assumptions are used',exact:true})
    .getByRole('link',{name:'Read security argument',exact:true}).click();
  await expect(page.locator('[data-nb="full"] .nb-full-title')).toBeVisible();
  await page.goBack();
  await expect(page).toHaveURL(/#scheme\/finite-field-dh\/7\?section=how-it-works$/);
  await expect(page.locator('#overview-workspace')).toBeVisible();
  // The old standalone assumptions page is still a supported bookmark even
  // though current overviews link directly to ordinary notes.
  await page.goto('/#scheme/teaching-dh-kem/7/assumptions');
  await expect(page).toHaveURL(/#scheme\/finite-field-dh\/7\/assumptions$/);
  await expect(page.locator('#assumptions-workspace')).toBeVisible();
  expect(ids.length).toBeGreaterThan(0);
  expect(ids.every(id=>id==='teaching-dh-kem')).toBe(true);
});

for (const width of [1440,390]) test('foundation map links open ordinary readable notes at '+width+'px',async({page},testInfo)=>{
  test.setTimeout(75000);
  await page.setViewportSize({width,height:950});await useDataSaver(page);
  await page.goto('/#challenge');await signIn(page,'alice',{navigate:false});
  const writes=[];page.on('request',request=>{if(request.method()==='POST')writes.push(new URL(request.url()).pathname);});
  const map=page.locator('.nb-map-panel'),reader=page.locator('[data-nb="full"]');
  for(const [scheme,note] of [['rsa-kem','research-rsa-kem'],['teaching-dh-kem','research-finite-field-dh'],
      ['dhkem-x25519','research-elliptic-curve-dh'],['frodokem','research-frodokem'],
      ['hqc','research-hqc'],['classic-mceliece','research-classic-mceliece'],
      ['sntrup','research-streamlined-ntru-prime'],['ml-kem','research-ml-kem']]){
    await page.goto('/#challenge?view=map');
    await map.locator('[data-scheme="'+scheme+'"]').click();
    if (scheme === 'teaching-dh-kem') {
      const parameters = map.getByRole('link',{name:'View parameters',exact:true});
      await expect(parameters).toHaveAttribute('href','#scheme/finite-field-dh/7');
    }
    const link=map.getByRole('link',{name:'Read research note',exact:true});
    await expect(link).toBeVisible();await expect(link).toHaveAttribute('href',new RegExp(note));
    await link.click();await expect(reader.locator('.nb-full-title')).toBeVisible();
    await expect(reader).not.toContainText('Archived from the featured collection');
    await expect(reader.getByRole('button',{name:'Human Explanation',exact:true})).toHaveAttribute('aria-pressed','true');
    await expect(reader.locator('#nb-readable-view')).toBeVisible();
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
    if(scheme==='sntrup') {
      await expect(reader.locator('#nb-readable-view')).toContainText('18 settings');
      await expect(reader.locator('#nb-readable-view')).toContainText('macOS and Linux');
    }
    await page.screenshot({path:testInfo.outputPath(scheme+'-readable.png')});
  }
  await expect(reader.locator('#nb-readable-view')).toContainText('A progression to ML-KEM-512');
  await expect(reader.locator('#nb-readable-view')).toContainText('32-byte shared key');
  await page.screenshot({path:testInfo.outputPath('ML-KEM-readable.png')});
  await reader.getByRole('button',{name:'Research details',exact:true}).click();
  await expect(reader).toContainText('Exact conditional bounds');
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
  expect(writes).toEqual([]);
});
