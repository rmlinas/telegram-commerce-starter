<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import LoadingState from '@/components/LoadingState.vue'
import { ApiError, api, errorMessage } from '@/services/api'
import { money } from '@/format'
import { haptic } from '@/telegram'
import { useAuthStore } from '@/stores/auth'
import { useCartStore } from '@/stores/cart'
import type { AddressInput, Order, Quote, ShippingMethod } from '@/types'

interface CheckoutDraft {
  form: AddressInput
  quote: Quote | null
  idempotencyKey: string
  order: Order | null
}

interface PendingRecovery {
  orderId: number
  idempotencyKey: string
}

const auth = useAuthStore()
const cartStore = useCartStore()
const shippingMethods = ref<ShippingMethod[]>([])
const selectedShipping = ref<number | null>(null)
const form = reactive<AddressInput>({
  full_name: auth.user?.first_name || '', street: '', city: '', postal_code: '', country: '', phone: '',
})
const loading = ref(true)
const submitting = ref(false)
const error = ref<string | null>(null)
const quote = ref<Quote | null>(null)
const reviewMode = ref(false)
const pendingOrder = ref<Order | null>(null)
const completedOrder = ref<Order | null>(null)
const recoveries = ref<PendingRecovery[]>([])
function newIdempotencyKey() {
  return globalThis.crypto?.randomUUID?.() ?? `checkout-${Date.now()}-${Math.random().toString(36).slice(2)}`
}
const idempotencyKey = ref<string>(newIdempotencyKey())
const draftKey = computed(() => `mini-market-checkout-draft-${auth.user?.id || 'anonymous'}`)
const recoveryKey = computed(() => `mini-market-checkout-recoveries-${auth.user?.id || 'anonymous'}`)
const selectedShippingMethod = computed(() => shippingMethods.value.find((method) => method.id === selectedShipping.value))
const paymentReady = computed(() => auth.config.payment_workflow_configured)
let loadOperation = 0

function saveDraft() {
  const order = pendingOrder.value?.status === 'pending_payment' ? pendingOrder.value : null
  const draft: CheckoutDraft = { form: { ...form }, quote: quote.value, idempotencyKey: idempotencyKey.value, order }
  window.sessionStorage.setItem(draftKey.value, JSON.stringify(draft))
}

function clearDraft() {
  window.sessionStorage.removeItem(draftKey.value)
}

function readRecoveries(): PendingRecovery[] {
  const raw = window.sessionStorage.getItem(recoveryKey.value)
  if (!raw) return []
  try {
    const parsed = JSON.parse(raw) as Partial<PendingRecovery>[]
    if (!Array.isArray(parsed)) return []
    return parsed.filter((item): item is PendingRecovery => (
      item !== null && typeof item === 'object'
      && typeof item.orderId === 'number' && typeof item.idempotencyKey === 'string'
    ))
  } catch {
    return []
  }
}

function writeRecoveries(value: PendingRecovery[]) {
  recoveries.value = value
  if (value.length) window.sessionStorage.setItem(recoveryKey.value, JSON.stringify(value))
  else window.sessionStorage.removeItem(recoveryKey.value)
}

function preserveRecovery(order: Order) {
  const value = readRecoveries().filter((item) => item.orderId !== order.id)
  value.push({ orderId: order.id, idempotencyKey: idempotencyKey.value })
  writeRecoveries(value)
}

function removeRecovery(orderId: number) {
  writeRecoveries(readRecoveries().filter((item) => item.orderId !== orderId))
}

async function refreshOrder(orderId: number) {
  return api<Order>(`/orders/${orderId}`)
}

async function refreshRecoveries(current: number, userId: number | undefined) {
  const pending: PendingRecovery[] = []
  for (const recovery of readRecoveries()) {
    try {
      const updated = await refreshOrder(recovery.orderId)
      if (current !== loadOperation || auth.user?.id !== userId) return
      if (updated.status === 'pending_payment') pending.push(recovery)
    } catch (cause) {
      if (!(cause instanceof ApiError && cause.status === 404)) pending.push(recovery)
    }
  }
  if (current === loadOperation && auth.user?.id === userId) writeRecoveries(pending)
}

