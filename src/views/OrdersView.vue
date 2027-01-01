<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import LoadingState from '@/components/LoadingState.vue'
import PaginationControls from '@/components/PaginationControls.vue'
import { api, apiPage, errorMessage } from '@/services/api'
import { formatDate, money, statusLabel } from '@/format'
import { useAuthStore } from '@/stores/auth'
import type { Order } from '@/types'

const auth = useAuthStore()
const orders = ref<Order[]>([])
const page = ref(1)
const pageSize = 50
const total = ref(0)
const loading = ref(true)
const error = ref<string | null>(null)
const busy = ref<number | null>(null)
let requestOperation = 0

async function loadOrders() {
  const current = ++requestOperation
  loading.value = true
  error.value = null
  try {
    const result = await apiPage<Order>(`/orders?page=${page.value}&page_size=${pageSize}`)
    if (current === requestOperation) {
      orders.value = result.items
      total.value = result.total
    }
  } catch (cause) {
    if (current === requestOperation) error.value = errorMessage(cause)
  } finally {
    if (current === requestOperation) loading.value = false
  }
}

async function payOrder(order: Order) {
  busy.value = order.id
  error.value = null
  try {
    await api('/payments/simulator/confirm', { method: 'POST', body: JSON.stringify({ order_id: order.id, outcome: 'succeeded' }) })
    await loadOrders()
  } catch (cause) {
    error.value = errorMessage(cause)
  } finally {
    busy.value = null
  }
}

async function cancelOrder(order: Order) {
  busy.value = order.id
  error.value = null
  try {
    await api(`/orders/${order.id}/cancel`, { method: 'POST' })
    await loadOrders()
  } catch (cause) {
    error.value = errorMessage(cause)
  } finally {
    busy.value = null
  }
}

onMounted(loadOrders)
onBeforeUnmount(() => { ++requestOperation })
</script>

<template>
  <div data-testid="orders-view">
    <div class="section-heading">
      <div><p class="eyebrow">Your purchase history</p><h1 class="page-title">Orders</h1></div>
      <button class="button secondary" type="button" @click="loadOrders">Refresh</button>
    </div>
    <LoadingState v-if="loading" title="Loading orders" />
    <div v-else-if="error" class="error-state" data-testid="orders-error"><div class="empty-icon">!</div><h2>Could not load orders</h2><p>{{ error }}</p><button class="button secondary" type="button" @click="loadOrders">Try again</button></div>
    <div v-else-if="orders.length === 0" class="empty-state" data-testid="orders-empty"><div class="empty-icon">📦</div><h2>No orders yet</h2><p>Your completed test checkouts will appear here.</p><RouterLink to="/" class="button primary">Browse catalog</RouterLink></div>
    <div v-else>
      <div class="order-list">
        <article v-for="order in orders" :key="order.id" class="order-card" :data-testid="`order-${order.id}`">
          <div class="order-card-header">
            <div><h3>Order #{{ order.id }}</h3><p>{{ formatDate(order.created_at) }}</p></div>
            <span class="badge" :class="order.status === 'paid' || ['fulfilled', 'dispatched', 'completed'].includes(order.status) ? 'success' : 'warning'">{{ statusLabel(order.status) }}</span>
          </div>
          <div class="notice">Ship to: {{ order.delivery.full_name }}, {{ order.delivery.street }}, {{ order.delivery.city }}, {{ order.delivery.country }}<br />{{ order.shipping_method_name }} · {{ money(order.shipping_cents, order.currency) }}</div>
          <p v-if="order.delivery_review_required" class="notice error">Delivery snapshot requires manual review before fulfilment.</p>
          <div class="order-items">
            <div v-for="item in order.items" :key="item.id" class="order-item"><span>{{ item.product_name }} · {{ item.variant_name }} ({{ item.sku }}) × {{ item.quantity }}</span><span>{{ money(item.line_total_cents, order.currency) }}</span></div>
          </div>
          <div class="order-total"><span>Total {{ order.currency }}</span><span>{{ money(order.total_cents, order.currency) }}</span></div>
          <p v-if="order.payment" class="stock-note">Test payment: {{ order.payment.provider }} · {{ order.payment.status }}</p>
          <p v-if="order.status === 'pending_payment'" class="stock-note">Reserved until {{ order.expires_at ? new Date(order.expires_at * 1000).toLocaleString() : 'unknown' }}. Payment is not complete.</p>
          <div v-if="order.status === 'pending_payment'" class="checkout-actions">
            <button v-if="auth.config.payment_simulator_enabled" class="button primary" type="button" :disabled="busy === order.id" @click="payOrder(order)">Pay test order</button>
            <button class="button danger" type="button" :disabled="busy === order.id" @click="cancelOrder(order)">Cancel order</button>
          </div>
          <details class="status-history"><summary>Status history</summary><div v-for="entry in order.status_history" :key="entry.created_at + entry.to_status" class="order-item"><span>{{ entry.from_status || 'created' }} → {{ entry.to_status }}</span><span>{{ entry.reason || '' }}</span></div></details>
        </article>
      </div>
      <PaginationControls
        v-if="total > pageSize"
        :page="page"
        :page-size="pageSize"
        :total="total"
        test-id="orders-pagination"
        @change="page = $event; loadOrders()"
      />
    </div>
  </div>
</template>
