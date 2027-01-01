<script setup lang="ts">
import { useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'

const auth = useAuthStore()
const router = useRouter()

async function enterMerchantDemo() {
  try {
    await auth.loginDemo('merchant')
    await router.push('/merchant')
  } catch {
    return
  }
}
</script>

<template>
  <div class="login-content">
    <section class="login-card" data-testid="login-view">
      <div class="brand-mark">M</div>
      <p class="eyebrow">Telegram Mini App starter</p>
      <h1>{{ auth.config.store_name }}</h1>
      <p>A complete synthetic storefront with server-checked prices, stock, carts and orders.</p>
      <button
        v-if="auth.config.demo_auth_enabled"
        class="button primary large full"
        type="button"
        data-testid="demo-login"
        :disabled="auth.loading"
        @click="auth.loginDemo().catch(() => undefined)"
      >
        {{ auth.loading ? 'Opening…' : 'Enter local demo' }}
      </button>
      <button
        v-if="auth.config.demo_auth_enabled"
        class="button secondary large full"
        type="button"
        data-testid="merchant-demo-login"
        :disabled="auth.loading"
        @click="enterMerchantDemo"
      >Enter merchant demo</button>
      <div v-else class="notice">
        Open this app inside Telegram with a configured bot, or start the documented local demo mode.
      </div>
      <div v-if="auth.error" class="notice error" data-testid="login-error">{{ auth.error }}</div>
      <div class="notice">
        Demo mode is available only when APP_ENV=development and ALLOW_DEMO_AUTH=true. No real payments are made.
      </div>
    </section>
  </div>
</template>