onMounted(async () => {
  const current = ++loadOperation
  const userId = auth.user?.id
  await cartStore.fetchCart()
  try {
    if (current !== loadOperation || auth.user?.id !== userId) return
    const methods = await api<ShippingMethod[]>('/shipping-methods')
    if (current !== loadOperation || auth.user?.id !== userId) return
    shippingMethods.value = methods
    selectedShipping.value = methods[0]?.id ?? null
    const raw = window.sessionStorage.getItem(draftKey.value)
    if (raw) {
      const draft = JSON.parse(raw) as CheckoutDraft
      Object.assign(form, draft.form)
      quote.value = draft.quote
      idempotencyKey.value = draft.idempotencyKey
      pendingOrder.value = draft.order
      if (draft.quote) reviewMode.value = true
      if (draft.order) {
        const updated = await refreshOrder(draft.order.id)
        if (current !== loadOperation || auth.user?.id !== userId) return
        completedOrder.value = updated
        if (updated.status === 'pending_payment') {
          pendingOrder.value = updated
          saveDraft()
        } else {
          pendingOrder.value = null
          quote.value = null
          reviewMode.value = false
          clearDraft()
          removeRecovery(updated.id)
        }
      }
    }
    await refreshRecoveries(current, userId)
  } catch (cause) {
    if (current === loadOperation && auth.user?.id === userId) error.value = errorMessage(cause)
  } finally {
    if (current === loadOperation && auth.user?.id === userId) loading.value = false
  }
})

onBeforeUnmount(() => {
  ++loadOperation
})

async function requestQuote() {
  if (!selectedShipping.value || submitting.value) return
  const current = ++loadOperation
  const userId = auth.user?.id
  submitting.value = true
  error.value = null
  try {
    const result = await api<Quote>('/checkout/quote', {
      method: 'POST',
      body: JSON.stringify({ address: { ...form }, shipping_method_id: selectedShipping.value }),
    })
    if (current !== loadOperation || auth.user?.id !== userId) return
    quote.value = result
    reviewMode.value = true
    saveDraft()
  } catch (cause) {
    if (current === loadOperation && auth.user?.id === userId) error.value = errorMessage(cause)
  } finally {
    if (current === loadOperation && auth.user?.id === userId) submitting.value = false
  }
}

function storeOrderState(order: Order) {
  completedOrder.value = order
  if (order.status === 'pending_payment') {
    pendingOrder.value = order
    saveDraft()
  } else {
    pendingOrder.value = null
    clearDraft()
    removeRecovery(order.id)
  }
}

async function confirmOrder() {
  if (!quote.value || !quote.value.can_order || !paymentReady.value || submitting.value) return
  const current = ++loadOperation
  const userId = auth.user?.id
  submitting.value = true
  error.value = null
  try {
    let order = await api<Order>('/orders', {
      method: 'POST',
      headers: { 'Idempotency-Key': idempotencyKey.value },
      body: JSON.stringify({
        quote_id: quote.value.quote_id,
        seen_total_cents: quote.value.total_cents,
        seen_version: quote.value.version,
      }),
    })
    if (current !== loadOperation || auth.user?.id !== userId) return
    storeOrderState(order)
    if (order.status === 'pending_payment' && auth.config.payment_simulator_enabled) {
      await api('/payments/simulator/confirm', {
        method: 'POST', body: JSON.stringify({ order_id: order.id, outcome: 'succeeded' }),
      })
      if (current !== loadOperation || auth.user?.id !== userId) return
      order = await refreshOrder(order.id)
      if (current !== loadOperation || auth.user?.id !== userId) return
      storeOrderState(order)
    }
    haptic('success')
  } catch (cause) {
    if (current !== loadOperation || auth.user?.id !== userId) return
    if (cause instanceof ApiError && cause.status === 409) {
      const payload = cause.payload as { quote?: Quote; code?: string } | null
      if (payload?.quote) {
        quote.value = payload.quote
        reviewMode.value = true
        pendingOrder.value = null
        completedOrder.value = null
        error.value = 'The cart, item identity, options, price, stock, currency, or shipping changed. Review the new quote before confirming.'
        saveDraft()
        return
      }
      if (payload?.code === 'order_expired' && pendingOrder.value) {
        const updated = await refreshOrder(pendingOrder.value.id)
        if (current !== loadOperation || auth.user?.id !== userId) return
        storeOrderState(updated)
      }
    }
    if (pendingOrder.value) saveDraft()
    error.value = errorMessage(cause)
  } finally {
    if (current === loadOperation && auth.user?.id === userId) submitting.value = false
  }
}

