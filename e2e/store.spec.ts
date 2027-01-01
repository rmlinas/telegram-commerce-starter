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

async function demoToken(page: Page, user: 'alice' | 'merchant') {
  const response = await page.request.post('/api/auth/demo', { data: { user } })
  expect(response.status()).toBe(200)
  return (await response.json()).session_token as string
}

async function createApiProduct(page: Page, token: string, slug: string, stock = 10) {
  const response = await page.request.post('/api/merchant/products', {
    headers: { Authorization: `Bearer ${token}` },
    data: {
      category_id: 1,
      slug,
      name: slug,
      description: 'Synthetic browser pagination product',
      image_urls: [],
      active: true,
      options: [],
      variants: [{
        sku: slug.toUpperCase(),
        name: 'Standard',
        price_cents: 1000,
        stock,
        option_value_ids: [],
        option_selections: {},
      }],
    },
  })
  expect(response.status()).toBe(201)
  return await response.json()
}

async function placeApiOrder(page: Page, token: string, variantId: number, key: string) {
  const auth = { Authorization: `Bearer ${token}` }
  const cart = await page.request.post('/api/cart/items', {
    headers: auth,
    data: { variant_id: variantId, quantity: 1 },
  })
  expect(cart.status()).toBe(200)
  const quoteResponse = await page.request.post('/api/checkout/quote', {
    headers: auth,
    data: {
      address: {
        full_name: 'Alice Demo', street: '1 Demo Street', city: 'Test City',
        postal_code: '10001', country: 'US', phone: '+10000000000',
      },
      shipping_method_id: 1,
    },
  })
  expect(quoteResponse.status()).toBe(200)
  const quote = await quoteResponse.json()
  const order = await page.request.post('/api/orders', {
    headers: { ...auth, 'Idempotency-Key': key },
    data: { quote_id: quote.quote_id, seen_total_cents: quote.total_cents, seen_version: quote.version },
  })
  expect(order.status()).toBe(200)
  return await order.json()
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
}

test('complete a quote-reviewed demo purchase and restore the session after reload', async ({ page }) => {
  await enterDemo(page)
  await page.getByTestId('product-search').fill('notebook')
  await expect(page.getByTestId('product-cloud-notebook')).toBeVisible()
  await page.getByTestId('product-cloud-notebook').click()
  await expect(page.getByTestId('product-view')).toBeVisible()
  await expect(page.locator('img[alt="Cloud Notebook"]').first()).toBeVisible()
  await page.getByRole('button', { name: 'Ink', exact: true }).click()
  await page.getByTestId('add-to-cart').click()
  await page.getByTestId('go-to-cart').click()
  await expect(page.getByTestId('cart-view')).toBeVisible()
  await expect(page.locator('.cart-item')).toHaveCount(1)
  await page.getByTestId('checkout-link').click()
  await expect(page.getByTestId('checkout-form')).toBeVisible()
  await fillAddress(page)
  await page.getByTestId('review-quote').click()
  await expect(page.getByTestId('quote-review')).toBeVisible()
  await page.getByTestId('place-order').click()
  await expect(page.getByTestId('order-success')).toBeVisible()
  await page.getByTestId('view-order').click()
  await expect(page.getByTestId('orders-view')).toBeVisible()
  await expect(page.locator('.order-card')).toHaveCount(1)
  await expect(page.locator('.order-card').first()).toContainText('paid')
  await page.reload()
  await expect(page.getByTestId('orders-view')).toBeVisible()
  await expect(page.locator('.order-card')).toHaveCount(1)
})

test('mobile dark theme, empty search and responsive layouts work in a real browser', async ({ page }) => {
  await page.emulateMedia({ colorScheme: 'dark' })
  await page.setViewportSize({ width: 320, height: 740 })
  await enterDemo(page)
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
  const narrow = await page.evaluate(() => ({ width: window.innerWidth, scroll: document.documentElement.scrollWidth }))
  expect(narrow.scroll).toBeLessThanOrEqual(narrow.width)
  await page.getByTestId('product-search').fill('no-such-product')
  await expect(page.getByTestId('catalog-empty')).toBeVisible()
  await page.getByRole('button', { name: 'Clear filters' }).click()
  await expect(page.getByTestId('product-cloud-notebook')).toBeVisible()
  await page.setViewportSize({ width: 1280, height: 900 })
  await expect(page.getByTestId('catalog-view')).toBeVisible()
})

