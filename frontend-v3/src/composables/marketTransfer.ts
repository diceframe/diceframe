import { shallowReactive } from 'vue'
import { api } from '@/api/client'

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
  const controller = new AbortController()
  const { signal } = controller
  transfers.set(key, { stage: 'preparing', done: 0, total: 0 })
  let timer: ReturnType<typeof setTimeout>
  async function poll() {
    try {
      const state = await api<Transfer>('/plugins/marketplace/progress', { headers, signal, cache: 'no-store' })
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
