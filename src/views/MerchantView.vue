<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import PaginationControls from '@/components/PaginationControls.vue'
import { api, apiPage, errorMessage, session } from '@/services/api'
import { money, statusLabel } from '@/format'
import { useAuthStore } from '@/stores/auth'
import type { Category, Order, ProductDetail, ShippingMethod } from '@/types'

interface Overview {
  active_products: number
  low_stock_variants: number
  pending_orders: number
  revenue_by_currency: Array<{ currency: string; total_cents: number }>
}

interface InventoryItem {
  variant_id: number
  sku: string
  product_name: string
  variant_name: string
  stock: number
}

interface OptionValueForm {
  id?: number
  label: string
}

interface OptionForm {
  id?: number
  name: string
  values: OptionValueForm[]
}

interface VariantForm {
  id?: number
  sku: string
  name: string
  price_cents: number
  stock: number
  selections: string[]
}

interface VariantFormState {
  price_cents: number
  initial_price_cents: number
  stock_delta: number
  stock_version: number
  adjustment_id: string | null
}

interface ProductEditForm {
  id: number
  category_id: number
  slug: string
  name: string
  description: string
  image_urls: string
  active: boolean
  options: OptionForm[]
  variants: VariantForm[]
}

const auth = useAuthStore()
const overview = ref<Overview | null>(null)
const products = ref<ProductDetail[]>([])
const orders = ref<Order[]>([])
const categories = ref<Category[]>([])
const shippingMethods = ref<ShippingMethod[]>([])
const inventory = ref<InventoryItem[]>([])
const loading = ref(true)
const error = ref<string | null>(null)
const busy = ref(false)
const importText = ref('')
const importResult = ref('')
const orderSearch = ref('')
const orderStatus = ref('')
const productPage = ref(1)
const productTotal = ref(0)
const orderPage = ref(1)
const orderTotal = ref(0)
const pageSize = 50
let loadOperation = 0

const productForm = reactive({
  name: '', slug: '', category_id: 1, description: '', sku: '', price_cents: 1000, stock: 10, image_url: '',
})
const variantForms = reactive<Record<number, VariantFormState>>({})
const categoryForm = reactive<{ id: number | null; slug: string; name: string; description: string }>({
  id: null, slug: '', name: '', description: '',
})
const shippingForm = reactive<{ id: number | null; name: string; description: string; price_cents: number; active: boolean }>({
  id: null, name: '', description: '', price_cents: 0, active: true,
})
const editing = ref(false)
const editForm = reactive<ProductEditForm>({
  id: 0, category_id: 1, slug: '', name: '', description: '', image_urls: '', active: true, options: [], variants: [],
})

function orderQuery() {
  const params = new URLSearchParams({ page: String(orderPage.value), page_size: String(pageSize) })
  if (orderSearch.value.trim()) params.set('search', orderSearch.value.trim())
  if (orderStatus.value) params.set('status', orderStatus.value)
  return params.toString()
}

async function loadAll() {
  const current = ++loadOperation
  loading.value = true
  error.value = null
  try {
    const productParams = new URLSearchParams({ page: String(productPage.value), page_size: String(pageSize) })
    const [summary, productResult, orderResult, categoryList, stockList, shippingList] = await Promise.all([
      api<Overview>('/merchant/overview'),
      apiPage<ProductDetail>(`/merchant/products?${productParams.toString()}`),
      apiPage<Order>(`/merchant/orders?${orderQuery()}`),
      api<Category[]>('/categories'),
      api<InventoryItem[]>('/merchant/inventory'),
      api<ShippingMethod[]>('/merchant/shipping-methods'),
    ])
    if (current !== loadOperation) return
    overview.value = summary
    products.value = productResult.items
    productTotal.value = productResult.total
    orders.value = orderResult.items
    orderTotal.value = orderResult.total
    categories.value = categoryList
    inventory.value = stockList
    shippingMethods.value = shippingList
    productResult.items.forEach((product) => product.variants.forEach((variant) => {
      variantForms[variant.id] = {
        price_cents: variant.price_cents,
        initial_price_cents: variant.price_cents,
        stock_delta: 0,
        stock_version: variant.stock_version,
        adjustment_id: null,
      }
    }))
  } catch (cause) {
    if (current === loadOperation) error.value = errorMessage(cause)
  } finally {
    if (current === loadOperation) loading.value = false
  }
}

