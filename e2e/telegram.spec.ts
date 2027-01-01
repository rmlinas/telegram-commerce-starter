import { createHmac } from 'node:crypto'
import { expect, test } from '@playwright/test'

function syntheticInitData(): string {
  const values: Record<string, string> = {
    auth_date: String(Math.floor(Date.now() / 1000)),
    query_id: 'AA-synthetic-browser-test',
    user: JSON.stringify({ id: 123456789, first_name: 'Synthetic', username: 'synthetic_telegram' }),
  }
  const dataCheckString = Object.keys(values).sort().map((key) => `${key}=${values[key]}`).join('\n')
  const secret = createHmac('sha256', 'WebAppData').update('playwright-bot-token').digest()
  const hash = createHmac('sha256', secret).update(dataCheckString).digest('hex')
  return new URLSearchParams({ ...values, hash }).toString()
}

test('synthetic signed Telegram bridge authenticates and survives reload @telegram-simulated', async ({ page }) => {
  const initData = syntheticInitData()
  await page.route('https://telegram.org/js/telegram-web-app.js', (route) => route.abort())
  await page.addInitScript(({ data }) => {
    ;(window as unknown as { Telegram: unknown }).Telegram = {
      WebApp: {
        initData: data,
        colorScheme: 'dark',
        themeParams: {},
        ready: () => undefined,
        expand: () => undefined,
        setHeaderColor: () => undefined,
        setBackgroundColor: () => undefined,
        onEvent: () => undefined,
        BackButton: { show: () => undefined, hide: () => undefined, onClick: () => undefined, offClick: () => undefined },
      },
    }
  }, { data: initData })
  await page.goto('/')
  await expect(page.getByTestId('catalog-view')).toBeVisible()
  await expect(page.getByTestId('login-view')).toHaveCount(0)
  await page.reload()
  await expect(page.getByTestId('catalog-view')).toBeVisible()
})
