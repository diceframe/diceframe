import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ProgressiveTextQueue } from '../progressiveTextQueue'

describe('ProgressiveTextQueue', () => {
  beforeEach(() => { vi.useFakeTimers() })
  afterEach(() => { vi.useRealTimers() })

  it('reveals pushed text progressively and resolves idle after closeInput', async () => {
    const chunks: string[] = []
    const onIdle = vi.fn()
    const queue = new ProgressiveTextQueue({ onText: text => chunks.push(text), onIdle, intervalMs: 10 })
    queue.push('你好世界')
    await vi.advanceTimersByTimeAsync(10)
    expect(chunks.join('')).not.toBe('')
    expect(chunks.join('')).not.toBe('你好世界')
    queue.closeInput()
    await vi.advanceTimersByTimeAsync(1000)
    expect(chunks.join('')).toBe('你好世界')
    expect(onIdle).toHaveBeenCalledTimes(1)
  })

  it('flush delivers pending text immediately and cancel drops it', () => {
    const chunks: string[] = []
    const queue = new ProgressiveTextQueue({ onText: text => chunks.push(text), onIdle: () => {} })
    queue.push('abc')
    queue.flush()
    expect(chunks.join('')).toBe('abc')

    const dropped: string[] = []
    const cancelled = new ProgressiveTextQueue({ onText: text => dropped.push(text), onIdle: () => {} })
    cancelled.push('xyz')
    cancelled.cancel()
    expect(dropped).toEqual([])
  })
})
