import { afterEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, nextTick } from 'vue'
import { mount } from '@vue/test-utils'
import { HONORS_CAMPAIGN_ROTATE_MS, useHonorsCampaignCarousel } from '../useHonorsCampaignCarousel'

const Host = defineComponent({
  props: {
    count: { type: Number, required: true },
    rotateMs: { type: Number, default: HONORS_CAMPAIGN_ROTATE_MS },
  },
  setup(props) {
    const carousel = useHonorsCampaignCarousel(() => props.count, props.rotateMs)
    return () => h('div', { 'data-index': String(carousel.index.value) })
  },
})

describe('honors campaign carousel', () => {
  afterEach(() => {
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
})