async function refreshOrders() {
  busy.value = true
  error.value = null
  try {
    const result = await apiPage<Order>(`/merchant/orders?${orderQuery()}`)
    orders.value = result.items
    orderTotal.value = result.total
  } catch (cause) {
    error.value = errorMessage(cause)
  } finally {
    busy.value = false
  }
}

function filterOrders() {
  orderPage.value = 1
  refreshOrders()
}

function changeProductPage(page: number) {
  productPage.value = page
  loadAll()
}

function changeOrderPage(page: number) {
  orderPage.value = page
  refreshOrders()
}

async function createProduct() {
  busy.value = true
  error.value = null
  try {
    await api('/merchant/products', {
      method: 'POST',
      body: JSON.stringify({
        category_id: Number(productForm.category_id), slug: productForm.slug, name: productForm.name,
        description: productForm.description, image_urls: productForm.image_url ? [productForm.image_url] : [], active: true,
        options: [], variants: [{
          sku: productForm.sku, name: productForm.name, price_cents: Number(productForm.price_cents),
          stock: Number(productForm.stock), option_value_ids: [], option_selections: {},
        }],
      }),
    })
    Object.assign(productForm, { name: '', slug: '', description: '', sku: '', price_cents: 1000, stock: 10, image_url: '' })
    productPage.value = 1
    await loadAll()
  } catch (cause) {
    error.value = errorMessage(cause)
  } finally {
    busy.value = false
  }
}

async function saveVariant(variantId: number) {
  const form = variantForms[variantId]
  const variant = products.value.flatMap((product) => product.variants).find((item) => item.id === variantId)
  if (!form || !variant || busy.value) return
  const priceChanged = Number(form.price_cents) !== form.initial_price_cents
  const delta = Number(form.stock_delta)
  if (!priceChanged && delta === 0) return
  busy.value = true
  error.value = null
  try {
    const payload: Record<string, number | string> = {}
    if (priceChanged) payload.price_cents = Number(form.price_cents)
    if (delta !== 0) {
      form.adjustment_id ||= globalThis.crypto?.randomUUID?.() ?? `stock-${Date.now()}-${Math.random().toString(36).slice(2)}`
      payload.stock_delta = delta
      payload.expected_stock_version = form.stock_version
      payload.adjustment_id = form.adjustment_id
    }
    await api(`/merchant/variants/${variantId}`, { method: 'PATCH', body: JSON.stringify(payload) })
    form.stock_delta = 0
    form.adjustment_id = null
    form.initial_price_cents = Number(form.price_cents)
    await loadAll()
  } catch (cause) {
    error.value = errorMessage(cause)
  } finally {
    busy.value = false
  }
}

async function setActive(product: ProductDetail, active: boolean) {
  busy.value = true
  try {
    await api(`/merchant/products/${product.id}/status`, { method: 'PATCH', body: JSON.stringify({ active }) })
    await loadAll()
  } catch (cause) {
    error.value = errorMessage(cause)
  } finally {
    busy.value = false
  }
}

function selectionsFor(product: ProductDetail, variant: ProductDetail['variants'][number]) {
  return product.options.map((option) => {
    const valueId = variant.option_value_ids.find((id) => option.values.some((value) => value.id === id))
    return option.values.find((value) => value.id === valueId)?.label || ''
  })
}

function newCategory() {
  Object.assign(categoryForm, { id: null, slug: '', name: '', description: '' })
}

function editCategory(category: Category) {
  Object.assign(categoryForm, { id: category.id, slug: category.slug, name: category.name, description: category.description })
}

function newShipping() {
  Object.assign(shippingForm, { id: null, name: '', description: '', price_cents: 0, active: true })
}

function editShipping(method: ShippingMethod) {
  Object.assign(shippingForm, {
    id: method.id, name: method.name, description: method.description,
    price_cents: method.price_cents, active: method.active !== false,
  })
}

