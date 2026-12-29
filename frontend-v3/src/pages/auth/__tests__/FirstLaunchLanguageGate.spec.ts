import { mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import FirstLaunchLanguageGate from '../FirstLaunchLanguageGate.vue'
import { i18n, hasStoredLocaleChoice, markLocaleChosen, LOCALE_CHOSEN_KEY, LOCALE_STORAGE_KEY } from '@/lib/i18n'
import { loginDoorCopy } from '../loginDoorCopy'

describe('FirstLaunchLanguageGate', () => {
  beforeEach(() => {
    localStorage.clear()
    i18n.global.locale.value = 'zh-CN'
  })

  afterEach(() => {
    localStorage.clear()
    i18n.global.locale.value = 'zh-CN'
  })

  it('shows all six languages, previews selection without persisting, and persists on confirm', async () => {
    const wrapper = mount(FirstLaunchLanguageGate, {
      global: { plugins: [i18n] },
    })

    expect(wrapper.findAll('[role="radio"]')).toHaveLength(6)
    expect(wrapper.text()).toContain('简体中文')
    expect(wrapper.text()).toContain('English')
    expect(wrapper.text()).toContain('Português (Brasil)')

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

  it('uses the pt-BR login scene copy', () => {
    expect(loginDoorCopy('pt-BR').welcomeTitle).toBe('Boas-vindas de volta à mesa')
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
