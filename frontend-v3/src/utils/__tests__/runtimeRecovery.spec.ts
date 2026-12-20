import { describe, expect, it, vi } from 'vitest'
import {
  detectMissingStyles,
  installRuntimeRecovery,
  installViewportHeightSync,
  isStaleRuntimeAssetError,
  reserveRuntimeReload,
  syncViewportHeight,
} from '../runtimeRecovery'

describe('runtimeRecovery', () => {
  it('identifies stale dynamic import and CSS preload errors', () => {
    expect(isStaleRuntimeAssetError(new Error('Failed to fetch dynamically imported module: /assets/Foo.js'))).toBe(true)
    expect(isStaleRuntimeAssetError(new Error('ChunkLoadError: Loading chunk 12 failed'))).toBe(true)
    expect(isStaleRuntimeAssetError(new Error('Unable to preload CSS for /assets/Bar.css'))).toBe(true)
    expect(isStaleRuntimeAssetError('Importing a module script failed')).toBe(true)
    expect(isStaleRuntimeAssetError(new Error('Network timeout'))).toBe(false)
    expect(isStaleRuntimeAssetError(null)).toBe(false)
  })

  it('enforces reload cooldown and fails safe when storage throws', () => {
    const store = new Map<string, string>()
    const storage = {
      getItem: (k: string) => store.get(k) ?? null,
      setItem: (k: string, v: string) => { store.set(k, v) },
    }
    expect(reserveRuntimeReload(storage, 1000, 30_000)).toBe(true)
    expect(reserveRuntimeReload(storage, 10_000, 30_000)).toBe(false)
    expect(reserveRuntimeReload(storage, 31_000, 30_000)).toBe(true)

    const brokenStorage = {
      getItem: () => { throw new Error('denied') },
      setItem: () => { throw new Error('denied') },
    }
    expect(reserveRuntimeReload(brokenStorage, 1000)).toBe(false)
  })

  it('detects missing main stylesheet conservatively', () => {
    const makeDoc = (opts: { readyState: string; hasApp: boolean; href?: string; sheet?: object | null }) => ({
      readyState: opts.readyState,
      getElementById: (id: string) => (id === 'app' && opts.hasApp ? {} : null),
      querySelectorAll: () => (opts.href
        ? [{ getAttribute: () => opts.href, sheet: opts.sheet ?? null }]
        : []),
    }) as unknown as Document

    expect(detectMissingStyles(makeDoc({ readyState: 'loading', hasApp: true, href: '/assets/index-abc.css', sheet: null }))).toBe(false)
    expect(detectMissingStyles(makeDoc({ readyState: 'complete', hasApp: false, href: '/assets/index-abc.css', sheet: null }))).toBe(false)
    expect(detectMissingStyles(makeDoc({ readyState: 'complete', hasApp: true, href: '/assets/other.css', sheet: null }))).toBe(false)
    expect(detectMissingStyles(makeDoc({ readyState: 'complete', hasApp: true, href: '/assets/index-abc.css', sheet: {} }))).toBe(false)
    expect(detectMissingStyles(makeDoc({ readyState: 'complete', hasApp: true, href: '/assets/index-abc.css', sheet: null }))).toBe(true)
  })

  it('installs preload and router recovery handlers and cleans up on uninstall', () => {
    const listeners = new Map<string, Set<EventListener>>()
    const win = {
      addEventListener: (type: string, fn: EventListener) => {
        if (!listeners.has(type)) listeners.set(type, new Set())
        listeners.get(type)!.add(fn)
      },
      removeEventListener: (type: string, fn: EventListener) => {
        listeners.get(type)?.delete(fn)
      },
    }
    const captured: { fn: ((err: unknown) => void) | null } = { fn: null }
    const router = {
      onError: (fn: (err: unknown) => void) => {
        captured.fn = fn
        return () => { captured.fn = null }
      },
    }
    const store = new Map<string, string>()
    const storage = {
      getItem: (k: string) => store.get(k) ?? null,
      setItem: (k: string, v: string) => { store.set(k, v) },
    }
    const reload = vi.fn()
    let nowVal = 100_000
    const doc = {
      readyState: 'complete',
      getElementById: () => ({}),
      querySelectorAll: () => [],
    } as unknown as Document

    const uninstall = installRuntimeRecovery(router as never, {
      win: win as unknown as Window,
      doc,
      storage,
      now: () => nowVal,
      reload,
    })

    // Non-stale router error should not reload
    captured.fn?.(new Error('Normal app error'))
    expect(reload).not.toHaveBeenCalled()

    // Stale chunk error reloads once
    captured.fn?.(new Error('Failed to fetch dynamically imported module'))
    expect(reload).toHaveBeenCalledTimes(1)

    // Preload error within cooldown does not reload
    const evt1 = { preventDefault: vi.fn() } as unknown as Event
    listeners.get('vite:preloadError')?.forEach(fn => fn(evt1))
    expect(reload).toHaveBeenCalledTimes(1)
    expect(evt1.preventDefault).not.toHaveBeenCalled()

    // Preload error after cooldown reloads and prevents default
    nowVal += 40_000
    const evt2 = { preventDefault: vi.fn() } as unknown as Event
    listeners.get('vite:preloadError')?.forEach(fn => fn(evt2))
    expect(reload).toHaveBeenCalledTimes(2)
    expect(evt2.preventDefault).toHaveBeenCalledTimes(1)

    // Uninstall removes listeners
    uninstall()
    expect(listeners.get('vite:preloadError')?.size ?? 0).toBe(0)
    expect(captured.fn).toBeNull()
  })

  it('syncs --app-h viewport height and unregisters listeners on cleanup', () => {
    const props = new Map<string, string>()
    const doc = {
      documentElement: {
        style: { setProperty: (k: string, v: string) => { props.set(k, v) } },
      },
    } as unknown as Document

    const winListeners = new Map<string, Set<EventListener>>()
    const vpListeners = new Map<string, Set<EventListener>>()
    const vp = {
      height: 742,
      addEventListener: (t: string, fn: EventListener) => {
        if (!vpListeners.has(t)) vpListeners.set(t, new Set())
        vpListeners.get(t)!.add(fn)
      },
      removeEventListener: (t: string, fn: EventListener) => {
        vpListeners.get(t)?.delete(fn)
      },
    }
    const win = {
      innerHeight: 800,
      visualViewport: vp,
      addEventListener: (t: string, fn: EventListener) => {
        if (!winListeners.has(t)) winListeners.set(t, new Set())
        winListeners.get(t)!.add(fn)
      },
      removeEventListener: (t: string, fn: EventListener) => {
        winListeners.get(t)?.delete(fn)
      },
    }

    const cleanup = installViewportHeightSync(win as never, doc)
    expect(props.get('--app-h')).toBe('742px')

    vp.height = 610
    vpListeners.get('resize')?.forEach(fn => fn(new Event('resize')))
    expect(props.get('--app-h')).toBe('610px')

    cleanup()
    expect(winListeners.get('resize')?.size ?? 0).toBe(0)
    expect(vpListeners.get('resize')?.size ?? 0).toBe(0)
    expect(vpListeners.get('scroll')?.size ?? 0).toBe(0)

    // Falls back to innerHeight when visualViewport is absent
    expect(syncViewportHeight({ innerHeight: 900, visualViewport: null }, doc)).toBe(900)
    expect(props.get('--app-h')).toBe('900px')
  })
})
