import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  callAndroidHost,
  getAndroidHostInfo,
  getAndroidHostTransport,
  isAndroidApkHost,
  openAndroidHostMenu,
  resetAndroidHostBridgeForTests,
  restartAndroidHostApp,
  subscribeAndroidHostEvent,
  triggerAndroidApkUpdate,
} from '../androidHostBridge'

import type { AndroidHostBridge, AndroidMessageListener } from '../androidHostBridge'

interface MockMessageBridge extends AndroidHostBridge {
  emitMessage: (raw: unknown) => void
}

function createMockMessageBridge(
  responder?: (req: { id?: string; method?: string; params?: Record<string, unknown> }, emit: (raw: unknown) => void) => void,
): MockMessageBridge {
  const listeners = new Set<AndroidMessageListener>()
  const emitMessage = (raw: unknown) => {
    for (const fn of [...listeners]) {
      fn({ data: raw })
    }
  }
  const bridge: MockMessageBridge = {
    postMessage: vi.fn<(message: string) => void>((raw: string) => {
      if (!responder) return
      const parsed = JSON.parse(raw) as { id?: string; method?: string; params?: Record<string, unknown> }
      responder(parsed, emitMessage)
    }),
    addEventListener: vi.fn<(type: string, fn: AndroidMessageListener) => void>((type, fn) => {
      if (type === 'message') listeners.add(fn)
    }),
    removeEventListener: vi.fn<(type: string, fn: AndroidMessageListener) => void>((type, fn) => {
      if (type === 'message') listeners.delete(fn)
    }),
    emitMessage,
  }
  return bridge
}

describe('androidHostBridge', () => {
  afterEach(() => {
    resetAndroidHostBridgeForTests()
    delete window.__DF_ANDROID__
    vi.useRealTimers()
    vi.restoreAllMocks()
  })

  it('reports unavailable and degrades safely in a standard browser', async () => {
    delete window.__DF_ANDROID__
    expect(isAndroidApkHost()).toBe(false)
    expect(getAndroidHostTransport()).toBe('none')
    expect(await getAndroidHostInfo()).toBeNull()
    expect(await triggerAndroidApkUpdate()).toMatchObject({ ok: false, transport: 'none' })
    expect(await openAndroidHostMenu()).toMatchObject({ ok: false, transport: 'none' })
    expect(await restartAndroidHostApp()).toMatchObject({ ok: false, transport: 'none' })
  })

  it('supports legacy direct-method Android APK bridges and handles malformed info or thrown errors', async () => {
    const checkApkUpdate = vi.fn()
    const openHostMenu = vi.fn()
    const getHostInfo = vi.fn(() => JSON.stringify({ platform: 'android', version_name: '5.0.8-android.17' }))
    window.__DF_ANDROID__ = { checkApkUpdate, openHostMenu, getHostInfo }

    expect(isAndroidApkHost()).toBe(true)
    expect(getAndroidHostTransport()).toBe('legacy')
    expect(await getAndroidHostInfo()).toMatchObject({ platform: 'android', version_name: '5.0.8-android.17' })

    const upd = await triggerAndroidApkUpdate()
    expect(upd).toMatchObject({ ok: true, transport: 'legacy' })
    expect(checkApkUpdate).toHaveBeenCalledTimes(1)

    // Legacy APK without restartApp falls back to openHostMenu
    const restart = await restartAndroidHostApp()
    expect(restart).toMatchObject({ ok: true, transport: 'legacy' })
    expect(openHostMenu).toHaveBeenCalledTimes(1)

    // Malformed host info JSON does not throw
    getHostInfo.mockReturnValueOnce('{broken-json')
    expect(await getAndroidHostInfo()).toBeNull()

    // Synchronous bridge throw returns structured error
    checkApkUpdate.mockImplementationOnce(() => {
      throw new Error('native crash')
    })
    const failed = await triggerAndroidApkUpdate()
    expect(failed.ok).toBe(false)
    expect(failed.error).toContain('native crash')
  })

  it('supports Android M1 postMessage bridge for update, host info, restart fallback, and events', async () => {
    const bridge = createMockMessageBridge((req, emit) => {
      if (req.method === 'getHostInfo') {
        emit(JSON.stringify({
          type: 'response',
          id: req.id,
          ok: true,
          data: { platform: 'android', transport: 'androidx_web_message_listener', capabilities: ['apk_update', 'shake_dice'] },
        }))
      } else if (req.method === 'checkApkUpdate') {
        emit(JSON.stringify({ type: 'response', id: req.id, ok: true, data: { started: true } }))
      } else if (req.method === 'restartApp') {
        emit(JSON.stringify({ type: 'response', id: req.id, ok: false, error: 'Unsupported bridge method: restartApp' }))
      } else if (req.method === 'openHostMenu') {
        emit(JSON.stringify({ type: 'response', id: req.id, ok: true, data: { opened: true } }))
      }
    })
    window.__DF_ANDROID__ = bridge

    expect(isAndroidApkHost()).toBe(true)
    expect(getAndroidHostTransport()).toBe('message')

    const info = await getAndroidHostInfo()
    expect(info?.transport).toBe('androidx_web_message_listener')
    expect(info?.capabilities).toContain('shake_dice')

    const upd = await triggerAndroidApkUpdate()
    expect(upd).toMatchObject({ ok: true, transport: 'message', data: { started: true } })

    // Unsupported restartApp falls back gracefully to openHostMenu
    const restart = await restartAndroidHostApp()
    expect(restart).toMatchObject({ ok: true, transport: 'message', data: { opened: true } })

    // Subscribing and unsubscribing host events
    const received: Array<Record<string, unknown>> = []
    const unsub = subscribeAndroidHostEvent('shake_commit', (data) => {
      received.push(data)
    })
    bridge.emitMessage('{not-valid-json')
    bridge.emitMessage(JSON.stringify({ type: 'event', event: 'shake_commit', data: { nonce: 'n1', peak_accel: 18.2 } }))
    expect(received).toEqual([{ nonce: 'n1', peak_accel: 18.2 }])

    unsub()
    bridge.emitMessage(JSON.stringify({ type: 'event', event: 'shake_commit', data: { nonce: 'n2' } }))
    expect(received).toHaveLength(1)
  })

  it('rejects bridge error responses and resolves with timeout instead of hanging forever', async () => {
    vi.useFakeTimers()
    const bridge = createMockMessageBridge((req, emit) => {
      if (req.method === 'failingMethod') {
        emit(JSON.stringify({ type: 'response', id: req.id, ok: false, error: 'Permission denied' }))
      }
      // 'neverReplies' intentionally emits nothing
    })
    window.__DF_ANDROID__ = bridge

    const errRes = await callAndroidHost('failingMethod')
    expect(errRes).toMatchObject({ ok: false, transport: 'message', error: 'Permission denied' })

    const hangingPromise = callAndroidHost('neverReplies', {}, { timeoutMs: 250 })
    await vi.advanceTimersByTimeAsync(260)
    const timeoutRes = await hangingPromise
    expect(timeoutRes.ok).toBe(false)
    expect(timeoutRes.timedOut).toBe(true)
    expect(timeoutRes.error).toContain('timeout')
  })
})