function startEdit(product: ProductDetail) {
  editing.value = true
  error.value = null
  Object.assign(editForm, {
    id: product.id,
    category_id: product.category_id || categories.value[0]?.id || 1,
    slug: product.slug,
    name: product.name,
    description: product.description,
    image_urls: product.image_urls.join('\n'),
    active: product.active !== false,
    options: product.options.map((option) => ({
      id: option.id,
      name: option.name,
      values: option.values.map((value) => ({ id: value.id, label: value.label })),
    })),
    variants: product.variants.map((variant) => ({
      id: variant.id,
      sku: variant.sku,
      name: variant.name,
      price_cents: variant.price_cents,
      stock: variant.stock,
      selections: selectionsFor(product, variant),
    })),
  })
}

function defaultSelections() {
  return editForm.options.map((option) => option.values[0]?.label || '')
}

function addOption() {
  editForm.options.push({ name: '', values: [{ label: '' }] })
  editForm.variants.forEach((variant) => variant.selections.push(''))
}

function removeOption(index: number) {
  if (editForm.options[index].id !== undefined) return
  const [removed] = editForm.options.splice(index, 1)
  editForm.variants.forEach((variant) => {
    variant.selections.splice(index, 1)
    if (removed && variant.selections[index] === removed.name) variant.selections[index] = ''
  })
}

function addValue(optionIndex: number) {
  editForm.options[optionIndex].values.push({ label: '' })
}

function removeValue(optionIndex: number, valueIndex: number) {
  if (editForm.options[optionIndex].values[valueIndex].id !== undefined) return
  editForm.options[optionIndex].values.splice(valueIndex, 1)
}

function addVariant() {
  editForm.variants.push({
    sku: '', name: '', price_cents: 1000, stock: 0, selections: defaultSelections(),
  })
}

function removeVariant(index: number) {
  if (editForm.variants[index].id === undefined) editForm.variants.splice(index, 1)
}

async function saveProductEdit() {
  busy.value = true
  error.value = null
  try {
    const payload = {
      category_id: Number(editForm.category_id),
      slug: editForm.slug,
      name: editForm.name,
      description: editForm.description,
      image_urls: editForm.image_urls.split('\n').map((url) => url.trim()).filter(Boolean),
      active: editForm.active,
      options: editForm.options.map((option) => ({
        ...(option.id === undefined ? {} : { id: option.id }),
        name: option.name,
        values: option.values.map((value) => ({
          ...(value.id === undefined ? {} : { id: value.id }), label: value.label,
        })),
      })),
      variants: editForm.variants.map((variant) => ({
        ...(variant.id === undefined ? {} : { id: variant.id }),
        sku: variant.sku,
        name: variant.name,
        price_cents: Number(variant.price_cents),
        stock: Number(variant.stock),
        option_value_ids: [],
        option_selections: Object.fromEntries(
          editForm.options.map((option, index) => [option.name, variant.selections[index] || ''])
            .filter(([, label]) => label),
        ),
      })),
    }
    await api(`/merchant/products/${editForm.id}`, { method: 'PUT', body: JSON.stringify(payload) })
    editing.value = false
    await loadAll()
  } catch (cause) {
    error.value = errorMessage(cause)
  } finally {
    busy.value = false
  }
}

async function saveCategory() {
  busy.value = true
  error.value = null
  try {
    const payload = { slug: categoryForm.slug, name: categoryForm.name, description: categoryForm.description }
    if (categoryForm.id === null) await api('/merchant/categories', { method: 'POST', body: JSON.stringify(payload) })
    else await api(`/merchant/categories/${categoryForm.id}`, { method: 'PATCH', body: JSON.stringify(payload) })
    Object.assign(categoryForm, { id: null, slug: '', name: '', description: '' })
    await loadAll()
  } catch (cause) {
    error.value = errorMessage(cause)
  } finally {
    busy.value = false
  }
}

async function saveShipping() {
  busy.value = true
  error.value = null
  try {
    const payload = {
      name: shippingForm.name, description: shippingForm.description,
      price_cents: Number(shippingForm.price_cents), active: shippingForm.active,
    }
    if (shippingForm.id === null) await api('/merchant/shipping-methods', { method: 'POST', body: JSON.stringify(payload) })
    else await api(`/merchant/shipping-methods/${shippingForm.id}`, { method: 'PATCH', body: JSON.stringify(payload) })
    Object.assign(shippingForm, { id: null, name: '', description: '', price_cents: 0, active: true })
    await loadAll()
  } catch (cause) {
    error.value = errorMessage(cause)
  } finally {
    busy.value = false
  }
}

