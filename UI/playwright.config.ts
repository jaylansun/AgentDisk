import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: 'tests',
  workers: 1,
  timeout: 45000,
  use: {
    channel: 'chrome',
    headless: true,
    viewport: { width: 1060, height: 800 },
    locale: 'zh-CN',
    colorScheme: 'light',
    launchOptions: { timeout: 75000 },
  },
})
