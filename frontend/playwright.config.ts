import { defineConfig, devices } from '@playwright/test'
export default defineConfig({
  testDir:'./tests', outputDir:'../docs/evidence/playwright-results', fullyParallel:false, workers:1, timeout:60000, expect:{timeout:20000},
  use:{baseURL:process.env.TRUSTMESH_URL||'http://localhost:5173',trace:'retain-on-failure',screenshot:'only-on-failure'},
  projects:[{name:'chromium',use:{...devices['Desktop Chrome'],viewport:{width:1440,height:900}}}],
  reporter:[['list'],['html',{open:'never',outputFolder:'../docs/evidence/playwright-report'}]],
})
