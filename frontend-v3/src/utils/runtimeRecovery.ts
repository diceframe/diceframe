import type { Router } from 'vue-router'

const RUNTIME_RELOAD_KEY = 'diceframe_runtime_reload_at'
const RUNTIME_RELOAD_COOLDOWN_MS = 30_000

export interface RuntimeRecoveryOptions {
  storage?: Pick<Storage, 'getItem' | 'setItem'>
  now?: () => number
  reload?: () => void
  win?: Pick<Window, 'addEventListener' | 'removeEventListener'>
  doc?: Document
}

export function isStaleRuntimeAssetError(error: unknown): boolean {
  const message = error instanceof Error ? error.message : String(error || '')
  return /(?:Failed to fetch dynamically imported module|Importing a module script failed|error loading dynamically imported module|ChunkLoadError|Loading chunk .+ failed|Unable to preload CSS)/iu.test(message)
}

/**
 * Detect whether the main Vite stylesheet failed to attach (observed occasionally
 * in WebView2 installs where index-*.css returns 200 but link.sheet stays null).
 * Conservative check: only triggers once document.readyState === 'complete',
 * #app exists, and a main index-*.css link exists with sheet === null.
 */
export function detectMissingStyles(doc: Document | undefined = typeof document !== 'undefined' ? document : undefined): boolean {
  if (!doc) return false
  try {
    if (doc.readyState !== 'complete') return false
    if (!doc.getElementById('app')) return false

    const mainLink = Array.from(doc.querySelectorAll<HTMLLinkElement>('link[rel="stylesheet"]'))
      .find(link => /\/index-[^/]*\.css/i.test(link.getAttribute('href') || ''))
    if (!mainLink) return false
    return mainLink.sheet === null
  } catch (error) {
    console.warn('[DiceFrame] Could not detect stylesheet status:', error)
    return false
  }
}

export function reserveRuntimeReload(
  storage: Pick<Storage, 'getItem' | 'setItem'>,
  now = Date.now(),
  cooldownMs = RUNTIME_RELOAD_COOLDOWN_MS,
): boolean {
  try {
    const previous = Number(storage.getItem(RUNTIME_RELOAD_KEY) || 0)
    if (Number.isFinite(previous) && previous > 0 && now - previous < cooldownMs) return false
    storage.setItem(RUNTIME_RELOAD_KEY, String(now))
    return true
  } catch {
    // Without persistent per-tab state an automatic reload could loop forever.
    return false
  }
}

export function installRuntimeRecovery(
  router: Pick<Router, 'onError'>,
  options: RuntimeRecoveryOptions = {},
): () => void {
  const win = options.win ?? window
  const doc = options.doc ?? document
  const storage = options.storage ?? window.sessionStorage
  const now = options.now ?? Date.now
  const reload = options.reload ?? (() => window.location.reload())

  const recover = (): boolean => {
    if (!reserveRuntimeReload(storage, now())) return false
    reload()
    return true
  }
  const onPreloadError = (event: Event) => {
    if (recover()) event.preventDefault()
  }
  win.addEventListener('vite:preloadError', onPreloadError)
  const removeRouterError = router.onError((error) => {
    if (isStaleRuntimeAssetError(error)) recover()
  })

  const checkStylesOnLoad = () => {
    if (detectMissingStyles(doc)) {
      console.warn('[DiceFrame] Main stylesheet not applied; attempting a reload to recover')
      recover()
    }
  }
  if (doc.readyState === 'complete') {
    checkStylesOnLoad()
  } else {
    win.addEventListener('load', checkStylesOnLoad, { once: true })
  }

  return () => {
    win.removeEventListener('vite:preloadError', onPreloadError)
    win.removeEventListener('load', checkStylesOnLoad)
    removeRouterError()
  }
}

export interface ViewportHeightTarget {
  innerHeight: number
  visualViewport?: Pick<VisualViewport, 'height' | 'addEventListener' | 'removeEventListener'> | null
  addEventListener: Window['addEventListener']
  removeEventListener: Window['removeEventListener']
}

/**
 * Sync the real visible viewport height to the `--app-h` CSS custom property.
 * Certain embedded WebViews / mobile shells do not update `100dvh` when toolbars
 * slide in or out; updating `--app-h` keeps full-height layouts aligned.
 */
export function syncViewportHeight(
  win: Pick<ViewportHeightTarget, 'innerHeight' | 'visualViewport'> | undefined = typeof window !== 'undefined' ? window : undefined,
  doc: Document | undefined = typeof document !== 'undefined' ? document : undefined,
): number {
  if (!win || !doc) return 0
  const height = win.visualViewport?.height || win.innerHeight
  if (Number.isFinite(height) && height > 0) {
    doc.documentElement.style.setProperty('--app-h', `${height}px`)
  }
  return height
}

export function installViewportHeightSync(
  win: ViewportHeightTarget | undefined = typeof window !== 'undefined' ? window : undefined,
  doc: Document | undefined = typeof document !== 'undefined' ? document : undefined,
): () => void {
  if (!win || !doc) return () => {}
  const sync = () => {
    syncViewportHeight(win, doc)
  }
  sync()
  win.addEventListener('resize', sync)
  win.visualViewport?.addEventListener('resize', sync)
  win.visualViewport?.addEventListener('scroll', sync)
  return () => {
    win.removeEventListener('resize', sync)
    win.visualViewport?.removeEventListener('resize', sync)
    win.visualViewport?.removeEventListener('scroll', sync)
  }
}
