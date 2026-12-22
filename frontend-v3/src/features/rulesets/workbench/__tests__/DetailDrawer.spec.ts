import { nextTick } from 'vue'
import { mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it } from 'vitest'
import DetailDrawer from '../components/DetailDrawer.vue'
import { useAppLocale } from '@/lib/i18n'

function pressEscape(target: EventTarget) {
  target.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', code: 'Escape', bubbles: true, cancelable: true }))
}

describe('DetailDrawer keyboard accessibility', () => {
  beforeEach(() => {
    useAppLocale().locale.value = 'zh-CN'
  })

  it('moves focus into the drawer, closes on Escape and restores focus to the trigger', async () => {
    const trigger = document.createElement('button')
    trigger.type = 'button'
    trigger.textContent = 'Open'
    document.body.appendChild(trigger)
    trigger.focus()
    expect(document.activeElement).toBe(trigger)

    const wrapper = mount(DetailDrawer, {
      props: { open: false, entry: { id: 'identity:name', label: 'Name', value: 'Mira' } },
      attachTo: document.body,
    })
    await wrapper.setProps({ open: true })
    await nextTick()
    await nextTick()
    const dialog = document.querySelector('[role="dialog"]') as HTMLElement | null
    const drawer = document.querySelector('[data-testid="detail-drawer"]') as HTMLElement | null
    expect(dialog).not.toBeNull()
    expect(drawer).not.toBeNull()
    expect(document.activeElement).toBeTruthy()
    expect(dialog!.contains(document.activeElement)).toBe(true)

    pressEscape(document.activeElement ?? document.body)
    await nextTick()
    await nextTick()
    await nextTick()
    expect(wrapper.emitted('update:open')?.at(-1)).toEqual([false])
    await wrapper.setProps({ open: false })
    await nextTick()
    await nextTick()
    expect(document.querySelector('[data-testid="detail-drawer"]')).toBeNull()
    expect(document.activeElement).toBe(trigger)
    wrapper.unmount()
    trigger.remove()
  })
})
