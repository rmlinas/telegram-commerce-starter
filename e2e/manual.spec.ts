import { execFileSync } from 'node:child_process'
import { expect, test, type Page } from '@playwright/test'

async function enterDemo(page: Page) {
  await page.goto('/')
  await page.getByTestId('demo-login').click()
  await expect(page.getByTestId('catalog-view')).toBeVisible()
}

async function fillAddress(page: Page) {
  await page.getByTestId('full-name').fill('Alice Demo')
  await page.getByTestId('street').fill('1 Demo Street')
  await page.getByTestId('city').fill('Test City')
  await page.getByTestId('postal-code').fill('10001')
  await page.getByTestId('country').fill('US')
  await page.getByTestId('phone').fill('+10000000000')
}

async function orders(page: Page) {
  const token = await page.evaluate(() => window.sessionStorage.getItem('mini-market-session'))
  const response = await page.request.get('/api/orders', { headers: { Authorization: `Bearer ${token || ''}` } })
  expect(response.status()).toBe(200)
  return await response.json()
}

async function purchaseSimpleProduct(page: Page, productTestId: string) {
  await page.getByTestId(productTestId).click()
  await page.getByTestId('add-to-cart').click()
  await page.getByTestId('go-to-cart').click()
  await page.getByTestId('checkout-link').click()
  await fillAddress(page)
  await page.getByTestId('review-quote').click()
  await expect(page.getByTestId('quote-review')).toBeVisible()
  await page.getByTestId('place-order').click()
  await expect(page.getByTestId('order-success')).toBeVisible()
  await expect(page.getByTestId('order-success')).toContainText('pending payment')
}

test('manual pending orders support consecutive checkout and merchant settlement', async ({ page }) => {
  await enterDemo(page)
  await purchaseSimpleProduct(page, 'product-pixel-planner')
  const first = (await orders(page))[0]
  await page.getByTestId('start-new-checkout').click()
  await expect(page.getByTestId('checkout-empty')).toBeVisible()
  await expect(page.getByTestId('pending-recovery')).toContainText('1 unresolved')
  const recovery = await page.evaluate(() => Object.keys(window.sessionStorage)
    .filter((key) => key.startsWith('mini-market-checkout-recoveries-'))
    .map((key) => window.sessionStorage.getItem(key) || '')
    .join('\n'))
  expect(recovery).toContain(String(first.id))
  expect(recovery).not.toContain('1 Demo Street')
  await page.getByTestId('nav-catalog').click()
  await purchaseSimpleProduct(page, 'product-focus-set')
  const second = (await orders(page))[0]
  expect(second.id).not.toBe(first.id)
  await page.getByRole('button', { name: 'Sign out', exact: true }).click()
  await page.getByTestId('merchant-demo-login').click()
  await page.getByTestId('nav-merchant').click()
  await expect(page.getByTestId('merchant-view')).toBeVisible()
  await page.getByTestId('merchant-order-search').fill(String(first.id))
  await page.getByTestId('filter-orders').click()
  const merchantOrder = page.getByTestId(`merchant-order-${first.id}`)
  await expect(merchantOrder).toBeVisible()
  await merchantOrder.getByRole('button', { name: 'Confirm payment', exact: true }).click()
  await expect(merchantOrder).toContainText('paid')
  await page.getByRole('button', { name: 'Sign out', exact: true }).click()
  await page.getByTestId('demo-login').click()
  await page.goto('/#/checkout')
  await expect(page.getByTestId('order-success')).toHaveCount(0)
  await expect(page.getByTestId('checkout-empty')).toBeVisible()
  const recovered = await page.evaluate(() => Object.keys(window.sessionStorage)
    .filter((key) => key.startsWith('mini-market-checkout-recoveries-'))
    .flatMap((key) => JSON.parse(window.sessionStorage.getItem(key) || '[]')))
  expect(recovered.some((item) => item.orderId === first.id)).toBe(false)
  const finalOrders = await orders(page)
  expect(finalOrders.find((item) => item.id === first.id).status).toBe('paid')
  expect(finalOrders.find((item) => item.id === second.id).status).toBe('pending_payment')
})

test('expired reloaded draft is cleared and a new cart can check out', async ({ page }) => {
  await enterDemo(page)
  await purchaseSimpleProduct(page, 'product-pixel-planner')
  const order = (await orders(page))[0]
  execFileSync('uv', ['run', 'python', '-c', [
    "import sqlite3, sys",
    "connection = sqlite3.connect('data/e2e-manual.sqlite3')",
    "connection.execute('UPDATE orders SET expires_at = 0 WHERE id = ?', (int(sys.argv[1]),))",
    'connection.commit()',
    'connection.close()',
  ].join('\n'), String(order.id)])
  await page.reload()
  await expect(page.getByTestId('order-success')).toContainText('expired')
  const stored = await page.evaluate(() => Object.keys(window.sessionStorage)
    .map((key) => window.sessionStorage.getItem(key) || '')
    .join('\n'))
  expect(stored).not.toContain('1 Demo Street')
  const drafts = await page.evaluate(() => Object.keys(window.sessionStorage).filter((key) => key.startsWith('mini-market-checkout-draft-')))
  expect(drafts).toEqual([])
  await page.getByTestId('start-new-checkout').click()
  await expect(page.getByTestId('checkout-empty')).toBeVisible()
  await page.getByTestId('nav-catalog').click()
  await purchaseSimpleProduct(page, 'product-focus-set')
  const finalOrders = await orders(page)
  expect(finalOrders[0].status).toBe('pending_payment')
  expect(finalOrders[0].id).not.toBe(order.id)
})
