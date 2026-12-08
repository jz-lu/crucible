const {test,expect,signIn}=require('./helpers.cjs');

async function home(page){
  await page.emulateMedia({reducedMotion:'reduce'});
  await page.goto('/#home');await signIn(page,'alice',{navigate:false});
}
async function trackNativeCopies(page){
  // Exercise the actual permitted Clipboard API independently of the Linux
  // headless browser's default permission policy. Denial/fallback is tested
  // separately below; WebKit uses its native user-gesture permission path.
  if(page.context().browser().browserType().name()==='chromium'){
    await page.context().grantPermissions(['clipboard-write'],{origin:new URL(page.url()).origin});
  }
  await page.bringToFront();
  await page.evaluate(()=>{
    window.completedPromptCopies=[];
    const native=navigator.clipboard.writeText.bind(navigator.clipboard);
    navigator.clipboard.writeText=text=>native(text).then(()=>{completedPromptCopies.push(text);});
  });
}

for(const width of [1440,390,320]){
  test.describe('agent actions at '+width+'px',()=>{
    test.use({viewport:{width,height:1000}});
    test('native clipboard works for home, bounty, proposal and challenge prompts',async({page},info)=>{
      await home(page);await trackNativeCopies(page);
      const root=page.locator('#home-agent-entry .agent-workflow');
      await root.locator('summary').click();
      await root.getByRole('button',{name:'Copy prompt',exact:true}).click();
      await expect(root.getByRole('button',{name:'Copied',exact:true})).toBeVisible();
      await page.screenshot({path:info.outputPath('home-copy.png')});
      await root.getByRole('button',{name:'Close agent prompt'}).click();
      await expect(root).not.toHaveAttribute('open','');

      await page.goto('/#bounties');
      await page.getByRole('button',{name:'Propose a bounty',exact:true}).click();
      await page.getByLabel('The task',{exact:true}).fill('Unsaved clipboard check');
      const bounty=page.locator('[data-bounty-agent]');
      await bounty.locator('summary').click();
      await bounty.getByRole('button',{name:'Copy prompt',exact:true}).click();
      await expect(bounty.getByRole('button',{name:'Copied',exact:true})).toBeVisible();
      await page.screenshot({path:info.outputPath('bounty-copy.png')});
      await bounty.getByRole('button',{name:'Close agent prompt'}).click();

      await page.goto('/#propose');await page.locator('#proposal-use-agent').click();
      await page.locator('#copy-proposal-agent').click();
      await expect(page.locator('#copy-proposal-agent')).toHaveText('Copied');

      await page.goto('/#challenge/teaching-dh-kem/4?view=challenge');
      await expect(page.locator('#workspace')).toBeVisible();
      if(await page.locator('#issue-button').isVisible())await page.locator('#issue-button').click();
      await expect(page.locator('#challenge-active')).toBeVisible();
      await page.locator('#copy-challenge-agent').click();
      await expect(page.locator('#copy-challenge-agent')).toHaveText('Copied');
      const copies=await page.evaluate(()=>completedPromptCopies);
      expect(copies).toHaveLength(4);
      expect(copies[0]).toContain('understand how Crucible works');
      expect(copies[1]).toContain('Unsaved clipboard check');
      expect(copies[2]).toContain('/api/protocol/proposal-guide');
      expect(copies[3]).toContain('get --challenge-id');
      // The short proposal handoff intentionally links its guide/contract;
      // the other three prompts include the client download directly.
      for(const value of [copies[0],copies[1],copies[3]])expect(value).toContain('/api/agent/client');
      expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
    });

    test('copy failure stays usable and late completion cannot revive a dismissed prompt',async({page})=>{
      await home(page);
      const root=page.locator('#home-agent-entry .agent-workflow');
      await root.locator('summary').click();
      await page.evaluate(()=>{navigator.clipboard.writeText=async()=>{throw Error('Synthetic clipboard denial');};});
      await root.getByRole('button',{name:'Copy prompt',exact:true}).click();
      await expect(root.locator('[role=status]')).toHaveText('Select the prompt and copy it.');
      expect(await page.evaluate(()=>String(getSelection()))).toContain('/api/agent/client');
      await expect(root.getByRole('button',{name:'Copied',exact:true})).toHaveCount(0);
      await page.keyboard.press('Escape');await expect(root).not.toHaveAttribute('open','');
      await root.locator('summary').click();
      await page.locator('#site-brand').focus();await expect(root).not.toHaveAttribute('open','');
      await root.locator('summary').click();
      await page.locator('#home-title').click();await expect(root).not.toHaveAttribute('open','');
      await root.locator('summary').click();
      await page.evaluate(()=>{navigator.clipboard.writeText=()=>new Promise(resolve=>{window.completePromptCopy=resolve;});});
      await root.getByRole('button',{name:'Copy prompt',exact:true}).click();
      await expect(root.locator('.agent-copy')).toBeDisabled();
      await page.goto('/#about');await page.evaluate(()=>completePromptCopy());
      await expect(root).not.toHaveAttribute('open','');
      await page.goto('/#home');await root.locator('summary').click();
      await expect(root.getByRole('button',{name:'Copy prompt',exact:true})).toBeEnabled();
    });

    test('nearby account and navigation actions survive keyboard-to-pointer changes',async({page},info)=>{
      await home(page);
      await page.locator('#account-handle').focus();await page.keyboard.press('ArrowDown');
      const feedback=page.locator('#account-menu-panel').getByRole('button',{name:'Feedback',exact:true});
      await expect(feedback).toBeVisible();await feedback.click();
      await expect(page.locator('#feedback-dialog')).toBeVisible();
      await page.screenshot({path:info.outputPath('feedback-action.png')});
      await page.keyboard.press('Escape');
      await page.locator('#account-handle').focus();await page.keyboard.press('ArrowDown');
      await page.locator('#site-brand').focus();
      await expect(page.locator('#account-menu-panel')).toBeHidden();
      await page.locator('#account-handle').focus();await page.keyboard.press('ArrowDown');
      await page.keyboard.press('Escape');
      await expect(page.locator('#account-menu-panel')).toBeHidden();
      if(width<1180){
        await page.locator('#primary-nav-toggle').click();
        await page.locator('#nav-challenge').focus();
        await page.locator('#site-brand').focus();
        await expect(page.locator('#primary-nav-toggle')).toHaveAttribute('aria-expanded','false');
        await page.locator('#primary-nav-toggle').click();
        await page.locator('#nav-challenge').focus();
      }
      await page.locator('#nav-bounties').click();
      await expect(page.locator('[data-nb=bounties]')).toBeVisible();
      expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
    });
  });
}