test('stale catalog responses cannot overwrite the latest search', async ({ page }) => {
  await page.route('**/api/products?*', async (route) => {
    if (route.request().url().includes('search=notebook')) {
      await new Promise((resolve) => setTimeout(resolve, 700))
    }
    await route.continue()
  })
  await enterDemo(page)
  const search = page.getByTestId('product-search')
  await search.fill('notebook')
  await page.waitForTimeout(350)
  await search.fill('orbit')
  await expect(page.getByTestId('product-orbit-bottle')).toBeVisible()
  await page.waitForTimeout(900)
  await expect(page.getByTestId('product-cloud-notebook')).toHaveCount(0)
  await expect(page.getByTestId('product-orbit-bottle')).toBeVisible()
})

test('lost order response recovers the durable quote and idempotent retry', async ({ page }) => {
  await enterDemo(page)
  await page.getByTestId('product-cloud-notebook').click()
  await page.getByRole('button', { name: 'Ink', exact: true }).click()
  await page.getByTestId('add-to-cart').click()
  await page.getByTestId('go-to-cart').click()
  await page.getByTestId('checkout-link').click()
  await fillAddress(page)
  await page.getByTestId('review-quote').click()
  await expect(page.getByTestId('quote-review')).toBeVisible()
  let firstOrder = true
  await page.route('**/api/orders', async (route) => {
    if (!firstOrder) {
      await route.continue()
      return
    }
    firstOrder = false
    const response = await route.fetch()
    await new Promise((resolve) => setTimeout(resolve, 900))
    await route.fulfill({ response })
  })
  await page.getByTestId('place-order').click()
  await page.waitForTimeout(150)
  await page.reload()
  await expect(page.getByTestId('quote-review')).toBeVisible()
  await page.getByTestId('place-order').click()
  await expect(page.getByTestId('order-success')).toBeVisible()
})

test('a late session restore cannot resurrect a cleared account', async ({ page }) => {
  await enterDemo(page)
  await page.route('**/api/auth/me', async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 700))
    await route.continue()
  })
  await page.reload()
  await page.waitForTimeout(100)
  await page.evaluate(() => {
    window.sessionStorage.clear()
    window.dispatchEvent(new Event('session-expired'))
  })
  await page.waitForTimeout(1000)
  await expect(page.getByTestId('demo-login')).toBeVisible()
  await expect(page.getByTestId('catalog-view')).toHaveCount(0)
})

test('merchant edits options and SKUs, filters orders, and applies a previewed import', async ({ page }) => {
  await page.goto('/')
  await page.getByTestId('merchant-demo-login').click()
  await expect(page.getByTestId('merchant-view')).toBeVisible()
  const suffix = Date.now()
  const slug = `merchant-editor-${suffix}`
  await page.getByTestId('merchant-product-name').fill('Merchant Editor Product')
  await page.getByTestId('merchant-product-slug').fill(slug)
  await page.getByTestId('merchant-product-sku').fill(`EDITOR-${suffix}`)
  await page.locator('#merchant-description').fill('Created for the editor browser scenario')
  await page.getByTestId('create-product').click()
  const product = page.locator('.merchant-product').filter({ hasText: slug })
  await expect(product).toBeVisible()
  await product.getByTestId('edit-product').click()
  await expect(page.getByTestId('merchant-product-editor')).toBeVisible()
  await page.getByTestId('add-option').click()
  await page.locator('#option-name-0').fill('Color')
  await page.getByRole('button', { name: 'Add value', exact: true }).click()
  await page.getByLabel('Option value 1').fill('Red')
  await page.getByLabel('Option value 2').fill('Blue')
  await page.locator('#variant-0-option-0').selectOption('Red')
  await page.locator('#edit-sku-0').fill(`EDITOR-EDITED-${suffix}`)
  await page.getByTestId('save-product-edit').click()
  await expect(page.getByTestId('merchant-product-editor')).toHaveCount(0)
  const token = await page.evaluate(() => window.sessionStorage.getItem('mini-market-session'))
  const productResponse = await page.request.get(`/api/merchant/products?search=${slug}`, { headers: { Authorization: `Bearer ${token}` } })
  const edited = (await productResponse.json())[0]
  expect(edited.options[0].name).toBe('Color')
  expect(edited.variants[0].sku).toBe(`EDITOR-EDITED-${suffix}`)

  await page.getByTestId('merchant-order-search').fill(`EDITOR-EDITED-${suffix}`)
  await page.getByTestId('filter-orders').click()
  await expect(page.locator('.order-card')).toHaveCount(0)

  const importSlug = `merchant-import-${suffix}`
  const importPayload = {
    products: [{
      category_id: 1, slug: importSlug, name: 'Imported browser product', description: 'Synthetic import',
      image_urls: [], active: true, options: [],
      variants: [{ sku: `IMPORT-${suffix}`, name: 'Standard', price_cents: 1100, stock: 2, option_value_ids: [], option_selections: {} }],
    }],
  }
  await page.getByLabel('Catalog import JSON').fill(JSON.stringify(importPayload))
  await page.getByRole('button', { name: 'Preview import', exact: true }).click()
  await expect(page.locator('.import-result')).toContainText('"valid": true')
  await expect(page.getByLabel('Catalog import JSON')).toHaveValue(JSON.stringify(importPayload))
  await page.getByRole('button', { name: 'Apply import', exact: true }).click()
  await expect(page.locator('.merchant-product').filter({ hasText: importSlug })).toBeVisible()
})

