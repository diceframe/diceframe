import { defineComponent, ref, type Ref } from 'vue'
import { mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useDeferredLoading } from '../useDeferredLoading'

function mountDeferred(loading: Ref<boolean>, options = { delayMs: 150, slowMs: 4000 }) {
  let state!: ReturnType<typeof useDeferredLoading>
  const wrapper = mount(defineComponent({
    setup() {
      state = useDeferredLoading(loading, options)
      return () => null
    },
  }))
  return { wrapper, state }
}

describe('useDeferredLoading', () => {
  beforeEach(() => {
    vi.useFakeTimers()
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('stays silent under delayMs, reveals skeleton after delayMs, and marks slow after slowMs', () => {
    const loading = ref(true)
    const { wrapper, state } = mountDeferred(loading)

    expect(state.showSkeleton.value).toBe(false)
    expect(state.isSlow.value).toBe(false)

    vi.advanceTimersByTime(100)
    expect(state.showSkeleton.value).toBe(false)

    vi.advanceTimersByTime(60)
    expect(state.showSkeleton.value).toBe(true)
    expect(state.isSlow.value).toBe(false)

    vi.advanceTimersByTime(3900)
    expect(state.isSlow.value).toBe(true)

    loading.value = false
    wrapper.unmount()
  })

  it('never shows skeleton when loading completes before delayMs', async () => {
    const loading = ref(true)
    const { wrapper, state } = mountDeferred(loading)

    vi.advanceTimersByTime(80)
    loading.value = false
    await wrapper.vm.$nextTick()
    vi.advanceTimersByTime(500)

    expect(state.showSkeleton.value).toBe(false)
    expect(state.isSlow.value).toBe(false)
    wrapper.unmount()
  })
})
