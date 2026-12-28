import { afterEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { defineComponent, h, KeepAlive, nextTick, ref } from 'vue'
import PlayerRollPrompt from '../PlayerRollPrompt.vue'
import { resetAndroidHostBridgeForTests, type AndroidHostBridge } from '@/lib/androidHostBridge'
import type { PendingPlayerRoll } from '@/api/types'

vi.mock('@/lib/i18n', () => ({
  useAppLocale: () => ({ t: (key: string) => key }),
}))

interface TestMessageBridge extends AndroidHostBridge {
  sent: Array<{ id?: string; method: string; params?: Record<string, unknown> }>
  emitEvent: (event: string, data: Record<string, unknown>) => void
}

function installMessageBridge(): TestMessageBridge {
  const listeners = new Set<(ev: { data: string }) => void>()
  const sent: Array<{ id?: string; method: string; params?: Record<string, unknown> }> = []
  const emitRaw = (raw: string) => {
    for (const fn of [...listeners]) {
      fn({ data: raw })
    }
  }
  const bridge: TestMessageBridge = {
    sent,
    postMessage: vi.fn((raw: string) => {
      const req = JSON.parse(raw) as { id?: string; method: string; params?: Record<string, unknown> }
      sent.push(req)
      if (req.id) {
        emitRaw(JSON.stringify({
          type: 'response',
          id: req.id,
          ok: true,
          data: { available: true, armed: Boolean(req.params?.enabled) },
        }))
      }
    }),
    addEventListener: vi.fn((type: string, fn: (ev: { data: string }) => void) => {
      if (type === 'message') listeners.add(fn)
    }),
    removeEventListener: vi.fn((type: string, fn: (ev: { data: string }) => void) => {
      if (type === 'message') listeners.delete(fn)
    }),
    emitEvent: (event: string, data: Record<string, unknown>) => {
      emitRaw(JSON.stringify({ type: 'event', event, data }))
    },
  }
  window.__DF_ANDROID__ = bridge
  return bridge
}

const samplePending: PendingPlayerRoll = {
  token: 'roll-token-1',
  checks: [
    { id: 'c1', actor_name: 'Aria', label: 'Perception', dice: '1d20' },
  ],
}

describe('PlayerRollPrompt shake_commit integration', () => {
  afterEach(() => {
    resetAndroidHostBridgeForTests()
    delete window.__DF_ANDROID__
    vi.restoreAllMocks()
  })

  it('arms shake detection in dock mode, commits roll once per shake, deduplicates replays, and disarms on unmount', async () => {
    const bridge = installMessageBridge()
    const onRoll = vi.fn()
    const wrapper = mount(PlayerRollPrompt, {
      props: { pending: samplePending, busy: false, dock: true, onRoll },
    })
    await nextTick()

    expect(bridge.sent.some(m => m.method === 'setShakeDiceEnabled' && m.params?.enabled === true)).toBe(true)

    // 1. Shake commit triggers official roll emit and immediately disarms sensor
    bridge.emitEvent('shake_commit', {
      event_id: 'shake_1_abc',
      nonce: 'shake_1_abc',
      timestamp_ms: 1700000001000,
      peak_accel: 19.5,
      duration_ms: 620,
    })
    await nextTick()
    expect(onRoll).toHaveBeenCalledTimes(1)
    expect(onRoll).toHaveBeenCalledWith('roll-token-1')
    expect(bridge.sent.some(m => m.method === 'setShakeDiceEnabled' && m.params?.enabled === false)).toBe(true)

    // 2. Duplicate nonce or second shake for the same pending token before refresh must be ignored
    bridge.emitEvent('shake_commit', {
      event_id: 'shake_1_abc',
      nonce: 'shake_1_abc',
      timestamp_ms: 1700000001000,
    })
    bridge.emitEvent('shake_commit', {
      event_id: 'shake_2_def',
      nonce: 'shake_2_def',
      timestamp_ms: 1700000002000,
    })
    await nextTick()
    expect(onRoll).toHaveBeenCalledTimes(1)

    // 3. Unmounting stops listening so subsequent commits never emit
    wrapper.unmount()
    bridge.emitEvent('shake_commit', {
      event_id: 'shake_after_unmount',
      nonce: 'shake_after_unmount',
      timestamp_ms: 1700000003000,
    })
    await nextTick()
    expect(onRoll).toHaveBeenCalledTimes(1)
  })

  it('disarms active shake sensor and removes listener when unmounting while armed', async () => {
    const bridge = installMessageBridge()
    const onRoll = vi.fn()
    const wrapper = mount(PlayerRollPrompt, {
      props: { pending: samplePending, busy: false, dock: true, onRoll },
    })
    await nextTick()
    expect(bridge.sent.some(m => m.method === 'setShakeDiceEnabled' && m.params?.enabled === true)).toBe(true)

    bridge.sent.length = 0
    wrapper.unmount()
    expect(bridge.sent.some(m => m.method === 'setShakeDiceEnabled' && m.params?.enabled === false)).toBe(true)

    bridge.emitEvent('shake_commit', {
      event_id: 'shake_post_unmount',
      nonce: 'shake_post_unmount',
      timestamp_ms: 1700000004000,
    })
    await nextTick()
    expect(onRoll).not.toHaveBeenCalled()
  })

  it('ignores shake_commit when busy or not in interactive dock mode', async () => {
    const bridge = installMessageBridge()

    // Non-dock status banner in PlayChronicle must NOT arm or emit roll
    const banner = mount(PlayerRollPrompt, {
      props: { pending: samplePending, busy: false, dock: false },
    })
    await nextTick()
    expect(bridge.sent).toHaveLength(0)
    bridge.emitEvent('shake_commit', { event_id: 'shake_banner_1', nonce: 'shake_banner_1' })
    await nextTick()
    expect(banner.emitted('roll')).toBeUndefined()
    banner.unmount()

    // Dock mode while busy=true must NOT submit
    const busyDock = mount(PlayerRollPrompt, {
      props: { pending: samplePending, busy: true, dock: true },
    })
    await nextTick()
    bridge.emitEvent('shake_commit', { event_id: 'shake_busy_1', nonce: 'shake_busy_1' })
    await nextTick()
    expect(busyDock.emitted('roll')).toBeUndefined()

    // Once busy clears for a new token, shaking works
    await busyDock.setProps({ pending: { ...samplePending, token: 'roll-token-2' }, busy: false })
    await nextTick()
    bridge.emitEvent('shake_commit', { event_id: 'shake_ready_2', nonce: 'shake_ready_2' })
    await nextTick()
    expect(busyDock.emitted('roll')).toEqual([['roll-token-2']])
    busyDock.unmount()
  })
})


it('disarms and ignores shakes while the play route is cached, then rearms on return', async () => {
  const bridge = installMessageBridge()
  const onRoll = vi.fn()
  const showPlay = ref(true)
  const PlayPage = defineComponent({
    name: 'PlayPage',
    setup: () => () => h(PlayerRollPrompt, { pending: samplePending, dock: true, onRoll }),
  })
  const SettingsPage = defineComponent({ setup: () => () => h('div') })
  const wrapper = mount(defineComponent({
    setup: () => () => h(KeepAlive, { include: ['PlayPage'] }, {
      default: () => h(showPlay.value ? PlayPage : SettingsPage),
    }),
  }))
  try {
    showPlay.value = false
    await nextTick()
    bridge.emitEvent('shake_commit', { event_id: 'while-hidden' })
    expect(onRoll).not.toHaveBeenCalled()
    expect(bridge.sent.at(-1)?.params?.enabled).toBe(false)
    showPlay.value = true
    await nextTick()
    expect(bridge.sent.at(-1)?.params?.enabled).toBe(true)
    bridge.emitEvent('shake_commit', { event_id: 'after-return' })
    expect(onRoll).toHaveBeenCalledOnce()
  } finally {
    wrapper.unmount()
    resetAndroidHostBridgeForTests()
    delete window.__DF_ANDROID__
  }
})
