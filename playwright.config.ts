import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: './e2e',
  testIgnore: /manual\.spec\.ts/,
  fullyParallel: false,
  workers: 1,
  timeout: 120_000,
  expect: { timeout: 10_000 },
  use: {
    baseURL: 'http://127.0.0.1:5173',
    viewport: { width: 390, height: 844 },
    headless: true,
    trace: 'retain-on-failure',
  },
  webServer: [
    {
      command: 'rm -f data/e2e.sqlite3 data/e2e.sqlite3-shm data/e2e.sqlite3-wal && uv run uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000',
      url: 'http://127.0.0.1:8000/api/health',
      reuseExistingServer: !process.env.CI,
      env: {
        APP_ENV: 'development',
        ALLOW_DEMO_AUTH: 'true',
        PAYMENT_MODE: 'simulator',
        RATE_LIMIT_REQUESTS: '500',
        DATABASE_PATH: 'data/e2e.sqlite3',
        TELEGRAM_BOT_TOKEN: 'playwright-bot-token',
      },
    },
    {
      command: 'npm run dev -- --port 5173',
      url: 'http://127.0.0.1:5173',
      reuseExistingServer: !process.env.CI,
    },
  ],
})