test.describe('touch activation',()=>{
  test.use({viewport:{width:390,height:844},hasTouch:true,isMobile:true});
  test('copy and feedback remain reachable by tapping',async({page})=>{
    await home(page);await trackNativeCopies(page);
    const root=page.locator('#home-agent-entry .agent-workflow');
    await root.locator('summary').tap();
    await root.getByRole('button',{name:'Copy prompt',exact:true}).tap();
    await expect(root.getByRole('button',{name:'Copied',exact:true})).toBeVisible();
    expect((await page.evaluate(()=>completedPromptCopies)).length).toBe(1);
    await root.getByRole('button',{name:'Close agent prompt'}).tap();
    await page.locator('#account-handle').tap();
    await page.locator('#account-menu-panel').getByRole('button',{name:'Feedback',exact:true}).tap();
    await expect(page.locator('#feedback-dialog')).toBeVisible();
    await page.getByRole('button',{name:'Close feedback',exact:true}).tap();
    await expect(page.locator('#feedback-dialog')).toBeHidden();
  });
});

test('desktop navigation mouse clicks do not flash a keyboard focus box',async({page},info)=>{
  await home(page);await page.locator('#nav-challenge').click();
  await expect(page.locator('#catalogue-workspace')).toBeVisible();
  const bounties=page.locator('#nav-bounties'),box=await bounties.boundingBox();
  await page.mouse.move(box.x+box.width/2,box.y+box.height/2);await page.mouse.down();
  expect(await bounties.evaluate(e=>e.matches(':focus-visible'))).toBe(false);
  await page.screenshot({path:info.outputPath('desktop-pointer-down.png')});
  await page.mouse.up();await expect(page.locator('[data-nb=bounties]')).toBeVisible();
  // Safari's default Tab policy may skip buttons. Check keyboard modality
  // without making this regression depend on the host's full-keyboard setting.
  await bounties.focus();await page.keyboard.press('ArrowRight');
  await expect(bounties).toBeFocused();
  expect(await bounties.evaluate(e=>e.matches(':focus-visible'))).toBe(true);
});