async function orderAction(order: Order, action: 'paid' | 'failed' | 'fulfilled' | 'dispatched' | 'completed' | 'cancelled') {
  busy.value = true
  error.value = null
  try {
    if (action === 'paid' || action === 'failed') {
      await api(`/merchant/orders/${order.id}/payment`, { method: 'POST', body: JSON.stringify({ outcome: action === 'paid' ? 'succeeded' : 'failed' }) })
    } else {
      await api(`/merchant/orders/${order.id}/status`, { method: 'POST', body: JSON.stringify({ status: action }) })
    }
    await loadAll()
  } catch (cause) {
    error.value = errorMessage(cause)
  } finally {
    busy.value = false
  }
}

async function previewImport(apply: boolean) {
  busy.value = true
  error.value = null
  try {
    const payload = JSON.parse(importText.value)
    const result = await api<{ valid: boolean; applied: boolean }>(`/merchant/import/${apply ? 'apply' : 'preview'}`, {
      method: 'POST', body: JSON.stringify(payload),
    })
    importResult.value = JSON.stringify(result, null, 2)
    if (apply) await loadAll()
  } catch (cause) {
    importResult.value = ''
    error.value = cause instanceof SyntaxError ? 'Invalid JSON' : errorMessage(cause)
  } finally {
    busy.value = false
  }
}

async function downloadExport(format: 'json' | 'csv') {
  busy.value = true
  try {
    if (format === 'json') {
      const data = await api<unknown>('/merchant/export')
      downloadBlob(JSON.stringify(data, null, 2), 'catalog.json', 'application/json')
    } else {
      const response = await fetch('/api/merchant/export.csv', { headers: { Authorization: `Bearer ${session.get() || ''}` } })
      if (!response.ok) throw new Error('Export failed')
      downloadBlob(await response.text(), 'catalog.csv', 'text/csv')
    }
  } catch (cause) {
    error.value = errorMessage(cause)
  } finally {
    busy.value = false
  }
}

function downloadBlob(content: string, name: string, type: string) {
  const url = URL.createObjectURL(new Blob([content], { type }))
  const link = document.createElement('a')
  link.href = url
  link.download = name
  link.click()
  URL.revokeObjectURL(url)
}

onMounted(() => {
  if (auth.user?.is_staff) loadAll()
  else loading.value = false
})
</script>

