import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it, beforeEach } from 'vitest'
import { mount } from '@vue/test-utils'
import { i18n } from '../src/i18n'
import ThemePanel from '../src/components/ThemePanel.vue'
import DiamondStepper from '../src/components/ui/DiamondStepper.vue'
import EmptyState from '../src/components/ui/EmptyState.vue'
import { useTheme } from '../src/composables/useTheme'

describe('Slice S1 UI foundations', () => {
  beforeEach(() => {
    localStorage.clear()
    const theme = useTheme()
    theme.closeThemePanel()
    theme.apply('dark')
    theme.applySkin('midnight')
    theme.setOrnaments(true)
    theme.setEffects('full')
  })

  it('toggles ornaments and effects attributes on documentElement', () => {
    const theme = useTheme()
    expect(document.documentElement.dataset.ornaments).toBe('true')
    expect(document.documentElement.dataset.effects).toBe('full')

    theme.setOrnaments(false)
    theme.setEffects('low')
    theme.setIconStyle('painterly')
    expect(document.documentElement.dataset.ornaments).toBe('false')
    expect(document.documentElement.dataset.effects).toBe('low')
    expect(document.documentElement.dataset.iconStyle).toBe('painterly')
    theme.setIconStyle('etched')
    expect(document.documentElement.dataset.iconStyle).toBe('etched')
  })

  it('opens non-modal ThemePanel and switches skins live', async () => {
    const theme = useTheme()
    const wrapper = mount(ThemePanel, { global: { plugins: [i18n] } })
    expect(wrapper.find('[data-testid="live-theme-panel"]').exists()).toBe(false)

    theme.openThemePanel()
    await wrapper.vm.$nextTick()
    const panel = wrapper.find('[data-testid="live-theme-panel"]')
    expect(panel.exists()).toBe(true)
    expect(panel.attributes('aria-modal')).toBe('false')

    const cards = wrapper.findAll('.df-theme-panel__skin-card')
    expect(cards.length).toBe(4)
    await cards[1].trigger('click')
    expect(theme.skin.value).toBe('royal')
    expect(document.documentElement.dataset.skin).toBe('royal')
  })

  it('renders DiamondStepper and emits step selection when clickable', async () => {
    const wrapper = mount(DiamondStepper, {
      props: {
        steps: [
          { id: 'one', label: 'One' },
          { id: 'two', label: 'Two' },
          { id: 'three', label: 'Three' },
        ],
        activeIndex: 1,
        clickable: true,
      },
    })
    const buttons = wrapper.findAll('button')
    expect(buttons[1].attributes('aria-current')).toBe('step')
    await buttons[2].trigger('click')
    expect(wrapper.emitted('select')).toEqual([[2]])
  })

  it('renders unified EmptyState with title, hint and slot actions', () => {
    const wrapper = mount(EmptyState, {
      props: { title: 'Empty', hint: 'Nothing here' },
      slots: { actions: '<button>Create</button>' },
    })
    expect(wrapper.text()).toContain('Empty')
    expect(wrapper.text()).toContain('Nothing here')
    expect(wrapper.find('button').text()).toBe('Create')
  })

  it('preserves --df-bg-atmosphere-image in materials.css for both dark and light modes', () => {
    const css = readFileSync(resolve(process.cwd(), 'src/styles/materials.css'), 'utf-8')
    const darkBlock = css.match(/html\[data-ornaments="true"\]\s+body\s*\{[\s\S]*?\}/)?.[0] || ''
    const lightBlock = css.match(/html\[data-ornaments="true"\]\s+body\.light\s*\{[\s\S]*?\}/)?.[0] || ''
    expect(darkBlock).toContain('var(--df-bg-atmosphere-image)')
    expect(lightBlock).toContain('var(--df-bg-atmosphere-image)')
  })
})
