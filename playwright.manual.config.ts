import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: './e2e',
  testMatch: /manual\.spec\.ts/,
  fullyParallel: false,
  workers: 1,
  timeout: 120_000,
  expect: { timeout: 10_000 },
  use: {
    baseURL: 'http://127.0.0.1:5174',
    viewport: { width: 390, height: 844 },
    headless: true,
    trace: 'retain-on-failure',
  },
  webServer: [
    {
      command: 'rm -f data/e2e-manual.sqlite3 data/e2e-manual.sqlite3-shm data/e2e-manual.sqlite3-wal && uv run uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8001',
      url: 'http://127.0.0.1:8001/api/health',
      reuseExistingServer: !process.env.CI,
      env: {
        APP_ENV: 'development',
        ALLOW_DEMO_AUTH: 'true',
        PAYMENT_MODE: 'manual',
        RATE_LIMIT_REQUESTS: '500',
        DATABASE_PATH: 'data/e2e-manual.sqlite3',
        TELEGRAM_BOT_TOKEN: 'playwright-manual-bot-token',
      },
    },
    {
      command: 'npm run dev -- --port 5174',
      url: 'http://127.0.0.1:5174',
      reuseExistingServer: !process.env.CI,
      env: {
        API_PROXY_TARGET: 'http://127.0.0.1:8001',
      },
    },
  ],
})