test('merchant creates a product, buyer orders it, and merchant fulfils it through UI and API', async ({ page }) => {
  await page.goto('/')
  await page.getByTestId('merchant-demo-login').click()
  await expect(page.getByTestId('merchant-view')).toBeVisible()
  const slug = `merchant-ui-${Date.now()}`
  await page.getByTestId('merchant-product-name').fill('Merchant UI Product')
  await page.getByTestId('merchant-product-slug').fill(slug)
  await page.getByTestId('merchant-product-sku').fill(`SKU-${Date.now()}`)
  await page.locator('#merchant-description').fill('Created by the merchant UI scenario')
  await page.getByTestId('create-product').click()
  const merchantProduct = page.locator('.merchant-product').filter({ hasText: slug })
  await expect(merchantProduct).toBeVisible()
  const merchantToken = await page.evaluate(() => window.sessionStorage.getItem('mini-market-session'))
  const productResponse = await page.request.get(`/api/merchant/products?search=${slug}`, { headers: { Authorization: `Bearer ${merchantToken}` } })
  const product = (await productResponse.json())[0]
  const variant = product.variants[0]
  const buyerLogin = await page.request.post('/api/auth/demo', { data: { user: 'alice' } })
  const buyerToken = (await buyerLogin.json()).session_token
  const buyerHeaders = { Authorization: `Bearer ${buyerToken}` }
  await page.request.post('/api/cart/items', { headers: buyerHeaders, data: { variant_id: variant.id, quantity: 1 } })
  const quoteResponse = await page.request.post('/api/checkout/quote', {
    headers: buyerHeaders,
    data: { address: { full_name: 'Alice Demo', street: '1 Demo Street', city: 'Test City', postal_code: '10001', country: 'US', phone: '' }, shipping_method_id: 1 },
  })
  const quote = await quoteResponse.json()
  const orderResponse = await page.request.post('/api/orders', {
    headers: { ...buyerHeaders, 'Idempotency-Key': `ui-order-${Date.now()}` },
    data: { quote_id: quote.quote_id, seen_total_cents: quote.total_cents, seen_version: quote.version },
  })
  const order = await orderResponse.json()
  await page.request.post('/api/payments/simulator/confirm', { headers: buyerHeaders, data: { order_id: order.id, outcome: 'succeeded' } })
  await page.getByRole('button', { name: 'Refresh', exact: true }).click()
  const merchantOrder = page.getByTestId(`merchant-order-${order.id}`)
  await expect(merchantOrder).toBeVisible()
  await merchantOrder.getByRole('button', { name: 'Mark fulfilled' }).click()
  await expect(page.getByTestId(`merchant-order-${order.id}`)).toContainText('fulfilled')
  await page.getByTestId(`merchant-order-${order.id}`).getByRole('button', { name: 'Dispatch' }).click()
  await expect(page.getByTestId(`merchant-order-${order.id}`)).toContainText('dispatched')
  await page.getByTestId(`merchant-order-${order.id}`).getByRole('button', { name: 'Complete' }).click()
  await expect(page.getByTestId(`merchant-order-${order.id}`)).toContainText('completed')
})

