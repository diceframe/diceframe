import { enableAutoUnmount, mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import AssistantGreetingBubble from '../src/features/overview/AssistantGreetingBubble.vue'
import { i18n } from '../src/i18n'

const LEGACY_BUBBLE_KEY = 'overview_assistant_bubble_dismissed'
const SNOOZE_KEY = 'overview_assistant_bubble_snooze_until'
enableAutoUnmount(afterEach)

function mountBubble() {
  return mount(AssistantGreetingBubble, { global: { plugins: [i18n] } })
}

describe('AssistantGreetingBubble', () => {
  beforeEach(() => {
    localStorage.clear()
    i18n.global.locale.value = 'zh-CN'
  })

  afterEach(() => {
    localStorage.clear()
    vi.restoreAllMocks()
  })

  it('greets, opens the assistant on tap, and snoozes for a week', async () => {
    const wrapper = mountBubble()
    expect(wrapper.find('.overview-assistant-bubble').text()).toBe('需要帮助吗？问问 DF Agent。')

    await wrapper.find('.overview-assistant-bubble').trigger('click')
    expect(wrapper.emitted('open')).toHaveLength(1)
    expect(wrapper.find('.overview-assistant-bubble-wrap').exists()).toBe(false)
    expect(Number(localStorage.getItem(SNOOZE_KEY))).toBeGreaterThan(Date.now())
    expect(localStorage.getItem(LEGACY_BUBBLE_KEY)).toBeNull()
  })

  it('stays hidden while the legacy permanent marker or an active snooze exists', () => {
    localStorage.setItem(LEGACY_BUBBLE_KEY, '1')
    expect(mountBubble().find('.overview-assistant-bubble-wrap').exists()).toBe(false)

    localStorage.clear()
    localStorage.setItem(SNOOZE_KEY, String(Date.now() + 60_000))
    expect(mountBubble().find('.overview-assistant-bubble-wrap').exists()).toBe(false)

    localStorage.clear()
    localStorage.setItem(SNOOZE_KEY, String(Date.now() - 60_000))
    expect(mountBubble().find('.overview-assistant-bubble-wrap').exists()).toBe(true)
  })

  it('hides for the session when a page action is used without snoozing it', async () => {
    const wrapper = mountBubble()
    document.body.dispatchEvent(new Event('pointerdown', { bubbles: true }))
    await nextTick()
    expect(wrapper.find('.overview-assistant-bubble-wrap').exists()).toBe(false)
    expect(localStorage.getItem(SNOOZE_KEY)).toBeNull()
    expect(localStorage.getItem(LEGACY_BUBBLE_KEY)).toBeNull()
    expect(wrapper.emitted('open')).toBeUndefined()
  })

  it('keeps its own buttons usable and removes its page listener on unmount', async () => {
    const wrapper = mount(AssistantGreetingBubble, { attachTo: document.body, global: { plugins: [i18n] } })
    await wrapper.find('.overview-assistant-bubble').trigger('pointerdown')
    expect(wrapper.find('.overview-assistant-bubble-wrap').exists()).toBe(true)
    wrapper.unmount()
    document.body.dispatchEvent(new Event('pointerdown', { bubbles: true }))
    expect(localStorage.getItem(SNOOZE_KEY)).toBeNull()
  })

  it('dismisses via the close button and snoozes', async () => {
    const wrapper = mountBubble()
    await wrapper.find('.overview-assistant-bubble-close').trigger('click')
    expect(wrapper.find('.overview-assistant-bubble-wrap').exists()).toBe(false)
    expect(Number(localStorage.getItem(SNOOZE_KEY))).toBeGreaterThan(Date.now())
    expect(wrapper.emitted('open')).toBeUndefined()
  })

  it('still dismisses in-session when storage writes are rejected', async () => {
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('storage denied')
    })
    const wrapper = mountBubble()
    await wrapper.find('.overview-assistant-bubble-close').trigger('click')
    expect(wrapper.find('.overview-assistant-bubble-wrap').exists()).toBe(false)
    // 当前 session 关闭即可；持久化失败被吞掉，不向页面抛未捕获异常
  })
})