<template>
  <div data-testid="merchant-view">
    <div v-if="!auth.user?.is_staff" class="error-state"><h2>Merchant access required</h2><p>This interface is restricted to authorized staff.</p></div>
    <template v-else>
      <div class="section-heading"><div><p class="eyebrow">Staff workspace</p><h1 class="page-title">Merchant dashboard</h1></div><button class="button secondary" type="button" @click="loadAll">Refresh</button></div>
      <div v-if="error" class="notice error" role="alert">{{ error }}</div>
      <div v-if="loading" class="loading-state">Loading merchant data…</div>
      <template v-else>
        <section v-if="overview" class="merchant-stats">
          <div><strong>{{ overview.active_products }}</strong><span>Active products</span></div><div><strong>{{ overview.pending_orders }}</strong><span>Pending orders</span></div><div><strong>{{ overview.low_stock_variants }}</strong><span>Low stock</span></div><div v-for="revenue in overview.revenue_by_currency" :key="revenue.currency" :data-testid="`revenue-${revenue.currency}`"><strong>{{ money(revenue.total_cents, revenue.currency) }}</strong><span>Recorded revenue ({{ revenue.currency }})</span></div>
        </section>

        <section class="form-card">
          <h2>Create product</h2>
          <div class="form-grid two-columns">
            <div class="field"><label for="merchant-name">Name</label><input id="merchant-name" v-model="productForm.name" data-testid="merchant-product-name" /></div>
            <div class="field"><label for="merchant-slug">Slug</label><input id="merchant-slug" v-model="productForm.slug" data-testid="merchant-product-slug" /></div>
            <div class="field"><label for="merchant-category">Category</label><select id="merchant-category" v-model="productForm.category_id"><option v-for="category in categories" :key="category.id" :value="category.id">{{ category.name }}</option></select></div>
            <div class="field"><label for="merchant-sku">SKU</label><input id="merchant-sku" v-model="productForm.sku" data-testid="merchant-product-sku" /></div>
            <div class="field"><label for="merchant-price">Price (cents)</label><input id="merchant-price" v-model="productForm.price_cents" type="number" min="0" /></div>
            <div class="field"><label for="merchant-stock">Stock</label><input id="merchant-stock" v-model="productForm.stock" type="number" min="0" /></div>
          </div>
          <div class="field"><label for="merchant-description">Description</label><textarea id="merchant-description" v-model="productForm.description" rows="3" /></div>
          <div class="field"><label for="merchant-image">Image path (optional)</label><input id="merchant-image" v-model="productForm.image_url" placeholder="/assets/products/example.svg" /></div>
          <button class="button primary" type="button" data-testid="create-product" :disabled="busy" @click="createProduct">Create product</button>
        </section>

        <div class="merchant-two-columns">
          <section class="form-card">
            <h2>Categories</h2>
            <div class="field"><label for="category-name">Name</label><input id="category-name" v-model="categoryForm.name" /></div>
            <div class="field"><label for="category-slug">Slug</label><input id="category-slug" v-model="categoryForm.slug" /></div>
            <div class="field"><label for="category-description">Description</label><textarea id="category-description" v-model="categoryForm.description" rows="2" /></div>
            <div class="checkout-actions"><button class="button primary" type="button" data-testid="save-category" :disabled="busy" @click="saveCategory">{{ categoryForm.id ? 'Save category' : 'Create category' }}</button><button v-if="categoryForm.id" class="button secondary" type="button" @click="newCategory">New category</button></div>
            <div v-for="category in categories" :key="category.id" class="admin-inline-row"><span>{{ category.name }} · {{ category.slug }}</span><button class="text-button" type="button" @click="editCategory(category)">Edit</button></div>
          </section>
          <section class="form-card">
            <h2>Shipping methods</h2>
            <div class="field"><label for="shipping-name">Name</label><input id="shipping-name" v-model="shippingForm.name" /></div>
            <div class="field"><label for="shipping-description">Description</label><textarea id="shipping-description" v-model="shippingForm.description" rows="2" /></div>
            <div class="field"><label for="shipping-price">Price (cents)</label><input id="shipping-price" v-model="shippingForm.price_cents" type="number" min="0" /></div>
            <label class="checkbox-field"><input v-model="shippingForm.active" type="checkbox" /> Active</label>
            <div class="checkout-actions"><button class="button primary" type="button" data-testid="save-shipping" :disabled="busy" @click="saveShipping">{{ shippingForm.id ? 'Save shipping' : 'Create shipping' }}</button><button v-if="shippingForm.id" class="button secondary" type="button" @click="newShipping">New shipping method</button></div>
            <div v-for="method in shippingMethods" :key="method.id" class="admin-inline-row"><span>{{ method.name }} · {{ money(method.price_cents) }} · {{ method.active ? 'active' : 'hidden' }}</span><button class="text-button" type="button" @click="editShipping(method)">Edit</button></div>
          </section>
        </div>

        <section v-if="editing" class="form-card" data-testid="merchant-product-editor">
          <div class="section-heading"><h2>Edit product #{{ editForm.id }}</h2><button class="button secondary" type="button" @click="editing = false">Close editor</button></div>
          <div class="form-grid two-columns">
            <div class="field"><label for="edit-product-name">Name</label><input id="edit-product-name" v-model="editForm.name" /></div>
            <div class="field"><label for="edit-product-slug">Slug</label><input id="edit-product-slug" v-model="editForm.slug" /></div>
            <div class="field"><label for="edit-product-category">Category</label><select id="edit-product-category" v-model="editForm.category_id"><option v-for="category in categories" :key="category.id" :value="category.id">{{ category.name }}</option></select></div>
            <label class="checkbox-field"><input v-model="editForm.active" type="checkbox" /> Active</label>
          </div>
          <div class="field"><label for="edit-product-description">Description</label><textarea id="edit-product-description" v-model="editForm.description" rows="3" /></div>
          <div class="field"><label for="edit-product-images">Image paths (one per line)</label><textarea id="edit-product-images" v-model="editForm.image_urls" rows="2" /></div>
          <h3>Options and values</h3>
          <div v-for="(option, optionIndex) in editForm.options" :key="optionIndex" class="admin-nested-card">
            <div class="form-grid two-columns"><div class="field"><label :for="`option-name-${optionIndex}`">Option name</label><input :id="`option-name-${optionIndex}`" v-model="option.name" /></div><button class="button secondary" type="button" :disabled="option.id !== undefined" @click="removeOption(optionIndex)">Remove new option</button></div>
            <div v-for="(value, valueIndex) in option.values" :key="valueIndex" class="admin-inline-row"><input v-model="value.label" :aria-label="`Option value ${valueIndex + 1}`" /><button class="text-button" type="button" :disabled="value.id !== undefined" @click="removeValue(optionIndex, valueIndex)">Remove new value</button></div>
            <button class="button secondary" type="button" @click="addValue(optionIndex)">Add value</button>
          </div>
          <button class="button secondary" type="button" data-testid="add-option" @click="addOption">Add option</button>
          <h3>Variants</h3>
          <div v-for="(variant, variantIndex) in editForm.variants" :key="variantIndex" class="admin-nested-card">
            <div class="form-grid two-columns"><div class="field"><label :for="`edit-sku-${variantIndex}`">SKU</label><input :id="`edit-sku-${variantIndex}`" v-model="variant.sku" /></div><div class="field"><label :for="`edit-variant-name-${variantIndex}`">Variant name</label><input :id="`edit-variant-name-${variantIndex}`" v-model="variant.name" /></div><div class="field"><label :for="`edit-price-${variantIndex}`">Price (cents)</label><input :id="`edit-price-${variantIndex}`" v-model="variant.price_cents" type="number" min="0" /></div><div class="field"><label :for="`edit-stock-${variantIndex}`">Stock</label><input :id="`edit-stock-${variantIndex}`" v-model="variant.stock" type="number" min="0" :readonly="variant.id !== undefined" /></div></div>
            <div v-for="(option, optionIndex) in editForm.options" :key="optionIndex" class="field"><label :for="`variant-${variantIndex}-option-${optionIndex}`">{{ option.name }}</label><select :id="`variant-${variantIndex}-option-${optionIndex}`" v-model="variant.selections[optionIndex]"><option value="">Select a value</option><option v-for="value in option.values" :key="value.id ?? value.label" :value="value.label">{{ value.label }}</option></select></div>
            <button class="button secondary" type="button" :disabled="variant.id !== undefined" @click="removeVariant(variantIndex)">Remove new variant</button>
          </div>
          <button class="button secondary" type="button" data-testid="add-variant" @click="addVariant">Add variant</button>
          <div class="checkout-actions"><button class="button primary" type="button" data-testid="save-product-edit" :disabled="busy" @click="saveProductEdit">Save product</button></div>
        </section>

        <section>
          <div class="section-heading"><h2>Catalog and inventory</h2><span class="badge">{{ productTotal }} products</span></div>
          <div class="merchant-product-list">
            <article v-for="product in products" :key="product.id" class="cart-item merchant-product">
              <div><h3>{{ product.name }} <span class="badge">{{ product.active ? 'active' : 'hidden' }}</span></h3><p>{{ product.slug }} · {{ product.category_name }}</p></div>
              <div class="checkout-actions"><button class="button secondary" type="button" data-testid="edit-product" @click="startEdit(product)">Edit options / SKU</button><button class="button secondary" type="button" @click="setActive(product, !product.active)">{{ product.active ? 'Deactivate' : 'Activate' }}</button></div>
              <div v-for="variant in product.variants" :key="variant.id" class="variant-admin-row">
                <strong>{{ variant.sku }}</strong><span>{{ variant.name }}</span>
                <label>Price <input v-model="variantForms[variant.id].price_cents" type="number" min="0" aria-label="Variant price in cents" /></label>
                <label>Stock Δ <input v-model="variantForms[variant.id].stock_delta" type="number" aria-label="Stock adjustment" /></label>
                <span>{{ variant.stock }} available · {{ variant.reserved_stock || 0 }} reserved · {{ variant.physical_stock ?? variant.stock }} physical</span>
                <button class="button secondary" type="button" :disabled="busy" @click="saveVariant(variant.id)">Save</button>
              </div>
            </article>
          </div>
          <PaginationControls
            v-if="productTotal > pageSize"
            :page="productPage"
            :page-size="pageSize"
            :total="productTotal"
            test-id="merchant-products-pagination"
            :busy="loading"
            @change="changeProductPage"
          />
        </section>

        <section>
          <div class="section-heading"><h2>Orders and fulfilment</h2><span class="badge">{{ orderTotal }} orders</span></div>
          <form class="order-filters" @submit.prevent="filterOrders"><div class="field"><label for="order-search">Search order, customer, or SKU</label><input id="order-search" v-model="orderSearch" data-testid="merchant-order-search" /></div><div class="field"><label for="order-status">Status</label><select id="order-status" v-model="orderStatus" data-testid="merchant-order-status"><option value="">All statuses</option><option value="pending_payment">Pending payment</option><option value="paid">Paid</option><option value="fulfilled">Fulfilled</option><option value="dispatched">Dispatched</option><option value="completed">Completed</option><option value="cancelled">Cancelled</option><option value="expired">Expired</option></select></div><button class="button secondary" type="submit" data-testid="filter-orders">Filter orders</button></form>
          <div class="order-list">
            <article v-for="order in orders" :key="order.id" class="order-card" :data-testid="`merchant-order-${order.id}`">
              <div class="order-card-header"><div><h3>Order #{{ order.id }} · {{ order.buyer?.first_name || 'Customer' }}</h3><p>{{ order.delivery.street }}, {{ order.delivery.city }}, {{ order.delivery.country }}</p></div><span class="badge">{{ statusLabel(order.status) }}</span></div>
              <p>{{ order.shipping_method_name }} · {{ money(order.total_cents, order.currency) }} · {{ order.items.length }} lines</p>
              <div class="checkout-actions">
                <button v-if="order.status === 'pending_payment' && auth.config.manual_payments_enabled" class="button primary" type="button" @click="orderAction(order, 'paid')">Confirm payment</button>
                <button v-if="order.status === 'pending_payment' && auth.config.manual_payments_enabled" class="button danger" type="button" @click="orderAction(order, 'failed')">Payment failed</button>
                <button v-if="order.status === 'paid'" class="button primary" type="button" @click="orderAction(order, 'fulfilled')">Mark fulfilled</button>
                <button v-if="order.status === 'fulfilled'" class="button primary" type="button" @click="orderAction(order, 'dispatched')">Dispatch</button>
                <button v-if="order.status === 'dispatched'" class="button primary" type="button" @click="orderAction(order, 'completed')">Complete</button>
                <button v-if="order.status === 'pending_payment'" class="button danger" type="button" @click="orderAction(order, 'cancelled')">Cancel order</button>
              </div>
              <p v-if="order.delivery_review_required" class="notice error">Delivery snapshot requires manual review before fulfilment.</p>
              <details class="status-history"><summary>Delivery and history</summary><p>{{ order.delivery.full_name }} · {{ order.delivery.postal_code }} · {{ order.delivery.phone }}</p><div v-for="entry in order.status_history" :key="entry.created_at + entry.to_status" class="order-item"><span>{{ entry.from_status || 'created' }} → {{ entry.to_status }}</span><span>{{ entry.reason }}</span></div></details>
            </article>
          </div>
          <PaginationControls
            v-if="orderTotal > pageSize"
            :page="orderPage"
            :page-size="pageSize"
            :total="orderTotal"
            test-id="merchant-orders-pagination"
            :busy="busy"
            @change="changeOrderPage"
          />
        </section>

        <section class="form-card">
          <h2>Catalog import / export</h2>
          <p class="stock-note">Paste a JSON object with a products array. Preview validates and rolls back; Apply writes atomically. The original JSON remains in the editor after preview.</p>
          <textarea v-model="importText" rows="6" aria-label="Catalog import JSON" placeholder='{"products": []}' />
          <pre v-if="importResult" class="import-result">{{ importResult }}</pre>
          <div class="checkout-actions"><button class="button secondary" type="button" @click="previewImport(false)">Preview import</button><button class="button primary" type="button" @click="previewImport(true)">Apply import</button><button class="button secondary" type="button" @click="downloadExport('json')">Export JSON</button><button class="button secondary" type="button" @click="downloadExport('csv')">Export CSV</button></div>
        </section>
        <section><div class="section-heading"><h2>Low stock</h2></div><div v-for="item in inventory" :key="item.variant_id" class="notice">{{ item.product_name }} · {{ item.sku }} · {{ item.stock }} left</div></section>
      </template>
    </template>
  </div>
</template>
