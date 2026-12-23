import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { nextTick } from 'vue'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { i18n } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import DfToastHost from '../DfToastHost.vue'

describe('DfToastHost', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'en'
    setActivePinia(createPinia())
    document.body.innerHTML = ''
  })

  afterEach(() => {
    document.body.innerHTML = ''
  })

  it('announces toasts as live regions and labels dismiss buttons', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const toast = useToastStore()
    const wrapper = mount(DfToastHost, {
      global: { plugins: [pinia, i18n] },
      attachTo: document.body,
    })
    toast.info('Saved')
    toast.error('Failed')
    await nextTick()

    const status = document.body.querySelector('[role="status"]')
    expect(status?.textContent).toContain('Saved')
    expect(status?.getAttribute('aria-live')).toBe('polite')
    const alert = document.body.querySelector('[role="alert"]')
    expect(alert?.textContent).toContain('Failed')
    expect(alert?.getAttribute('aria-live')).toBe('assertive')

    const dismiss = status?.querySelector('button')
    expect(dismiss?.getAttribute('aria-label')).toBe(i18n.global.t('close'))
    dismiss?.click()
    await nextTick()
    expect(toast.items.some(item => item.text === 'Saved')).toBe(false)
    wrapper.unmount()
  })

  it('renders a three-way choice prompt and settles the secondary action', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const toast = useToastStore()
    const wrapper = mount(DfToastHost, {
      global: { plugins: [pinia, i18n] },
      attachTo: document.body,
    })
    const pending = toast.choose({
      title: 'Unsaved changes',
      content: 'Save before leaving?',
      confirmText: 'Save',
      secondaryText: 'Discard',
      cancelText: 'Keep Editing',
    })
    await nextTick()
    await nextTick()

    const buttons = Array.from(document.body.querySelectorAll('button'))
    const discard = buttons.find(button => button.textContent?.trim() === 'Discard')
    expect(discard).toBeTruthy()
    discard!.click()
    expect(await pending).toBe('secondary')
    await nextTick()
    expect(toast.choiceReq).toBeNull()
    wrapper.unmount()
  })
})
