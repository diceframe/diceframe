import { AmbientLightLayer } from './ambientLightFilter'
import { AvatarCardRenderer } from './AvatarCardRenderer'
import { Live2DActorRenderer } from './Live2DActorRenderer'
import { loadPixi } from './loadPixi'
import { StageAssetPool } from './StageAssetPool'
import { StaticPortraitRenderer } from './StaticPortraitRenderer'
import type {
  CanonicalEmotion,
  StageActorRenderer,
  StageActorSpec,
  StageAmbientPreset,
  StageApplicationLike,
  StageContainerLike,
  StageGraphicsLike,
  StagePixiModule,
  StageSpriteLike,
  StageTickerLike,
  StageViewport,
} from './types'

export interface StageLayers {
  rootContainer: StageContainerLike
  backgroundLayer: StageContainerLike
  ambientBackLayer: StageContainerLike
  actorLayer: StageContainerLike
  lightingOverlayLayer: StageContainerLike
  foregroundFxLayer: StageContainerLike
}

interface ActorEntry {
  renderer: StageActorRenderer
  spec: StageActorSpec
  requestSeq: number
}

const DEFAULT_WIDTH = 1280
const DEFAULT_HEIGHT = 720
const BG_DISSOLVE_SECONDS = 0.45

/**
 * Shared 5-layer PixiJS v8 visual-novel stage controller.
 * - Dynamically lazy-loads `pixi.js` via `loadPixi()`
 * - Runs on-demand rendering (`autoStart: false`) so static scenes sit at 0 FPS
 * - Cross-dissolves dual-buffered backgrounds and guards async loads with `requestId`
 * - Cleans up ResizeObserver, textures, renderers, and Pixi Application on `destroy()`
 */
export class PixiStageController {
  private pixi: StagePixiModule | null = null
  private app: StageApplicationLike | null = null
  private pool: StageAssetPool | null = null
  private layerMap: StageLayers | null = null
  private ambientLayer: AmbientLightLayer | null = null
  private hostEl: HTMLElement | null = null
  private resizeObserver: ResizeObserver | null = null

  private bgCurrent: StageSpriteLike | null = null
  private bgIncoming: StageSpriteLike | null = null
  private bgCurrentUrl = ''
  private bgIncomingUrl = ''
  private bgRequestId = 0
  private bgDissolveElapsed = -1

  private fgFlash: StageGraphicsLike | null = null
  private fgFlashAlpha = 0

  private readonly actors = new Map<string, ActorEntry>()
  private viewportState: StageViewport = { width: DEFAULT_WIDTH, height: DEFAULT_HEIGHT, scale: 1 }
  private ticking = false
  private disposed = false
  private tickerCallback: ((ticker: StageTickerLike) => void) | null = null

  get layers(): StageLayers | null { return this.layerMap }
  get isTicking(): boolean { return this.ticking }
  get actorCount(): number { return this.actors.size }
  get viewport(): StageViewport { return { ...this.viewportState } }
  get isInitialized(): boolean { return this.app !== null && !this.disposed }

  slotOf(actorId: string): StageActorSpec['slot'] | null {
    return this.actors.get(actorId)?.spec.slot ?? null
  }

