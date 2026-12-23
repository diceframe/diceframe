import { mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import { afterEach, describe, expect, it } from 'vitest'
import { i18n } from '@/lib/i18n'
import DfImageLightbox from '../common/DfImageLightbox.vue'

describe('DfImageLightbox', () => {
  afterEach(() => {
    document.body.innerHTML = ''
  })

  it('exposes dialog semantics, labels close, closes on Escape, and restores focus', async () => {
    i18n.global.locale.value = 'en'
    const trigger = document.createElement('button')
    trigger.textContent = 'Open image'
    document.body.appendChild(trigger)
    trigger.focus()
    const wrapper = mount(DfImageLightbox, {
      props: { src: 'https://example.com/scene.png', alt: 'Scene preview' },
      global: { plugins: [i18n] },
      attachTo: document.body,
    })
    await nextTick()
    await nextTick()

    const dialog = document.body.querySelector('[role="dialog"]') as HTMLElement | null
    expect(dialog).not.toBeNull()
    expect(dialog?.getAttribute('aria-modal')).toBe('true')
    expect(dialog?.getAttribute('aria-label')).toBe('Scene preview')
    expect(document.activeElement).toBe(dialog)

    const close = dialog?.querySelector('button')
    expect(close?.getAttribute('aria-label')).toBe(i18n.global.t('close'))
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }))
    expect(wrapper.emitted('close')).toHaveLength(1)

    await wrapper.setProps({ src: '' })
    await nextTick()
    await nextTick()
    await new Promise(resolve => setTimeout(resolve, 10))
    expect(document.activeElement).toBe(trigger)
    wrapper.unmount()
  })
})
