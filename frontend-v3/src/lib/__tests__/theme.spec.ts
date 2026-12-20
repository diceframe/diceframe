import { afterEach, describe, expect, it } from 'vitest'
import {
  applyPluginTheme,
  clearPluginTheme,
  setPluginThemesCatalog,
  setSkin,
  useThemeState,
} from '../theme'

describe('theme plugin CSS injection and cleanup', () => {
  afterEach(() => {
    clearPluginTheme()
    setPluginThemesCatalog([])
  })

  it('injects safe CSS custom properties and inline CSS, then cleans up on clear or skin switch', async () => {
    const state = useThemeState()
    setPluginThemesCatalog([
      {
        id: 'obsidian-gold',
        name: 'Obsidian Gold',
        tokens: {
          base: {
            '--accent': '#d4af37',
            '--unsafe': 'url(javascript:alert(1))',
          },
        },
        css: 'body { letter-spacing: 0.01em; }',
      },
    ])

    applyPluginTheme('obsidian-gold')
    await Promise.resolve()

    expect(state.pluginThemeId.value).toBe('obsidian-gold')
    expect(document.documentElement.style.getPropertyValue('--accent')).toBe('#d4af37')
    expect(document.documentElement.style.getPropertyValue('--unsafe')).toBe('')
    expect(document.querySelectorAll('style[data-df-plugin-theme="obsidian-gold"]').length).toBe(1)

    setSkin('royal')
    expect(state.pluginThemeId.value).toBe('')
    expect(document.documentElement.style.getPropertyValue('--accent')).toBe('')
    expect(document.querySelectorAll('style[data-df-plugin-theme]').length).toBe(0)
  })
})
