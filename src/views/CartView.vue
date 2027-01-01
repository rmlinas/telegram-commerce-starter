<script setup lang="ts">
import { computed, ref } from 'vue'
import { onMounted } from 'vue'
import LoadingState from '@/components/LoadingState.vue'
import { money } from '@/format'
import { useCartStore } from '@/stores/cart'
import type { CartItem } from '@/types'

const cartStore = useCartStore()
const updating = ref<number | null>(null)
const localError = ref<string | null>(null)
const loading = computed(() => cartStore.loading && cartStore.cart.items.length === 0)
const error = computed(() => localError.value || cartStore.error)

onMounted(() => cartStore.fetchCart())

async function changeQuantity(item: CartItem, quantity: number) {
  updating.value = item.id
  localError.value = null
  try {
    await cartStore.update(item.id, quantity)
  } catch (cause) {
    localError.value = cause instanceof Error ? cause.message : 'Could not update cart'
  } finally {
    updating.value = null
  }
}

async function removeItem(item: CartItem) {
  updating.value = item.id
  localError.value = null
  try {
    await cartStore.remove(item.id)
  } catch (cause) {
    localError.value = cause instanceof Error ? cause.message : 'Could not remove item'
  } finally {
    updating.value = null
  }
}
</script>

<template>
  <div data-testid="cart-view">
    <div class="section-heading">
      <div>
        <p class="eyebrow">Your selection</p>
        <h1 class="page-title">Cart</h1>
      </div>
      <RouterLink to="/" class="text-link">Continue shopping</RouterLink>
    </div>
    <LoadingState v-if="loading" title="Loading cart" />
    <div v-else-if="cartStore.cart.items.length === 0" class="empty-state" data-testid="cart-empty">
      <div class="empty-icon">🛒</div>
      <h2>Your cart is empty</h2>
      <p>Browse the synthetic catalog and add a variant to get started.</p>
      <RouterLink to="/" class="button primary">Explore products</RouterLink>
    </div>
    <template v-else>
      <p v-if="error" class="notice error" data-testid="cart-error">{{ error }}</p>
      <div class="cart-list">
        <article v-for="item in cartStore.cart.items" :key="item.id" class="cart-item" :data-testid="`cart-item-${item.id}`">
          <div class="cart-item-art" :style="{ background: '#e2e8f0' }">{{ item.image_emoji }}</div>
          <div>
            <RouterLink :to="`/products/${item.product_slug}`"><h3>{{ item.product_name }}</h3></RouterLink>
            <p>{{ item.variant_name }} · {{ money(item.unit_price_cents) }} each</p>
            <p>{{ item.stock }} available</p>
          </div>
          <div class="cart-item-actions">
            <strong>{{ money(item.line_total_cents) }}</strong>
            <div class="quantity-control">
              <button type="button" aria-label="Decrease item quantity" :disabled="updating === item.id" @click="changeQuantity(item, item.quantity - 1)">−</button>
              <span>{{ item.quantity }}</span>
              <button type="button" aria-label="Increase item quantity" :disabled="updating === item.id || item.quantity >= item.stock" @click="changeQuantity(item, item.quantity + 1)">+</button>
            </div>
            <button class="text-button" type="button" :disabled="updating === item.id" @click="removeItem(item)">Remove</button>
          </div>
        </article>
      </div>
      <section class="summary-card">
        <div class="summary-row"><span>Items</span><span>{{ cartStore.cart.total_items }}</span></div>
        <div class="summary-row total"><span>Subtotal</span><span data-testid="cart-subtotal">{{ money(cartStore.cart.subtotal_cents) }}</span></div>
        <p class="stock-note">Shipping is calculated by the server at checkout.</p>
        <RouterLink to="/checkout" class="button primary large full" data-testid="checkout-link">Checkout</RouterLink>
      </section>
    </template>
  </div>
</template>
