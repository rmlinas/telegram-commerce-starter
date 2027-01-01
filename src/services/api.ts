const TOKEN_KEY = 'mini-market-session'
const CHECKOUT_KEY_PREFIX = 'mini-market-checkout-'

function clearCheckoutData() {
  const keys: string[] = []
  for (let index = 0; index < window.sessionStorage.length; index += 1) {
    const key = window.sessionStorage.key(index)
    if (key?.startsWith(CHECKOUT_KEY_PREFIX)) keys.push(key)
  }
  keys.forEach((key) => window.sessionStorage.removeItem(key))
}

export const session = {
  get: () => window.sessionStorage.getItem(TOKEN_KEY),
  set: (token: string) => {
    clearCheckoutData()
    window.sessionStorage.setItem(TOKEN_KEY, token)
  },
  clear: () => {
    window.sessionStorage.removeItem(TOKEN_KEY)
    clearCheckoutData()
  },
}

export class ApiError extends Error {
  status: number
  payload: unknown

  constructor(status: number, detail: string, payload: unknown = null) {
    super(detail)
    this.status = status
    this.payload = payload
  }
}

async function request<T>(path: string, init: RequestInit = {}, isCurrent?: () => boolean): Promise<{ data: T; response: Response }> {
  const headers = new Headers(init.headers)
  if (init.body && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }
  const token = session.get()
  if (token) {
    headers.set('Authorization', `Bearer ${token}`)
  }
  const response = await fetch(`/api${path}`, { ...init, headers })
  const data = await response.json().catch(() => null)
  if (!response.ok) {
    if (response.status === 401 && session.get() === token && (!isCurrent || isCurrent())) {
      session.clear()
      window.dispatchEvent(new Event('session-expired'))
    }
    const detail = data && typeof data.detail === 'string' ? data.detail : `Request failed (${response.status})`
    throw new ApiError(response.status, detail, data)
  }
  return { data: data as T, response }
}

export async function api<T>(path: string, init: RequestInit = {}, isCurrent?: () => boolean): Promise<T> {
  return (await request<T>(path, init, isCurrent)).data
}

export interface Page<T> {
  items: T[]
  total: number
  page: number
  pageSize: number
}

export async function apiPage<T>(path: string, init: RequestInit = {}): Promise<Page<T>> {
  const { data, response } = await request<T[]>(path, init)
  const total = Number(response.headers.get('X-Total-Count') ?? data.length)
  const page = Number(response.headers.get('X-Page') ?? 1)
  const pageSize = Number(response.headers.get('X-Page-Size') ?? data.length)
  return { items: data, total, page, pageSize }
}

export function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : 'Something went wrong'
}
