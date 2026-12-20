import { nextTick } from 'vue'
import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import DfModal from '../DfModal.vue'
import DfSwitch from '../DfSwitch.vue'
import DfTabs from '../DfTabs.vue'

function pressKey(target: EventTarget, key: string) {
  target.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true }))
}

describe('UI primitives keyboard accessibility', () => {
  it('DfTabs moves selection with ArrowRight from the focused tab', async () => {
    const wrapper = mount(DfTabs, {
      attachTo: document.body,
      props: {
        modelValue: 'a',
        items: [
          { id: 'a', label: 'First' },
          { id: 'b', label: 'Second' },
          { id: 'c', label: 'Third' },
        ],
      },
    })
    const tabs = wrapper.findAll('[role="tab"]')
    expect(tabs).toHaveLength(3)

    const first = tabs[0]!.element as HTMLElement
    first.focus()
    await nextTick()
    expect(document.activeElement).toBe(first)
    pressKey(first, 'ArrowRight')
    await nextTick()
    await nextTick()
    await nextTick()

    expect(wrapper.emitted('update:modelValue')?.[0]).toEqual(['b'])
    expect(document.activeElement).toBe(tabs[1]!.element)
    wrapper.unmount()
  })

  it('DfSwitch exposes switch semantics and toggles from the keyboard', async () => {
    const wrapper = mount(DfSwitch, {
      attachTo: document.body,
      props: { modelValue: false, label: 'Enable notifications' },
    })
    const control = wrapper.find('[role="switch"]')
    expect(control.attributes('aria-checked')).toBe('false')
    expect(control.attributes('aria-label')).toBe('Enable notifications')

    const element = control.element as HTMLElement
    element.focus()
    expect(document.activeElement).toBe(element)
    await control.trigger('keydown', { key: 'Enter' })
    expect(wrapper.emitted('update:modelValue')?.[0]).toEqual([true])

    await wrapper.setProps({ modelValue: true })
    expect(wrapper.find('[role="switch"]').attributes('aria-checked')).toBe('true')
    wrapper.unmount()
  })

  it('DfModal focuses inside the dialog and closes on Escape', async () => {
    const wrapper = mount(DfModal, {
      attachTo: document.body,
      props: { open: true, title: 'Keyboard Dialog' },
      slots: { default: '<button type="button" class="inside-action">Confirm</button>' },
    })
    await nextTick()
    await nextTick()

    const dialog = document.querySelector('[role="dialog"]') as HTMLElement | null
    expect(dialog).not.toBeNull()
    const active = document.activeElement as HTMLElement | null
    expect(active).not.toBeNull()
    expect(active).not.toBe(document.body)
    expect(active === dialog || dialog!.contains(active)).toBe(true)

    pressKey(document.activeElement ?? document, 'Escape')
    await nextTick()
    expect(wrapper.emitted('update:open')?.[0]).toEqual([false])
    expect(wrapper.emitted('close')).toBeTruthy()
    wrapper.unmount()
  })
})
