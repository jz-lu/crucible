const base = require('./playwright.config.cjs');

// A separate portable catalogue exercises real participation policy. Historical
// lifecycle journeys keep their deliberately unlocked synthetic fixture.
module.exports = {
  ...base,
  testMatch: '*.policy.cjs',
  outputDir: 'participation-results',
  reporter: [['list'], ['html', {open: 'never', outputFolder: 'participation-report'}]],
  use: {...base.use, baseURL:'http://127.0.0.1:8057'},
  webServer: {...base.webServer,
    command:'"'+(process.env.CRUCIBLE_BROWSER_PYTHON || 'python')+'" -B server.py --port 8057 --participation-policy-fixtures',
    url:'http://127.0.0.1:8057/health',
  },
};
