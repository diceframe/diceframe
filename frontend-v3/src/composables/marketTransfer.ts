import { shallowReactive } from 'vue'
import { api, buildApiUrl } from '@/api/client'

const progressPath = '/plugins/marketplace/progress'

interface Transfer {
  stage: 'preparing' | 'downloading' | 'installing' | 'unavailable'
  done: number
  total: number
}

export const transfers = shallowReactive(new Map<string, Transfer>())
export const storeTransferKey = (store: string, id: string) => JSON.stringify([store, id])

// The install task outlives cards and dialogs. Only its POST owns the poller.
export async function marketPost<T>(key: string, path: string, body: string): Promise<T> {
  if (!globalThis.crypto?.getRandomValues || transfers.has(key)) {
    return api<T>(path, { method: 'POST', body })
  }
  const bytes = crypto.getRandomValues(new Uint8Array(16))
  const headers = { 'X-DiceFrame-Transfer': Array.from(bytes, b => b.toString(16).padStart(2, '0')).join('') }
  const target = buildApiUrl(path)
  if (new URL(target, location.href).origin !== location.origin) {
    // Probe the optional header on a read. A failed POST may already have installed the package.
    let supported = false
    try {
      const response = await api<unknown>(progressPath, { headers, cache: 'no-store', timeoutMs: 2000 })
      supported = response !== null && typeof response === 'object' && !Array.isArray(response)
    } catch {
      // Older CORS policies reject the transfer header before the request reaches the server.
    }
    if (buildApiUrl(path) !== target) throw new DOMException('', 'AbortError')
    if (!supported) return api<T>(path, { method: 'POST', body })
  }
  const controller = new AbortController()
  const { signal } = controller
  transfers.set(key, { stage: 'preparing', done: 0, total: 0 })
  let timer: ReturnType<typeof setTimeout>
  async function poll() {
    try {
      const state = await api<Transfer>(progressPath, { headers, signal, cache: 'no-store' })
      if (!signal.aborted && state.stage) {
        transfers.set(key, state)
        if (state.stage === 'installing') return
      }
    } catch {
      // Older servers may lack the optional endpoint. Preserve the POST result.
      if (!signal.aborted) transfers.set(key, { stage: 'unavailable', done: 0, total: 0 })
      return
    }
    if (!signal.aborted) timer = setTimeout(poll, 500)
  }
  timer = setTimeout(poll, 350)
  try {
    return await api<T>(path, { method: 'POST', body, headers })
  } finally {
    clearTimeout(timer)
    controller.abort()
    transfers.delete(key)
  }
}
