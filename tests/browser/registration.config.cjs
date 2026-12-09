const base=require('./playwright.config.cjs');
module.exports={...base,
  testMatch:['registration-flow.spec.cjs','registration-races.spec.cjs','registration-rollout.spec.cjs','account-deletion.spec.cjs','public-preview.spec.cjs'],
  testIgnore:[],
  outputDir:'registration-results',reporter:[['list']],
  projects:[
    {name:'chromium',use:{browserName:'chromium'}},
    {name:'webkit',use:{browserName:'webkit',launchOptions:{}}}
  ],
  webServer:{...base.webServer,command:base.webServer.command+' --public-signup --registration-flow --public-preview-fixtures'}
};
