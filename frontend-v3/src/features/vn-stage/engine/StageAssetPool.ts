import type { StagePixiModule, StageTextureLike } from './types'

interface PoolEntry {
  texture: StageTextureLike
  refCount: number
}

/**
 * Reference-counted texture cache preventing duplicate decoding and GPU memory leaks
 * across rapid background dissolves and character expression swaps.
 */
export class StageAssetPool {
  private readonly pixi: StagePixiModule
  private readonly entries = new Map<string, PoolEntry>()
  private readonly inflight = new Map<string, Promise<StageTextureLike>>()
  private readonly pendingRefs = new Map<string, number>()
  private disposed = false

  constructor(pixi: StagePixiModule) {
    this.pixi = pixi
  }

  async acquireTexture(url: string): Promise<StageTextureLike> {
    if (this.disposed) {
      throw new Error('StageAssetPool has been cleared')
    }
    const normalized = url.trim()
    if (!normalized) {
      throw new Error('Texture URL is required')
    }

    const existing = this.entries.get(normalized)
    if (existing && !existing.texture.destroyed) {
      existing.refCount += 1
      return existing.texture
    }

    this.pendingRefs.set(normalized, (this.pendingRefs.get(normalized) ?? 0) + 1)

    let request = this.inflight.get(normalized)
    if (!request) {
      request = this.loadTexture(normalized)
        .then((texture) => {
          this.inflight.delete(normalized)
          const refs = this.pendingRefs.get(normalized) ?? 0
          this.pendingRefs.delete(normalized)
          if (this.disposed || refs <= 0) {
            this.disposeTexture(normalized, texture)
            return texture
          }
          const current = this.entries.get(normalized)
          if (current && !current.texture.destroyed) {
            current.refCount += refs
            return current.texture
          }
          this.entries.set(normalized, { texture, refCount: refs })
          return texture
        })
        .catch((err) => {
          this.inflight.delete(normalized)
          this.pendingRefs.delete(normalized)
          throw err
        })
      this.inflight.set(normalized, request)
    }

    return request
  }

  releaseTexture(url: string): void {
    const normalized = url.trim()
    if (!normalized) return

    const existing = this.entries.get(normalized)
    if (existing) {
      existing.refCount -= 1
      if (existing.refCount <= 0) {
        this.entries.delete(normalized)
        this.disposeTexture(normalized, existing.texture)
      }
      return
    }

    const pending = this.pendingRefs.get(normalized)
    if (pending && pending > 0) {
      if (pending === 1) {
        this.pendingRefs.delete(normalized)
      } else {
        this.pendingRefs.set(normalized, pending - 1)
      }
    }
  }

  getRefCount(url: string): number {
    const normalized = url.trim()
    return (this.entries.get(normalized)?.refCount ?? 0) + (this.pendingRefs.get(normalized) ?? 0)
  }

  hasTexture(url: string): boolean {
    const entry = this.entries.get(url.trim())
    return Boolean(entry && !entry.texture.destroyed)
  }

  clear(): void {
    this.disposed = true
    const snapshot = [...this.entries.entries()]
    this.entries.clear()
    this.pendingRefs.clear()
    this.inflight.clear()
    for (const [url, entry] of snapshot) {
      this.disposeTexture(url, entry.texture)
    }
  }

  private loadTexture(url: string): Promise<StageTextureLike> {
    if (url.startsWith('blob:') || url.startsWith('data:')) {
      if (typeof Image !== 'undefined' && typeof this.pixi.Texture.from === 'function') {
        return new Promise<StageTextureLike>((resolve, reject) => {
          const img = new Image()
          img.crossOrigin = 'anonymous'
          img.onload = () => {
            try {
              resolve(this.pixi.Texture.from!(img))
            } catch (err) {
              reject(err instanceof Error ? err : new Error(String(err)))
            }
          }
          img.onerror = () => reject(new Error(`Failed to decode image texture: ${url.slice(0, 64)}`))
          img.src = url
        })
      }
      const loadAny = this.pixi.Assets.load as (req: unknown) => Promise<StageTextureLike>
      return loadAny({ src: url, loadParser: 'loadTextures' })
    }
    return this.pixi.Assets.load(url)
  }

  private disposeTexture(url: string, texture: StageTextureLike): void {
    if (!url.startsWith('blob:') && !url.startsWith('data:') && this.pixi.Assets.unload) {
      void this.pixi.Assets.unload(url).catch(() => {
        if (!texture.destroyed) texture.destroy(true)
      })
      return
    }
    if (!texture.destroyed) {
      texture.destroy(true)
    }
  }
}
