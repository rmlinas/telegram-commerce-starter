import { expect, test } from '@playwright/test'
import type { ProductDetail, ProductOption, Variant } from '../src/types'
import {
  applyOptionSelection,
  combinationExists,
  combinationStock,
  findMatchingVariant,
} from '../src/variantSelection'

function option(id: number, name: string, values: Array<[number, string]>): ProductOption {
  return { id, name, values: values.map(([valueId, label]) => ({ id: valueId, label })) }
}

function variant(
  id: number,
  name: string,
  sku: string,
  price: number,
  stock: number,
  optionValueIds: number[],
): Variant {
  return { id, name, sku, price_cents: price, stock, stock_version: 1, option_value_ids: optionValueIds }
}

function product(partial: Pick<ProductDetail, 'options' | 'variants'>): ProductDetail {
  return {
    id: 1,
    slug: 'synthetic-notebook',
    name: 'Synthetic Notebook',
    description: 'Synthetic fixture',
    image_emoji: '📓',
    image_urls: [],
    accent: '#dbeafe',
    category_slug: 'stationery',
    category_name: 'Stationery',
    options: partial.options,
    variants: partial.variants,
  }
}

const color = option(10, 'Color', [[101, 'Sand'], [102, 'Ink']])
const size = option(20, 'Size', [[201, 'A5'], [202, 'A4']])

const disjoint = product({
  options: [color, size],
  variants: [
    variant(1, 'Sand / A5', 'SAND-A5', 1200, 12, [101, 201]),
    variant(2, 'Ink / A4', 'INK-A4', 1500, 3, [102, 202]),
  ],
})

const fullMatrix = product({
  options: [color, size],
  variants: [
    variant(11, 'Sand / A5', 'SAND-A5', 1200, 12, [101, 201]),
    variant(12, 'Sand / A4', 'SAND-A4', 1500, 8, [101, 202]),
    variant(13, 'Ink / A5', 'INK-A5', 1200, 5, [102, 201]),
    variant(14, 'Ink / A4', 'INK-A4', 1500, 0, [102, 202]),
  ],
})

const simple = product({
  options: [],
  variants: [variant(99, 'Standard', 'PIXEL-STANDARD', 1800, 8, [])],
})

test('Sand/A5 to Ink keeps only Ink, then A4 finds the exact variant', () => {
  const afterInk = applyOptionSelection(disjoint, { 10: 101, 20: 201 }, 10, 102)
  expect(afterInk).toEqual({ 10: 102 })
  expect(findMatchingVariant(disjoint, afterInk)).toBeNull()
  expect(combinationExists(disjoint, afterInk)).toBe(false)
  expect(combinationStock(disjoint, afterInk)).toBeNull()

  const afterA4 = applyOptionSelection(disjoint, afterInk, 20, 202)
  expect(afterA4).toEqual({ 10: 102, 20: 202 })
  const match = findMatchingVariant(disjoint, afterA4)
  expect(match?.id).toBe(2)
  expect(combinationExists(disjoint, afterA4)).toBe(true)
  expect(combinationStock(disjoint, afterA4)).toBe(3)
})

test('full matrix color change keeps the current size', () => {
  const next = applyOptionSelection(fullMatrix, { 10: 101, 20: 201 }, 10, 102)
  expect(next).toEqual({ 10: 102, 20: 201 })
  expect(findMatchingVariant(fullMatrix, next)?.id).toBe(13)
})

test('combination existence is separate from stock', () => {
  const soldOut = { 10: 102, 20: 202 }
  expect(combinationExists(fullMatrix, soldOut)).toBe(true)
  expect(combinationStock(fullMatrix, soldOut)).toBe(0)
  expect(findMatchingVariant(fullMatrix, soldOut)?.sku).toBe('INK-A4')
})

test('a single variant with no options still resolves', () => {
  expect(findMatchingVariant(simple, {})?.id).toBe(99)
  expect(combinationExists(simple, {})).toBe(true)
  expect(combinationStock(simple, {})).toBe(8)
})