test('two consecutive purchases can start fresh without a stale completed order', async ({ page }) => {
  await enterDemo(page)
  await purchaseSimpleProduct(page, 'product-pixel-planner')
  const first = await page.getByTestId('order-success').textContent()
  await page.getByTestId('start-new-checkout').click()
  await expect(page.getByTestId('checkout-empty')).toBeVisible()
  await page.getByTestId('nav-catalog').click()
  await purchaseSimpleProduct(page, 'product-focus-set')
  const second = await page.getByTestId('order-success').textContent()
  expect(second).not.toBe(first)
  await page.getByTestId('start-new-checkout').click()
  await expect(page.getByTestId('checkout-empty')).toBeVisible()
})

test('logout and account switch erase checkout address PII', async ({ page }) => {
  await enterDemo(page)
  await page.getByTestId('product-pixel-planner').click()
  await page.getByTestId('add-to-cart').click()
  await page.getByTestId('go-to-cart').click()
  await page.getByTestId('checkout-link').click()
  await fillAddress(page)
  await page.getByTestId('review-quote').click()
  await expect(page.getByTestId('quote-review')).toBeVisible()
  const before = await page.evaluate(() => Object.values(window.sessionStorage).join('\n'))
  expect(before).toContain('1 Demo Street')
  await page.getByRole('button', { name: 'Sign out', exact: true }).click()
  await expect(page.getByTestId('demo-login')).toBeVisible()
  const afterLogout = await page.evaluate(() => Object.keys(window.sessionStorage).filter((key) => key.startsWith('mini-market-checkout-')))
  expect(afterLogout).toEqual([])
  await page.getByTestId('merchant-demo-login').click()
  await expect(page.getByTestId('merchant-view')).toBeVisible()
  const afterSwitch = await page.evaluate(() => Object.keys(window.sessionStorage).filter((key) => key.startsWith('mini-market-checkout-')))
  expect(afterSwitch).toEqual([])
})

test('merchant stock retry replays a lost adjustment without applying delta twice', async ({ page }) => {
  await page.goto('/')
  await page.getByTestId('merchant-demo-login').click()
  await expect(page.getByTestId('merchant-view')).toBeVisible()
  const slug = `stock-retry-${Date.now()}`
  await page.getByTestId('merchant-product-name').fill(slug)
  await page.getByTestId('merchant-product-slug').fill(slug)
  await page.getByTestId('merchant-product-sku').fill(slug.toUpperCase())
  await page.locator('#merchant-description').fill('Synthetic stock retry scenario')
  await page.locator('#merchant-stock').fill('10')
  await page.getByTestId('create-product').click()
  const product = page.locator('.merchant-product').filter({ hasText: slug })
  await expect(product).toBeVisible()
  const row = product.locator('.variant-admin-row').first()
  await row.getByLabel('Stock adjustment').fill('2')
  let first = true
  await page.route('**/api/merchant/variants/*', async (route) => {
    if (first) {
      first = false
      await route.fetch()
      await route.abort()
    } else {
      await route.continue()
    }
  })
  await row.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(page.getByRole('alert')).toBeVisible()
  await page.unroute('**/api/merchant/variants/*')
  await row.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(row).toContainText('12 available')
  const token = await page.evaluate(() => window.sessionStorage.getItem('mini-market-session'))
  const response = await page.request.get(`/api/merchant/products?search=${slug}`, { headers: { Authorization: `Bearer ${token}` } })
  expect((await response.json())[0].variants[0].stock).toBe(12)
})

test('catalog and merchant product pagination expose 51 filtered products', async ({ page }) => {
  await page.goto('/')
  await page.getByTestId('merchant-demo-login').click()
  await expect(page.getByTestId('merchant-view')).toBeVisible()
  const token = await page.evaluate(() => window.sessionStorage.getItem('mini-market-session'))
  const prefix = `page-${Date.now()}-product-`
  for (let index = 0; index < 51; index += 1) {
    await createApiProduct(page, token || '', `${prefix}${index.toString().padStart(2, '0')}`, 1)
  }
  await page.getByRole('button', { name: 'Refresh', exact: true }).click()
  await expect(page.getByTestId('merchant-products-pagination')).toBeVisible()
  await page.getByTestId('merchant-products-pagination-next').click()
  await expect(page.getByTestId('merchant-products-pagination-status')).toContainText('Page 2 of')
  await page.getByRole('button', { name: 'Sign out', exact: true }).click()
  await page.getByTestId('demo-login').click()
  await page.getByTestId('nav-catalog').click()
  await expect(page.getByTestId('catalog-view')).toBeVisible()
  await page.getByTestId('product-search').fill(prefix)
  await expect(page.getByTestId('catalog-pagination-status')).toContainText('51 items')
  await expect(page.locator('.product-grid > *')).toHaveCount(50)
  await page.getByTestId('catalog-pagination-next').click()
  await expect(page.getByTestId('catalog-pagination-status')).toContainText('Page 2 of 2')
  await expect(page.locator('.product-grid > *')).toHaveCount(1)
})

