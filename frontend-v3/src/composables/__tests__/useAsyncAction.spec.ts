import { describe, expect, it, vi } from 'vitest'
import { useAsyncAction } from '../useAsyncAction'

describe('useAsyncAction', () => {
  it('runs async function, updates loading, and calls onSuccess', async () => {
    const onSuccess = vi.fn()
    const action = useAsyncAction(async (x: number) => x * 2, { onSuccess })

    expect(action.loading.value).toBe(false)
    const promise = action.run(21)
    expect(action.loading.value).toBe(true)

    const result = await promise
    expect(result).toBe(42)
    expect(action.loading.value).toBe(false)
    expect(action.error.value).toBe('')
    expect(onSuccess).toHaveBeenCalledWith(42)
  })

  it('prevents concurrent execution by default', async () => {
    let resolveFirst!: (v: string) => void
    const fn = vi.fn(() => new Promise<string>((r) => { resolveFirst = r }))
    const action = useAsyncAction(fn)

    const p1 = action.run()
    const p2 = action.run()
    expect(fn).toHaveBeenCalledTimes(1)
    expect(await p2).toBeUndefined()

    resolveFirst('done')
    expect(await p1).toBe('done')
  })

  it('captures error message and calls onError on rejection', async () => {
    const onError = vi.fn()
    const action = useAsyncAction(async () => {
      throw new Error('network failed')
    }, { onError })

    const result = await action.run()
    expect(result).toBeUndefined()
    expect(action.loading.value).toBe(false)
    expect(action.error.value).toContain('network failed')
    expect(onError).toHaveBeenCalledTimes(1)

    action.resetError()
    expect(action.error.value).toBe('')
  })

  it('ignores stale responses after invalidate()', async () => {
    let resolvePending!: (v: string) => void
    const onSuccess = vi.fn()
    const action = useAsyncAction(() => new Promise<string>((r) => { resolvePending = r }), { onSuccess })

    const p = action.run()
    action.invalidate()
    expect(action.loading.value).toBe(false)

    resolvePending('late')
    expect(await p).toBeUndefined()
    expect(onSuccess).not.toHaveBeenCalled()
  })
})