  async init(hostEl: HTMLElement): Promise<void> {
    if (this.disposed) return
    this.hostEl = hostEl
    const pixi = await loadPixi()
    if (this.disposed) return

    this.pixi = pixi
    const app = new pixi.Application()
    const width = Math.max(hostEl.clientWidth || DEFAULT_WIDTH, 320)
    const height = Math.max(hostEl.clientHeight || DEFAULT_HEIGHT, 240)
    this.viewportState = { width, height, scale: Math.min(width / DEFAULT_WIDTH, height / DEFAULT_HEIGHT) }

    await app.init({
      width,
      height,
      backgroundAlpha: 0,
      antialias: true,
      autoStart: false,
      resolution: typeof window !== 'undefined' ? Math.min(window.devicePixelRatio || 1, 2) : 1,
      autoDensity: true,
    })

    if (this.disposed) {
      app.destroy(true, { children: true })
      return
    }

    this.app = app
    this.pool = new StageAssetPool(pixi)

    const rootContainer = new pixi.Container()
    rootContainer.label = 'rootContainer'
    const backgroundLayer = new pixi.Container()
    backgroundLayer.label = 'backgroundLayer'
    const ambientBackLayer = new pixi.Container()
    ambientBackLayer.label = 'ambientBackLayer'
    const actorLayer = new pixi.Container()
    actorLayer.label = 'actorLayer'
    actorLayer.sortableChildren = true
    const lightingOverlayLayer = new pixi.Container()
    lightingOverlayLayer.label = 'lightingOverlayLayer'
    const foregroundFxLayer = new pixi.Container()
    foregroundFxLayer.label = 'foregroundFxLayer'

    rootContainer.addChild(
      backgroundLayer,
      ambientBackLayer,
      actorLayer,
      lightingOverlayLayer,
      foregroundFxLayer,
    )
    app.stage.addChild(rootContainer)

    this.layerMap = {
      rootContainer,
      backgroundLayer,
      ambientBackLayer,
      actorLayer,
      lightingOverlayLayer,
      foregroundFxLayer,
    }

    this.bgCurrent = new pixi.Sprite(pixi.Texture.EMPTY)
    this.bgCurrent.anchor.set(0.5, 0.5)
    this.bgIncoming = new pixi.Sprite(pixi.Texture.EMPTY)
    this.bgIncoming.anchor.set(0.5, 0.5)
    this.bgIncoming.alpha = 0
    backgroundLayer.addChild(this.bgCurrent, this.bgIncoming)

    this.ambientLayer = new AmbientLightLayer(pixi, ambientBackLayer, lightingOverlayLayer)
    this.ambientLayer.resize(this.viewportState)

    this.fgFlash = new pixi.Graphics()
    this.fgFlash.alpha = 0
    foregroundFxLayer.addChild(this.fgFlash)

    if (app.canvas && typeof hostEl.appendChild === 'function') {
      hostEl.innerHTML = ''
      app.canvas.style.width = '100%'
      app.canvas.style.height = '100%'
      app.canvas.style.display = 'block'
      hostEl.appendChild(app.canvas)
    }

    this.tickerCallback = (ticker) => {
      const dt = (ticker.deltaMS || 16.67) / 1000
      this.onTick(dt)
    }
    app.ticker.add(this.tickerCallback)
    app.ticker.stop()

    this.bindResizeObserver(hostEl)
    this.renderSingleFrame()
  }

  async setBackground(url: string): Promise<void> {
    if (!this.pixi || !this.pool || !this.bgCurrent || !this.bgIncoming || this.disposed) return
    const nextUrl = url.trim()
    const requestId = ++this.bgRequestId

    if (!nextUrl) {
      this.bgCurrent.texture = this.pixi.Texture.EMPTY
      this.bgIncoming.texture = this.pixi.Texture.EMPTY
      if (this.bgCurrentUrl) {
        this.pool.releaseTexture(this.bgCurrentUrl)
        this.bgCurrentUrl = ''
      }
      if (this.bgIncomingUrl) {
        this.pool.releaseTexture(this.bgIncomingUrl)
        this.bgIncomingUrl = ''
      }
      this.bgCurrent.alpha = 0
      this.bgIncoming.alpha = 0
      this.bgDissolveElapsed = -1
      this.renderSingleFrame()
      return
    }

    if (nextUrl === this.bgCurrentUrl || nextUrl === this.bgIncomingUrl) return

    let texture
    try {
      texture = await this.pool.acquireTexture(nextUrl)
    } catch {
      this.pool.releaseTexture(nextUrl)
      return
    }

    if (this.disposed || requestId !== this.bgRequestId || !this.bgCurrent || !this.bgIncoming) {
      this.pool.releaseTexture(nextUrl)
      return
    }

    if (this.bgIncomingUrl) {
      this.pool.releaseTexture(this.bgIncomingUrl)
    }

    if (!this.bgCurrentUrl) {
      this.bgCurrentUrl = nextUrl
      this.bgCurrent.texture = texture
      this.bgCurrent.alpha = 1
      this.fitCoverSprite(this.bgCurrent)
      this.renderSingleFrame()
      return
    }

    this.bgIncomingUrl = nextUrl
    this.bgIncoming.texture = texture
    this.bgIncoming.alpha = 0
    this.fitCoverSprite(this.bgIncoming)
    this.bgDissolveElapsed = 0
    this.ensureTicking()
  }

  setAmbient(preset: StageAmbientPreset): void {
    if (!this.ambientLayer || this.disposed) return
    this.ambientLayer.setPreset(preset)
    if (this.ambientLayer.hasActiveAnimation) {
      this.ensureTicking()
    } else {
      this.renderSingleFrame()
      this.maybeStopTicker()
    }
  }

