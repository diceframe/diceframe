/**
 * Unified typed bridge to the embedded Android APK host (`window.__DF_ANDROID__`).
 *
 * Supports both:
 * 1. Modern AndroidX `WebViewCompat.addWebMessageListener` message bridge (`postMessage` + `message` events)
 * 2. Legacy `@JavascriptInterface` direct-method bridge (`checkApkUpdate()`, `openHostMenu()`, `getHostInfo()`, ...)
 *
 * Degrades cleanly to unavailable (`transport: 'none'`) in ordinary desktop/mobile browsers.
 */

export type AndroidHostTransport = 'message' | 'legacy' | 'none'

export interface AndroidMessageEventLike {
  data?: unknown
}

export type AndroidMessageListener = (event: AndroidMessageEventLike) => void

export interface AndroidHostBridge {
  // Modern AndroidX WebMessageListener socket
  postMessage?: (message: string) => void
  addEventListener?: (type: string, listener: AndroidMessageListener) => void
  removeEventListener?: (type: string, listener: AndroidMessageListener) => void
  onmessage?: AndroidMessageListener | null

  // Legacy direct JS methods (older APK builds & origin-scoped compat shim)
  getHostInfo?: () => string
  checkApkUpdate?: () => void
  openHostMenu?: () => void
  restartApp?: () => void
  resetUiBundle?: () => void
  openHandoffSync?: () => void
  saveBase64File?: (filename: string, mimeType: string, base64Data: string) => void
  syncSystemBars?: (bgHex: string, isLight: boolean) => void
  syncLocale?: (locale: string) => void
}

export interface AndroidHostInfo {
  platform?: string
  platform_channel?: string
  transport?: string
  bridge_active?: boolean
  application_id?: string
  version_code?: number
  version_name?: string
  core_version?: string
  update_repo?: string
  allow_ui_hot_update?: boolean
  mode?: string
  install_id?: string
  capabilities?: string[]
  [key: string]: unknown
}

export interface AndroidHostCallResult<T = Record<string, unknown>> {
  ok: boolean
  transport: AndroidHostTransport
  data?: T
  error?: string
  timedOut?: boolean
}

export interface AndroidShakeCommitPayload {
  event_id?: string
  nonce?: string
  timestamp_ms?: number
  peak_accel?: number
  duration_ms?: number
  [key: string]: unknown
}

declare global {
  interface Window {
    __DF_ANDROID__?: AndroidHostBridge
  }
}

const DEFAULT_BRIDGE_TIMEOUT_MS = 5_000

interface PendingRequest {
  timer: ReturnType<typeof setTimeout>
  resolve: (result: AndroidHostCallResult<Record<string, unknown>>) => void
}

let requestSeq = 0
let attachedBridge: AndroidHostBridge | null = null
let attachedViaOnMessage = false
const pendingRequests = new Map<string, PendingRequest>()
const eventListeners = new Map<string, Set<(data: Record<string, unknown>) => void>>()

function hasLegacyDirectMethods(bridge: AndroidHostBridge): boolean {
  return (
    typeof bridge.checkApkUpdate === 'function'
    || typeof bridge.openHostMenu === 'function'
    || typeof bridge.getHostInfo === 'function'
  )
}

export function getAndroidHostBridge(): AndroidHostBridge | null {
  if (typeof window === 'undefined') return null
  const bridge = window.__DF_ANDROID__
  return bridge && typeof bridge === 'object' ? bridge : null
}

export function getAndroidHostTransport(): AndroidHostTransport {
  const bridge = getAndroidHostBridge()
  if (!bridge) return 'none'
  if (typeof bridge.postMessage === 'function') return 'message'
  if (hasLegacyDirectMethods(bridge)) return 'legacy'
  return 'none'
}

export function isAndroidApkHost(): boolean {
  return getAndroidHostTransport() !== 'none'
}

function parseIncomingEnvelope(raw: unknown): Record<string, unknown> | null {
  if (raw && typeof raw === 'object' && !Array.isArray(raw)) {
    return raw as Record<string, unknown>
  }
  if (typeof raw !== 'string') return null
  const trimmed = raw.trim()
  if (!trimmed) return null
  try {
    const parsed: unknown = JSON.parse(trimmed)
    return parsed && typeof parsed === 'object' && !Array.isArray(parsed)
      ? (parsed as Record<string, unknown>)
      : null
  } catch {
    return null
  }
}

