import { mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import ThemesTab from '../src/features/plugins/tabs/ThemesTab.vue'

vi.mock('../src/composables/useLocale', () => ({
  useLocale: () => ({ t: (key: string) => key }),
}))

const skins = [
  { id: 'midnight', name: 'Midnight', description: 'Night', swatches: ['#000', '#111', '#222'] },
  { id: 'jade', name: 'Jade', description: 'Green', swatches: ['#010', '#020', '#030'] },
] as const

function mountTab(pluginThemeId: string) {
  return mount(ThemesTab, {
    props: {
      builtinSkins: skins,
      skin: 'midnight',
      pluginThemeId,
      skinNameKeys: { midnight: 'skinMidnight', royal: 'skinRoyal', jade: 'skinJade', crimson: 'skinCrimson' },
      skinDescriptionKeys: { midnight: 'skinMidnight', royal: 'skinRoyal', jade: 'skinJade', crimson: 'skinCrimson' },
      selectBuiltinSkin: vi.fn(),
    },
    global: { stubs: { RouterLink: true } },
  })
}

describe('plugin themes tab', () => {
  it('marks the built-in skin active only when no plugin theme is selected', () => {
    const wrapper = mountTab('')
    const first = wrapper.findAll('.builtin-theme-card')[0]

    expect(first.classes()).toContain('active')
    expect(first.attributes('aria-pressed')).toBe('true')
    wrapper.unmount()
  })

  it('offers a jump to the theme-filtered marketplace', async () => {
    const wrapper = mountTab('')
    await wrapper.get('[data-testid="theme-market-link"]').trigger('click')
    expect(wrapper.emitted('browse-themes')).toHaveLength(1)
    wrapper.unmount()
  })

  it('does not show a built-in card as active while a plugin theme applies', () => {
    const wrapper = mountTab('plugin-theme')
    const first = wrapper.findAll('.builtin-theme-card')[0]

    expect(first.classes()).not.toContain('active')
    expect(first.attributes('aria-pressed')).toBe('false')
    wrapper.unmount()
  })
})