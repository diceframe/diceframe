import { defineConfig, devices } from '@playwright/test'

// 与 scripts/run_v3_e2e.py 共用 TRPG_E2E_PORT，未设置时默认 18000。
const e2ePort = process.env.TRPG_E2E_PORT || '18000'

export default defineConfig({
  testDir: './e2e',
  workers: 1,
  fullyParallel: false,
  // CI 偶发网络/渲染抖动自动重试 1 次；本地保持 0 次快速暴露问题。
  retries: process.env.CI ? 1 : 0,
  use: {
    baseURL: `http://127.0.0.1:${e2ePort}`,
    trace: 'retain-on-failure',
  },
  expect: {
    toHaveScreenshot: {
      animations: 'disabled',
      caret: 'hide',
      maxDiffPixelRatio: 0.01,
    },
  },
  snapshotPathTemplate: '{testDir}/__screenshots__/{projectName}/{arg}{ext}',
  projects: [
    {
      name: 'desktop-zh-CN',
      use: { ...devices['Desktop Chrome'], locale: 'zh-CN', viewport: { width: 1366, height: 900 } },
    },
    {
      name: 'desktop-en',
      use: { ...devices['Desktop Chrome'], locale: 'en', viewport: { width: 1366, height: 900 } },
    },
  ],
})
