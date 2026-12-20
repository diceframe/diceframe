import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  applyPluginTheme,
  clearPluginTheme,
  isV3CompatibleTheme,
  setPluginThemesCatalog,
  setSkin,
  useThemeState,
} from '../theme'

describe('theme plugin CSS injection, V3 compatibility gate, and cleanup', () => {
  afterEach(() => {
    clearPluginTheme()
    setPluginThemesCatalog([])
    vi.restoreAllMocks()
  })

  it('recognizes only explicit V3 themes (target_ui=v3 or schema_version>=4) as V3-compatible', () => {
    expect(isV3CompatibleTheme({ id: 'legacy-2', schema_version: 2 })).toBe(false)
    expect(isV3CompatibleTheme({ id: 'legacy-3', schema_version: 3 })).toBe(false)
    expect(isV3CompatibleTheme({ id: 'explicit-v2', schema_version: 4, target_ui: 'v2' })).toBe(false)
    expect(isV3CompatibleTheme({ id: 'v3-flagged', schema_version: 3, target_ui: 'v3' })).toBe(true)
    expect(isV3CompatibleTheme({ id: 'v4-theme', schema_version: 4 })).toBe(true)
  })

  it('rejects legacy V2 themes and never injects their tokens or styles in V3', async () => {
    const state = useThemeState()
    setPluginThemesCatalog([
      {
        id: 'old-v2-theme',
        name: 'Old V2 Theme',
        schema_version: 3,
        target_ui: 'v2',
        tokens: { base: { '--accent': '#ff0000' } },
        css: 'body { background: red; }',
      },
    ])

    applyPluginTheme('old-v2-theme')
    await Promise.resolve()

    expect(state.pluginThemeId.value).toBe('')
    expect(state.pluginThemeError.value).toBe('pluginThemeV2Incompatible')
    expect(document.documentElement.style.getPropertyValue('--accent')).toBe('')
    expect(document.querySelectorAll('style[data-df-plugin-theme]').length).toBe(0)
  })

  it('injects safe CSS custom properties, inline CSS, and normalized backend style URLs for V3 themes', async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      text: async () => ':root { --v3-sheet-applied: 1; }',
    })
    vi.stubGlobal('fetch', fetchMock)

    const state = useThemeState()
    setPluginThemesCatalog([
      {
        id: 'obsidian-gold',
        name: 'Obsidian Gold',
        schema_version: 4,
        target_ui: 'v3',
        tokens: {
          base: {
            '--accent': '#d4af37',
            '--unsafe': 'url(javascript:alert(1))',
          },
        },
        css: 'body { letter-spacing: 0.01em; }',
        styles: ['/plugins/assets/obsidian-gold/theme/v3.css'],
      },
    ])

    applyPluginTheme('obsidian-gold')
    await new Promise(resolve => setTimeout(resolve, 0))

    expect(fetchMock).toHaveBeenCalledWith('/api/plugins/assets/obsidian-gold/theme/v3.css')
    expect(state.pluginThemeId.value).toBe('obsidian-gold')
    expect(document.documentElement.style.getPropertyValue('--accent')).toBe('#d4af37')
    expect(document.documentElement.style.getPropertyValue('--unsafe')).toBe('')
    expect(document.querySelectorAll('style[data-df-plugin-theme="obsidian-gold"]').length).toBe(2)

    setSkin('royal')
    expect(state.pluginThemeId.value).toBe('')
    expect(document.documentElement.style.getPropertyValue('--accent')).toBe('')
    expect(document.querySelectorAll('style[data-df-plugin-theme]').length).toBe(0)
  })
})
