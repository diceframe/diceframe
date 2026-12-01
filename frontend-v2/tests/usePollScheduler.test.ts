import { defineComponent } from 'vue'
import { mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { useScheduledPoll } from '../src/composables/usePollScheduler'

function host(run: () => void, intervalMs: number) {
  return mount(defineComponent({
    setup() {
      useScheduledPoll(run, intervalMs)
      return () => null
    },
  }))
}

function setHidden(value: boolean) {
  Object.defineProperty(document, 'hidden', { configurable: true, get: () => value })
}

afterEach(() => {
  Reflect.deleteProperty(document, 'hidden')
  vi.useRealTimers()
})

describe('usePollScheduler', () => {
  it('drives every registered task from one shared 1s ticker', async () => {
    vi.useFakeTimers()
    const fast = vi.fn()
    const slow = vi.fn()
    const first = host(fast, 1000)
    const sharedTickers = vi.getTimerCount()
    expect(sharedTickers).toBeGreaterThan(0)
    const second = host(slow, 2000)
    // Registering another task reuses the ticker instead of starting a second one.
    expect(vi.getTimerCount()).toBe(sharedTickers)

    await vi.advanceTimersByTimeAsync(1000)
    expect(fast).toHaveBeenCalledTimes(1)
    expect(slow).not.toHaveBeenCalled()

    await vi.advanceTimersByTimeAsync(1000)
    expect(fast).toHaveBeenCalledTimes(2)
    expect(slow).toHaveBeenCalledTimes(1)

    first.unmount()
    second.unmount()
  })

  it('pauses while the document is hidden and resumes when it becomes visible', async () => {
    vi.useFakeTimers()
    const run = vi.fn()
    const wrapper = host(run, 1000)

    setHidden(true)
    await vi.advanceTimersByTimeAsync(3000)
    expect(run).not.toHaveBeenCalled()

    setHidden(false)
    await vi.advanceTimersByTimeAsync(1000)
    expect(run).toHaveBeenCalledTimes(1)

    wrapper.unmount()
  })

  it('removes its task and clears the shared ticker on unmount', async () => {
    vi.useFakeTimers()
    const run = vi.fn()
    const wrapper = host(run, 1000)
    const tickers = vi.getTimerCount()
    expect(tickers).toBeGreaterThan(0)

    wrapper.unmount()
    expect(vi.getTimerCount()).toBeLessThan(tickers)
    await vi.advanceTimersByTimeAsync(5000)
    expect(run).not.toHaveBeenCalled()
  })
})