const handleIncomingMessage: AndroidMessageListener = (event) => {
  const envelope = parseIncomingEnvelope(event?.data)
  if (!envelope) return

  const type = typeof envelope.type === 'string' ? envelope.type : ''
  if (type === 'response') {
    const id = typeof envelope.id === 'string' ? envelope.id.trim() : ''
    if (!id) return
    const pending = pendingRequests.get(id)
    if (!pending) return
    pendingRequests.delete(id)
    clearTimeout(pending.timer)

    if (envelope.ok === true) {
      const data = envelope.data && typeof envelope.data === 'object' && !Array.isArray(envelope.data)
        ? (envelope.data as Record<string, unknown>)
        : {}
      pending.resolve({ ok: true, transport: 'message', data })
    } else {
      const errText = typeof envelope.error === 'string' && envelope.error.trim()
        ? envelope.error.trim()
        : 'Android host bridge request failed'
      pending.resolve({ ok: false, transport: 'message', error: errText })
    }
    return
  }

  if (type === 'event') {
    const eventName = typeof envelope.event === 'string' ? envelope.event.trim() : ''
    if (!eventName) return
    const listeners = eventListeners.get(eventName)
    if (!listeners || listeners.size === 0) return
    const data = envelope.data && typeof envelope.data === 'object' && !Array.isArray(envelope.data)
      ? (envelope.data as Record<string, unknown>)
      : {}
    for (const listener of [...listeners]) {
      try {
        listener(data)
      } catch {
        // Isolate subscriber errors so other listeners continue receiving events.
      }
    }
  }
}

function detachMessageListener(): void {
  if (!attachedBridge) return
  try {
    if (!attachedViaOnMessage && typeof attachedBridge.removeEventListener === 'function') {
      attachedBridge.removeEventListener('message', handleIncomingMessage)
    } else if (attachedViaOnMessage && attachedBridge.onmessage === handleIncomingMessage) {
      attachedBridge.onmessage = null
    }
  } catch {
    // Ignore detach errors on torn-down WebView objects.
  }
  attachedBridge = null
  attachedViaOnMessage = false
}

function ensureMessageListenerAttached(bridge: AndroidHostBridge): void {
  if (attachedBridge === bridge) return
  if (attachedBridge && attachedBridge !== bridge) {
    detachMessageListener()
  }
  if (typeof bridge.addEventListener === 'function') {
    bridge.addEventListener('message', handleIncomingMessage)
    attachedBridge = bridge
    attachedViaOnMessage = false
    return
  }
  bridge.onmessage = handleIncomingMessage
  attachedBridge = bridge
  attachedViaOnMessage = true
}

function formatThrownError(err: unknown): string {
  if (err instanceof Error && err.message) return err.message
  return String(err || 'Android host bridge error')
}

export function callAndroidHost<T = Record<string, unknown>>(
  method: string,
  params: Record<string, unknown> = {},
  options?: { timeoutMs?: number },
): Promise<AndroidHostCallResult<T>> {
  const bridge = getAndroidHostBridge()
  if (!bridge || typeof bridge.postMessage !== 'function') {
    return Promise.resolve({
      ok: false,
      transport: getAndroidHostTransport(),
      error: 'Android message bridge unavailable',
    })
  }

  const cleanMethod = method.trim()
  if (!cleanMethod) {
    return Promise.resolve({ ok: false, transport: 'message', error: 'Invalid bridge method' })
  }

  ensureMessageListenerAttached(bridge)
  const id = `df_req_${++requestSeq}_${Date.now().toString(36)}`
  const timeoutMs = Math.max(50, options?.timeoutMs ?? DEFAULT_BRIDGE_TIMEOUT_MS)

  return new Promise<AndroidHostCallResult<T>>((resolve) => {
    const timer = setTimeout(() => {
      if (!pendingRequests.delete(id)) return
      resolve({
        ok: false,
        transport: 'message',
        timedOut: true,
        error: `Android host bridge timeout: ${cleanMethod}`,
      })
    }, timeoutMs)

    pendingRequests.set(id, {
      timer,
      resolve: (res) => resolve(res as AndroidHostCallResult<T>),
    })

    try {
      bridge.postMessage!(JSON.stringify({ id, method: cleanMethod, params }))
    } catch (err) {
      pendingRequests.delete(id)
      clearTimeout(timer)
      resolve({
        ok: false,
        transport: 'message',
        error: formatThrownError(err),
      })
    }
  })
}

