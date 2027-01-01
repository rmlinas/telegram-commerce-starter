export interface User {
  id: number
  telegram_id: number | null
  first_name: string
  last_name: string | null
  username: string | null
  is_staff: boolean
  demo: boolean
}

export interface PublicConfig {
  demo_auth_enabled: boolean
  payment_simulator_enabled: boolean
  manual_payments_enabled: boolean
  synthetic_webhook_enabled: boolean
  payment_workflow_configured: boolean
  telegram_configured: boolean
  store_name: string
  store_currency: string
  store_locale: string
}

export interface Category {
  id: number
  slug: string
  name: string
  description: string
  product_count: number
}

export interface ProductSummary {
  id: number
  slug: string
  name: string
  description: string
  image_emoji: string
  image_urls: string[]
  accent: string
  category_slug: string
  category_name: string
  min_price_cents: number
  max_price_cents: number
  available_variants: number
}

export interface OptionValue {
  id: number
  label: string
}

export interface ProductOption {
  id: number
  name: string
  values: OptionValue[]
}

export interface Variant {
  id: number
  sku: string
  name: string
  price_cents: number
  stock: number
  stock_version: number
  reserved_stock?: number
  physical_stock?: number
  option_value_ids: number[]
  active?: boolean
}

export interface ProductDetail {
  id: number
  category_id?: number
  slug: string
  name: string
  description: string
  image_emoji: string
  image_urls: string[]
  accent: string
  active?: boolean
  category_slug: string
  category_name: string
  options: ProductOption[]
  variants: Variant[]
}

export interface CartItem {
  id: number
  variant_id: number
  quantity: number
  product_name: string
  product_slug: string
  variant_name: string
  sku: string
  image_emoji: string
  unit_price_cents: number
  line_total_cents: number
  stock: number
}

export interface Cart {
  items: CartItem[]
  subtotal_cents: number
  total_items: number
}

export interface AddressInput {
  full_name: string
  street: string
  city: string
  postal_code: string
  country: string
  phone: string | null
}

export interface Address extends AddressInput {
  id: number
}

export interface ShippingMethod {
  id: number
  name: string
  description: string
  price_cents: number
  active?: boolean
}

export interface QuoteOption {
  option_id: number
  option_name: string
  value_id: number
  value_label: string
}

export interface QuoteItem {
  variant_id: number
  product_id: number
  product_slug: string
  product_name: string
  variant_name: string
  sku: string
  options: QuoteOption[]
  quantity: number
  unit_price_cents: number
  line_total_cents: number
  stock: number
  active?: boolean
}

export interface Quote {
  quote_id: string
  version: number
  status: string
  items: QuoteItem[]
  address: AddressInput
  shipping_method_id: number
  shipping_method_name: string
  subtotal_cents: number
  shipping_cents: number
  total_cents: number
  currency: string
  can_order: boolean
  created_at: number
  expires_at: number
}

export interface OrderItem {
  id: number
  variant_id: number
  product_id: number | null
  sku: string
  product_slug: string
  options: QuoteOption[]
  product_name: string
  variant_name: string
  quantity: number
  unit_price_cents: number
  line_total_cents: number
}

export interface Order {
  id: number
  status: string
  quote_id: string | null
  quote_version: number | null
  delivery: AddressInput
  delivery_review_required: boolean
  address_id: number | null
  shipping_method_id: number | null
  shipping_method_name: string
  subtotal_cents: number
  shipping_cents: number
  total_cents: number
  currency: string
  created_at: string
  expires_at: number | null
  reservation_released_at: number | null
  stock_state?: string
  cancel_reason?: string | null
  items: OrderItem[]
  payment: {
    provider: string
    status: string
    external_id: string
    event_id?: string | null
  } | null
  status_history: Array<{
    from_status: string | null
    to_status: string
    reason: string | null
    actor_user_id: number | null
    created_at: string
  }>
  buyer?: { first_name: string; username: string | null } | null
}

export interface AuthResponse {
  session_token: string
  user: User
  expires_in: number
}
