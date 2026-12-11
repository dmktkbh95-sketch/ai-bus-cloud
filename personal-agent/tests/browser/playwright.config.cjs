const {defineConfig, devices} = require('@playwright/test');

module.exports = defineConfig({
  testDir: '.',
  testMatch: 'site-handoff.spec.cjs',
  timeout: 20000,
  retries: 0,
  workers: 1,
  use: {...devices['Pixel 7'], baseURL: 'http://127.0.0.1:8765'},
  webServer: {
    command: 'python3 -m http.server 8765 --bind 127.0.0.1 --directory ../../app',
    url: 'http://127.0.0.1:8765/site-handoff.html',
    reuseExistingServer: false,
    timeout: 10000,
  },
});
