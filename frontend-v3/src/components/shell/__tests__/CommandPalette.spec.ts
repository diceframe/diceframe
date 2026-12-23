import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { nextTick, ref } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { i18n } from '@/lib/i18n'
import CommandPalette from '../CommandPalette.vue'

const pushMock = vi.fn()
const refreshPeerMock = vi.fn()

vi.mock('vue-router', () => ({
  useRouter: () => ({ push: pushMock }),
}))

vi.mock('@/composables', () => ({
  usePeerEntryVisibility: () => ({
    peerEntryVisible: ref(false),
    loaded: ref(true),
    refresh: refreshPeerMock,
  }),
}))

describe('CommandPalette', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'en'
    setActivePinia(createPinia())
    pushMock.mockReset()
    refreshPeerMock.mockReset()
  })

  afterEach(() => {
    document.body.innerHTML = ''
  })

  it('renders a Reka dialog, focuses the search input, and closes on Escape', async () => {
    const wrapper = mount(CommandPalette, {
      props: { open: true },
      attachTo: document.body,
    })
    await nextTick()
    await nextTick()

    const dialog = document.body.querySelector('[role="dialog"]') as HTMLElement | null
    expect(dialog).not.toBeNull()
    expect(dialog?.getAttribute('aria-modal')).toBe('true')
    expect(dialog?.getAttribute('aria-label')).toBe(i18n.global.t('appCmdPaletteTitle'))
    const input = dialog?.querySelector('input')
    expect(input).not.toBeNull()
    expect(document.activeElement).toBe(input)

    input!.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }))
    await nextTick()
    expect(wrapper.emitted('close')).toBeTruthy()
    wrapper.unmount()
  })

  it('keeps arrow-key selection and Enter navigation', async () => {
    const wrapper = mount(CommandPalette, {
      props: { open: true },
      attachTo: document.body,
    })
    await nextTick()
    await nextTick()
    const input = document.body.querySelector('[role="dialog"] input') as HTMLInputElement | null
    expect(input).not.toBeNull()

    input!.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true, cancelable: true }))
    input!.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }))
    await nextTick()

    expect(wrapper.emitted('close')).toBeTruthy()
    expect(pushMock).toHaveBeenCalledWith('/create')
    wrapper.unmount()
  })
})