test('buyer and filtered merchant order pagination expose 51 orders', async ({ page }) => {
  await page.goto('/')
  await page.getByTestId('merchant-demo-login').click()
  await expect(page.getByTestId('merchant-view')).toBeVisible()
  const merchantToken = await page.evaluate(() => window.sessionStorage.getItem('mini-market-session'))
  const slug = `orders-${Date.now()}`
  const product = await createApiProduct(page, merchantToken || '', slug, 100)
  const variant = product.variants[0]
  const buyerToken = await demoToken(page, 'alice')
  for (let index = 0; index < 51; index += 1) {
    await placeApiOrder(page, buyerToken, variant.id, `pagination-${Date.now()}-${index}`)
  }
  await page.getByRole('button', { name: 'Sign out', exact: true }).click()
  await page.getByTestId('demo-login').click()
  await page.getByTestId('nav-orders').click()
  await expect(page.getByTestId('orders-view')).toBeVisible()
  await expect(page.getByTestId('orders-pagination')).toBeVisible()
  await page.getByTestId('orders-pagination-next').click()
  await expect(page.getByTestId('orders-pagination-status')).toContainText('Page 2 of')
  await page.getByRole('button', { name: 'Sign out', exact: true }).click()
  await page.getByTestId('merchant-demo-login').click()
  await expect(page.getByTestId('merchant-view')).toBeVisible()
  await page.getByTestId('merchant-order-search').fill(variant.sku)
  await page.getByTestId('filter-orders').click()
  await expect(page.getByTestId('merchant-orders-pagination-status')).toContainText('51 items')
  await expect(page.locator('.order-list .order-card')).toHaveCount(50)
  await page.getByTestId('merchant-orders-pagination-next').click()
  await expect(page.getByTestId('merchant-orders-pagination-status')).toContainText('Page 2 of 2')
  await expect(page.locator('.order-list .order-card')).toHaveCount(1)
})

test('historical orders and merchant revenue keep their saved currencies', async ({ page }) => {
  await enterDemo(page)
  await purchaseSimpleProduct(page, 'product-pixel-planner')
  const token = await page.evaluate(() => window.sessionStorage.getItem('mini-market-session'))
  const auth = { Authorization: `Bearer ${token || ''}` }
  const first = (await (await page.request.get('/api/orders', { headers: auth })).json())[0]
  await page.getByTestId('start-new-checkout').click()
  await page.getByTestId('nav-catalog').click()
  await purchaseSimpleProduct(page, 'product-focus-set')
  const second = (await (await page.request.get('/api/orders', { headers: auth })).json())[0]
  execFileSync('uv', ['run', 'python', '-c', [
    "import sqlite3, sys",
    "connection = sqlite3.connect('data/e2e.sqlite3')",
    "connection.execute('UPDATE orders SET currency = ? WHERE id = ?', ('EUR', int(sys.argv[1])))",
    'connection.commit()',
    'connection.close()',
  ].join('\n'), String(second.id)])
  await page.getByTestId('nav-orders').click()
  const firstCard = page.getByTestId(`order-${first.id}`)
  const secondCard = page.getByTestId(`order-${second.id}`)
  const usd = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' }).format(first.total_cents / 100)
  const eur = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'EUR' }).format(second.total_cents / 100)
  await expect(firstCard.locator('.order-total')).toContainText('Total USD')
  await expect(firstCard.locator('.order-total')).toContainText(usd)
  await expect(secondCard.locator('.order-total')).toContainText('Total EUR')
  await expect(secondCard.locator('.order-total')).toContainText(eur)
  await page.getByRole('button', { name: 'Sign out', exact: true }).click()
  await page.getByTestId('merchant-demo-login').click()
  await page.getByTestId('nav-merchant').click()
  await expect(page.getByTestId('merchant-view')).toBeVisible()
  const merchantToken = await page.evaluate(() => window.sessionStorage.getItem('mini-market-session'))
  const overviewResponse = await page.request.get('/api/merchant/overview', {
    headers: { Authorization: `Bearer ${merchantToken || ''}` },
  })
  const overview = await overviewResponse.json()
  expect(overview.revenue_by_currency.length).toBeGreaterThanOrEqual(2)
  for (const revenue of overview.revenue_by_currency) {
    const expected = new Intl.NumberFormat('en-US', { style: 'currency', currency: revenue.currency }).format(revenue.total_cents / 100)
    await expect(page.getByTestId(`revenue-${revenue.currency}`)).toContainText(expected)
  }
})

