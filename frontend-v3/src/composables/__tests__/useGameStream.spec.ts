import { defineComponent, ref } from 'vue'
import { mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const mockOpenGameEventSource = vi.fn()
const mockActivePeerGameClient = vi.fn(() => null)

vi.mock('@/api/client', () => ({
  openGameEventSource: (...args: unknown[]) => mockOpenGameEventSource(...args),
}))

vi.mock('@/peer/game/bridge', () => ({
  activePeerGameClient: () => mockActivePeerGameClient(),
}))

import { useGameStream } from '../useGameStream'

class FakeEventSource {
  onopen: (() => void) | null = null
  onerror: (() => void) | null = null
  onmessage: ((ev: { data: string }) => void) | null = null
  listeners = new Map<string, Array<(ev: unknown) => void>>()
  closed = false

  addEventListener(name: string, fn: (ev: unknown) => void) {
    const list = this.listeners.get(name) || []
    list.push(fn)
    this.listeners.set(name, list)
  }

  emit(name: string, payload: unknown) {
    for (const fn of this.listeners.get(name) || []) fn(payload)
  }

  close() {
    this.closed = true
  }
}

describe('useGameStream', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    mockOpenGameEventSource.mockReset()
    mockActivePeerGameClient.mockReturnValue(null)
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('streams narration_delta, ignores baseline/heartbeat, and debounces refresh', async () => {
    const fakeEs = new FakeEventSource()
    mockOpenGameEventSource.mockResolvedValue(fakeEs)
    const onRefresh = vi.fn()
    let api!: ReturnType<typeof useGameStream>

    const Host = defineComponent({
      setup() {
        const gameKey = ref('demo-game')
        api = useGameStream({ gameKey, onRefresh, debounceMs: 100 })
        return {}
      },
      template: '<div />',
    })

    const wrapper = mount(Host)
    await api.connectStream()

    fakeEs.onmessage?.({ data: JSON.stringify({ type: 'baseline' }) })
    fakeEs.onmessage?.({ data: JSON.stringify({ type: 'heartbeat' }) })
    vi.advanceTimersByTime(200)
    expect(onRefresh).not.toHaveBeenCalled()

    fakeEs.onmessage?.({ data: JSON.stringify({ type: 'narration_delta', delta: 'Hello ' }) })
    fakeEs.emit('narration_delta', { data: JSON.stringify({ delta: 'world' }) })
    expect(api.liveNarration.value).toBe('Hello world')

    fakeEs.emit('update', {})
    expect(api.liveNarration.value).toBe('')
    vi.advanceTimersByTime(100)
    expect(onRefresh).toHaveBeenCalledTimes(1)

    wrapper.unmount()
    expect(fakeEs.closed).toBe(true)
  })
})
