import type { ProductDetail, Variant } from './types'

export type OptionSelection = Record<number, number>

function selectedValueIds(product: ProductDetail, selection: OptionSelection): number[] | null {
  const ids: number[] = []
  for (const option of product.options) {
    const valueId = selection[option.id]
    if (valueId == null) return null
    ids.push(valueId)
  }
  return ids
}

function variantContains(variant: Variant, valueIds: number[]): boolean {
  const ids = new Set(variant.option_value_ids)
  return valueIds.every((valueId) => ids.has(valueId))
}

export function isOptionValueOffered(product: ProductDetail, valueId: number): boolean {
  return product.variants.some((variant) => variant.option_value_ids.includes(valueId))
}

export function selectionIsCompatible(product: ProductDetail, selection: OptionSelection): boolean {
  const valueIds = Object.values(selection)
  if (valueIds.length === 0) return product.variants.length > 0
  return product.variants.some((variant) => variantContains(variant, valueIds))
}

export function findMatchingVariant(product: ProductDetail, selection: OptionSelection): Variant | null {
  if (product.options.length === 0) return product.variants[0] ?? null
  const valueIds = selectedValueIds(product, selection)
  if (!valueIds) return null
  return product.variants.find((variant) => variantContains(variant, valueIds)) ?? null
}

export function combinationExists(product: ProductDetail, selection: OptionSelection): boolean {
  return findMatchingVariant(product, selection) !== null
}

export function combinationStock(product: ProductDetail, selection: OptionSelection): number | null {
  const variant = findMatchingVariant(product, selection)
  return variant ? variant.stock : null
}

export function applyOptionSelection(
  product: ProductDetail,
  current: OptionSelection,
  optionId: number,
  valueId: number,
): OptionSelection {
  const next: OptionSelection = { [optionId]: valueId }
  for (const option of product.options) {
    if (option.id === optionId) continue
    const previous = current[option.id]
    if (previous == null) continue
    const candidate = { ...next, [option.id]: previous }
    if (selectionIsCompatible(product, candidate)) {
      next[option.id] = previous
    }
  }
  return next
}