test('delayed old-session 401 cannot clear a new buyer session or checkout draft', async ({ page }) => {
  await enterDemo(page)
  const oldToken = await page.evaluate(() => window.sessionStorage.getItem('mini-market-session'))
  let delayOldRequest = true
  await page.route('**/api/cart', async (route) => {
    if (delayOldRequest && route.request().headers().authorization === `Bearer ${oldToken}`) {
      delayOldRequest = false
      await new Promise((resolve) => setTimeout(resolve, 10000))
      await route.fulfill({
        status: 401,
        contentType: 'application/json',
        body: JSON.stringify({ detail: 'Expired old session', code: 'session_expired' }),
      })
    } else {
      await route.continue()
    }
  })
  await page.evaluate(() => {
    window.__oldSessionRequest = import('/src/services/api.ts').then(({ api }) => (
      api('/cart').catch((error) => ({ status: error.status }))
    ))
  })
  await page.waitForTimeout(100)
  await page.getByRole('button', { name: 'Sign out', exact: true }).click()
  await expect(page.getByTestId('merchant-demo-login')).toBeVisible()
  await page.getByTestId('demo-login').click()
  await expect(page.getByTestId('catalog-view')).toBeVisible()
  const newToken = await page.evaluate(() => window.sessionStorage.getItem('mini-market-session'))
  expect(newToken).not.toBe(oldToken)
  await page.getByTestId('product-pixel-planner').click()
  await page.getByTestId('add-to-cart').click()
  await page.getByTestId('go-to-cart').click()
  await page.getByTestId('checkout-link').click()
  await fillAddress(page)
  await page.getByTestId('review-quote').click()
  await expect(page.getByTestId('quote-review')).toBeVisible()
  const draftBefore = await page.evaluate(() => Object.keys(window.sessionStorage)
    .filter((key) => key.startsWith('mini-market-checkout-draft-'))
    .map((key) => window.sessionStorage.getItem(key) || '')
    .join('\n'))
  expect(draftBefore).toContain('1 Demo Street')
  const oldError = await page.evaluate(() => window.__oldSessionRequest)
  expect(oldError.status).toBe(401)
  expect(await page.evaluate(() => window.sessionStorage.getItem('mini-market-session'))).toBe(newToken)
  const draftAfter = await page.evaluate(() => Object.keys(window.sessionStorage)
    .filter((key) => key.startsWith('mini-market-checkout-draft-'))
    .map((key) => window.sessionStorage.getItem(key) || '')
    .join('\n'))
  expect(draftAfter).toContain('1 Demo Street')
  await expect(page.getByTestId('quote-review')).toBeVisible()
})

test('current-session 401 still clears the session and checkout data', async ({ page }) => {
  await enterDemo(page)
  const token = await page.evaluate(() => window.sessionStorage.getItem('mini-market-session'))
  await page.evaluate(() => window.sessionStorage.setItem('mini-market-checkout-draft-test', '{"street":"1 Demo Street"}'))
  await page.route('**/api/cart', async (route) => {
    if (route.request().headers().authorization === `Bearer ${token}`) {
      await route.fulfill({
        status: 401,
        contentType: 'application/json',
        body: JSON.stringify({ detail: 'Expired current session', code: 'session_expired' }),
      })
    } else {
      await route.continue()
    }
  })
  const status = await page.evaluate(async () => {
    const { api } = await import('/src/services/api.ts')
    try {
      await api('/cart')
      return 200
    } catch (error) {
      return error.status
    }
  })
  expect(status).toBe(401)
  await expect(page.getByTestId('demo-login')).toBeVisible()
  expect(await page.evaluate(() => window.sessionStorage.getItem('mini-market-session'))).toBeNull()
  expect(await page.evaluate(() => Object.keys(window.sessionStorage).filter((key) => key.startsWith('mini-market-checkout-')))).toEqual([])
})
