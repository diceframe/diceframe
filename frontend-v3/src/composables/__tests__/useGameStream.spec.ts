import { defineComponent, ref } from 'vue'
import { mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const mockOpenGameEventSource = vi.fn()
const mockActivePeerGameClient = vi.fn(() => null)

vi.mock('@/api/client', () => ({
  openGameEventSource: (...args: unknown[]) => mockOpenGameEventSource(...args),
  api: vi.fn(),
  buildApiUrl: (path: string) => `/api${path}`,
  invalidateApiCache: vi.fn(),
}))

vi.mock('@/peer/game/bridge', () => ({
  activePeerGameClient: () => mockActivePeerGameClient(),
}))

import { useGameStream } from '../useGameStream'
import { gameSseEffect, gameSseRefreshScope, updatedGameSseCursor } from '../gameSse'

class FakeEventSource {
  onopen: (() => void) | null = null
  onerror: (() => void) | null = null
  onmessage: ((ev: { data: string; lastEventId?: string }) => void) | null = null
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

describe('gameSse helpers', () => {
  it('classifies SSE effects and narrow refresh scopes accurately', () => {
    expect(gameSseEffect({ type: 'baseline' })).toBe('baseline')
    expect(gameSseEffect({ type: 'narration_delta', text: 'hi' })).toBe('narration-delta')
    expect(gameSseEffect({ type: 'narration_reset' })).toBe('narration-reset')
    expect(gameSseEffect({ type: 'story_update', story: {} })).toBe('story-update')
    expect(gameSseEffect({ type: 'table_talk_changed' })).toBe('refresh')
    expect(updatedGameSseCursor('r1.p0.a0', '')).toBe('r1.p0.a0')
    expect(updatedGameSseCursor('r1.p0.a0', 'r2.p1.a0')).toBe('r2.p1.a0')
    expect(gameSseRefreshScope('table_talk_changed')).toEqual(['tableTalk'])
    expect(gameSseRefreshScope('table_speech_changed')).toEqual(['tableTalk'])
    expect(gameSseRefreshScope('combat_state_changed')).toEqual(['detail', 'players', 'log', 'gameplay'])
    expect(gameSseRefreshScope('check_revealed')).toEqual(['log'])
    expect(gameSseRefreshScope('heartbeat')).toBeNull()
    expect(gameSseRefreshScope('tactical_scene_updated')).toBeNull()
    expect(gameSseRefreshScope('unknown_event')).toBeUndefined()
    expect(gameSseRefreshScope('constructor')).toBeUndefined()
  })
})

function mountStream(opts: Omit<Parameters<typeof useGameStream>[0], 'gameKey'>) {
  let streamApi!: ReturnType<typeof useGameStream>
  const Host = defineComponent({
    setup() {
      const gameKey = ref('demo-game')
      streamApi = useGameStream({ gameKey, ...opts })
      return {}
    },
    template: '<div />',
  })
  const wrapper = mount(Host)
  return { wrapper, streamApi }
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

  it('streams narration and reconciles the initial snapshot once the server sends its baseline', async () => {
    const fakeEs = new FakeEventSource()
    mockOpenGameEventSource.mockResolvedValue(fakeEs)
    const onRefresh = vi.fn()
    const { wrapper, streamApi } = mountStream({ onRefresh, debounceMs: 100 })
    await streamApi.connectStream()

    fakeEs.onmessage?.({ data: JSON.stringify({ type: 'baseline' }), lastEventId: 'r1.p0.a0' })
    fakeEs.onmessage?.({ data: JSON.stringify({ type: 'heartbeat' }) })
    vi.advanceTimersByTime(200)
    expect(onRefresh).toHaveBeenCalledExactlyOnceWith(['detail', 'players', 'log', 'private', 'gameplay'])
    expect(streamApi.eventCursor.value).toBe('r1.p0.a0')

    // Exact backend payload uses `text`, NOT `delta`
    fakeEs.onmessage?.({ data: JSON.stringify({ type: 'narration_delta', delta: 'WRONG' }) })
    expect(streamApi.liveNarration.value).toBe('')
    fakeEs.onmessage?.({ data: JSON.stringify({ type: 'narration_delta', text: 'The tavern ' }) })
    fakeEs.onmessage?.({ data: JSON.stringify({ type: 'narration_delta', text: 'grows quiet.' }) })
    expect(streamApi.liveNarration.value).toBe('The tavern grows quiet.')

    // Exact backend story_update payload
    const validStory = {
      version: 1,
      segments: [
        {
          id: 'seg-1',
          kind: 'dialogue',
          speaker_id: 's_0123456789abcdef0123',
          speaker_name: 'Innkeeper',
          text: 'Welcome in.',
        },
      ],
    }
    fakeEs.onmessage?.({ data: JSON.stringify({ type: 'story_update', story: validStory }) })
    expect(streamApi.liveStory.value).toEqual(validStory)

    // narration_reset with retry reason sets streamResetReason until next stream event or clear
    fakeEs.onmessage?.({ data: JSON.stringify({ type: 'narration_reset', reason: 'story_retry' }) })
    expect(streamApi.liveNarration.value).toBe('')
    expect(streamApi.liveStory.value).toBeNull()
    expect(streamApi.streamResetReason.value).toBe('story_retry')

    // Next narration_delta clears streamResetReason
    fakeEs.onmessage?.({ data: JSON.stringify({ type: 'narration_delta', text: 'Rewritten.' }) })
    expect(streamApi.streamResetReason.value).toBe('')
    expect(streamApi.liveNarration.value).toBe('Rewritten.')

    // narration_reset with story_sync keeps liveStory onscreen and replaces narration on next delta
    // without collapsing dialogue cards into a skeleton or flat prose block
    streamApi.clearLiveNarration()
    fakeEs.onmessage?.({ data: JSON.stringify({ type: 'story_update', story: validStory }) })
    fakeEs.onmessage?.({ data: JSON.stringify({ type: 'narration_delta', text: 'Innkeeper: Welcome in.' }) })
    fakeEs.onmessage?.({ data: JSON.stringify({ type: 'narration_reset', reason: 'story_sync' }) })
    expect(streamApi.liveStory.value).toEqual(validStory)
    expect(streamApi.liveNarration.value).toBe('Innkeeper: Welcome in.')
    expect(streamApi.streamResetReason.value).toBe('')
    fakeEs.onmessage?.({ data: JSON.stringify({ type: 'narration_delta', text: 'Innkeeper: Welcome in, traveler.' }) })
    expect(streamApi.liveNarration.value).toBe('Innkeeper: Welcome in, traveler.')
    const syncedStory = {
      version: 1,
      segments: [{ ...validStory.segments[0], id: 'seg-final-1', text: 'Welcome in, traveler.' }],
    }
    fakeEs.onmessage?.({ data: JSON.stringify({ type: 'story_update', story: syncedStory }) })
    expect(streamApi.liveStory.value).toEqual(syncedStory)

    // P2-4: story_sync followed by empty delta + story_update must clear replace flag
    fakeEs.onmessage?.({ data: JSON.stringify({ type: 'narration_reset', reason: 'story_sync' }) })
    fakeEs.onmessage?.({ data: JSON.stringify({ type: 'story_update', story: syncedStory }) })
    fakeEs.onmessage?.({ data: JSON.stringify({ type: 'narration_delta', text: ' Next line.' }) })
    expect(streamApi.liveNarration.value).toBe('Innkeeper: Welcome in, traveler. Next line.')

    // narration_reset with rollback clears narration and keeps streamResetReason empty
    fakeEs.onmessage?.({ data: JSON.stringify({ type: 'narration_reset', reason: 'rollback' }) })
    expect(streamApi.liveNarration.value).toBe('')
    expect(streamApi.liveStory.value).toBeNull()
    expect(streamApi.streamResetReason.value).toBe('')

    wrapper.unmount()
    expect(fakeEs.closed).toBe(true)
  })

  it('refreshes the current round while the ordinary seat stream reconnects', async () => {
    const source = new FakeEventSource()
    const onRefresh = vi.fn()
    const { wrapper, streamApi } = mountStream({
      onRefresh, openSource: async () => source as unknown as EventSource, debounceMs: 100,
    })
    await streamApi.connectStream()
    source.onerror?.()
    vi.advanceTimersByTime(100)
    expect(onRefresh).toHaveBeenCalledExactlyOnceWith(['detail', 'players', 'log', 'private', 'gameplay'])
    wrapper.unmount()
  })

  it('backs off repeated connection failures until the stream actually opens', async () => {
    const sources: FakeEventSource[] = []
    const openSource = vi.fn(async () => {
      const source = new FakeEventSource()
      sources.push(source)
      return source as unknown as EventSource
    })
    const { wrapper, streamApi } = mountStream({ onRefresh: vi.fn(), openSource })
    try {
      await streamApi.connectStream()
      sources[0]!.onerror?.()
      await vi.advanceTimersByTimeAsync(1500)
      expect(openSource).toHaveBeenCalledTimes(2)

      sources[1]!.onerror?.()
      await vi.advanceTimersByTimeAsync(1500)
      expect(openSource).toHaveBeenCalledTimes(2)
      await vi.advanceTimersByTimeAsync(1500)
      expect(openSource).toHaveBeenCalledTimes(3)
      expect(streamApi.disconnected.value).toBe(true)

      sources[2]!.onopen?.()
      expect(streamApi.disconnected.value).toBe(false)
      sources[2]!.onerror?.()
      await vi.advanceTimersByTimeAsync(1500)
      expect(openSource).toHaveBeenCalledTimes(4)
    } finally {
      wrapper.unmount()
    }
  })

  it('merges narrow domain refresh scopes and upgrades to full refresh on unknown events', async () => {
    const fakeEs = new FakeEventSource()
    mockOpenGameEventSource.mockResolvedValue(fakeEs)
    const onRefresh = vi.fn()
    const onTacticalUpdate = vi.fn()
    const { wrapper, streamApi } = mountStream({ onRefresh, onTacticalUpdate, debounceMs: 100 })
    await streamApi.connectStream()

    fakeEs.onmessage?.({ data: JSON.stringify({ type: 'table_talk_changed' }), lastEventId: 'r2.p0.a0' })
    fakeEs.onmessage?.({ data: JSON.stringify({ type: 'check_revealed' }) })
    vi.advanceTimersByTime(100)
    expect(onRefresh).toHaveBeenCalledTimes(1)
    expect(onRefresh).toHaveBeenLastCalledWith(['tableTalk', 'log'])

    fakeEs.onmessage?.({ data: JSON.stringify({ type: 'tactical_scene_updated' }) })
    fakeEs.onmessage?.({ data: JSON.stringify({ event_type: 'tactical_scene_updated' }) })
    expect(onTacticalUpdate).toHaveBeenCalledTimes(2)

    fakeEs.onmessage?.({ data: JSON.stringify({ type: 'table_talk_changed' }) })
    fakeEs.onmessage?.({ data: JSON.stringify({ type: 'narration_delta', text: 'Still streaming...' }) })
    fakeEs.onmessage?.({ data: JSON.stringify({ type: 'narration', round: 3 }) })
    // Live narration must NOT flash away before caller finishes refreshing log and calls clearLiveNarration
    expect(streamApi.liveNarration.value).toBe('Still streaming...')
    vi.advanceTimersByTime(100)
    expect(onRefresh).toHaveBeenCalledTimes(2)
    expect(onRefresh).toHaveBeenLastCalledWith(undefined)
    expect(streamApi.liveNarration.value).toBe('Still streaming...')
    streamApi.clearLiveNarration()
    expect(streamApi.liveNarration.value).toBe('')

    wrapper.unmount()
  })

  it('handles revoked PLAYER_ACCESS_CLOSED and needs_room_password without blind reconnect', async () => {
    const fakeEs = new FakeEventSource()
    const openSource = vi.fn().mockResolvedValue(fakeEs)
    const onAccessClosed = vi.fn()
    const onRoomPasswordRequired = vi.fn()
    const { wrapper, streamApi } = mountStream({
      onRefresh: vi.fn(),
      onAccessClosed,
      onRoomPasswordRequired,
      openSource,
      debounceMs: 50,
    })
    await streamApi.connectStream()
    fakeEs.emit('revoked', { data: JSON.stringify({ error_code: 'PLAYER_ACCESS_CLOSED' }) })
    expect(streamApi.accessClosed.value).toBe(true)
    expect(fakeEs.closed).toBe(true)
    expect(onAccessClosed).toHaveBeenCalledTimes(1)

    const fakeEs2 = new FakeEventSource()
    openSource.mockResolvedValue(fakeEs2)
    streamApi.reconnectNow()
    await Promise.resolve()
    fakeEs2.emit('revoked', { data: JSON.stringify({ error_code: 'ROOM_TOKEN_INVALID', needs_room_password: true }) })
    expect(streamApi.needsRoomPassword.value).toBe(true)
    expect(fakeEs2.closed).toBe(true)
    expect(onRoomPasswordRequired).toHaveBeenCalledTimes(1)

    const fakeEs3 = new FakeEventSource()
    openSource.mockResolvedValue(fakeEs3)
    streamApi.reconnectNow()
    await Promise.resolve()
    fakeEs3.emit('revoked', { data: JSON.stringify({ error_code: 'SEAT_TOKEN_INVALID' }) })
    expect(streamApi.accessClosed.value).toBe(true)
    expect(fakeEs3.closed).toBe(true)
    expect(onAccessClosed).toHaveBeenCalledTimes(2)

    wrapper.unmount()
  })
  it('never opens a late connection after the page unmounted', async () => {
    const openSource = vi.fn().mockResolvedValue(new FakeEventSource())
    const { wrapper, streamApi } = mountStream({ onRefresh: vi.fn(), openSource })
    wrapper.unmount()
    await streamApi.connectStream()
    expect(openSource).not.toHaveBeenCalled()
  })

  it('closes a source that resolves after unmount', async () => {
    let resolveSource!: (value: FakeEventSource) => void
    const openSource = vi.fn().mockImplementation(() => new Promise<FakeEventSource>((resolve) => { resolveSource = resolve }))
    const { wrapper, streamApi } = mountStream({ onRefresh: vi.fn(), openSource })
    const connecting = streamApi.connectStream()
    wrapper.unmount()
    const fakeEs = new FakeEventSource()
    resolveSource(fakeEs)
    await connecting
    expect(openSource).toHaveBeenCalledTimes(1)
    expect(fakeEs.closed).toBe(true)
  })
})
