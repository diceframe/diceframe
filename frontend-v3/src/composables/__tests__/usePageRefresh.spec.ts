/* eslint-disable vue/one-component-per-file */
import { KeepAlive, defineComponent, h, nextTick, ref } from 'vue'
import { mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const clientMocks = vi.hoisted(() => ({
  invalidateApiCache: vi.fn(),
}))

vi.mock('@/api/client', () => ({
  invalidateApiCache: clientMocks.invalidateApiCache,
}))

import {
  _resetPageRefreshRegistryForTest,
  useGlobalPageRefresh,
  usePageRefresh,
} from '../usePageRefresh'

describe('usePageRefresh / useGlobalPageRefresh', () => {
  beforeEach(() => {
    _resetPageRefreshRegistryForTest()
    clientMocks.invalidateApiCache.mockReset()
  })

  afterEach(() => {
    _resetPageRefreshRegistryForTest()
  })

  it('invokes all mounted page & card refresh handlers, invalidates cache, and unregisters on unmount', async () => {
    const pageRefresh = vi.fn().mockResolvedValue(undefined)
    const cardRefresh = vi.fn().mockResolvedValue(undefined)
    const fallback = vi.fn()

    const Page = defineComponent({
      setup() {
        usePageRefresh(pageRefresh)
        return () => h('div')
      },
    })
    const Card = defineComponent({
      setup() {
        usePageRefresh(cardRefresh)
        return () => h('div')
      },
    })

    const wPage = mount(Page)
    const wCard = mount(Card)
    const { hasHandlers, triggerRefresh } = useGlobalPageRefresh(fallback)

    expect(hasHandlers.value).toBe(true)
    await triggerRefresh()

    expect(clientMocks.invalidateApiCache).toHaveBeenCalledTimes(1)
    expect(pageRefresh).toHaveBeenCalledTimes(1)
    expect(cardRefresh).toHaveBeenCalledTimes(1)
    expect(fallback).not.toHaveBeenCalled()

    wCard.unmount()
    await triggerRefresh()
    expect(pageRefresh).toHaveBeenCalledTimes(2)
    expect(cardRefresh).toHaveBeenCalledTimes(1)

    wPage.unmount()
    expect(hasHandlers.value).toBe(false)
    await triggerRefresh()
    expect(fallback).toHaveBeenCalledTimes(1)
  })

  it('guards against concurrent re-entry and isolates individual handler failures', async () => {
    let release!: () => void
    const slow = vi.fn(() => new Promise<void>((resolve) => { release = resolve }))
    const broken = vi.fn().mockRejectedValue(new Error('network blip'))

    const Host = defineComponent({
      setup() {
        usePageRefresh(broken)
        usePageRefresh(slow)
        return () => h('div')
      },
    })
    const wrapper = mount(Host)
    const { refreshing, triggerRefresh } = useGlobalPageRefresh()

    const p1 = triggerRefresh()
    expect(refreshing.value).toBe(true)
    // Second concurrent call is ignored while first is in flight.
    const p2 = triggerRefresh()
    await Promise.resolve()
    expect(slow).toHaveBeenCalledTimes(1)
    expect(broken).toHaveBeenCalledTimes(1)

    release()
    await Promise.all([p1, p2])
    expect(refreshing.value).toBe(false)
    wrapper.unmount()
  })

  it('invokes only the currently active KeepAlive page handler and avoids duplicate registration', async () => {
    const overviewRefresh = vi.fn().mockResolvedValue(undefined)
    const settingsRefresh = vi.fn().mockResolvedValue(undefined)

    const OverviewPage = defineComponent({
      name: 'OverviewPage',
      setup() {
        usePageRefresh(overviewRefresh)
        return () => h('div', 'overview')
      },
    })
    const SettingsPage = defineComponent({
      name: 'SettingsPage',
      setup() {
        usePageRefresh(settingsRefresh)
        return () => h('div', 'settings')
      },
    })

    const active = ref<'overview' | 'settings'>('overview')
    const Shell = defineComponent({
      setup() {
        return () => h(KeepAlive, null, {
          default: () => h(active.value === 'overview' ? OverviewPage : SettingsPage),
        })
      },
    })

    const wrapper = mount(Shell)
    const { hasHandlers, triggerRefresh } = useGlobalPageRefresh()
    expect(hasHandlers.value).toBe(true)

    // Switch from cached Overview to Settings without unmounting Overview.
    active.value = 'settings'
    await nextTick()
    await triggerRefresh()
    expect(settingsRefresh).toHaveBeenCalledTimes(1)
    expect(overviewRefresh).toHaveBeenCalledTimes(0)

    // Switch back to cached Overview; only Overview should refresh once.
    active.value = 'overview'
    await nextTick()
    await triggerRefresh()
    expect(overviewRefresh).toHaveBeenCalledTimes(1)
    expect(settingsRefresh).toHaveBeenCalledTimes(1)

    // Switch to Settings again and ensure activation does not register duplicates.
    active.value = 'settings'
    await nextTick()
    await triggerRefresh()
    expect(settingsRefresh).toHaveBeenCalledTimes(2)
    expect(overviewRefresh).toHaveBeenCalledTimes(1)

    // Unmounting clears every registered handler.
    wrapper.unmount()
    expect(hasHandlers.value).toBe(false)
  })
})
