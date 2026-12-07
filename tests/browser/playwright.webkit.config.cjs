// Focused Safari-engine checks, without Chromium-only permission overrides.
const base=require('./playwright.config.cjs');
module.exports={...base,testMatch:'agent-prompt-copy.spec.cjs',
  use:{...base.use,browserName:'webkit',launchOptions:{}}};
