interface TelegramWebApp {
  initData: string
  platform?: string
  colorScheme: 'light' | 'dark'
  themeParams: Record<string, string>
  ready: () => void
  expand: () => void
  setHeaderColor: (color: string) => void
  setBackgroundColor: (color: string) => void
  onEvent: (event: string, callback: () => void) => void
  HapticFeedback?: {
    impactOccurred: (style: string) => void
    notificationOccurred: (style: string) => void
  }
  BackButton?: {
    show: () => void
    hide: () => void
    onClick: (callback: () => void) => void
    offClick: (callback: () => void) => void
  }
}

declare global {
  interface Window {
    Telegram?: {
      WebApp?: TelegramWebApp
    }
  }
}

export function telegramApp(): TelegramWebApp | undefined {
  return window.Telegram?.WebApp
}

// The SDK creates WebApp even in a standalone browser. Only a host
// with launch data or a platform/theme should override the OS theme.
function themeHost() {
  const app = telegramApp()
  if (!app) return undefined
  const hosted = app.initData || (app.platform && app.platform !== 'unknown') || app.themeParams?.bg_color
  return hosted ? app : undefined
}

function applyTheme() {
  const app = themeHost()
  const scheme = app?.colorScheme === 'dark' || (!app && window.matchMedia('(prefers-color-scheme: dark)').matches) ? 'dark' : 'light'
  document.documentElement.dataset.theme = scheme
  const params = app?.themeParams ?? {}
  const variables: Record<string, string> = {
    '--bg': params.bg_color || (scheme === 'dark' ? '#111827' : '#f8fafc'),
    '--text': params.text_color || (scheme === 'dark' ? '#f9fafb' : '#111827'),
    '--muted': params.hint_color || (scheme === 'dark' ? '#9ca3af' : '#64748b'),
    '--surface': params.secondary_bg_color || (scheme === 'dark' ? '#1f2937' : '#ffffff'),
    '--accent': params.button_color || '#2563eb',
    '--accent-text': params.button_text_color || '#ffffff',
    '--border': scheme === 'dark' ? '#374151' : '#e2e8f0',
  }
  Object.entries(variables).forEach(([name, value]) => document.documentElement.style.setProperty(name, value))
  if (app) {
    app.setHeaderColor(variables['--surface'])
    app.setBackgroundColor(variables['--bg'])
  }
}

export function initializeTelegram() {
  const app = themeHost()
  if (!app) {
    applyTheme()
    window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', applyTheme)
    return
  }
  app.ready()
  app.expand()
  applyTheme()
  app.onEvent('themeChanged', applyTheme)
}

export function haptic(style: 'light' | 'medium' | 'success' | 'error' = 'light') {
  const feedback = telegramApp()?.HapticFeedback
  if (!feedback) return
  if (style === 'success' || style === 'error') {
    feedback.notificationOccurred(style)
  } else {
    feedback.impactOccurred(style)
  }
}
