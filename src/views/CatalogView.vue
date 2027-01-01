<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import ProductCard from '@/components/ProductCard.vue'
import LoadingState from '@/components/LoadingState.vue'
import PaginationControls from '@/components/PaginationControls.vue'
import { api, apiPage, errorMessage } from '@/services/api'
import type { Category, ProductSummary } from '@/types'

const products = ref<ProductSummary[]>([])
const categories = ref<Category[]>([])
const search = ref('')
const category = ref('')
const page = ref(1)
const pageSize = 50
const total = ref(0)
const loading = ref(true)
const error = ref<string | null>(null)
let timer: ReturnType<typeof setTimeout> | undefined
let requestOperation = 0

async function loadCategories() {
  categories.value = await api<Category[]>('/categories')
}

async function loadProducts() {
  const current = ++requestOperation
  loading.value = true
  error.value = null
  try {
    const params = new URLSearchParams({ page: String(page.value), page_size: String(pageSize) })
    if (search.value) params.set('search', search.value)
    if (category.value) params.set('category', category.value)
    const result = await apiPage<ProductSummary>(`/products?${params.toString()}`)
    if (current === requestOperation) {
      products.value = result.items
      total.value = result.total
    }
  } catch (cause) {
    if (current === requestOperation) error.value = errorMessage(cause)
  } finally {
    if (current === requestOperation) loading.value = false
  }
}

onMounted(() => {
  loadCategories().catch((cause) => { error.value = errorMessage(cause) })
  loadProducts()
})

onBeforeUnmount(() => {
  ++requestOperation
  if (timer) clearTimeout(timer)
})

watch([search, category, page], () => {
  if (timer) clearTimeout(timer)
  timer = setTimeout(loadProducts, 250)
})
</script>

<template>
  <div data-testid="catalog-view">
    <section class="hero">
      <div>
        <p class="eyebrow">Everyday objects, thoughtfully selected</p>
        <h1>Find your next favorite.</h1>
        <p>A synthetic catalog for trying the complete Mini App shopping flow.</p>
      </div>
    </section>
    <div class="search-field">
      <input v-model="search" type="search" placeholder="Search products" aria-label="Search products" data-testid="product-search" @input="page = 1" />
    </div>
    <div class="filters" aria-label="Product categories">
      <button class="filter-button" :class="{ active: category === '' }" type="button" @click="category = ''; page = 1">All</button>
      <button
        v-for="item in categories"
        :key="item.slug"
        class="filter-button"
        :class="{ active: category === item.slug }"
        type="button"
        :data-testid="`category-${item.slug}`"
        @click="category = item.slug; page = 1"
      >
        {{ item.name }}
      </button>
    </div>
    <div class="section-heading">
      <h2>Catalog</h2>
      <span class="badge">{{ total }} items</span>
    </div>
    <LoadingState v-if="loading" title="Loading catalog" />
    <div v-else-if="error" class="error-state" data-testid="catalog-error">
      <div class="empty-icon">!</div>
      <h2>Could not load the catalog</h2>
      <p>{{ error }}</p>
      <button class="button secondary" type="button" @click="loadProducts">Try again</button>
    </div>
    <div v-else-if="products.length === 0" class="empty-state" data-testid="catalog-empty">
      <div class="empty-icon">⌕</div>
      <h2>No matching products</h2>
      <p>Try another search or clear the category filter.</p>
      <button class="button secondary" type="button" @click="search = ''; category = ''; page = 1">Clear filters</button>
    </div>
    <div v-else>
      <div class="product-grid">
        <ProductCard v-for="product in products" :key="product.id" :product="product" />
      </div>
      <PaginationControls
        v-if="total > pageSize"
        :page="page"
        :page-size="pageSize"
        :total="total"
        test-id="catalog-pagination"
        @change="page = $event"
      />
    </div>
  </div>
</template>
