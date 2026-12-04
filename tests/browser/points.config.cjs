const base = require('./playwright.config.cjs');
const port = Number(process.env.CRUCIBLE_POINTS_PORT || 8030);
if (!Number.isInteger(port) || port < 1024 || port > 65535) throw new Error('Use a nonprivileged local test port.');
const origin = `http://127.0.0.1:${port}`;

// Scored recoveries and operator admissions need a separate catalogue/database.
// Never reuse or stop the ordinary preview on port 8029.
module.exports = {
  ...base,
  testMatch: 'points.check.cjs',
  outputDir: 'points-results',
  reporter: [['list'], ['html', {open: 'never', outputFolder: 'points-report'}]],
  use: {...base.use, baseURL: origin},
  webServer: {...base.webServer,
    command: '"' + (process.env.CRUCIBLE_BROWSER_PYTHON || 'python') + '" -B points_server.py --port ' + port,
    url: origin + '/health',
    timeout: 90000,
  },
};
