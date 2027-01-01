import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { api, errorMessage, session } from '@/services/api'
import { configureFormatting } from '@/format'
import { telegramApp } from '@/telegram'
import type { AuthResponse, PublicConfig, User } from '@/types'

const defaultConfig = (): PublicConfig => ({
  demo_auth_enabled: false,
  payment_simulator_enabled: false,
  manual_payments_enabled: false,
  synthetic_webhook_enabled: false,
  payment_workflow_configured: false,
  telegram_configured: false,
  store_name: 'Mini Market',
  store_currency: 'USD',
  store_locale: 'en-US',
})

export const useAuthStore = defineStore('auth', () => {
  const user = ref<User | null>(null)
  const ready = ref(false)
  const loading = ref(false)
  const error = ref<string | null>(null)
  const config = ref<PublicConfig>(defaultConfig())
  const isAuthenticated = computed(() => user.value !== null)
  let operation = 0

  function beginOperation() {
    const current = ++operation
    let token = session.get()
    const isCurrent = () => current === operation && token === session.get()

    function saveAuth(response: AuthResponse) {
      if (!isCurrent()) return
      session.set(response.session_token)
      // Keep this operation current through its own token rotation.
      token = response.session_token
      user.value = response.user
      configureFormatting(config.value.store_currency, config.value.store_locale)
    }

    return { isCurrent, saveAuth }
  }

  async function initialize() {
    if (ready.value) return
    const { isCurrent, saveAuth } = beginOperation()
    loading.value = true
    error.value = null
    try {
      const settings = await api<PublicConfig>('/config', {}, isCurrent)
      if (!isCurrent()) return
      config.value = settings
      configureFormatting(config.value.store_currency, config.value.store_locale)
      let restored = false
      if (session.get()) {
        try {
          const response = await api<{ user: User }>('/auth/me', {}, isCurrent)
          if (!isCurrent()) return
          user.value = response.user
          restored = true
        } catch {
          if (!isCurrent()) return
          user.value = null
        }
      }
      const initData = telegramApp()?.initData
      if (!restored && initData && isCurrent()) {
        const response = await api<AuthResponse>('/auth/telegram', {
          method: 'POST',
          body: JSON.stringify({ init_data: initData }),
        }, isCurrent)
        saveAuth(response)
      }
    } catch (cause) {
      if (isCurrent()) {
        user.value = null
        error.value = errorMessage(cause)
      }
    } finally {
      if (isCurrent()) {
        ready.value = true
        loading.value = false
      }
    }
  }

  async function loginDemo(role: 'alice' | 'merchant' = 'alice') {
    const { isCurrent, saveAuth } = beginOperation()
    loading.value = true
    error.value = null
    try {
      const response = await api<AuthResponse>('/auth/demo', {
        method: 'POST',
        body: JSON.stringify({ user: role }),
      }, isCurrent)
      saveAuth(response)
    } catch (cause) {
      if (isCurrent()) error.value = errorMessage(cause)
      throw cause
    } finally {
      if (isCurrent()) {
        ready.value = true
        loading.value = false
      }
    }
  }

  async function logout() {
    const { isCurrent } = beginOperation()
    try {
      await api('/auth/logout', { method: 'POST' }, isCurrent)
    } finally {
      if (isCurrent()) sessionExpired()
    }
  }

  function sessionExpired() {
    ++operation
    session.clear()
    user.value = null
    ready.value = true
    loading.value = false
  }

  return { user, ready, loading, error, config, isAuthenticated, initialize, loginDemo, logout, sessionExpired }
})