  async syncActors(specs: StageActorSpec[]): Promise<void> {
    if (!this.pixi || !this.pool || !this.layerMap || this.disposed) return
    const nextIds = new Set(specs.map((s) => s.actorId))

    for (const [actorId, entry] of this.actors.entries()) {
      if (!nextIds.has(actorId)) {
        entry.renderer.unmount()
        this.actors.delete(actorId)
      }
    }

    const actorLayer = this.layerMap.actorLayer
    const tasks: Promise<void>[] = []

    for (const spec of specs) {
      const existing = this.actors.get(spec.actorId)
      if (existing && existing.renderer.kind === spec.modelKind) {
        const reqId = ++existing.requestSeq
        existing.spec = { ...spec }
        tasks.push(existing.renderer.update(spec, reqId))
        continue
      }

      if (existing) {
        existing.renderer.unmount()
        this.actors.delete(spec.actorId)
      }

      const renderer = this.createRenderer(spec.modelKind)
      const entry: ActorEntry = {
        renderer,
        spec: { ...spec },
        requestSeq: 1,
      }
      this.actors.set(spec.actorId, entry)
      tasks.push(renderer.mount(actorLayer, spec, this.viewportState))
    }

    await Promise.all(tasks)
    if (!this.disposed) {
      this.ambientLayer?.setVignetteActive(this.actors.size > 0)
      if (this.actors.size > 0) this.ensureTicking()
      else this.renderSingleFrame()
    }
  }

  triggerEmotion(actorId: string, emotion: CanonicalEmotion): void {
    const entry = this.actors.get(actorId)
    if (!entry || this.disposed) return
    entry.spec = { ...entry.spec, emotion }
    entry.renderer.triggerEmotionFx(emotion)
    this.ensureTicking()
  }

  triggerFullBodySweep(actorId?: string): void {
    if (this.disposed || this.actors.size === 0) return
    const target = actorId ? [this.actors.get(actorId)].filter(Boolean) : [...this.actors.values()]
    const speakers = actorId ? target : target.filter((e) => e?.spec.isSpeaking)
    const list = speakers.length ? speakers : target
    for (const entry of list) {
      entry?.renderer.triggerFullBodySweep?.()
    }
    this.ensureTicking()
  }

  setLipSync(actorId: string, amplitude: number): void {
    const entry = this.actors.get(actorId)
    if (!entry || this.disposed) return
    entry.renderer.setLipSyncAmplitude?.(amplitude)
    this.ensureTicking()
  }

  triggerFlash(alpha = 0.65): void {
    if (!this.fgFlash || this.disposed) return
    this.fgFlashAlpha = Math.min(Math.max(alpha, 0), 1)
    this.redrawFlash()
    this.ensureTicking()
  }

  destroy(): void {
    if (this.disposed) return
    this.disposed = true

    this.resizeObserver?.disconnect()
    this.resizeObserver = null

    for (const entry of this.actors.values()) {
      entry.renderer.unmount()
    }
    this.actors.clear()

    this.ambientLayer?.destroy()
    this.ambientLayer = null

    if (this.bgCurrent && this.pixi) this.bgCurrent.texture = this.pixi.Texture.EMPTY
    if (this.bgIncoming && this.pixi) this.bgIncoming.texture = this.pixi.Texture.EMPTY
    if (this.bgCurrentUrl) this.pool?.releaseTexture(this.bgCurrentUrl)
    if (this.bgIncomingUrl) this.pool?.releaseTexture(this.bgIncomingUrl)
    this.bgCurrentUrl = ''; this.bgIncomingUrl = ''
    for (const node of [this.bgCurrent, this.bgIncoming, this.fgFlash]) {
      node?.removeFromParent(); node?.destroy()
    }
    this.bgCurrent = null; this.bgIncoming = null; this.fgFlash = null
    this.pool?.clear(); this.pool = null

    if (this.app) {
      if (this.tickerCallback) this.app.ticker.remove(this.tickerCallback)
      this.app.ticker.stop()
      this.ticking = false
      this.app.destroy(true, { children: true })
      this.app = null
    }
    this.tickerCallback = null; this.layerMap = null; this.pixi = null; this.hostEl = null
  }

