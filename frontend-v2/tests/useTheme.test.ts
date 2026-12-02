import { beforeEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({
  api: vi.fn(),
  apiBlob: vi.fn(),
}))

vi.mock('../src/api/client', () => ({
  api: mocks.api,
  apiBlob: mocks.apiBlob,
}))

describe('useTheme v2', () => {
  beforeEach(() => {
    vi.resetModules()
    mocks.api.mockReset()
    mocks.apiBlob.mockReset()
    localStorage.clear()
    document.documentElement.removeAttribute('data-mode')
    document.documentElement.removeAttribute('data-skin')
    document.documentElement.removeAttribute('style')
    document.body.className = ''
    document.head.querySelectorAll('link[data-df-plugin-theme], style[data-df-plugin-theme], style[data-df-theme-layout]').forEach(node => node.remove())
  })

  it('initializes the v2 mode and built-in skin attributes', async () => {
    const { DEFAULT_THEME_MODE, DEFAULT_THEME_SKIN, useTheme } = await import('../src/composables/useTheme')
    const theme = useTheme()

    expect(DEFAULT_THEME_MODE).toBe('dark')
    expect(DEFAULT_THEME_SKIN).toBe('midnight')
    expect(theme.current.value).toBe(DEFAULT_THEME_MODE)
    expect(theme.skin.value).toBe(DEFAULT_THEME_SKIN)
    expect(document.documentElement.dataset.mode).toBe('dark')
    expect(document.documentElement.dataset.skin).toBe('midnight')

    theme.applySkin('jade')
    theme.apply('light')

    expect(document.documentElement.dataset.skin).toBe('jade')
    expect(document.documentElement.dataset.mode).toBe('light')
    expect(document.body.classList.contains('light')).toBe(true)
    expect(localStorage.getItem('diceframe_skin_v2')).toBe('jade')
  })

  it('loads only v2 plugin themes and reapplies mode-specific tokens', async () => {
    mocks.api.mockResolvedValue({
      ok: true,
      themes: [
        {
          schema_version: 2,
          id: 'v2-theme',
          name: 'V2',
          plugin_id: 'theme-pack',
          tokens: {
            base: {
              '--df-accent': '#abcdef',
              '--df-bg-scene-image': 'url(https://example.com/unsafe.jpg)',
            },
            dark: { '--df-canvas': '#010203' },
            light: { '--df-canvas': '#fafafa' },
          },
        },
        {
          schema_version: 1,
          id: 'legacy-theme',
          name: 'Legacy',
          plugin_id: 'old-pack',
          tokens: { base: { '--gold': '#fff' } },
        },
      ],
    })

    const { useTheme } = await import('../src/composables/useTheme')
    const theme = useTheme()
    await theme.loadPluginThemes()
    theme.applyPluginTheme('v2-theme')

    expect(theme.pluginThemes.value.map(item => item.id)).toEqual(['v2-theme'])
    expect(document.documentElement.style.getPropertyValue('--df-accent')).toBe('#abcdef')
    expect(document.documentElement.style.getPropertyValue('--df-canvas')).toBe('#010203')
    expect(document.documentElement.style.getPropertyValue('--df-bg-scene-image')).toBe('')

    theme.apply('light')
    expect(document.documentElement.style.getPropertyValue('--df-canvas')).toBe('#fafafa')

    theme.suspendPluginTheme()
    expect(document.documentElement.style.getPropertyValue('--df-accent')).toBe('')
    expect(document.documentElement.style.getPropertyValue('--df-canvas')).toBe('')

    theme.restorePluginTheme()
    expect(document.documentElement.style.getPropertyValue('--df-accent')).toBe('#abcdef')
    expect(document.documentElement.style.getPropertyValue('--df-canvas')).toBe('#fafafa')

    theme.clearPluginTheme()
    expect(document.documentElement.style.getPropertyValue('--df-accent')).toBe('')
    expect(document.documentElement.style.getPropertyValue('--df-canvas')).toBe('')
  })

  it('fetches v3 styles with auth, rewrites relative assets, and applies custom properties', async () => {
    mocks.api.mockResolvedValue({
      ok: true,
      themes: [
        {
          schema_version: 3,
          id: 'hud-theme',
          name: 'HUD',
          plugin_id: 'hud-pack',
          tokens: { base: { '--hud-glow': '0 0 10px #35d0e8' } },
          styles: [
            'https://example.com/unsafe.css',
            '/plugins/assets/hud-pack/theme/hud.css',
          ],
        },
      ],
    })
    mocks.apiBlob.mockImplementation(async (path: string) => ({
      ok: true,
      text: async () => (path.endsWith('.css') ? 'body{background:url("./hud-grid.svg")}' : ''),
      blob: async () => new Blob(['asset']),
    }))
    const createObjectUrl = vi.fn(() => 'blob:df-theme-asset')
    Object.defineProperty(URL, 'createObjectURL', { value: createObjectUrl, configurable: true })
    Object.defineProperty(URL, 'revokeObjectURL', { value: vi.fn(), configurable: true })

    const { useTheme } = await import('../src/composables/useTheme')
    const theme = useTheme()
    await theme.loadPluginThemes()
    theme.applyPluginTheme('hud-theme')

    const styles = () => Array.from(document.head.querySelectorAll<HTMLStyleElement>('style[data-df-plugin-theme="hud-theme"]'))
    expect(theme.pluginThemes.value.map(item => item.id)).toEqual(['hud-theme'])
    expect(document.documentElement.style.getPropertyValue('--hud-glow')).toBe('0 0 10px #35d0e8')
    await vi.waitFor(() => expect(styles()).toHaveLength(1))
    expect(mocks.apiBlob).toHaveBeenCalledWith('/plugins/assets/hud-pack/theme/hud.css')
    expect(mocks.apiBlob).toHaveBeenCalledWith('/plugins/assets/hud-pack/theme/hud-grid.svg')
    expect(styles()[0].textContent).toContain('blob:df-theme-asset')

    theme.apply('light')
    await Promise.resolve()
    expect(styles()).toHaveLength(1)

    theme.suspendPluginTheme()
    expect(styles()).toHaveLength(0)

    theme.restorePluginTheme()
    await vi.waitFor(() => expect(styles()).toHaveLength(1))

    theme.clearPluginTheme()
    expect(styles()).toHaveLength(0)
    expect(document.documentElement.style.getPropertyValue('--hud-glow')).toBe('')
  })

  it('applies declarative copy and whitelisted layout, then restores them', async () => {
    mocks.api.mockResolvedValue({
      ok: true,
      themes: [
        {
          schema_version: 3,
          id: 'hud-theme',
          name: 'HUD',
          plugin_id: 'hud-pack',
          copy: { en: { overviewTitle: 'Tactical Overview' } },
          layout: [
            { region: 'overview.guide', hide: true },
            { region: 'overview.stats', order: 1 },
            { region: 'play.sidebar', hide: true },
          ],
        },
      ],
    })
    const { i18n } = await import('../src/i18n')
    i18n.global.locale.value = 'en'
    const baseline = i18n.global.t('overviewTitle')

    const { useTheme } = await import('../src/composables/useTheme')
    const theme = useTheme()
    await theme.loadPluginThemes()
    theme.applyPluginTheme('hud-theme')

    expect(i18n.global.t('overviewTitle')).toBe('Tactical Overview')
    const layout = () => document.head.querySelector<HTMLStyleElement>('style[data-df-theme-layout]')
    expect(layout()?.textContent).toContain('[data-df-theme-region="overview.guide"]{display:none!important}')
    expect(layout()?.textContent).toContain('[data-df-theme-region="overview.stats"]{order:1!important}')
    expect(layout()?.textContent).toContain('.overview-main{display:flex;flex-direction:column}')
    expect(layout()?.textContent).not.toContain('play.sidebar')

    theme.clearPluginTheme()
    expect(i18n.global.t('overviewTitle')).toBe(baseline)
    expect(layout()).toBeNull()
  })
})
