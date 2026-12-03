const {test, expect, signIn, gate, navigationAction} = require('./helpers.cjs');

// UI-only measurements decorate an authorized fixture response. This never
// registers or publishes evidence; backend identity/ZIP checks have separate tests.
for (const width of [1440, 390]) {
  test(`resource timing keeps operation focus, history and evidence at ${width}px`, async ({page}, testInfo) => {
    await page.setViewportSize({width, height:1000});
    await page.route('**/api/schemes?*', async route => {
      const response=await route.fetch(); if(response.status()!==200) return route.fulfill({response});
      const data=await response.json();
      for(const scheme of data.schemes || (data.scheme ? [data.scheme] : [])) if(scheme.id==='teaching-dh-kem' && String(scheme.version)==='4') {
        scheme.record_inheritance=false;scheme.recovered_profile_ids=['dh-20','dh-160'];scheme.largest_recovered_profile_id='dh-160';
      }
      return route.fulfill({response,json:data});
    });
    await page.route('**/api/protocol/resources?*', async route => {
      // Fictional historical IDs are not in the disposable database. Check the
      // actual authenticated release read, then decorate it with UI-only history.
      const fixtureUrl = new URL(route.request().url()), query = fixtureUrl.searchParams;
      const authorizedUrl = new URL(fixtureUrl); authorizedUrl.searchParams.delete('publication_id');
      const response = await route.fetch({url: authorizedUrl.href});
      if (response.status() !== 200) return route.fulfill({response});
      const scheme = query.get('scheme_id'), version = query.get('version');
      if (scheme !== 'teaching-dh-kem' || version !== '4') return route.fulfill({response});
      const impl = {id:'browser-fixture',sha256:'a'.repeat(64)}, method='b'.repeat(64);
      const op = {complete:true,duration_ns:{n:100,median:2000,q1:1000,q3:3000}};
      const rows = [20,21].map(n=>({configuration:String(n),sizes_bytes:{public_key:32,ciphertext:64,private_key:48},
        communication:{fresh_exchange_bytes:96,cached_exchange_bytes:64},
        native_evidence:[{comparison_profile:method,implementation:impl,platform_identified:true,
          computation:{keygen:op,encapsulate:{...op,duration_ns:{...op.duration_ns,median:4000,q1:3000,q3:5000}},decapsulate:{...op,duration_ns:{...op.duration_ns,median:8000,q1:7000,q3:9000}}},
          first_call:{keygen:{complete:true,duration_ns:{n:5,median:6000,q1:5000,q3:7000}}},
          profile:{method:{id:'serialized-native-honest-v2'},environment:{os:'Linux',cpu:'Synthetic browser fixture'},sampling:{workers:5,trials:20}},
          memory_components:{'keygen:rss':{complete:true,values:{n:5,max:8192}}}}],
        stack_evidence:[{implementation:impl,comparison_profile:method,operations:{keygen:{measured:5,planned:5,max_observed_bytes:256}}}],
        memory_evidence:[{implementation:impl,comparison_profile:method,operations:{keygen:{measured:2,planned:2,max_observed_bytes:1024}}}]}));
      const publication={completeness:'complete',id:'c'.repeat(64),received_at:1800000000,
        binding:{implementation:impl,profiles:[20,21].map(n=>({profile_id:'dh-'+n,configuration:String(n)}))},
        source:{repository:'countableclouds/crucible-schemes',commit:'d'.repeat(40),run_id:'12345'}};
      const earlier={...publication,id:'e'.repeat(64)}, historical=query.has('publication_id');
      await route.fulfill({response,json:{scheme_id:scheme,version,state:historical?'outdated':'current',selected_historical:historical,
        historical:[earlier],publication:historical?earlier:publication,resources:{configurations:rows}}});
    });
    await page.goto('/#scheme/teaching-dh-kem/4');
    await signIn(page,'bob',{navigate:false});
    await expect(page.locator('#overview-resources')).toHaveAttribute('open','');
    const card=page.locator('#overview-chart-computation');
    await expect(page.locator('#overview-badge-computation')).toHaveText('Current');
    for(const name of ['public','cipher','computation','security']) {
      const graph=page.locator('#overview-chart-'+name);
      await expect(graph.locator('.chart-recovery-line')).toHaveCount(1);
      await expect(graph.locator('.chart-recovery-line')).toHaveAttribute('data-profile-id','dh-160');
      if(name==='cipher')await page.locator('.resource-size-options').getByRole('tab',{name:'Ciphertext',exact:true}).click();
      await expect(graph.locator('.chart-recovery-area')).toBeVisible();
      if(name==='cipher')await page.locator('.resource-size-options').getByRole('tab',{name:'Public key',exact:true}).click();
    }
    const operation=card.getByLabel('Operation',{exact:true});
    await expect(page.locator('#overview-title-computation')).toHaveText('Computation');
    await expect(operation.locator('option')).toHaveText(['Key generation','Encapsulation','Decapsulation']);
    for (const name of ['public','cipher','computation']) {
      const graph=page.locator('#overview-chart-'+name);
      if (name !== 'public') await expect(graph.getByLabel('Measure',{exact:true})).toHaveCount(0);
      else await expect(graph.getByLabel('Measure',{exact:true}).locator('option')).toHaveCount(2);
      await expect(graph.locator('details').getByLabel('Report',{exact:true})).toBeHidden();
      await expect(graph.getByLabel('Measurement profile',{exact:true})).toHaveCount(0);
      await expect(graph.locator('option[value="legacy"]')).toHaveCount(0);
    }
    await expect(card.locator('.resource-whisker')).toHaveCount(0);
    await expect(card.locator('.resource-whisker-cap')).toHaveCount(0);
    await expect(card.locator('.chart-point title').first()).toContainText('median 2 microseconds; middle 50% 1–3 microseconds; 100 samples');
    await card.getByText('Values, method & source',{exact:true}).click();
    await expect(card.getByRole('columnheader',{name:'Middle 50% (µs)',exact:true})).toBeVisible();
    await expect(card).toContainText('not a confidence interval or a hardware correction');
    await page.screenshot({path:testInfo.outputPath('resource-timing.png'),fullPage:true});
    await operation.focus();
    await operation.selectOption('encapsulate');
    await expect(operation).toBeFocused();
    await expect(card.locator('.chart-point')).toHaveCount(2);
    await expect(card.locator('.chart-point').first()).toHaveAttribute('data-value','4');
    await operation.selectOption('decapsulate');
    await expect(operation).toBeFocused();
    await expect(card.locator('.chart-point').first()).toHaveAttribute('data-value','8');
    await expect(card.locator('option[value="rss"]')).toHaveCount(0);
    await card.locator('details').getByLabel('Report',{exact:true}).selectOption('e'.repeat(64));
    await expect(page.locator('#overview-badge-computation')).toHaveText('Historical');
    await expect(card.locator('.chart-point').first()).toHaveAttribute('data-value','8');
    await expect(operation).toHaveValue('decapsulate');
    await card.locator('details').getByLabel('Report',{exact:true}).selectOption('current');
    await expect(card.getByRole('link',{name:'Download measurements & evidence'})).toHaveAttribute('href',/\/api\/resource-publications\/[a-f0-9]{64}\/download/);
    await expect(card).toContainText('browser-fixture');
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
    await page.screenshot({path:testInfo.outputPath('resource-operation-history.png'),fullPage:true});
    await navigationAction(page, '#nav-challenge');
    await page.goto('/#scheme/teaching-dh-kem/4');
    await expect(page.locator('#overview-badge-computation')).toHaveText('Current');
  });

  test(`missing resources preserve card geometry without a legacy fallback at ${width}px`, async ({page}, testInfo) => {
    await page.setViewportSize({width, height:1000});
    const ready = gate(), release = gate();
    await page.route('**/api/protocol/resources?*', async route => {
      const response = await route.fetch();
      if (response.status() !== 200) return route.fulfill({response});
      const query = new URL(route.request().url()).searchParams;
      ready.resolve(); await release.promise;
      return route.fulfill({response, json: {scheme_id: query.get('scheme_id'), version: query.get('version'),
        state: 'outdated', publication: null, resources: null, historical: []}});
    });
    await page.goto('/#scheme/teaching-dh-kem/4');
    await signIn(page, 'bob', {navigate:false});
    await expect(page.locator('#overview-resources')).toHaveAttribute('open','');
    await ready.promise;
    const chart = page.locator('#overview-chart-public');
    await expect(chart.getByLabel('Measure', {exact:true})).toBeVisible();
    const card = chart.locator('..'), initial = await card.boundingBox();
    await expect(chart.locator('.chart-point')).toHaveCount(0);
    release.resolve();
    await expect(chart).toContainText('Resources not calculated');
    await expect(page.locator('#overview-badge-public')).toHaveText('Outdated');
    const settled = await card.boundingBox();
    expect(Math.abs(initial.height - settled.height)).toBeLessThan(2);
    await expect(chart.getByLabel('Report', {exact:true})).toHaveCount(0);
    await expect(chart).not.toContainText('Earlier site reference');
    await chart.getByLabel('Measure', {exact:true}).selectOption('fresh');
    await expect(chart).toContainText('Resources not calculated');
    await expect(chart.locator('.chart-point')).toHaveCount(0);
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
    await page.screenshot({path:testInfo.outputPath('resource-not-calculated.png'),fullPage:true});
  });
}
