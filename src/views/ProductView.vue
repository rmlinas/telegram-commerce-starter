<script setup lang="ts">
import { computed, onBeforeUnmount, reactive, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import LoadingState from '@/components/LoadingState.vue'
import { api, errorMessage } from '@/services/api'
import { money } from '@/format'
import { haptic } from '@/telegram'
import { useCartStore } from '@/stores/cart'
import type { ProductDetail } from '@/types'

const route = useRoute()
const cartStore = useCartStore()
const product = ref<ProductDetail | null>(null)
const selected = reactive<Record<number, number>>({})
const selectedImage = ref('')
const quantity = ref(1)
const loading = ref(true)
const adding = ref(false)
const added = ref(false)
const error = ref<string | null>(null)
let requestOperation = 0
let cartOperation = 0

const selectedVariant = computed(() => {
  if (!product.value) return null
  if (product.value.options.length === 0) return product.value.variants[0] ?? null
  const values = Object.values(selected)
  if (values.length !== product.value.options.length) return null
  return product.value.variants.find((variant) => values.every((valueId) => variant.option_value_ids.includes(valueId))) ?? null
})

const displayPrice = computed(() => {
  if (!product.value) return ''
  if (selectedVariant.value) return money(selectedVariant.value.price_cents)
  const prices = product.value.variants.map((variant) => variant.price_cents)
  if (!prices.length) return ''
  const min = Math.min(...prices)
  const max = Math.max(...prices)
  return min === max ? money(min) : `${money(min)}–${money(max)}`
})

function selectDefault() {
  if (!product.value) return
  Object.keys(selected).forEach((key) => delete selected[Number(key)])
  const defaultVariant = product.value.variants.find((variant) => variant.stock > 0) ?? product.value.variants[0]
  defaultVariant?.option_value_ids.forEach((valueId) => {
    const option = product.value?.options.find((item) => item.values.some((value) => value.id === valueId))
    if (option) selected[option.id] = valueId
  })
  selectedImage.value = product.value.image_urls[0] || ''
  quantity.value = 1
  added.value = false
}

async function loadProduct() {
  const current = ++requestOperation
  ++cartOperation
  adding.value = false
  loading.value = true
  error.value = null
  product.value = null
  try {
    const result = await api<ProductDetail>(`/products/${route.params.slug}`)
    if (current !== requestOperation) return
    product.value = result
    selectDefault()
  } catch (cause) {
    if (current === requestOperation) error.value = errorMessage(cause)
  } finally {
    if (current === requestOperation) loading.value = false
  }
}

function isValueAvailable(optionId: number, valueId: number) {
  if (!product.value) return false
  const otherValues = Object.entries(selected)
    .filter(([key]) => Number(key) !== optionId)
    .map(([, value]) => value)
  return product.value.variants.some((variant) => {
    const ids = new Set(variant.option_value_ids)
    return ids.has(valueId) && otherValues.every((other) => ids.has(other))
  })
}

function selectValue(optionId: number, valueId: number) {
  ++cartOperation
  adding.value = false
  selected[optionId] = valueId
  quantity.value = 1
  added.value = false
  haptic('light')
}

async function addToCart() {
  if (!selectedVariant.value || adding.value) return
  const current = ++cartOperation
  adding.value = true
  error.value = null
  try {
    await cartStore.add(selectedVariant.value.id, quantity.value)
    if (current === cartOperation) {
      added.value = true
      haptic('success')
    }
  } catch (cause) {
    if (current === cartOperation) error.value = errorMessage(cause)
  } finally {
    if (current === cartOperation) adding.value = false
  }
}

onBeforeUnmount(() => {
  ++requestOperation
  ++cartOperation
})

watch(() => route.params.slug, loadProduct, { immediate: true })
</script>

<template>
  <div data-testid="product-view">
    <RouterLink to="/" class="text-link">← Back to catalog</RouterLink>
    <LoadingState v-if="loading" title="Loading product" class="product-loading" />
    <div v-else-if="error && !product" class="error-state" data-testid="product-error">
      <div class="empty-icon">!</div>
      <h2>Product unavailable</h2>
      <p>{{ error }}</p>
      <button class="button secondary" type="button" @click="loadProduct">Try again</button>
    </div>
    <div v-else-if="product" class="product-detail">
      <section>
        <div class="detail-art" :style="{ background: product.accent }">
          <img v-if="selectedImage" :src="selectedImage" :alt="product.name" />
          <span v-else aria-hidden="true">{{ product.image_emoji }}</span>
        </div>
        <div v-if="product.image_urls.length > 1" class="gallery-thumbnails" aria-label="Product images">
          <button
            v-for="(image, index) in product.image_urls" :key="image" type="button"
            :class="{ active: selectedImage === image }" :aria-label="`View image ${index + 1}`"
            @click="selectedImage = image"
          ><img :src="image" :alt="`${product.name} view ${index + 1}`" /></button>
        </div>
      </section>
      <section class="detail-info">
        <span class="badge">{{ product.category_name }}</span>
        <h1>{{ product.name }}</h1>
        <p>{{ product.description }}</p>
        <div class="price" data-testid="product-price">{{ displayPrice }}</div>
        <div v-for="option in product.options" :key="option.id" class="option-group">
          <h3>{{ option.name }}</h3>
          <div class="option-values">
            <button
              v-for="value in option.values" :key="value.id" class="option-button"
              :class="{ selected: selected[option.id] === value.id }" type="button"
              :data-testid="`option-${option.id}-${value.id}`" :aria-pressed="selected[option.id] === value.id"
              :disabled="!isValueAvailable(option.id, value.id) && selected[option.id] !== value.id"
              @click="selectValue(option.id, value.id)"
            >{{ value.label }}</button>
          </div>
        </div>
        <div class="purchase-panel">
          <div class="purchase-row">
            <div>
              <strong>{{ selectedVariant ? selectedVariant.name : 'Select all options' }}</strong>
              <p v-if="selectedVariant" class="stock-note" data-testid="variant-stock">
                {{ selectedVariant.stock }} in stock · {{ selectedVariant.sku }}
              </p>
            </div>
            <div class="quantity-control" aria-label="Quantity">
              <button type="button" aria-label="Decrease quantity" :disabled="quantity <= 1" @click="quantity--">−</button>
              <span data-testid="quantity">{{ quantity }}</span>
              <button type="button" aria-label="Increase quantity" :disabled="!selectedVariant || quantity >= selectedVariant.stock" @click="quantity++">+</button>
            </div>
          </div>
          <p v-if="error" class="notice error" data-testid="product-error-message" role="alert">{{ error }}</p>
          <button
            class="button primary large full" type="button" data-testid="add-to-cart"
            :disabled="!selectedVariant || selectedVariant.stock === 0 || quantity > selectedVariant.stock || adding"
            @click="addToCart"
          >{{ adding ? 'Adding…' : added ? 'Added to cart' : selectedVariant?.stock ? `Add to cart · ${money(selectedVariant.price_cents * quantity)}` : 'Select a variant' }}</button>
          <RouterLink v-if="added" to="/cart" class="button secondary full" data-testid="go-to-cart">Go to cart</RouterLink>
        </div>
      </section>
    </div>
  </div>
</template>
