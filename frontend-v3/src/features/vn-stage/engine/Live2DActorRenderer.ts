import { AvatarCardRenderer } from './AvatarCardRenderer'
import type { StageAssetPool } from './StageAssetPool'
import { StaticPortraitRenderer } from './StaticPortraitRenderer'
import {
  getSlotNormalizedX,
  type CanonicalEmotion,
  type Live2DModelHandle,
  type Live2DRuntimeAdapter,
  type StageActorRenderer,
  type StageActorSpec,
  type StageContainerLike,
  type StagePixiModule,
  type StageViewport,
} from './types'

let registeredRuntime: Live2DRuntimeAdapter | null = null

export function registerLive2DRuntime(adapter: Live2DRuntimeAdapter | null): void {
  registeredRuntime = adapter
}

function getLive2DRuntime(): Live2DRuntimeAdapter | null {
  if (registeredRuntime) return registeredRuntime
  const globalCandidate = (globalThis as Record<string, unknown>).__DICEFRAME_LIVE2D_RUNTIME__
  if (
    globalCandidate &&
    typeof globalCandidate === 'object' &&
    typeof (globalCandidate as Live2DRuntimeAdapter).loadModel === 'function'
  ) {
    return globalCandidate as Live2DRuntimeAdapter
  }
  return null
}

/**
 * Pluggable Live2D renderer adapter supporting optional external runtimes for `.model3.json`.
 * Honors `Live2DControlPolicy` (disabled expressions / motions), exposes lip-sync amplitude,
 * and gracefully degrades to `StaticPortraitRenderer` or `AvatarCardRenderer` whenever
 * the runtime is unavailable or model loading fails.
 */
export class Live2DActorRenderer implements StageActorRenderer {
  readonly kind = 'live2d' as const
  private readonly pixi: StagePixiModule
  private readonly pool: StageAssetPool
  private parent: StageContainerLike | null = null
  private viewport: StageViewport = { width: 1280, height: 720, scale: 1 }
  private spec: StageActorSpec | null = null
  private model: Live2DModelHandle | null = null
  private fallbackRenderer: StageActorRenderer | null = null
  private lipSyncLevel = 0
  private latestRequestId = 0
  private mounted = false

  constructor(pixi: StagePixiModule, pool: StageAssetPool) {
    this.pixi = pixi
    this.pool = pool
  }

  get isDegraded(): boolean {
    return this.fallbackRenderer !== null
  }

  async mount(
    parent: StageContainerLike,
    spec: StageActorSpec,
    viewport: StageViewport,
  ): Promise<void> {
    this.parent = parent
    this.viewport = { ...viewport }
    this.spec = { ...spec }
    this.mounted = true

    const runtime = getLive2DRuntime()
    if (!runtime || !spec.baseUrl.trim()) {
      await this.mountFallback(spec)
      return
    }

    const reqId = ++this.latestRequestId
    try {
      const handle = await runtime.loadModel(spec.baseUrl.trim(), this.pixi)
      if (!this.mounted || reqId !== this.latestRequestId) {
        handle.destroy()
        return
      }
      this.model = handle
      this.positionModel(spec)
      this.parent.addChild(handle.displayObject)
      handle.resize?.(this.viewport)
      this.applyEmotion(spec.emotion, spec)
      handle.setLipSync?.(this.lipSyncLevel)
    } catch {
      if (!this.mounted || reqId !== this.latestRequestId) return
      await this.mountFallback(spec)
    }
  }

  async update(spec: StageActorSpec, requestId: number): Promise<void> {
    if (!this.mounted || requestId < this.latestRequestId) return
    this.latestRequestId = requestId
    const prevEmotion = this.spec?.emotion
    this.spec = { ...spec }

    if (this.fallbackRenderer) {
      await this.fallbackRenderer.update(this.buildFallbackSpec(spec), requestId)
      return
    }
    if (!this.model) return

    this.positionModel(spec)
    if (prevEmotion !== spec.emotion) {
      this.applyEmotion(spec.emotion, spec)
    }
  }

  resize(viewport: StageViewport): void {
    this.viewport = { ...viewport }
    if (this.fallbackRenderer) {
      this.fallbackRenderer.resize?.(viewport)
      return
    }
    if (this.model && this.spec) {
      this.positionModel(this.spec)
      this.model.resize?.(viewport)
    }
  }

  tick(deltaSeconds: number): boolean {
    if (this.fallbackRenderer) {
      return this.fallbackRenderer.tick?.(deltaSeconds) ?? false
    }
    if (!this.model) return false
    this.model.tick?.(deltaSeconds)
    return true
  }

  triggerEmotionFx(emotion: CanonicalEmotion): void {
    if (this.fallbackRenderer) {
      this.fallbackRenderer.triggerEmotionFx(emotion)
      return
    }
    if (this.spec) {
      this.applyEmotion(emotion, this.spec)
    }
  }

  setLipSyncAmplitude(level: number): void {
    const clamped = Math.min(Math.max(Number.isFinite(level) ? level : 0, 0), 1)
    this.lipSyncLevel = clamped
    this.model?.setLipSync?.(clamped)
    this.fallbackRenderer?.setLipSyncAmplitude?.(clamped)
  }

  unmount(): void {
    this.mounted = false
    this.latestRequestId += 1
    if (this.model) {
      const display = this.model.displayObject as { removeFromParent?: () => void }
      display.removeFromParent?.()
      this.model.destroy()
      this.model = null
    }
    if (this.fallbackRenderer) {
      this.fallbackRenderer.unmount()
      this.fallbackRenderer = null
    }
    this.parent = null
  }

  private buildFallbackSpec(spec: StageActorSpec): StageActorSpec {
    const hasPortrait = Boolean(spec.fallbackPortraitUrl?.trim())
    return {
      ...spec,
      modelKind: hasPortrait ? 'standing_portrait' : 'avatar_card',
      baseUrl: hasPortrait ? spec.fallbackPortraitUrl!.trim() : '',
    }
  }

  private async mountFallback(spec: StageActorSpec): Promise<void> {
    if (!this.parent) return
    const fallbackSpec = this.buildFallbackSpec(spec)
    const renderer: StageActorRenderer =
      fallbackSpec.modelKind === 'standing_portrait'
        ? new StaticPortraitRenderer(this.pixi, this.pool)
        : new AvatarCardRenderer(this.pixi, this.pool)
    this.fallbackRenderer = renderer
    await renderer.mount(this.parent, fallbackSpec, this.viewport)
  }

  private positionModel(spec: StageActorSpec): void {
    if (!this.model) return
    const obj = this.model.displayObject
    obj.x = this.viewport.width * getSlotNormalizedX(spec.slot)
    obj.y = this.viewport.height
    obj.zIndex = spec.isSpeaking ? 20 : 10
    obj.alpha = spec.isSpeaking ? 1 : 0.85
  }

  private applyEmotion(emotion: CanonicalEmotion, spec: StageActorSpec): void {
    if (!this.model) return
    const disabledExpr = new Set(spec.live2dControls?.disabledExpressions ?? [])
    const disabledMotions = new Set(spec.live2dControls?.disabledMotions ?? [])
    if (!disabledExpr.has(emotion)) {
      this.model.setExpression?.(emotion)
    }
    if (!disabledMotions.has(emotion)) {
      this.model.playMotion?.(emotion)
    }
  }
}
