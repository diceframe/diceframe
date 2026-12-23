/* eslint-disable vue/one-component-per-file */
import { mount } from '@vue/test-utils'
import { computed, defineComponent, h, nextTick, ref } from 'vue'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { useOverlayA11y } from '../useOverlayA11y'

function pressKey(target: EventTarget, key: string, init: KeyboardEventInit = {}) {
  target.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true, ...init }))
}

describe('useOverlayA11y', () => {
  afterEach(() => {
    document.body.innerHTML = ''
  })

  it('focuses the overlay, closes on Escape, traps Tab, and restores focus', async () => {
    const Host = defineComponent({
      props: { open: { type: Boolean, default: false } },
      emits: ['close'],
      setup(props, { emit }) {
        const el = ref<HTMLElement | null>(null)
        useOverlayA11y({
          active: computed(() => props.open),
          container: el,
          onClose: () => emit('close'),
          trapFocus: true,
        })
        return () => h('div', { ref: el, role: 'dialog', tabindex: -1 }, [
          h('button', { class: 'first' }, 'First'),
          h('button', { class: 'last' }, 'Last'),
        ])
      },
    })

    const trigger = document.createElement('button')
    trigger.textContent = 'Open'
    document.body.appendChild(trigger)
    trigger.focus()
    expect(document.activeElement).toBe(trigger)

    const wrapper = mount(Host, { props: { open: false }, attachTo: document.body })
    await wrapper.setProps({ open: true })
    await nextTick()
    await nextTick()
    const dialog = wrapper.element as HTMLElement
    expect(document.activeElement).toBe(dialog)

    const buttons = dialog.querySelectorAll('button')
    ;(buttons[1] as HTMLElement).focus()
    pressKey(document, 'Tab')
    expect(document.activeElement).toBe(buttons[0])
    pressKey(document, 'Tab', { shiftKey: true })
    expect(document.activeElement).toBe(buttons[1])

    pressKey(document, 'Escape')
    expect(wrapper.emitted('close')).toHaveLength(1)

    await wrapper.setProps({ open: false })
    await nextTick()
    expect(document.activeElement).toBe(trigger)
    wrapper.unmount()
  })

  it('does not call onClose for Escape when inactive', () => {
    const onClose = vi.fn()
    const Host = defineComponent({
      setup() {
        const el = ref<HTMLElement | null>(null)
        useOverlayA11y({ active: ref(false), container: el, onClose })
        return () => h('div', { ref: el })
      },
    })
    const wrapper = mount(Host)
    pressKey(document, 'Escape')
    expect(onClose).not.toHaveBeenCalled()
    wrapper.unmount()
  })
})