function invokeLegacyMethod(
  methodName: 'checkApkUpdate' | 'openHostMenu' | 'restartApp' | 'resetUiBundle' | 'openHandoffSync',
): AndroidHostCallResult {
  const bridge = getAndroidHostBridge()
  const fn = bridge?.[methodName]
  if (!bridge || typeof fn !== 'function') {
    return {
      ok: false,
      transport: getAndroidHostTransport(),
      error: `Android legacy bridge method unavailable: ${methodName}`,
    }
  }
  try {
    fn.call(bridge)
    return { ok: true, transport: 'legacy', data: {} }
  } catch (err) {
    return {
      ok: false,
      transport: 'legacy',
      error: formatThrownError(err),
    }
  }
}

export async function getAndroidHostInfo(options?: { timeoutMs?: number }): Promise<AndroidHostInfo | null> {
  const transport = getAndroidHostTransport()
  if (transport === 'message') {
    const res = await callAndroidHost<AndroidHostInfo>('getHostInfo', {}, options)
    return res.ok && res.data ? res.data : null
  }
  if (transport === 'legacy') {
    const bridge = getAndroidHostBridge()
    if (!bridge || typeof bridge.getHostInfo !== 'function') return null
    try {
      const raw = bridge.getHostInfo()
      const parsed = parseIncomingEnvelope(raw)
      return parsed as AndroidHostInfo | null
    } catch {
      return null
    }
  }
  return null
}

export async function triggerAndroidApkUpdate(options?: { timeoutMs?: number }): Promise<AndroidHostCallResult> {
  const transport = getAndroidHostTransport()
  if (transport === 'message') {
    return callAndroidHost('checkApkUpdate', {}, options)
  }
  if (transport === 'legacy') {
    return invokeLegacyMethod('checkApkUpdate')
  }
  return { ok: false, transport: 'none', error: 'Android host bridge unavailable' }
}

export async function openAndroidHostMenu(options?: { timeoutMs?: number }): Promise<AndroidHostCallResult> {
  const transport = getAndroidHostTransport()
  if (transport === 'message') {
    return callAndroidHost('openHostMenu', {}, options)
  }
  if (transport === 'legacy') {
    return invokeLegacyMethod('openHostMenu')
  }
  return { ok: false, transport: 'none', error: 'Android host bridge unavailable' }
}

export async function restartAndroidHostApp(options?: { timeoutMs?: number }): Promise<AndroidHostCallResult> {
  const transport = getAndroidHostTransport()
  if (transport === 'message') {
    const res = await callAndroidHost('restartApp', {}, options)
    if (res.ok || res.timedOut) return res
    if (res.error && /unsupported/i.test(res.error)) {
      return callAndroidHost('openHostMenu', {}, options)
    }
    return res
  }
  if (transport === 'legacy') {
    const bridge = getAndroidHostBridge()
    if (bridge && typeof bridge.restartApp === 'function') {
      return invokeLegacyMethod('restartApp')
    }
    return invokeLegacyMethod('openHostMenu')
  }
  return { ok: false, transport: 'none', error: 'Android host bridge unavailable' }
}

export async function setAndroidShakeDiceEnabled(
  enabled: boolean,
  options?: { sensitivity?: 'low' | 'normal' | 'high'; timeoutMs?: number },
): Promise<AndroidHostCallResult> {
  if (getAndroidHostTransport() !== 'message') {
    return { ok: false, transport: getAndroidHostTransport(), error: 'Android shake_dice bridge unavailable' }
  }
  const params: Record<string, unknown> = { enabled }
  if (options?.sensitivity) params.sensitivity = options.sensitivity
  return callAndroidHost('setShakeDiceEnabled', params, { timeoutMs: options?.timeoutMs })
}

export function subscribeAndroidHostEvent<T = Record<string, unknown>>(
  eventName: string,
  listener: (data: T) => void,
): () => void {
  const cleanName = eventName.trim()
  const bridge = getAndroidHostBridge()
  if (!cleanName || !bridge || typeof bridge.postMessage !== 'function') {
    return () => {}
  }

  ensureMessageListenerAttached(bridge)
  let bucket = eventListeners.get(cleanName)
  if (!bucket) {
    bucket = new Set()
    eventListeners.set(cleanName, bucket)
  }
  const wrapped = listener as (data: Record<string, unknown>) => void
  bucket.add(wrapped)

  return () => {
    const current = eventListeners.get(cleanName)
    if (!current) return
    current.delete(wrapped)
    if (current.size === 0) {
      eventListeners.delete(cleanName)
    }
  }
}

export function resetAndroidHostBridgeForTests(): void {
  for (const [, pending] of pendingRequests) {
    clearTimeout(pending.timer)
  }
  pendingRequests.clear()
  eventListeners.clear()
  detachMessageListener()
  requestSeq = 0
}
