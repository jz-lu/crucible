const base = require('./playwright.config.cjs');
module.exports = {
  ...base,
  testMatch:'public-signup.cases.cjs',
  outputDir:'public-signup-results',
  reporter:[['list']],
  webServer:{...base.webServer,command:base.webServer.command + ' --public-signup'},
};
