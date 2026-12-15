import { defineConfig } from '@playwright/test'

const remote = process.env.BASE_URL

const phone = {
  viewport: { width: 390, height: 844 },
  deviceScaleFactor: 3,
  isMobile: true,
  hasTouch: true,
}

export default defineConfig({
  testDir: 'e2e',
  timeout: 60_000,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [['list'], ['html', { open: 'never' }]] : 'list',
  use: {
    baseURL: remote ?? 'http://localhost:4173',
    locale: 'en-IE',
    timezoneId: 'Europe/Dublin',
    trace: 'retain-on-failure',
  },
  projects: [
    { name: 'phone', use: { browserName: 'chromium', ...phone }, testIgnore: /display|desktop/ },
    {
      name: 'laptop',
      use: { browserName: 'chromium', viewport: { width: 1280, height: 800 } },
      testMatch: /desktop/,
    },
    {
      name: 'ipad',
      use: {
        browserName: 'chromium',
        viewport: { width: 1180, height: 820 },
        deviceScaleFactor: 2,
        hasTouch: true,
      },
      testMatch: /display/,
    },
  ],
  webServer: remote
    ? undefined
    : {
        command: 'npm run build:mock && npx vite preview --mode mock --port 4173 --strictPort',
        url: 'http://localhost:4173',
        reuseExistingServer: !process.env.CI,
        timeout: 120_000,
      },
})
