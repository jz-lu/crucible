const {test,expect,signIn,useDataSaver}=require('./helpers.cjs');

for(const width of [1440,390]) test('note sorting is selectable, retained and readable at '+width+'px',async({page},testInfo)=>{
  await page.setViewportSize({width,height:900});await useDataSaver(page);
  await page.goto('/#notebook');await signIn(page,'alice',{navigate:false});
  const sort=page.locator('[name="note-order"]');await expect(sort).toBeVisible();
  const response=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/notebook/notes'&&new URL(r.url()).searchParams.get('order')==='upvotes');
  await sort.selectOption('upvotes');const ranked=await response;expect(ranked.ok()).toBe(true);
  const result=await ranked.json(),votes=result.notes.map(n=>n.rating.raters);
  expect(votes).toEqual([...votes].sort((a,b)=>b-a));
  await expect(page).toHaveURL(/order=upvotes/);await expect(sort).toHaveValue('upvotes');
  await page.reload();await expect(sort).toHaveValue('upvotes');
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
  await page.screenshot({path:testInfo.outputPath('most-upvoted.png'),fullPage:true});
  await sort.selectOption('newest');await expect(page).not.toHaveURL(/order=upvotes/);
});
