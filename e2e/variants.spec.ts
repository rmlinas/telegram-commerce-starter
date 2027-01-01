import { expect, test, type Page } from '@playwright/test'
import type { ProductDetail, Variant } from '../src/types'

async function enterDemo(page: Page) {
  await page.goto('/')
  await page.getByTestId('demo-login').click()
  await expect(page.getByTestId('catalog-view')).toBeVisible()
}

function valueByLabel(product: ProductDetail, optionName: string, label: string) {
  const option = product.options.find((item) => item.name === optionName)
  const value = option?.values.find((item) => item.label === label)
  if (!option || !value) throw new Error(`Missing ${optionName}/${label}`)
  return { option, value }
}

function variantFor(product: ProductDetail, valueIds: number[]): Variant {
  const match = product.variants.find((variant) => valueIds.every((id) => variant.option_value_ids.includes(id)))
  if (!match) throw new Error(`No variant for ${valueIds.join(',')}`)
  return match
}

async function interceptDisjointNotebook(page: Page) {
  const captured: { product: ProductDetail | null } = { product: null }
  await page.route('**/api/products/cloud-notebook', async (route) => {
    if (route.request().method() !== 'GET') {
      await route.continue()
      return
    }
    const response = await route.fetch()
    const body = (await response.json()) as ProductDetail
    const sand = valueByLabel(body, 'Color', 'Sand')
    const ink = valueByLabel(body, 'Color', 'Ink')
    const a5 = valueByLabel(body, 'Size', 'A5')
    const a4 = valueByLabel(body, 'Size', 'A4')
    body.variants = body.variants.filter((variant) => {
      const ids = new Set(variant.option_value_ids)
      const sandA5 = ids.has(sand.value.id) && ids.has(a5.value.id)
      const inkA4 = ids.has(ink.value.id) && ids.has(a4.value.id)
      return sandA5 || inkA4
    })
    for (const variant of body.variants) {
      if (variant.stock <= 0) variant.stock = 3
    }
    captured.product = body
    await route.fulfill({
      status: response.status(),
      headers: { ...response.headers(), 'content-type': 'application/json' },
      json: body,
    })
  })
  return captured
}

async function interceptCartAdds(page: Page) {
  const adds: Array<{ variant_id: number; quantity: number }> = []
  await page.route('**/api/cart/items', async (route) => {
    if (route.request().method() === 'POST') {
      adds.push(route.request().postDataJSON() as { variant_id: number; quantity: number })
    }
    await route.continue()
  })
  return adds
}

async function openDisjointNotebook(page: Page) {
  const captured = await interceptDisjointNotebook(page)
  await enterDemo(page)
  await page.goto('/#/products/cloud-notebook')
  await expect(page.getByTestId('product-view')).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Cloud Notebook' })).toBeVisible()
  const product = captured.product
  expect(product).not.toBeNull()
  if (!product) throw new Error('Disjoint notebook payload was not captured')
  return product
}

test('from Sand/A5 the disjoint Ink/A4 combination remains reachable', async ({ page }) => {
  const product = await openDisjointNotebook(page)
  const sand = valueByLabel(product, 'Color', 'Sand')
  const ink = valueByLabel(product, 'Color', 'Ink')
  const a5 = valueByLabel(product, 'Size', 'A5')
  const a4 = valueByLabel(product, 'Size', 'A4')

  const sandButton = page.getByTestId(`option-${sand.option.id}-${sand.value.id}`)
  const inkButton = page.getByTestId(`option-${ink.option.id}-${ink.value.id}`)
  const a5Button = page.getByTestId(`option-${a5.option.id}-${a5.value.id}`)
  const a4Button = page.getByTestId(`option-${a4.option.id}-${a4.value.id}`)

  if ((await sandButton.getAttribute('aria-pressed')) !== 'true') await sandButton.click()
  if ((await a5Button.getAttribute('aria-pressed')) !== 'true') await a5Button.click()
  await expect(sandButton).toHaveAttribute('aria-pressed', 'true')
  await expect(a5Button).toHaveAttribute('aria-pressed', 'true')
  await expect(page.getByTestId('variant-stock')).toBeVisible()

  const inkDisabled = await inkButton.isDisabled()
  const a4Disabled = await a4Button.isDisabled()
  test.info().annotations.push({
    type: 'v1-other-variant-buttons',
    description: `Ink disabled=${inkDisabled}; A4 disabled=${a4Disabled}`,
  })

  expect(inkDisabled && a4Disabled, 'both buttons of the other variant must not stay disabled').toBeFalsy()

  await expect(inkButton).toBeEnabled()
  await expect(a4Button).toBeEnabled()
  await inkButton.click()
  await a4Button.click()

  await expect(inkButton).toHaveAttribute('aria-pressed', 'true')
  await expect(a4Button).toHaveAttribute('aria-pressed', 'true')
  await expect(page.getByTestId('add-to-cart')).toBeEnabled()
})

