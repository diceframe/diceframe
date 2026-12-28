import { onActivated, onBeforeUnmount, onDeactivated, watch } from 'vue'
import {
  getAndroidHostTransport,
  setAndroidShakeDiceEnabled,
  subscribeAndroidHostEvent,
  type AndroidShakeCommitPayload,
} from '@/lib/androidHostBridge'

export interface UseAndroidShakeRollOptions {
  /** Returns true strictly when the UI is in an interactive, ready-to-roll state. */
  canRoll: () => boolean
  /** Optional stable token/key identifying the current pending roll batch. */
  rollKey?: () => string
  /** Invoked at most once per shake gesture (and per rollKey) to trigger the formal roll submit. */
  onCommit: (payload: AndroidShakeCommitPayload) => void | Promise<void>
}

const MAX_REMEMBERED_NONCES = 32
const FALLBACK_DEBOUNCE_MS = 1_500

/**
 * Bridges Android host `shake_commit` hardware events to the active V3 dice roll submit entry.
 *
 * Safety invariants:
 * - Only arms the native accelerometer while `canRoll()` is true and the page is visible.
 * - Strictly ignores commits when not rollable or while a roll submission is in flight.
 * - Deduplicates repeated `shake_commit` deliveries by `event_id` / `nonce` and per `rollKey`.
 * - Always unsubscribes and disarms the native sensor on `onBeforeUnmount` or tab hide.
 */
export function useAndroidShakeRoll(options: UseAndroidShakeRollOptions) {
  let active = true
  let armedByUs = false
  let committing = false
  let lastCommittedRollKey = ''
  let lastFallbackCommitAt = 0
  const seenNonces = new Set<string>()
  let unsubscribe: (() => void) | null = null

  function isPageVisible(): boolean {
    return typeof document === 'undefined' || document.visibilityState !== 'hidden'
  }

  function rememberNonce(nonce: string): void {
    seenNonces.add(nonce)
    if (seenNonces.size > MAX_REMEMBERED_NONCES) {
      const oldest = seenNonces.values().next().value
      if (oldest) seenNonces.delete(oldest)
    }
  }

  function extractNonce(payload: AndroidShakeCommitPayload): string {
    const raw = String(payload?.event_id || payload?.nonce || '').trim()
    if (raw) return raw
    if (typeof payload?.timestamp_ms === 'number' && Number.isFinite(payload.timestamp_ms)) {
      return `ts:${payload.timestamp_ms}:${String(payload.duration_ms ?? '')}`
    }
    return ''
  }

  function syncNativeArmed(shouldArm: boolean): void {
    if (getAndroidHostTransport() !== 'message') return
    if (shouldArm === armedByUs) return
    armedByUs = shouldArm
    void setAndroidShakeDiceEnabled(shouldArm)
  }

  function handleShakeCommit(payload: AndroidShakeCommitPayload): void {
    if (!active || !isPageVisible() || !options.canRoll() || committing) return

    const currentKey = String(options.rollKey?.() || '').trim()
    if (currentKey && currentKey === lastCommittedRollKey) return

    const nonce = extractNonce(payload)
    if (nonce) {
      if (seenNonces.has(nonce)) return
      rememberNonce(nonce)
    } else {
      const now = Date.now()
      if (now - lastFallbackCommitAt < FALLBACK_DEBOUNCE_MS) return
      lastFallbackCommitAt = now
    }

    if (currentKey) {
      lastCommittedRollKey = currentKey
    }
    committing = true
    syncNativeArmed(false)

    Promise.resolve(options.onCommit(payload)).finally(() => {
      committing = false
    })
  }

  function refreshArmedState(): void {
    const ready = active && isPageVisible() && options.canRoll() && !committing
    if (ready) {
      if (!unsubscribe && getAndroidHostTransport() === 'message') {
        unsubscribe = subscribeAndroidHostEvent<AndroidShakeCommitPayload>('shake_commit', handleShakeCommit)
      }
      syncNativeArmed(true)
    } else {
      syncNativeArmed(false)
    }
  }

  const handleVisibilityChange = () => {
    refreshArmedState()
  }

  if (typeof document !== 'undefined') {
    document.addEventListener('visibilitychange', handleVisibilityChange)
  }

  watch(
    () => [options.canRoll(), String(options.rollKey?.() || '')] as const,
    ([canRoll, rollKey], prev) => {
      if (prev && prev[1] !== rollKey) {
        lastCommittedRollKey = ''
      }
      if (!canRoll) {
        syncNativeArmed(false)
      }
      refreshArmedState()
    },
    { immediate: true },
  )

  function deactivate() {
    active = false
    unsubscribe?.()
    unsubscribe = null
    syncNativeArmed(false)
  }

  onActivated(() => {
    active = true
    refreshArmedState()
  })
  onDeactivated(deactivate)
  onBeforeUnmount(() => {
    deactivate()
    if (typeof document !== 'undefined') {
      document.removeEventListener('visibilitychange', handleVisibilityChange)
    }
  })
}
