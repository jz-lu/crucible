// Local counterpart of all six independent CI browser jobs. Each configuration
// gets a fresh server/database; continue after failures to report the full set.
const {spawnSync} = require('node:child_process');
const {dirname, join} = require('node:path');
const cli = join(dirname(require.resolve('playwright/package.json')), 'cli.js');
const configurations = ['playwright.config.cjs', 'participant.config.cjs', 'points.config.cjs'];
let failed = 0;
for (const config of configurations) {
  const started = Date.now();
  const result = spawnSync(process.execPath, [cli, 'test', '--config', config], {cwd:__dirname, stdio:'inherit'});
  const passed = !result.error && result.status === 0;
  if (!passed) failed++;
  console.log(`${passed ? 'PASS' : 'FAIL'} ${config} (${((Date.now()-started)/1000).toFixed(1)}s)`);
}
console.log(`${configurations.length-failed}/${configurations.length} browser configurations passed. No hosted services were tested.`);
process.exitCode = failed ? 1 : 0;
