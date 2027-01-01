import type { ProductSummary } from '@/types'

let currency = 'USD'
let locale = 'en-US'

export function configureFormatting(nextCurrency: string, nextLocale: string) {
  currency = nextCurrency
  locale = nextLocale
}

export function money(cents: number, savedCurrency?: string): string {
  return new Intl.NumberFormat(locale, { style: 'currency', currency: savedCurrency ?? currency }).format(cents / 100)
}

export function priceRange(product: ProductSummary): string {
  if (product.min_price_cents === product.max_price_cents) return money(product.min_price_cents)
  return `${money(product.min_price_cents)}–${money(product.max_price_cents)}`
}

export function statusLabel(status: string): string {
  return status.replaceAll('_', ' ')
}

export function formatDate(value: string): string {
  return new Intl.DateTimeFormat(locale, { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(value))
}