async function payCurrentOrder() {
  const order = pendingOrder.value
  if (!order || submitting.value) return
  const current = ++loadOperation
  const userId = auth.user?.id
  submitting.value = true
  error.value = null
  try {
    await api('/payments/simulator/confirm', {
      method: 'POST', body: JSON.stringify({ order_id: order.id, outcome: 'succeeded' }),
    })
    const updated = await refreshOrder(order.id)
    if (current !== loadOperation || auth.user?.id !== userId) return
    storeOrderState(updated)
    haptic('success')
  } catch (cause) {
    if (current !== loadOperation || auth.user?.id !== userId) return
    if (cause instanceof ApiError && cause.status === 409) {
      const payload = cause.payload as { code?: string } | null
      if (payload?.code === 'order_expired') {
        const updated = await refreshOrder(order.id)
        if (current !== loadOperation || auth.user?.id !== userId) return
        storeOrderState(updated)
      }
    }
    error.value = errorMessage(cause)
  } finally {
    if (current === loadOperation && auth.user?.id === userId) submitting.value = false
  }
}

async function cancelCurrentOrder() {
  const order = pendingOrder.value || completedOrder.value
  if (!order) return
  const current = ++loadOperation
  const userId = auth.user?.id
  submitting.value = true
  error.value = null
  try {
    const updated = await api<Order>(`/orders/${order.id}/cancel`, { method: 'POST' })
    if (current !== loadOperation || auth.user?.id !== userId) return
    storeOrderState(updated)
  } catch (cause) {
    if (current === loadOperation && auth.user?.id === userId) error.value = errorMessage(cause)
  } finally {
    if (current === loadOperation && auth.user?.id === userId) submitting.value = false
  }
}

async function startFresh() {
  if (pendingOrder.value) preserveRecovery(pendingOrder.value)
  clearDraft()
  pendingOrder.value = null
  completedOrder.value = null
  quote.value = null
  reviewMode.value = false
  error.value = null
  idempotencyKey.value = newIdempotencyKey()
  await cartStore.fetchCart()
}
</script>

