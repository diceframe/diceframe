import { beforeEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({
  api: vi.fn(),
  apiBlob: vi.fn(),
}))

vi.mock('../src/api/client', () => ({
  api: mocks.api,
  apiBlob: mocks.apiBlob,
}))

function blobResponse(text: string) {
  return {
    ok: true,
    text: async () => text,
    blob: async () => new Blob([text || 'x']),
  }
}

function deferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (reason?: unknown) => void
  const promise = new Promise<T>((res, rej) => { resolve = res; reject = rej })
  return { promise, resolve, reject }
}

function themeStyles(id?: string) {
  return Array.from(document.head.querySelectorAll<HTMLStyleElement>(
    id ? `style[data-df-plugin-theme="${id}"]` : 'style[data-df-plugin-theme]',
  ))
}

function layoutStyle() {
  return document.head.querySelector<HTMLStyleElement>('style[data-df-theme-layout]')
}

describe('useTheme v2/v3', () => {
  beforeEach(() => {
    vi.resetModules()
    mocks.api.mockReset()
    mocks.apiBlob.mockReset()
    localStorage.clear()
    window.location.hash = ''
    document.documentElement.removeAttribute('data-mode')
    document.documentElement.removeAttribute('data-skin')
    document.documentElement.removeAttribute('style')
    document.body.className = ''
    document.head.querySelectorAll('link[data-df-plugin-theme], style[data-df-plugin-theme], style[data-df-theme-layout]').forEach(node => node.remove())
    Object.defineProperty(URL, 'createObjectURL', { value: vi.fn((blob: Blob) => `blob:df-${blob.size}`), configurable: true })
    Object.defineProperty(URL, 'revokeObjectURL', { value: vi.fn(), configurable: true })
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
          revision: 'r1',
          tokens: { base: { '--hud-glow': '0 0 10px #35d0e8' } },
          styles: [
            'https://example.com/unsafe.css',
            '/plugins/assets/hud-pack/theme/hud.css',
          ],
          assets: [
            '/plugins/assets/hud-pack/theme/hud-grid.svg',
            '/plugins/assets/hud-pack/theme/hud.css',
          ],
        },
      ],
    })
    mocks.apiBlob.mockImplementation(async (path: string) => (
      blobResponse(path.endsWith('.css') ? 'body{background:url("./hud-grid.svg")}' : 'asset')
    ))

    const { useTheme } = await import('../src/composables/useTheme')
    const theme = useTheme()
    await theme.loadPluginThemes()
    theme.applyPluginTheme('hud-theme')

    expect(theme.pluginThemes.value.map(item => item.id)).toEqual(['hud-theme'])
    expect(document.documentElement.style.getPropertyValue('--hud-glow')).toBe('0 0 10px #35d0e8')
    await vi.waitFor(() => expect(themeStyles()).toHaveLength(1))
    expect(mocks.apiBlob).toHaveBeenCalledWith('/plugins/assets/hud-pack/theme/hud.css', expect.anything())
    expect(mocks.apiBlob).toHaveBeenCalledWith('/plugins/assets/hud-pack/theme/hud-grid.svg', expect.anything())
    expect(themeStyles()[0].textContent).toContain('blob:df-')
    expect(themeStyles()[0].textContent).not.toContain('https://example.com')

    theme.apply('light')
    await Promise.resolve()
    expect(themeStyles()).toHaveLength(1)

    theme.suspendPluginTheme()
    expect(themeStyles()).toHaveLength(0)

    theme.restorePluginTheme()
    await vi.waitFor(() => expect(themeStyles()).toHaveLength(1))

    theme.clearPluginTheme()
    expect(themeStyles()).toHaveLength(0)
    expect(document.documentElement.style.getPropertyValue('--hud-glow')).toBe('')
  })

  it('replaces undeclared, cross-package and external assets instead of fetching them', async () => {
    mocks.api.mockResolvedValue({
      ok: true,
      themes: [{
        schema_version: 3,
        id: 'hud-theme',
        name: 'HUD',
        plugin_id: 'hud-pack',
        revision: 'r1',
        styles: ['/plugins/assets/hud-pack/theme/hud.css'],
        assets: ['/plugins/assets/hud-pack/theme/hud.css'],
      }],
    })
    mocks.apiBlob.mockImplementation(async (path: string) => (
      blobResponse(path.endsWith('.css')
        ? 'a{background:url("./allowed.svg")}b{background:url("../other/x.svg")}'
          + 'c{background:url("/plugins/assets/other-pack/theme/x.svg")}'
          + 'd{background:url("https://evil.example/x.png")}'
        : 'asset')
    ))

    const { useTheme } = await import('../src/composables/useTheme')
    const theme = useTheme()
    await theme.loadPluginThemes()
    theme.applyPluginTheme('hud-theme')
    await vi.waitFor(() => expect(themeStyles()).toHaveLength(1))

    const calls = mocks.apiBlob.mock.calls.map(call => call[0])
    expect(calls).toEqual(['/plugins/assets/hud-pack/theme/hud.css'])
    const css = themeStyles()[0].textContent || ''
    expect(css).toContain('url("about:blank")')
    expect(css).not.toContain('other-pack')
    expect(css).not.toContain('evil.example')
  })

  it('does not mount a partial stylesheet and cancels it when suspended', async () => {
    const second = deferred<ReturnType<typeof blobResponse>>()
    mocks.apiBlob
      .mockImplementationOnce(async () => blobResponse('a{color:red}'))
      .mockImplementationOnce(() => second.promise)
    mocks.api.mockResolvedValue({
      ok: true,
      themes: [{
        schema_version: 3,
        id: 'two-style',
        name: 'Two',
        plugin_id: 'two-pack',
        revision: 'r1',
        styles: ['/plugins/assets/two-pack/theme/a.css', '/plugins/assets/two-pack/theme/b.css'],
        assets: [
          '/plugins/assets/two-pack/theme/a.css',
          '/plugins/assets/two-pack/theme/b.css',
        ],
      }],
    })

    const { useTheme } = await import('../src/composables/useTheme')
    const theme = useTheme()
    await theme.loadPluginThemes()
    theme.applyPluginTheme('two-style')
    await vi.waitFor(() => expect(mocks.apiBlob).toHaveBeenCalledTimes(2))
    expect(themeStyles()).toHaveLength(0)

    theme.suspendPluginTheme()
    second.resolve(blobResponse('b{color:blue}'))
    await new Promise(resolve => setTimeout(resolve, 0))
    expect(themeStyles()).toHaveLength(0)
  })

  it('invalidates a pending v3 load when switching to a token-only v2 theme', async () => {
    const pendingCss = deferred<ReturnType<typeof blobResponse>>()
    mocks.apiBlob.mockImplementationOnce(() => pendingCss.promise)
    mocks.api.mockResolvedValue({
      ok: true,
      themes: [
        {
          schema_version: 3,
          id: 'hud-theme',
          name: 'HUD',
          plugin_id: 'hud-pack',
          revision: 'r1',
          styles: ['/plugins/assets/hud-pack/theme/hud.css'],
          assets: ['/plugins/assets/hud-pack/theme/hud.css'],
        },
        {
          schema_version: 2,
          id: 'v2-theme',
          name: 'V2',
          plugin_id: 'v2-pack',
          tokens: { base: { '--df-accent': '#abcdef' } },
        },
      ],
    })

    const { useTheme } = await import('../src/composables/useTheme')
    const theme = useTheme()
    await theme.loadPluginThemes()
    theme.applyPluginTheme('hud-theme')
    await Promise.resolve()
    theme.applyPluginTheme('v2-theme')

    pendingCss.resolve(blobResponse('body{color:red}'))
    await new Promise(resolve => setTimeout(resolve, 0))

    expect(themeStyles('hud-theme')).toHaveLength(0)
    expect(document.documentElement.style.getPropertyValue('--df-accent')).toBe('#abcdef')
  })

  it('clears styles, copy and layout when the selection becomes empty', async () => {
    mocks.api.mockResolvedValue({
      ok: true,
      themes: [
        {
          schema_version: 3,
          id: 'hud-theme',
          name: 'HUD',
          plugin_id: 'hud-pack',
          revision: 'r1',
          styles: ['/plugins/assets/hud-pack/theme/hud.css'],
          assets: ['/plugins/assets/hud-pack/theme/hud.css'],
          copy: { en: { overviewTitle: 'Tactical Overview' } },
          layout: [{ region: 'overview.guide', hide: true }],
        },
      ],
    })
    mocks.apiBlob.mockImplementation(async () => blobResponse('body{color:red}'))
    const { i18n } = await import('../src/i18n')
    i18n.global.locale.value = 'en'
    const baseline = i18n.global.t('overviewTitle')

    const { useTheme } = await import('../src/composables/useTheme')
    const theme = useTheme()
    await theme.loadPluginThemes()
    theme.applyPluginTheme('hud-theme')
    await vi.waitFor(() => expect(themeStyles()).toHaveLength(1))
    expect(i18n.global.t('overviewTitle')).toBe('Tactical Overview')
    expect(layoutStyle()?.textContent).toContain('overview.guide')

    theme.applyPluginTheme(null)
    await new Promise(resolve => setTimeout(resolve, 0))

    expect(themeStyles()).toHaveLength(0)
    expect(layoutStyle()).toBeNull()
    expect(i18n.global.t('overviewTitle')).toBe(baseline)
  })

  it('keeps the public-page gate closed until a trusted context restores it', async () => {
    mocks.api.mockResolvedValue({
      ok: true,
      themes: [{
        schema_version: 3,
        id: 'hud-theme',
        name: 'HUD',
        plugin_id: 'hud-pack',
        revision: 'r1',
        styles: ['/plugins/assets/hud-pack/theme/hud.css'],
        assets: ['/plugins/assets/hud-pack/theme/hud.css'],
        tokens: { base: { '--hud-glow': '1px' }, light: { '--hud-glow': '2px' } },
        copy: { en: { overviewTitle: 'Tactical Overview' } },
      }],
    })
    mocks.apiBlob.mockImplementation(async () => blobResponse('body{color:red}'))

    const { useTheme } = await import('../src/composables/useTheme')
    const theme = useTheme()
    await theme.loadPluginThemes()
    theme.applyPluginTheme('hud-theme')
    await vi.waitFor(() => expect(themeStyles()).toHaveLength(1))

    theme.suspendPluginTheme()
    theme.apply('light')
    await new Promise(resolve => setTimeout(resolve, 0))
    expect(themeStyles()).toHaveLength(0)
    expect(document.documentElement.style.getPropertyValue('--hud-glow')).toBe('')

    theme.restorePluginTheme()
    await vi.waitFor(() => expect(themeStyles()).toHaveLength(1))
    expect(document.documentElement.style.getPropertyValue('--hud-glow')).toBe('2px')
  })

  it('starts suspended in trusted safe mode until the user picks a theme', async () => {
    window.location.hash = '#/overview?df_theme=safe'
    mocks.api.mockResolvedValue({
      ok: true,
      themes: [{
        schema_version: 3,
        id: 'hud-theme',
        name: 'HUD',
        plugin_id: 'hud-pack',
        revision: 'r1',
        tokens: { base: { '--hud-glow': '1px' } },
        copy: { en: { overviewTitle: 'Tactical Overview' } },
      }],
    })
    const { i18n } = await import('../src/i18n')
    i18n.global.locale.value = 'en'
    const baseline = i18n.global.t('overviewTitle')

    const { useTheme } = await import('../src/composables/useTheme')
    const theme = useTheme()
    await theme.loadPluginThemes()
    expect(document.documentElement.style.getPropertyValue('--hud-glow')).toBe('')
    expect(i18n.global.t('overviewTitle')).toBe(baseline)

    theme.applyPluginTheme('hud-theme')
    expect(document.documentElement.style.getPropertyValue('--hud-glow')).toBe('1px')
    expect(i18n.global.t('overviewTitle')).toBe('Tactical Overview')

    window.location.hash = '#/overview'
  })

  it('refetches a theme when the server revision changes', async () => {
    const themePayload = (revision: string) => ({
      ok: true,
      themes: [{
        schema_version: 3,
        id: 'hud-theme',
        name: 'HUD',
        plugin_id: 'hud-pack',
        revision,
        styles: ['/plugins/assets/hud-pack/theme/hud.css'],
        assets: ['/plugins/assets/hud-pack/theme/hud.css'],
      }],
    })
    mocks.api.mockResolvedValue(themePayload('r1'))
    mocks.apiBlob.mockImplementation(async () => blobResponse('body{color:red}'))

    const { useTheme } = await import('../src/composables/useTheme')
    const theme = useTheme()
    await theme.loadPluginThemes()
    theme.applyPluginTheme('hud-theme')
    await vi.waitFor(() => expect(themeStyles()).toHaveLength(1))
    expect(mocks.apiBlob).toHaveBeenCalledTimes(1)

    mocks.api.mockResolvedValue(themePayload('r2'))
    mocks.apiBlob.mockImplementation(async () => blobResponse('body{color:blue}'))
    await theme.loadPluginThemes()
    await vi.waitFor(() => expect(themeStyles()[0]?.textContent).toContain('blue'))
    expect(mocks.apiBlob).toHaveBeenCalledTimes(2)
  })

  it('resolves uppercase URL() references through the same allowlist', async () => {
    mocks.api.mockResolvedValue({
      ok: true,
      themes: [{
        schema_version: 3,
        id: 'hud-theme',
        name: 'HUD',
        plugin_id: 'hud-pack',
        revision: 'r1',
        styles: ['/plugins/assets/hud-pack/theme/hud.css'],
        assets: [
          '/plugins/assets/hud-pack/theme/hud.css',
          '/plugins/assets/hud-pack/theme/grid.svg',
        ],
      }],
    })
    mocks.apiBlob.mockImplementation(async (path: string) => (
      blobResponse(path.endsWith('.css') ? 'A{background:URL("./grid.svg")}' : 'asset')
    ))

    const { useTheme } = await import('../src/composables/useTheme')
    const theme = useTheme()
    await theme.loadPluginThemes()
    theme.applyPluginTheme('hud-theme')
    await vi.waitFor(() => expect(themeStyles()).toHaveLength(1))

    expect(mocks.apiBlob).toHaveBeenCalledWith('/plugins/assets/hud-pack/theme/grid.svg', expect.anything())
    expect(themeStyles()[0].textContent).toContain('blob:')
    expect(themeStyles()[0].textContent).not.toContain('./grid.svg')
  })

  it('ignores an older directory response that resolves after a newer one', async () => {
    const first = deferred<{ ok: boolean; themes: unknown[] }>()
    const second = deferred<{ ok: boolean; themes: unknown[] }>()
    mocks.api
      .mockImplementationOnce(() => first.promise)
      .mockImplementationOnce(() => second.promise)

    const { useTheme } = await import('../src/composables/useTheme')
    const theme = useTheme()
    const older = theme.loadPluginThemes()
    const newer = theme.loadPluginThemes()

    second.resolve({
      ok: true,
      themes: [{ schema_version: 2, id: 'new-theme', name: 'New', plugin_id: 'p2', tokens: { base: {} } }],
    })
    await newer
    first.resolve({
      ok: true,
      themes: [{ schema_version: 2, id: 'old-theme', name: 'Old', plugin_id: 'p1', tokens: { base: {} } }],
    })
    await older
    await new Promise(resolve => setTimeout(resolve, 0))

    expect(theme.pluginThemes.value.map(item => item.id)).toEqual(['new-theme'])
  })

  it('keeps the built-in theme and reports a diagnostic when a v3 stylesheet fails', async () => {
    mocks.api.mockResolvedValue({
      ok: true,
      themes: [{
        schema_version: 3,
        id: 'hud-theme',
        name: 'HUD',
        plugin_id: 'hud-pack',
        revision: 'r1',
        styles: ['/plugins/assets/hud-pack/theme/hud.css'],
        assets: ['/plugins/assets/hud-pack/theme/hud.css'],
        tokens: { base: { '--hud-glow': '1px' } },
        copy: { en: { overviewTitle: 'Tactical Overview' } },
        layout: [{ region: 'overview.guide', hide: true }],
      }],
    })
    mocks.apiBlob.mockRejectedValue(new Error('offline'))

    const { i18n } = await import('../src/i18n')
    i18n.global.locale.value = 'en'
    const baseline = i18n.global.t('overviewTitle')
    const { useTheme } = await import('../src/composables/useTheme')
    const theme = useTheme()
    await theme.loadPluginThemes()
    theme.applyPluginTheme('hud-theme')
    await vi.waitFor(() => expect(theme.pluginThemeError.value).toBe('pluginThemeLoadFailed'))

    expect(themeStyles()).toHaveLength(0)
    expect(layoutStyle()).toBeNull()
    expect(document.documentElement.style.getPropertyValue('--hud-glow')).toBe('')
    expect(i18n.global.t('overviewTitle')).toBe(baseline)
  })

  it('applies the first theme contributed by a plugin', async () => {
    mocks.api.mockResolvedValue({
      ok: true,
      themes: [
        {
          schema_version: 3,
          id: 'hud-theme',
          name: 'HUD',
          plugin_id: 'hud-pack',
        },
      ],
    })
    const { useTheme } = await import('../src/composables/useTheme')
    const theme = useTheme()
    const applied = await theme.applyThemesFromPlugin('hud-pack')
    expect(applied?.id).toBe('hud-theme')
    expect(theme.pluginThemeId.value).toBe('hud-theme')
    expect(localStorage.getItem('diceframe_plugin_theme_v2')).toBe('hud-theme')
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
          revision: 'r1',
          copy: { en: { overviewTitle: 'Tactical Overview', ok: 'Approve' } },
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
    const baselineOk = i18n.global.t('ok')

    const { useTheme } = await import('../src/composables/useTheme')
    const theme = useTheme()
    await theme.loadPluginThemes()
    theme.applyPluginTheme('hud-theme')

    expect(i18n.global.t('overviewTitle')).toBe('Tactical Overview')
    expect(i18n.global.t('ok')).toBe(baselineOk)
    const layout = layoutStyle()
    expect(layout?.textContent).toContain('[data-df-theme-region="overview.guide"]{display:none!important}')
    expect(layout?.textContent).toContain('[data-df-theme-region="overview.stats"]{order:1!important}')
    expect(layout?.textContent).toContain('.overview-main{display:flex;flex-direction:column}')
    expect(layout?.textContent).not.toContain('play.sidebar')

    theme.clearPluginTheme()
    expect(i18n.global.t('overviewTitle')).toBe(baseline)
    expect(layoutStyle()).toBeNull()
  })

  it('never hides core overview regions even if a theme declares it', async () => {
    const { buildThemeLayoutCss } = await import('../src/composables/themeLayout')

    const css = buildThemeLayoutCss([
      { region: 'overview.hero', hide: true },
      { region: 'overview.library', hide: true },
      { region: 'overview.guide', hide: true },
      { region: 'overview.hero', order: 999 },
    ])

    expect(css).not.toContain('overview.hero"]{display:none')
    expect(css).not.toContain('overview.library"]{display:none')
    expect(css).toContain('overview.guide"]{display:none!important}')
    expect(css).toContain('overview.hero"]{order:100!important}')
  })
  it('resolves uppercase URL() references through the same allowlist', async () => {
    mocks.api.mockResolvedValue({
      ok: true,
      themes: [{
        schema_version: 3,
        id: 'hud-theme',
        name: 'HUD',
        plugin_id: 'hud-pack',
        revision: 'r1',
        styles: ['/plugins/assets/hud-pack/theme/hud.css'],
        assets: [
          '/plugins/assets/hud-pack/theme/hud.css',
          '/plugins/assets/hud-pack/theme/grid.svg',
        ],
      }],
    })
    mocks.apiBlob.mockImplementation(async (path: string) => (
      blobResponse(path.endsWith('.css') ? 'A{background:URL("./grid.svg")}' : 'asset')
    ))

    const { useTheme } = await import('../src/composables/useTheme')
    const theme = useTheme()
    await theme.loadPluginThemes()
    theme.applyPluginTheme('hud-theme')
    await vi.waitFor(() => expect(themeStyles()).toHaveLength(1))

    expect(mocks.apiBlob).toHaveBeenCalledWith('/plugins/assets/hud-pack/theme/grid.svg', expect.anything())
    expect(themeStyles()[0].textContent).toContain('blob:')
    expect(themeStyles()[0].textContent).not.toContain('./grid.svg')
  })

  it('ignores an older directory response that resolves after a newer one', async () => {
    const first = deferred<{ ok: boolean; themes: unknown[] }>()
    const second = deferred<{ ok: boolean; themes: unknown[] }>()
    mocks.api
      .mockImplementationOnce(() => first.promise)
      .mockImplementationOnce(() => second.promise)

    const { useTheme } = await import('../src/composables/useTheme')
    const theme = useTheme()
    const older = theme.loadPluginThemes()
    const newer = theme.loadPluginThemes()

    second.resolve({
      ok: true,
      themes: [{ schema_version: 2, id: 'new-theme', name: 'New', plugin_id: 'p2', tokens: { base: {} } }],
    })
    await newer
    first.resolve({
      ok: true,
      themes: [{ schema_version: 2, id: 'old-theme', name: 'Old', plugin_id: 'p1', tokens: { base: {} } }],
    })
    await older
    await new Promise(resolve => setTimeout(resolve, 0))

    expect(theme.pluginThemes.value.map(item => item.id)).toEqual(['new-theme'])
  })
  it('does not auto-apply a theme from a directory request that went stale', async () => {
    const pending = deferred<{ ok: boolean; themes: unknown[] }>()
    mocks.api.mockImplementationOnce(() => pending.promise)
    const { useTheme } = await import('../src/composables/useTheme')
    const theme = useTheme()
    const auto = theme.applyThemesFromPlugin('hud-pack')

    theme.suspendPluginTheme()
    pending.resolve({
      ok: true,
      themes: [{ schema_version: 2, id: 'hud-theme', name: 'HUD', plugin_id: 'hud-pack', tokens: { base: {} } }],
    })

    await expect(auto).resolves.toBeNull()
    expect(theme.pluginThemeId.value).toBe('')
    expect(theme.pluginThemes.value).toEqual([])
  })

  it('does not overwrite a selection the user made while the enable request was waiting', async () => {
    const pending = deferred<{ ok: boolean; themes: unknown[] }>()
    mocks.api.mockImplementationOnce(() => pending.promise)
    const { useTheme } = await import('../src/composables/useTheme')
    const theme = useTheme()
    const auto = theme.applyThemesFromPlugin('hud-pack')

    theme.applyPluginTheme('user-theme')
    pending.resolve({
      ok: true,
      themes: [{ schema_version: 2, id: 'hud-theme', name: 'HUD', plugin_id: 'hud-pack', tokens: { base: {} } }],
    })

    await expect(auto).resolves.toBeNull()
    expect(theme.pluginThemeId.value).toBe('user-theme')
  })

  it('treats a failed directory refresh as best-effort, not an applied theme', async () => {
    mocks.api.mockRejectedValueOnce(new Error('offline'))
    const { useTheme } = await import('../src/composables/useTheme')
    const theme = useTheme()

    await expect(theme.applyThemesFromPlugin('hud-pack')).resolves.toBeNull()
    expect(theme.pluginThemeId.value).toBe('')
  })
})
