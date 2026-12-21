import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { useInstallTaskStore } from '../useInstallTaskStore'

describe('useInstallTaskStore', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.useFakeTimers()
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('tracks a running task, dedupes the same key and notifies completion once', async () => {
    const store = useInstallTaskStore()
    let resolve!: (value: string) => void
    const worker = vi.fn(() => new Promise<string>((done) => { resolve = done }))

    const first = store.start('plugin-install:p1', { kind: 'plugin-install', id: 'p1', label: 'P1' }, worker)
    const second = store.start('plugin-install:p1', { kind: 'plugin-install', id: 'p1', label: 'P1' }, worker)

    expect(worker).toHaveBeenCalledTimes(1)
    expect(store.isRunning('plugin-install:p1')).toBe(true)
    expect(store.runningTasks(['plugin-install'])).toHaveLength(1)
    expect(store.hasRunning(['module-install'])).toBe(false)

    resolve('ok')
    await expect(Promise.all([first, second])).resolves.toEqual(['ok', 'ok'])
    expect(store.isRunning('plugin-install:p1')).toBe(false)
    expect(store.taskFor('plugin-install:p1')?.state).toBe('done')

    vi.advanceTimersByTime(60)
    expect(store.completionTick).toBe(1)
  })

  it('records failures and still notifies completion', async () => {
    const store = useInstallTaskStore()
    const worker = vi.fn(() => Promise.reject(new Error('network down')))

    await expect(store.start('module-install:m1', { kind: 'module-install', id: 'm1', label: 'M1' }, worker)).rejects.toThrow('network down')

    expect(store.isRunning('module-install:m1')).toBe(false)
    expect(store.taskFor('module-install:m1')).toMatchObject({ state: 'failed', error: 'network down' })
    vi.advanceTimersByTime(60)
    expect(store.completionTick).toBe(1)
  })

  it('batches completion ticks for tasks finishing together', async () => {
    const store = useInstallTaskStore()
    const done = () => Promise.resolve()

    await Promise.all([
      store.start('embedding-install:a', { kind: 'embedding-install', id: 'a', label: 'A' }, done),
      store.start('kokoro-model', { kind: 'kokoro-model', id: 'model', label: 'Kokoro' }, done),
    ])

    expect(store.runningTasks()).toHaveLength(0)
    vi.advanceTimersByTime(60)
    expect(store.completionTick).toBe(1)
  })
})
