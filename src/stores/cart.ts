import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { api, errorMessage } from '@/services/api'
import type { Cart } from '@/types'

const emptyCart = (): Cart => ({ items: [], subtotal_cents: 0, total_items: 0 })

export const useCartStore = defineStore('cart', () => {
  const cart = ref<Cart>(emptyCart())
  const loading = ref(false)
  const error = ref<string | null>(null)
  const totalItems = computed(() => cart.value.total_items)
  let operation = 0

  async function fetchCart() {
    const current = ++operation
    loading.value = true
    error.value = null
    try {
      const result = await api<Cart>('/cart')
      if (current === operation) cart.value = result
    } catch (cause) {
      if (current === operation) error.value = errorMessage(cause)
    } finally {
      if (current === operation) loading.value = false
    }
  }

  async function add(variantId: number, quantity: number) {
    const current = ++operation
    error.value = null
    try {
      const result = await api<Cart>('/cart/items', {
        method: 'POST', body: JSON.stringify({ variant_id: variantId, quantity }),
      })
      if (current === operation) cart.value = result
      return result
    } catch (cause) {
      if (current === operation) error.value = errorMessage(cause)
      throw cause
    }
  }

  async function update(itemId: number, quantity: number) {
    const current = ++operation
    error.value = null
    try {
      const result = await api<Cart>(`/cart/items/${itemId}`, {
        method: 'PATCH', body: JSON.stringify({ quantity }),
      })
      if (current === operation) cart.value = result
      return result
    } catch (cause) {
      if (current === operation) error.value = errorMessage(cause)
      throw cause
    }
  }

  async function remove(itemId: number) {
    const current = ++operation
    error.value = null
    try {
      const result = await api<Cart>(`/cart/items/${itemId}`, { method: 'DELETE' })
      if (current === operation) cart.value = result
      return result
    } catch (cause) {
      if (current === operation) error.value = errorMessage(cause)
      throw cause
    }
  }

  function clearLocal() {
    ++operation
    cart.value = emptyCart()
    loading.value = false
    error.value = null
  }

  return { cart, loading, error, totalItems, fetchCart, add, update, remove, clearLocal }
})