<template>
  <div data-testid="checkout-view">
    <RouterLink to="/cart" class="text-link">← Back to cart</RouterLink>
    <div class="section-heading">
      <div><p class="eyebrow">Quote-reviewed checkout</p><h1 class="page-title">Checkout</h1></div>
    </div>
    <div v-if="!loading && recoveries.length && !completedOrder" class="notice" data-testid="pending-recovery">
      {{ recoveries.length }} unresolved order recovery record(s) preserved without address PII.
      <RouterLink to="/orders" class="text-link">View order history</RouterLink>
    </div>
    <LoadingState v-if="loading" title="Preparing checkout" />
    <div v-else-if="completedOrder" class="empty-state" data-testid="order-success">
      <div class="empty-icon">{{ completedOrder.status === 'paid' ? '✓' : completedOrder.status === 'pending_payment' ? '◷' : 'i' }}</div>
      <h2>Order #{{ completedOrder.id }} · {{ completedOrder.status.replaceAll('_', ' ') }}</h2>
      <p v-if="completedOrder.status === 'paid'">The test payment is confirmed. No real charge was made.</p>
      <p v-else-if="completedOrder.status === 'pending_payment'">The order is reserved but unpaid. Complete payment, cancel, or explicitly start another checkout before the reservation expires.</p>
      <p v-else-if="completedOrder.status === 'cancelled' || completedOrder.status === 'expired'">This order is {{ completedOrder.status }}; its reservation has been released.</p>
      <p v-else>This order is {{ completedOrder.status.replaceAll('_', ' ') }}.</p>
      <div v-if="error" class="notice error" role="alert">{{ error }}</div>
      <div v-if="completedOrder.delivery_review_required" class="notice error">Delivery snapshot requires manual review before fulfilment.</div>
      <div class="notice">Delivery: {{ completedOrder.delivery.full_name }}, {{ completedOrder.delivery.street }}, {{ completedOrder.delivery.city }}, {{ completedOrder.delivery.country }}<br />{{ completedOrder.shipping_method_name }} · {{ money(completedOrder.total_cents, completedOrder.currency) }}</div>
      <div class="checkout-actions">
        <button v-if="completedOrder.status === 'pending_payment' && auth.config.payment_simulator_enabled" class="button primary" type="button" data-testid="retry-payment" :disabled="submitting" @click="payCurrentOrder">Retry test payment</button>
        <button v-if="completedOrder.status === 'pending_payment'" class="button danger" type="button" :disabled="submitting" @click="cancelCurrentOrder">Cancel order</button>
        <button class="button secondary" type="button" data-testid="start-new-checkout" :disabled="submitting" @click="startFresh">Start new checkout</button>
        <RouterLink to="/orders" class="button primary" data-testid="view-order">View order history</RouterLink>
      </div>
    </div>
    <div v-else-if="cartStore.cart.items.length === 0 && !quote" class="empty-state" data-testid="checkout-empty">
      <div class="empty-icon">🛒</div><h2>Your cart is empty</h2><p>Add a product before starting checkout.</p>
      <RouterLink to="/" class="button primary">Browse catalog</RouterLink>
    </div>
    <section v-else-if="quote && reviewMode" class="form-card" data-testid="quote-review">
      <h2>Review your quote</h2>
      <p class="stock-note">Quote expires {{ new Date(quote.expires_at * 1000).toLocaleString() }}. Your total is binding only after you confirm.</p>
      <div v-if="error" class="notice error" role="alert">{{ error }}</div>
      <div class="order-items">
        <div v-for="item in quote.items" :key="item.variant_id" class="order-item">
          <span>
            {{ item.product_name }} · {{ item.variant_name }} · {{ item.sku }} × {{ item.quantity }}
            <small v-if="item.options.length" class="stock-note">
              {{ item.options.map((option) => `${option.option_name}: ${option.value_label}`).join(' · ') }}
            </small>
          </span>
          <span>{{ money(item.line_total_cents, quote.currency) }}</span>
        </div>
      </div>
      <div class="summary-row"><span>Delivery</span><span>{{ quote.address.full_name }}, {{ quote.address.street }}, {{ quote.address.city }}, {{ quote.address.country }}</span></div>
      <div class="summary-row"><span>Shipping</span><span>{{ quote.shipping_method_name }} · {{ money(quote.shipping_cents, quote.currency) }}</span></div>
      <div class="summary-row total"><span>Total</span><span data-testid="quote-total">{{ money(quote.total_cents, quote.currency) }}</span></div>
      <div v-if="!quote.can_order" class="notice error">This quote has unavailable items. Edit your cart before confirming.</div>
      <div v-if="!paymentReady" class="notice error">No usable payment workflow is configured. Order creation is blocked.</div>
      <div class="checkout-actions">
        <button class="button secondary" type="button" @click="reviewMode = false">Edit details</button>
        <button class="button primary" type="button" data-testid="place-order" :disabled="submitting || !quote.can_order || !paymentReady" @click="confirmOrder">{{ submitting ? 'Placing order…' : 'Confirm and place order' }}</button>
      </div>
    </section>
    <form v-else class="form-grid" data-testid="checkout-form" @submit.prevent="requestQuote">
      <div v-if="error" class="notice error" role="alert" data-testid="checkout-error">{{ error }}</div>
      <section class="form-card">
        <h2>Delivery details</h2>
        <div class="form-grid">
          <div class="field"><label for="full-name">Full name</label><input id="full-name" v-model="form.full_name" required autocomplete="name" data-testid="full-name" /></div>
          <div class="field"><label for="street">Street</label><input id="street" v-model="form.street" required autocomplete="street-address" data-testid="street" /></div>
          <div class="field-row">
            <div class="field"><label for="city">City</label><input id="city" v-model="form.city" required autocomplete="address-level2" data-testid="city" /></div>
            <div class="field"><label for="postal-code">Postal code</label><input id="postal-code" v-model="form.postal_code" required autocomplete="postal-code" data-testid="postal-code" /></div>
          </div>
          <div class="field"><label for="country">Country</label><input id="country" v-model="form.country" required autocomplete="country-name" data-testid="country" /></div>
          <div class="field"><label for="phone">Phone (optional)</label><input id="phone" v-model="form.phone" type="tel" autocomplete="tel" data-testid="phone" /></div>
        </div>
      </section>
      <section class="form-card">
        <h2>Shipping method</h2>
        <div class="shipping-options">
          <label v-for="method in shippingMethods" :key="method.id" class="shipping-option"><input v-model="selectedShipping" type="radio" name="shipping" :value="method.id" :data-testid="`shipping-${method.id}`" /><span>{{ method.name }}<small>{{ method.description }}</small></span><strong>{{ money(method.price_cents) }}</strong></label>
        </div>
      </section>
      <section class="summary-card">
        <div class="summary-row"><span>Items</span><span>{{ cartStore.cart.total_items }}</span></div>
        <div class="summary-row"><span>Subtotal</span><span>{{ money(cartStore.cart.subtotal_cents) }}</span></div>
        <div class="summary-row"><span>Shipping</span><span>{{ selectedShippingMethod ? money(selectedShippingMethod.price_cents) : '—' }}</span></div>
        <div class="summary-row total"><span>Estimated total</span><span>{{ selectedShippingMethod ? money(cartStore.cart.subtotal_cents + selectedShippingMethod.price_cents) : '—' }}</span></div>
        <div class="notice">You will review a server-issued quote before placing the order. Test payments only.</div>
        <button class="button primary large full" type="submit" data-testid="review-quote" :disabled="submitting || !selectedShipping">{{ submitting ? 'Creating quote…' : 'Review quote' }}</button>
      </section>
    </form>
  </div>
</template>
