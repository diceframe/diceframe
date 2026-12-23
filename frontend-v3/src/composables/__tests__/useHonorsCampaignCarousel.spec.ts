import { afterEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, nextTick } from 'vue'
import { mount } from '@vue/test-utils'
import { HONORS_CAMPAIGN_ROTATE_MS, useHonorsCampaignCarousel } from '../useHonorsCampaignCarousel'

let api: ReturnType<typeof useHonorsCampaignCarousel> | null = null

const Host = defineComponent({
  props: {
    count: { type: Number, required: true },
    rotateMs: { type: Number, default: HONORS_CAMPAIGN_ROTATE_MS },
  },
  setup(props) {
    const carousel = useHonorsCampaignCarousel(() => props.count, props.rotateMs)
    api = carousel
    return () => h('div', {
      'data-index': String(carousel.index.value),
      'data-paused': String(carousel.pausedByUser.value),
    })
  },
})

describe('honors campaign carousel', () => {
  afterEach(() => {
    api = null
    vi.useRealTimers()
  })

  it('rotates automatically and stops after unmount', async () => {
    vi.useFakeTimers()
    const wrapper = mount(Host, { props: { count: 3, rotateMs: 1000 } })
    expect(wrapper.attributes('data-index')).toBe('0')

    vi.advanceTimersByTime(1000)
    await nextTick()
    expect(wrapper.attributes('data-index')).toBe('1')

    vi.advanceTimersByTime(2000)
    await nextTick()
    expect(wrapper.attributes('data-index')).toBe('0')

    expect(vi.getTimerCount()).toBeGreaterThan(0)
    wrapper.unmount()
    expect(vi.getTimerCount()).toBe(0)
    vi.advanceTimersByTime(3000)
  })

  it('does not rotate with a single campaign', async () => {
    vi.useFakeTimers()
    const wrapper = mount(Host, { props: { count: 1, rotateMs: 1000 } })
    vi.advanceTimersByTime(3000)
    await nextTick()
    expect(wrapper.attributes('data-index')).toBe('0')
    wrapper.unmount()
  })

  it('pauses and resumes rotation via the user control', async () => {
    vi.useFakeTimers()
    const wrapper = mount(Host, { props: { count: 3, rotateMs: 1000 } })
    api!.togglePaused()
    await nextTick()
    expect(wrapper.attributes('data-paused')).toBe('true')
    vi.advanceTimersByTime(5000)
    await nextTick()
    expect(wrapper.attributes('data-index')).toBe('0')

    api!.togglePaused()
    await nextTick()
    expect(wrapper.attributes('data-paused')).toBe('false')
    vi.advanceTimersByTime(1000)
    await nextTick()
    expect(wrapper.attributes('data-index')).toBe('1')
    wrapper.unmount()
  })

  it('resets the rotation timer after manual prev/next or dot selection', async () => {
    vi.useFakeTimers()
    const wrapper = mount(Host, { props: { count: 3, rotateMs: 1000 } })
    vi.advanceTimersByTime(800)
    api!.go(1)
    await nextTick()
    expect(wrapper.attributes('data-index')).toBe('1')

    vi.advanceTimersByTime(900)
    await nextTick()
    expect(wrapper.attributes('data-index')).toBe('1')

    vi.advanceTimersByTime(100)
    await nextTick()
    expect(wrapper.attributes('data-index')).toBe('2')

    api!.goTo(0)
    await nextTick()
    expect(wrapper.attributes('data-index')).toBe('0')
    vi.advanceTimersByTime(900)
    await nextTick()
    expect(wrapper.attributes('data-index')).toBe('0')
    wrapper.unmount()
  })

  it('still pauses on hover and focus', async () => {
    vi.useFakeTimers()
    const wrapper = mount(Host, { props: { count: 3, rotateMs: 1000 } })
    api!.pausedByHover.value = true
    vi.advanceTimersByTime(3000)
    await nextTick()
    expect(wrapper.attributes('data-index')).toBe('0')

    api!.pausedByHover.value = false
    api!.pausedByFocus.value = true
    vi.advanceTimersByTime(3000)
    await nextTick()
    expect(wrapper.attributes('data-index')).toBe('0')

    api!.pausedByFocus.value = false
    vi.advanceTimersByTime(1000)
    await nextTick()
    expect(wrapper.attributes('data-index')).toBe('1')
    wrapper.unmount()
  })
})
