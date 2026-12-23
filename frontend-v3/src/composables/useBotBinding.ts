import { onBeforeUnmount, ref } from 'vue'
import { gamesApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'

export type BotBindingState = 'bound' | 'pending' | 'unbound'

export interface BotAdapterInfo {
  id?: string
  name?: string
  installed?: boolean
  running?: boolean
  ready?: boolean
}

export const BOT_BIND_COMMAND = '绑定'

export function useBotBinding(gameKey: () => string) {
  const adapter = ref<BotAdapterInfo | null>(null)
  const state = ref<BotBindingState>('unbound')
  const groupId = ref('')
  const boundAt = ref('')
  const command = ref('')
  const loading = ref(false)
  const error = ref('')
  let timer: ReturnType<typeof setInterval> | null = null
  let disposed = false

  function stopPolling() {
    if (timer !== null) {
      clearInterval(timer)
      timer = null
    }
  }

  function ensurePolling() {
    if (disposed || timer !== null) return
    timer = setInterval(() => {
      if (state.value !== 'bound') void refreshStatus()
    }, 2500)
  }

  async function refreshStatus() {
    const key = gameKey()
    if (disposed || !key) return
    try {
      const res = await gamesApi.botBinding(key)
      if (res.ok === false) return
      adapter.value = res.adapter || null
      state.value = res.state === 'bound' || res.state === 'pending' ? res.state : 'unbound'
      groupId.value = String(res.group_id || '')
      boundAt.value = String(res.bound_at || '')
      if (state.value === 'bound') stopPolling()
    } catch {
      // Status polling is best-effort; the explicit generate action surfaces errors.
    }
  }

  async function generateCommand(rotate = true): Promise<boolean> {
    const key = gameKey()
    if (!key || loading.value) return false
    loading.value = true
    error.value = ''
    try {
      const res = await gamesApi.botBindToken(key, rotate)
      if (res.ok === false || !res.bind_token) throw new Error(res.error || '')
      command.value = `${BOT_BIND_COMMAND} ${key} ${res.bind_token}`
      await refreshStatus()
      ensurePolling()
      return true
    } catch (err) {
      error.value = errorMessage(err)
      return false
    } finally {
      loading.value = false
    }
  }

  async function initialize(autoGenerate: boolean) {
    await refreshStatus()
    if (disposed || state.value === 'bound') return
    if (autoGenerate) await generateCommand(false)
    ensurePolling()
  }

  onBeforeUnmount(() => {
    disposed = true
    stopPolling()
  })
  return {
    adapter, state, groupId, boundAt, command, loading, error,
    refreshStatus, generateCommand, initialize, stopPolling,
  }
}
