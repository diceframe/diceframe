import { mount } from '@vue/test-utils'
import { defineComponent, h, nextTick, ref } from 'vue'
import { afterEach, describe, expect, it } from 'vitest'
import { usePlayMobileDrawerA11y } from '../usePlayMobileDrawerA11y'

function pressEscape() {
  document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }))
}

function mountDrawer(isMdUpInitial = false) {
  const open = ref(false)
  const isMdUp = ref(isMdUpInitial)
  const Host = defineComponent({
    setup() {
      const { drawerEl, dialogAttrs } = usePlayMobileDrawerA11y(open, isMdUp, () => 'Play tools')
      return () => open.value
        ? h('aside', {
            ref: (el: unknown) => { drawerEl.value = el as HTMLElement | null },
            ...dialogAttrs.value,
          }, [h('button', { class: 'inside' }, 'Inside')])
        : h('div', { class: 'closed' })
    },
  })
  const wrapper = mount(Host, { attachTo: document.body })
  return { wrapper, open, isMdUp }
}

describe('usePlayMobileDrawerA11y', () => {
  afterEach(() => {
    document.body.innerHTML = ''
  })

  it('applies dialog semantics on mobile, closes on Escape, and restores focus', async () => {
    const trigger = document.createElement('button')
    document.body.appendChild(trigger)
    trigger.focus()
    const { wrapper, open, isMdUp } = mountDrawer(false)

    open.value = true
    await nextTick()
    await nextTick()
    const dialog = wrapper.find('aside').element as HTMLElement
    expect(dialog.getAttribute('role')).toBe('dialog')
    expect(dialog.getAttribute('aria-modal')).toBe('true')
    expect(dialog.getAttribute('aria-label')).toBe('Play tools')
    expect(dialog.getAttribute('tabindex')).toBe('-1')
    expect(document.activeElement).toBe(dialog)

    pressEscape()
    await nextTick()
    expect(open.value).toBe(false)
    expect(document.activeElement).toBe(trigger)

    isMdUp.value = true
    open.value = true
    await nextTick()
    const desktopAside = wrapper.find('aside').element as HTMLElement
    expect(desktopAside.getAttribute('role')).toBeNull()
    expect(desktopAside.getAttribute('aria-modal')).toBeNull()
    pressEscape()
    await nextTick()
    expect(open.value).toBe(true)
    wrapper.unmount()
  })
})
