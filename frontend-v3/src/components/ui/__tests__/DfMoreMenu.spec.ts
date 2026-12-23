import { flushPromises, mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import { describe, expect, it, vi } from 'vitest'
import { i18n } from '@/lib/i18n'
import DfMoreMenu from '../DfMoreMenu.vue'

describe('DfMoreMenu', () => {
  it('shows loading feedback on the trigger while busy', async () => {
    i18n.global.locale.value = 'en'
    const wrapper = mount(DfMoreMenu, {
      props: {
        busy: true,
        items: [{ id: 'run', label: 'Run', busy: true, onSelect: vi.fn() }],
      },
      global: { plugins: [i18n] },
      attachTo: document.body,
    })
    await nextTick()
    const trigger = wrapper.find('button[aria-label]')
    expect(trigger.attributes('aria-busy')).toBe('true')
    expect(trigger.attributes('disabled')).toBeDefined()
    wrapper.unmount()
  })

  it('shows a spinner on busy menu items', async () => {
    i18n.global.locale.value = 'en'
    const wrapper = mount(DfMoreMenu, {
      props: {
        items: [
          { id: 'run', label: 'Run', busy: true, onSelect: vi.fn() },
          { id: 'idle', label: 'Idle', onSelect: vi.fn() },
        ],
      },
      global: { plugins: [i18n] },
      attachTo: document.body,
    })
    await wrapper.find('button[aria-label]').trigger('click')
    await nextTick()
    await flushPromises()

    const menuButtons = Array.from(document.body.querySelectorAll('button'))
      .filter(button => button.textContent?.includes('Run'))
    expect(menuButtons).toHaveLength(1)
    expect(menuButtons[0]!.getAttribute('aria-busy')).toBe('true')
    expect(menuButtons[0]!.hasAttribute('disabled')).toBe(true)
    expect(menuButtons[0]!.querySelector('svg.animate-spin')).not.toBeNull()
    wrapper.unmount()
  })
})
