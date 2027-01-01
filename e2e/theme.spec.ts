import { expect, test } from '@playwright/test'

for (const mode of ['standalone', 'sdk', 'host']) {
  test(`theme follows the active environment: ${mode}`, async ({ page }) => {
    await page.route('https://telegram.org/js/telegram-web-app.js', route => route.abort())
    await page.emulateMedia({ colorScheme: 'dark' })
    if (mode !== 'standalone') {
      await page.addInitScript((hosted) => {
        Object.assign(window, {
          Telegram: {
            WebApp: {
              platform: hosted ? 'android' : 'unknown',
              initData: '',
              colorScheme: 'light',
              themeParams: {},
              ready() {}, expand() {}, setHeaderColor() {}, setBackgroundColor() {},
              onEvent(name: string, handler: () => void) {
                window.addEventListener(name, handler)
              },
            },
          },
        })
      }, mode === 'host')
    }
    await page.goto('/')
    const html = page.locator('html')
    await expect(html).toHaveAttribute('data-theme', mode === 'host' ? 'light' : 'dark')
    if (mode === 'host') {
      await page.evaluate(() => {
        Object.assign(Reflect.get(window, 'Telegram').WebApp, { colorScheme: 'dark' })
        window.dispatchEvent(new Event('themeChanged'))
      })
      await expect(html).toHaveAttribute('data-theme', 'dark')
    } else {
      await page.emulateMedia({ colorScheme: 'light' })
      await expect(html).toHaveAttribute('data-theme', 'light')
      await page.emulateMedia({ colorScheme: 'dark' })
      await expect(html).toHaveAttribute('data-theme', 'dark')
    }
  })
}
