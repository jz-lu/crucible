const {test,expect,signIn,useDataSaver}=require('./helpers.cjs');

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