test('disjoint combinations can switch in both directions without adding an incomplete cart item', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  const adds = await interceptCartAdds(page)
  const product = await openDisjointNotebook(page)
  const sand = valueByLabel(product, 'Color', 'Sand')
  const ink = valueByLabel(product, 'Color', 'Ink')
  const a5 = valueByLabel(product, 'Size', 'A5')
  const a4 = valueByLabel(product, 'Size', 'A4')
  const sandA5 = variantFor(product, [sand.value.id, a5.value.id])
  const inkA4 = variantFor(product, [ink.value.id, a4.value.id])

  const sandButton = page.getByTestId(`option-${sand.option.id}-${sand.value.id}`)
  const inkButton = page.getByTestId(`option-${ink.option.id}-${ink.value.id}`)
  const a5Button = page.getByTestId(`option-${a5.option.id}-${a5.value.id}`)
  const a4Button = page.getByTestId(`option-${a4.option.id}-${a4.value.id}`)
  const addButton = page.getByTestId('add-to-cart')

  await sandButton.click()
  await a5Button.click()
  await expect(page.getByTestId('variant-stock')).toContainText(sandA5.sku)
  await page.getByRole('button', { name: 'Increase quantity' }).click()
  await expect(page.getByTestId('quantity')).toHaveText('2')

  await inkButton.click()
  await expect(inkButton).toHaveAttribute('aria-pressed', 'true')
  await expect(a5Button).toHaveAttribute('aria-pressed', 'false')
  await expect(a4Button).toHaveAttribute('aria-pressed', 'false')
  await expect(page.getByText('Select all options')).toBeVisible()
  await expect(addButton).toBeDisabled()
  await expect(page.getByTestId('quantity')).toHaveText('1')
  await addButton.click({ force: true })
  expect(adds).toHaveLength(0)

  await a4Button.click()
  await expect(page.getByTestId('variant-stock')).toContainText(inkA4.sku)
  await expect(addButton).toBeEnabled()
  await addButton.click()
  await expect(page.getByTestId('go-to-cart')).toBeVisible()
  expect(adds).toHaveLength(1)
  expect(adds[0]?.variant_id).toBe(inkA4.id)

  await a5Button.click()
  await expect(page.getByText('Select all options')).toBeVisible()
  await expect(addButton).toBeDisabled()
  expect(adds).toHaveLength(1)

  await sandButton.click()
  await expect(page.getByTestId('variant-stock')).toContainText(sandA5.sku)
  await addButton.click()
  await expect.poll(() => adds.length).toBe(2)
  expect(adds[1]?.variant_id).toBe(sandA5.id)
})

test('keyboard selection at 390 px reaches the other disjoint combination', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  const adds = await interceptCartAdds(page)
  const product = await openDisjointNotebook(page)
  const sand = valueByLabel(product, 'Color', 'Sand')
  const ink = valueByLabel(product, 'Color', 'Ink')
  const a5 = valueByLabel(product, 'Size', 'A5')
  const a4 = valueByLabel(product, 'Size', 'A4')
  const inkA4 = variantFor(product, [ink.value.id, a4.value.id])

  const sandButton = page.getByTestId(`option-${sand.option.id}-${sand.value.id}`)
  const inkButton = page.getByTestId(`option-${ink.option.id}-${ink.value.id}`)
  const a5Button = page.getByTestId(`option-${a5.option.id}-${a5.value.id}`)
  const a4Button = page.getByTestId(`option-${a4.option.id}-${a4.value.id}`)

  await sandButton.click()
  await a5Button.click()
  await inkButton.focus()
  await page.keyboard.press('Enter')
  await expect(inkButton).toHaveAttribute('aria-pressed', 'true')
  await expect(page.getByTestId('add-to-cart')).toBeDisabled()
  expect(adds).toHaveLength(0)

  await a4Button.focus()
  await page.keyboard.press(' ')
  await expect(a4Button).toHaveAttribute('aria-pressed', 'true')
  await expect(page.getByTestId('variant-stock')).toContainText(inkA4.sku)
  await page.getByTestId('add-to-cart').click()
  await expect.poll(() => adds.length).toBe(1)
  expect(adds[0]?.variant_id).toBe(inkA4.id)
})

test('seed sold-out variant shows stock and cannot be added', async ({ page }) => {
  await enterDemo(page)
  await page.goto('/#/products/solar-clip')
  await expect(page.getByRole('heading', { name: 'Solar Clip' })).toBeVisible()
  await page.getByRole('button', { name: 'Slate', exact: true }).click()
  await expect(page.getByTestId('variant-stock')).toContainText('0 in stock')
  await expect(page.getByTestId('variant-stock')).toContainText('CLIP-SLATE')
  await expect(page.getByTestId('add-to-cart')).toBeDisabled()
})

test('seed notebook full matrix keeps size when color changes', async ({ page }) => {
  await enterDemo(page)
  await page.goto('/#/products/cloud-notebook')
  await expect(page.getByRole('heading', { name: 'Cloud Notebook' })).toBeVisible()
  await page.getByRole('button', { name: 'Sand', exact: true }).click()
  await page.getByRole('button', { name: 'A5', exact: true }).click()
  await page.getByRole('button', { name: 'Ink', exact: true }).click()
  await expect(page.getByRole('button', { name: 'A5', exact: true })).toHaveAttribute('aria-pressed', 'true')
  await expect(page.getByTestId('variant-stock')).toContainText('CLOUD-INK-A5')
})

test('seed product with no options can be added', async ({ page }) => {
  await enterDemo(page)
  await page.goto('/#/products/pixel-planner')
  await expect(page.getByRole('heading', { name: 'Pixel Planner' })).toBeVisible()
  await expect(page.getByTestId('variant-stock')).toContainText('PIXEL-STANDARD')
  await expect(page.getByTestId('add-to-cart')).toBeEnabled()
})
