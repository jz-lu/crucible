const {test, expect, signIn, notebookReady, publishOwnNote} = require('./helpers.cjs');

for (const width of [1440, 390, 320]) {
  test(`permanent note references stay quiet, searchable and exact at ${width}px`, async ({page}, testInfo) => {
    await page.setViewportSize({width, height: 1000});
    // Mutating fixtures own a separate actor so read-only neighboring suites
    // continue to see their exact seeded account, regardless of file order.
    await signIn(page, 'numbers');
    await notebookReady(page, 'numbers');
    const title = `Numeric reference browser fixture ${width} ${testInfo.project.name}`;
    const created = await page.evaluate(async title => api('/api/notebook/notes', {
      idempotency_key: crypto.randomUUID(),
      content: {title, claim: 'Disposable reference and layout check.',
        conditions: 'Synthetic browser fixture only.', body: 'A private fixture body.', tags: ['fixture']},
    }), title);
    const note = created.note;
    expect(note.number).toBeGreaterThan(0);
    const label = '#' + String(note.number).padStart(4, '0');
    const workspace = page.locator('#notebook-workspace');
    await workspace.locator('[name="visibility"]').selectOption('mine');
    const row = workspace.locator('.nb-entry').filter({hasText: title});
    await expect(row).toHaveCount(1);
    expect(await row.evaluate(element => element.scrollWidth <= element.clientWidth)).toBe(true);
    await workspace.locator('[data-nb="search"]').fill(label);
    await expect(workspace.locator('.nb-entry')).toHaveCount(1);
    await expect(row).toContainText(title);
    await row.locator('.nb-title').click();
    const reader = workspace.locator('[data-nb="full"]');
    await expect(reader.locator('.nb-full-title')).toHaveText(title);
    await expect(reader.getByRole('heading',{level:1,name:title,exact:true})).toBeVisible();
    await expect(workspace.locator('.nb-heading')).toBeHidden();
    for(const name of ['files','publish-all','new'])await expect(workspace.locator('[data-nb="'+name+'"]')).toBeHidden();
    expect((await reader.boundingBox()).width).toBeGreaterThanOrEqual(Math.min(960,(await workspace.boundingBox()).width-2));
    await expect(reader.locator('.nb-note-number')).toHaveText(label);
    const cite=reader.getByRole('button',{name:'Cite passage at line 1',exact:true});
    await expect(cite).toHaveCount(0);
    await publishOwnNote(page, note, 'numbers');
    // Restore keyboard focus after closing; Safari pointer clicks need not
    // focus a button in the first place.
    await cite.focus(); await page.keyboard.press('Enter');
    const dialog=workspace.locator('dialog[data-nb="dialog"]');
    await expect(dialog.locator('.nb-citation-number')).toHaveText(label + ' · revision 1 · body line 1');
    const citation=await dialog.locator('[name="citation-link"]').inputValue();
    expect(citation).toContain('note=' + encodeURIComponent(note.id));
    expect(citation).toContain('revision=1');
    expect(citation).toContain('sha256=' + note.content_sha256);
    expect(citation).toContain('location=L1');
    expect(await dialog.evaluate(element => element.scrollWidth <= element.clientWidth)).toBe(true);
    await dialog.locator('[data-nb="close"]').click();
    await expect(cite).toBeFocused();
    await page.reload();
    await expect(reader.locator('.nb-note-number')).toHaveText(label);
    await expect(reader.locator('.nb-full-title')).toHaveText(title);
    await page.screenshot({path: testInfo.outputPath('reader-reference.png'), fullPage: true});
    await reader.locator('.nb-back').click();await expect(workspace.locator('.nb-heading')).toBeVisible();
  });
}
