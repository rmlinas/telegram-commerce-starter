<script setup lang="ts">
import { onBeforeUnmount, onMounted, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import LoginView from '@/views/LoginView.vue'
import LoadingState from '@/components/LoadingState.vue'
import { useAuthStore } from '@/stores/auth'
import { useCartStore } from '@/stores/cart'
import { initializeTelegram, telegramApp } from '@/telegram'

const auth = useAuthStore()
const cart = useCartStore()
const route = useRoute()
const router = useRouter()
let activeUserId: number | null = null

function goBack() {
  if (route.path !== '/') router.back()
}

function handleSessionExpired() {
  auth.sessionExpired()
}

onMounted(() => {
  initializeTelegram()
  auth.initialize()
  window.addEventListener('session-expired', handleSessionExpired)
  telegramApp()?.BackButton?.onClick(goBack)
})

onBeforeUnmount(() => {
  window.removeEventListener('session-expired', handleSessionExpired)
  telegramApp()?.BackButton?.offClick(goBack)
})

watch(
  () => auth.user,
  (user) => {
    if (activeUserId !== (user?.id ?? null)) {
      cart.clearLocal()
      activeUserId = user?.id ?? null
    }
    if (user) cart.fetchCart()
  },
  { immediate: true },
)

watch(
  () => route.path,
  (path) => {
    const button = telegramApp()?.BackButton
    if (!button) return
    if (path === '/') button.hide()
    else button.show()
  },
  { immediate: true },
)
</script>

<template>
  <div class="app-shell">
    <template v-if="auth.user">
      <header class="topbar">
        <RouterLink to="/" class="brand" data-testid="brand">
          <span class="brand-mark">M</span>
          <span>{{ auth.config.store_name }}</span>
        </RouterLink>
        <div class="topbar-actions">
          <RouterLink to="/cart" class="cart-link" data-testid="nav-cart">
            Cart <span class="cart-count">{{ cart.totalItems }}</span>
          </RouterLink>
          <button class="text-button" type="button" @click="auth.logout().catch(() => undefined)">Sign out</button>
        </div>
      </header>
      <nav class="nav" aria-label="Main navigation">
        <RouterLink to="/" data-testid="nav-catalog">Catalog</RouterLink>
        <RouterLink to="/orders" data-testid="nav-orders">Orders</RouterLink>
        <RouterLink to="/cart" data-testid="nav-cart-secondary">Cart</RouterLink>
        <RouterLink v-if="auth.user.is_staff" to="/merchant" data-testid="nav-merchant">Merchant</RouterLink>
      </nav>
    </template>
    <div v-if="!auth.ready || (auth.loading && !auth.user)" class="login-content">
      <LoadingState title="Opening Mini Market" message="Checking your secure session." />
    </div>
    <LoginView v-else-if="!auth.user" />
    <main v-else class="page-content">
      <RouterView />
    </main>
    <footer v-if="auth.user" class="footer">Synthetic catalog · Local test payments only</footer>
  </div>
</template>
