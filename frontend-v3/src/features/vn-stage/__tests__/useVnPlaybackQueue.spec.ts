import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { defineComponent, ref } from 'vue'
import { useVnPlaybackQueue } from '../composables/useVnPlaybackQueue'
import type { VnStorySegmentInput } from '../engine/types'

function mountQueue(opts?: {
  initial?: VnStorySegmentInput[]
  live?: VnStorySegmentInput[] | null
  streaming?: boolean
  round?: number
  tts?: boolean
  charIntervalMs?: number
}) {
  const segments = ref<VnStorySegmentInput[]>(opts?.initial ?? [])
  const liveSegments = ref<VnStorySegmentInput[] | null>(opts?.live ?? null)
  const isStreaming = ref(Boolean(opts?.streaming))
  const round = ref(opts?.round ?? 1)
  const ttsSpeaking = ref(Boolean(opts?.tts))
  const onTailReached = vi.fn()
  const onBeatChange = vi.fn()

  let queue!: ReturnType<typeof useVnPlaybackQueue>
  const wrapper = mount(
    defineComponent({
      setup() {
        queue = useVnPlaybackQueue({
          segments,
          liveSegments,
          isStreaming,
          round,
          ttsSpeaking,
          charIntervalMs: opts?.charIntervalMs ?? 20,
          onTailReached,
          onBeatChange,
        })
        return () => null
      },
    }),
  )

  return {
    wrapper,
    queue,
    segments,
    liveSegments,
    isStreaming,
    round,
    ttsSpeaking,
    onTailReached,
    onBeatChange,
  }
}

describe('useVnPlaybackQueue', () => {
  beforeEach(() => {
    vi.useFakeTimers()
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('normalizes unknown emotions to neutral and reveals characters smoothly', () => {
    const ctx = mountQueue({
      initial: [
        { id: 's1', kind: 'dialogue', speaker_id: 'npc_1', speaker_name: 'Aria', text: 'Hello', emotion: 'HAPPY' },
        { id: 's2', kind: 'dialogue', speaker_id: 'npc_1', speaker_name: 'Aria', text: 'Wait', emotion: 'mystery' },
      ],
      charIntervalMs: 10,
    })

    expect(ctx.queue.beats.value[0]?.emotion).toBe('happy')
    expect(ctx.queue.beats.value[1]?.emotion).toBe('neutral')
    expect(ctx.queue.isTyping.value).toBe(true)
    expect(ctx.queue.visibleText.value).toBe('')

    vi.advanceTimersByTime(30)
    expect(ctx.queue.visibleText.value).toBe('Hel')

    // First advance completes current line; second advance moves to next beat.
    ctx.queue.advance()
    expect(ctx.queue.visibleText.value).toBe('Hello')
    expect(ctx.queue.currentIndex.value).toBe(0)
    expect(ctx.queue.isAtTail.value).toBe(false)

    ctx.queue.advance()
    expect(ctx.queue.currentIndex.value).toBe(1)
    expect(ctx.queue.visibleText.value).toBe('')

    ctx.queue.advance()
    expect(ctx.queue.visibleText.value).toBe('Wait')
    expect(ctx.queue.isAtTail.value).toBe(true)
    expect(ctx.onTailReached).toHaveBeenCalledTimes(1)

    ctx.wrapper.unmount()
  })

  it('keeps reading position while streaming incremental segments and blocks tail until done', async () => {
    const ctx = mountQueue({
      initial: [],
      live: [{ id: 'l1', kind: 'narration', text: 'Hi' }],
      streaming: true,
      charIntervalMs: 10,
    })

    vi.advanceTimersByTime(50)
    expect(ctx.queue.visibleText.value).toBe('Hi')
    expect(ctx.queue.isAtTail.value).toBe(false)

    ctx.liveSegments.value = [
      { id: 'l1', kind: 'narration', text: 'Hi there' },
      { id: 'l2', kind: 'dialogue', speaker_id: 'a', speaker_name: 'A', text: 'Next' },
    ]
    await ctx.wrapper.vm.$nextTick()

    expect(ctx.queue.currentIndex.value).toBe(0)
    expect(ctx.queue.beats.value).toHaveLength(2)

    vi.advanceTimersByTime(100)
    expect(ctx.queue.visibleText.value).toBe('Hi there')
    expect(ctx.queue.isAtTail.value).toBe(false)

    ctx.queue.advance()
    ctx.queue.advance()
    expect(ctx.queue.visibleText.value).toBe('Next')
    expect(ctx.queue.isAtTail.value).toBe(false)

    ctx.isStreaming.value = false
    ctx.segments.value = [...ctx.liveSegments.value]
    await ctx.wrapper.vm.$nextTick()
    expect(ctx.queue.isAtTail.value).toBe(true)

    ctx.wrapper.unmount()
  })

  it('waits for TTS to finish before auto-advancing', async () => {
    const ctx = mountQueue({
      initial: [
        { id: 'a1', kind: 'dialogue', speaker_id: 'a', text: 'One' },
        { id: 'a2', kind: 'dialogue', speaker_id: 'a', text: 'Two' },
      ],
      tts: true,
      charIntervalMs: 5,
    })

    ctx.queue.toggleAutoPlay()
    vi.advanceTimersByTime(5000)
    // Typing finished, but TTS is still active so auto-play must wait.
    expect(ctx.queue.visibleText.value).toBe('One')
    expect(ctx.queue.currentIndex.value).toBe(0)

    ctx.ttsSpeaking.value = false
    await ctx.wrapper.vm.$nextTick()
    vi.advanceTimersByTime(1300)
    expect(ctx.queue.currentIndex.value).toBe(1)

    ctx.wrapper.unmount()
  })

  it('handles Space/Enter/Escape shortcuts and ignores editable elements', () => {
    const ctx = mountQueue({
      initial: [
        { id: 'k1', kind: 'narration', text: 'Line one' },
        { id: 'k2', kind: 'narration', text: 'Line two' },
      ],
      charIntervalMs: 50,
    })

    const input = document.createElement('input')
    document.body.appendChild(input)
    input.dispatchEvent(new KeyboardEvent('keydown', { key: ' ', bubbles: true }))
    expect(ctx.queue.visibleText.value).toBe('')
    document.body.removeChild(input)

    window.dispatchEvent(new KeyboardEvent('keydown', { key: ' ' }))
    expect(ctx.queue.visibleText.value).toBe('Line one')

    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter' }))
    expect(ctx.queue.currentIndex.value).toBe(1)

    ctx.queue.setHideUi(true)
    expect(ctx.queue.hideUi.value).toBe(true)
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
    expect(ctx.queue.hideUi.value).toBe(false)

    ctx.wrapper.unmount()
  })

  it('clears timers and keyboard listeners on unmount', () => {
    const removeSpy = vi.spyOn(window, 'removeEventListener')
    const ctx = mountQueue({
      initial: [{ id: 'u1', kind: 'narration', text: 'Cleanup test' }],
      charIntervalMs: 20,
    })

    ctx.wrapper.unmount()
    expect(removeSpy).toHaveBeenCalledWith('keydown', expect.any(Function))
    const revealed = ctx.queue.revealedChars.value
    vi.advanceTimersByTime(500)
    expect(ctx.queue.revealedChars.value).toBe(revealed)
    removeSpy.mockRestore()
  })
})
