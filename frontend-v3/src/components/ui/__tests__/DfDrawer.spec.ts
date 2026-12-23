import { mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import { afterEach, describe, expect, it } from 'vitest'
import { i18n } from '@/lib/i18n'
import DfDrawer from '../DfDrawer.vue'

async function flush() {
  await nextTick()
  await nextTick()
}

describe('DfDrawer', () => {
  afterEach(() => {
    document.body.innerHTML = ''
  })

  it('renders a Reka dialog with side, z-index token, and accessible label', async () => {
    i18n.global.locale.value = 'en'
    const wrapper = mount(DfDrawer, {
      props: { open: true, title: 'Appearance', side: 'left' },
      slots: { default: '<button type="button" class="inside-action">Inside</button>' },
      attachTo: document.body,
    })
    await flush()

    const dialog = document.body.querySelector('[role="dialog"]') as HTMLElement | null
    expect(dialog).not.toBeNull()
    expect(dialog?.getAttribute('aria-modal')).toBe('true')
    expect(dialog?.getAttribute('aria-label')).toBe('Appearance')
    expect(dialog?.className).toContain('left-0')
    expect(dialog?.className).toContain('z-[var(--z-modal)]')
    expect(dialog?.textContent).toContain('Appearance')
    expect(dialog?.textContent).toContain('Inside')
    expect(document.activeElement && (document.activeElement === dialog || dialog?.contains(document.activeElement))).toBe(true)
    wrapper.unmount()
  })

  it('falls back to localized hidden title and description when untitled', async () => {
    i18n.global.locale.value = 'en'
    const wrapper = mount(DfDrawer, {
      props: { open: true },
      slots: { default: '<div>Body</div>' },
      attachTo: document.body,
    })
    await flush()
    const dialog = document.body.querySelector('[role="dialog"]')
    expect(dialog?.textContent).toContain(i18n.global.t('dialogTitle'))
    expect(dialog?.textContent).toContain(i18n.global.t('dialogContent'))
    wrapper.unmount()
  })

  it('closes on Escape unless dismissible is false', async () => {
    const wrapper = mount(DfDrawer, {
      props: { open: true, title: 'Appearance' },
      slots: { default: '<button type="button">Inside</button>' },
      attachTo: document.body,
    })
    await flush()
    const active = (document.activeElement ?? document) as EventTarget
    active.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }))
    await nextTick()
    expect(wrapper.emitted('update:open')?.[0]).toEqual([false])
    expect(wrapper.emitted('close')).toBeTruthy()
    wrapper.unmount()

    const locked = mount(DfDrawer, {
      props: { open: true, title: 'Appearance', dismissible: false },
      slots: { default: '<button type="button">Inside</button>' },
      attachTo: document.body,
    })
    await flush()
    const lockedActive = (document.activeElement ?? document) as EventTarget
    lockedActive.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }))
    await nextTick()
    expect(locked.emitted('close')).toBeUndefined()
    locked.unmount()
  })

  it('closes when pointer-down lands outside the drawer over the overlay', async () => {
    const wrapper = mount(DfDrawer, {
      props: { open: true, title: 'Appearance' },
      slots: { default: '<button type="button">Inside</button>' },
      attachTo: document.body,
    })
    await flush()
    await new Promise(resolve => setTimeout(resolve, 0))
    document.body.dispatchEvent(new Event('pointerdown', { bubbles: true, cancelable: true }))
    await nextTick()
    await nextTick()
    expect(wrapper.emitted('close')).toBeTruthy()
    wrapper.unmount()
  })
})