  private createRenderer(kind: StageActorSpec['modelKind']): StageActorRenderer {
    if (!this.pixi || !this.pool) {
      throw new Error('PixiStageController not initialized')
    }
    if (kind === 'live2d') return new Live2DActorRenderer(this.pixi, this.pool)
    if (kind === 'avatar_card') return new AvatarCardRenderer(this.pixi, this.pool)
    return new StaticPortraitRenderer(this.pixi, this.pool)
  }

  private bindResizeObserver(hostEl: HTMLElement): void {
    if (typeof ResizeObserver === 'undefined') return
    this.resizeObserver = new ResizeObserver(() => {
      if (!this.app || this.disposed || !this.hostEl) return
      const width = Math.max(this.hostEl.clientWidth || DEFAULT_WIDTH, 320)
      const height = Math.max(this.hostEl.clientHeight || DEFAULT_HEIGHT, 240)
      if (width === this.viewportState.width && height === this.viewportState.height) return
      this.viewportState = {
        width,
        height,
        scale: Math.min(width / DEFAULT_WIDTH, height / DEFAULT_HEIGHT),
      }
      this.app.renderer.resize(width, height)
      if (this.bgCurrent && this.bgCurrentUrl) this.fitCoverSprite(this.bgCurrent)
      if (this.bgIncoming && this.bgIncomingUrl) this.fitCoverSprite(this.bgIncoming)
      this.ambientLayer?.resize(this.viewportState)
      for (const entry of this.actors.values()) {
        entry.renderer.resize?.(this.viewportState)
      }
      this.redrawFlash()
      this.renderSingleFrame()
    })
    this.resizeObserver.observe(hostEl)
  }

  private fitCoverSprite(sprite: StageSpriteLike): void {
    const { width, height } = this.viewportState
    const texW = sprite.texture.width || width
    const texH = sprite.texture.height || height
    const coverScale = Math.max(width / texW, height / texH)
    sprite.x = width / 2
    sprite.y = height / 2
    sprite.scale.set(coverScale, coverScale)
  }

  private redrawFlash(): void {
    if (!this.fgFlash) return
    this.fgFlash.clear()
    if (this.fgFlashAlpha > 0.005) {
      this.fgFlash
        .rect(0, 0, this.viewportState.width, this.viewportState.height)
        .fill({ color: 0xffffff, alpha: 1 })
      this.fgFlash.alpha = this.fgFlashAlpha
    } else {
      this.fgFlash.alpha = 0
    }
  }

  private ensureTicking(): void {
    if (!this.app || this.disposed) return
    if (!this.ticking) {
      this.ticking = true
      this.app.ticker.start()
    }
  }

  private maybeStopTicker(): void {
    if (!this.app || !this.ticking) return
    this.ticking = false
    this.app.ticker.stop()
  }

  private renderSingleFrame(): void {
    if (!this.app || this.disposed) return
    this.app.render()
  }

  private onTick(dt: number): void {
    if (this.disposed || !this.app) return
    let keepRunning = false

    if (this.bgDissolveElapsed >= 0 && this.bgCurrent && this.bgIncoming) {
      this.bgDissolveElapsed += dt
      const t = Math.min(this.bgDissolveElapsed / BG_DISSOLVE_SECONDS, 1)
      this.bgIncoming.alpha = t
      if (t >= 1) {
        const oldUrl = this.bgCurrentUrl
        this.bgCurrentUrl = this.bgIncomingUrl
        this.bgIncomingUrl = ''
        this.bgCurrent.texture = this.bgIncoming.texture
        this.bgCurrent.alpha = 1
        this.fitCoverSprite(this.bgCurrent)
        this.bgIncoming.alpha = 0
        this.bgDissolveElapsed = -1
        if (oldUrl && oldUrl !== this.bgCurrentUrl) {
          this.pool?.releaseTexture(oldUrl)
        }
      } else {
        keepRunning = true
      }
    }

    if (this.ambientLayer?.hasActiveAnimation) {
      this.ambientLayer.update(dt)
      keepRunning = true
    }

    for (const entry of this.actors.values()) {
      if (entry.renderer.tick?.(dt)) {
        keepRunning = true
      }
    }

    if (this.fgFlashAlpha > 0.005) {
      this.fgFlashAlpha = Math.max(0, this.fgFlashAlpha - dt * 1.8)
      this.redrawFlash()
      if (this.fgFlashAlpha > 0.005) {
        keepRunning = true
      }
    }

    if (!keepRunning) {
      this.renderSingleFrame()
      this.maybeStopTicker()
    }
  }
}
