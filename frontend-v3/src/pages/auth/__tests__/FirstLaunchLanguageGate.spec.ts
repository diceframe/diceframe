import { mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import FirstLaunchLanguageGate from '@/components/common/FirstLaunchLanguageGate.vue'
import { i18n, hasStoredLocaleChoice, markLocaleChosen, LOCALE_CHOSEN_KEY, LOCALE_STORAGE_KEY } from '@/lib/i18n'

describe('FirstLaunchLanguageGate', () => {
  beforeEach(() => {
    localStorage.clear()
    i18n.global.locale.value = 'zh-CN'
  })

  afterEach(() => {
    localStorage.clear()
    i18n.global.locale.value = 'zh-CN'
  })

  it('shows all five languages, previews selection without persisting, and persists on confirm', async () => {
    const wrapper = mount(FirstLaunchLanguageGate, {
      global: { plugins: [i18n] },
    })

    expect(wrapper.findAll('[role="radio"]')).toHaveLength(5)
    expect(wrapper.text()).toContain('简体中文')
    expect(wrapper.text()).toContain('English')

    const english = wrapper.findAll('[role="radio"]').find(el => el.text().includes('English'))
    await english!.trigger('click')
    expect(wrapper.text()).toContain('Choose your language')
    expect(hasStoredLocaleChoice()).toBe(false)
    expect(localStorage.getItem(LOCALE_CHOSEN_KEY)).toBeNull()

    await wrapper.find('[data-testid="first-launch-language-confirm"]').trigger('click')
    expect(wrapper.emitted('confirmed')).toHaveLength(1)
    expect(localStorage.getItem(LOCALE_CHOSEN_KEY)).toBe('1')
    expect(localStorage.getItem(LOCALE_STORAGE_KEY)).toBe('en')
    expect(hasStoredLocaleChoice()).toBe(true)
  })

  it('treats an existing saved locale as already chosen', () => {
    expect(hasStoredLocaleChoice()).toBe(false)
    localStorage.setItem(LOCALE_STORAGE_KEY, 'ja')
    expect(hasStoredLocaleChoice()).toBe(true)
    localStorage.clear()
    markLocaleChosen()
    expect(hasStoredLocaleChoice()).toBe(true)
  })
})
