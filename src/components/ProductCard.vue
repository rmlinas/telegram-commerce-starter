<script setup lang="ts">
import type { ProductSummary } from '@/types'
import { priceRange } from '@/format'

defineProps<{ product: ProductSummary }>()
</script>

<template>
  <RouterLink class="product-card" :to="`/products/${product.slug}`" :data-testid="`product-${product.slug}`">
    <div class="product-art" :style="{ background: product.accent }">
      <img v-if="product.image_urls.length" :src="product.image_urls[0]" :alt="product.name" loading="lazy" />
      <span v-else aria-hidden="true">{{ product.image_emoji }}</span>
    </div>
    <div class="product-card-body">
      <span class="badge">{{ product.category_name }}</span>
      <h3>{{ product.name }}</h3>
      <p>{{ product.description }}</p>
      <div class="product-card-footer">
        <span class="price price-range">{{ priceRange(product) }}</span>
        <span class="badge" :class="product.available_variants ? 'success' : 'warning'">
          {{ product.available_variants ? 'In stock' : 'Sold out' }}
        </span>
      </div>
    </div>
  </RouterLink>
</template>
