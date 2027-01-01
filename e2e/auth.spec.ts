import { expect, test } from '@playwright/test'

for (const scenario of ['double logout', 'Telegram', 'replaced token', 'superseded 200', 'superseded 401'] as const) {
  test(`stale auth response preserves the buyer and draft: ${scenario}`, async ({ page }) => {
    await page.route('**/api/config', route => route.fulfill({ json: { demo_auth_enabled: true } }))
    await page.route('https://telegram.org/**', route => route.abort())
    await page.goto('/')
    await expect(page.getByTestId('demo-login')).toBeVisible()

    const result = await page.evaluate(async (scenario) => {
      const { useAuthStore } = await import('/src/stores/auth.ts')
      const auth = useAuthStore()
      const token = 'mini-market-session'
      const draft = 'mini-market-checkout-draft-2'
      // Reuse the token to isolate the operation-generation check.
      const buyer = { session_token: scenario.startsWith('superseded') ? 'old' : 'new', user: { id: 2 } }
      let release!: (response: Response) => void
      const pending = new Promise<Response>(resolve => { release = resolve })
      let started!: () => void
      const requested = new Promise<void>(resolve => { started = resolve })
      let held = false
      window.fetch = async (url) => {
        if (url === '/api/config') return Response.json(auth.config)
        if (!held && (url === '/api/auth/logout' || url === '/api/auth/telegram')) {
          held = true
          started()
          return pending
        }
        if (url === '/api/auth/demo') return Response.json(buyer)
        return Response.json(url === '/api/cart' ? { items: [], total_items: 0, subtotal_cents: 0 } : {})
      }

      if (scenario === 'Telegram') {
        auth.ready = false
        window.Telegram = { WebApp: { initData: 'synthetic' } }
      } else {
        sessionStorage.setItem(token, 'old')
      }
      const first = scenario === 'Telegram' ? auth.initialize() : auth.logout()
      await requested
      if (scenario === 'double logout') {
        await auth.logout()
        if (sessionStorage.getItem(token) !== null) throw new Error('Second logout did not clear the session')
      }
      if (scenario === 'replaced token') {
        sessionStorage.setItem(token, 'new')
        auth.user = buyer.user
      } else {
        await auth.loginDemo()
      }
      sessionStorage.setItem(draft, 'new draft')
      if (scenario === 'superseded 401') {
        release(Response.json({}, { status: 401 }))
        await first.catch((error: { status: number }) => {
          if (error.status !== 401) throw error
        })
      } else {
        release(Response.json({ session_token: 'late', user: { id: 1 } }))
        await first
      }
      return [sessionStorage.getItem(token), auth.user?.id, sessionStorage.getItem(draft), auth.ready, auth.loading]
    }, scenario)
    expect(result).toEqual([scenario.startsWith('superseded') ? 'old' : 'new', 2, 'new draft', true, false])
  })
}
