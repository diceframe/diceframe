import { BADGE_EMOTIONS, drawEmotionBadgeGraphic } from './emotionBadgeGraphic'
import { createEmotionFx, sampleEmotionFx, type EmotionFxState } from './emotionMotion'
import type { StageAssetPool } from './StageAssetPool'
import {
  getSlotNormalizedX,
  type CanonicalEmotion,
  type StageActorRenderer,
  type StageActorSpec,
  type StageColorMatrixFilterLike,
  type StageContainerLike,
  type StageGraphicsLike,
  type StagePixiModule,
  type StageSpriteLike,
  type StageViewport,
} from './types'

const SPEAKING_SCALE = 1.035
const SPEAKING_BRIGHTNESS = 1.0
const IDLE_BRIGHTNESS = 0.78
// Aspect-aware Galgame half-body framing:
// - Pre-cropped busts (aspect <= 1.12) stay flush at ~1.04x viewport height.
// - Full-body standing portraits (aspect >= 1.40, e.g. 1024x1536) zoom to
//   classic VN waist/thigh-up framing (1.60x solo / 1.44x multi) with the head
//   cleanly below the top bar and shoes tucked below the viewport edge.
const BUST_HEIGHT_RATIO = 1.04
const FULL_BODY_SOLO_HEIGHT_RATIO = 1.6
const FULL_BODY_MULTI_HEIGHT_RATIO = 1.44
const BUST_MAX_WIDTH_RATIO = 0.56
const FULL_BODY_SOLO_MAX_WIDTH_RATIO = 0.76
const FULL_BODY_MULTI_MAX_WIDTH_RATIO = 0.5
const HEAD_TOP_MARGIN_RATIO = 0.015
const BREATH_SPEED = 1.9
const BREATH_AMPLITUDE_Y = 2.0
const BREATH_SCALE_DELTA = 0.004
const EMOTION_BADGE_DURATION = 1.4
const FULL_BODY_SWEEP_DURATION = 2.4

interface FullBodySweepState {
  elapsed: number
  duration: number
  fromY: number
  toY: number
}

function clamp01(value: number): number {
  return Math.min(Math.max(value, 0), 1)
}

function easeInOutCubic(t: number): number {
  return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2
}

interface EmotionBadgeState {
  emotion: CanonicalEmotion
  elapsed: number
  duration: number
}

function resolvePortraitUrl(spec: StageActorSpec): string {
  const exprUrl = spec.expressions?.[spec.emotion]
  if (exprUrl && exprUrl.trim()) return exprUrl.trim()
  return spec.baseUrl.trim()
}

/**
 * Renders full-body or bust transparent standing portraits bottom-aligned in the
 * 7-slot adaptive layout, with `requestId` race-condition protection, reference-counted
 * texture management, speaker focus/dimming, and emotion-driven micro-animations.
 */
export class StaticPortraitRenderer implements StageActorRenderer {
  readonly kind = 'standing_portrait' as const
  private readonly pixi: StagePixiModule
  private readonly pool: StageAssetPool
  private root: StageContainerLike | null = null
  private sprite: StageSpriteLike | null = null
  private fxBadge: StageGraphicsLike | null = null
  private colorFilter: StageColorMatrixFilterLike | null = null
  private viewport: StageViewport = { width: 1280, height: 720, scale: 1 }
  private spec: StageActorSpec | null = null
  private activeUrl = ''
  private latestRequestId = 0
  private mounted = false
  private baseScale = 1
  private currentX = 0
  private targetX = 0
  private currentY = 0
  private targetY = 0
  private currentScale = 1
  private targetScale = 1
  private currentAlpha = 0
  private targetAlpha = 1
  private currentBrightness = SPEAKING_BRIGHTNESS
  private targetBrightness = SPEAKING_BRIGHTNESS
  private breathPhase = 0
  private fx: EmotionFxState | null = null
  private badgeState: EmotionBadgeState | null = null
  private sweepState: FullBodySweepState | null = null

  constructor(pixi: StagePixiModule, pool: StageAssetPool) {
    this.pixi = pixi
    this.pool = pool
  }

  async mount(
    parent: StageContainerLike,
    spec: StageActorSpec,
    viewport: StageViewport,
  ): Promise<void> {
    this.viewport = { ...viewport }
    this.spec = { ...spec }
    this.mounted = true

    const root = new this.pixi.Container()
    root.label = `actor:${spec.actorId}`
    root.alpha = 0
    root.zIndex = spec.isSpeaking ? 20 : 10

    const sprite = new this.pixi.Sprite(this.pixi.Texture.EMPTY)
    sprite.anchor.set(0.5, 1)

    const filter = new this.pixi.ColorMatrixFilter()
    filter.brightness(spec.isSpeaking ? SPEAKING_BRIGHTNESS : IDLE_BRIGHTNESS, false)
    sprite.filters = [filter]

    const fxBadge = new this.pixi.Graphics()
    fxBadge.alpha = 0
    fxBadge.visible = false

    root.addChild(sprite, fxBadge)
    parent.addChild(root)

    this.root = root
    this.sprite = sprite
    this.fxBadge = fxBadge
    this.colorFilter = filter

    this.targetX = this.computeSlotX(spec.slot)
    this.currentX = this.targetX
    this.targetY = this.viewport.height
    this.currentY = this.targetY
    root.x = this.currentX
    root.y = this.currentY

    await this.update(spec, ++this.latestRequestId)
    if (this.mounted) {
      this.currentScale = this.targetScale
      this.currentY = this.targetY
      if (this.root) {
        this.root.x = this.currentX
        this.root.y = this.currentY
      }
      this.sprite?.scale.set(this.currentScale, this.currentScale)
    }
  }

  async update(spec: StageActorSpec, requestId: number): Promise<void> {
    if (!this.mounted || !this.root || !this.sprite) return
    if (requestId < this.latestRequestId) return
    this.latestRequestId = requestId

    const prevEmotion = this.spec?.emotion
    this.spec = { ...spec }

    this.targetX = this.computeSlotX(spec.slot)
    this.targetAlpha = 1
    this.targetBrightness = spec.isSpeaking ? SPEAKING_BRIGHTNESS : IDLE_BRIGHTNESS
    this.root.zIndex = spec.isSpeaking ? 20 : 10

    if (prevEmotion && prevEmotion !== spec.emotion) {
      this.triggerEmotionFx(spec.emotion)
    }

    const desiredUrl = resolvePortraitUrl(spec)
    const fallbackUrl = spec.baseUrl.trim()
    if (desiredUrl && desiredUrl !== this.activeUrl) {
      await this.loadSpriteTexture(desiredUrl, fallbackUrl, requestId)
    } else {
      this.recomputeScale()
    }
  }

  resize(viewport: StageViewport): void {
    this.viewport = { ...viewport }
    if (!this.root || !this.spec) return
    this.targetX = this.computeSlotX(this.spec.slot)
    this.currentX = this.targetX
    this.recomputeScale()
    this.currentScale = this.targetScale
    this.currentY = this.targetY
    this.sweepState = null
    this.root.x = this.currentX
    this.root.y = this.currentY
    this.sprite?.scale.set(this.currentScale, this.currentScale)
  }

  triggerFullBodySweep(): void {
    if (!this.mounted || !this.sprite) return
    this.recomputeScale()
    // Start framed at the character's shoes/hem, then glide smoothly up to the
    // standard half-body Galgame framing (or gentle nod if already bust-cropped).
    const feetY = this.viewport.height * 0.99
    if (this.targetY <= this.viewport.height * 1.08) {
      this.sweepState = {
        elapsed: 0,
        duration: 1.0,
        fromY: this.targetY - Math.min(this.viewport.height * 0.04, 24),
        toY: this.targetY,
      }
    } else {
      this.sweepState = {
        elapsed: 0,
        duration: FULL_BODY_SWEEP_DURATION,
        fromY: feetY,
        toY: this.targetY,
      }
    }
    this.currentY = this.sweepState.fromY
  }

  triggerEmotionFx(emotion: CanonicalEmotion): void {
    this.fx = createEmotionFx(emotion)
    if (BADGE_EMOTIONS.has(emotion)) {
      this.badgeState = { emotion, elapsed: 0, duration: EMOTION_BADGE_DURATION }
      this.positionEmotionBadge()
      if (this.fxBadge) {
        this.fxBadge.visible = true
      }
    } else {
      this.badgeState = null
      if (this.fxBadge) {
        this.fxBadge.clear()
        this.fxBadge.visible = false
        this.fxBadge.alpha = 0
      }
    }
  }

  tick(deltaSeconds: number): boolean {
    if (!this.mounted || !this.root || !this.sprite) return false
    const dt = Math.min(Math.max(deltaSeconds, 0), 0.1)
    const lerp = 1 - Math.exp(-dt * 12)
    let animating = false

    const dx = this.targetX - this.currentX
    if (Math.abs(dx) > 0.35) {
      this.currentX += dx * lerp
      animating = true
    } else {
      this.currentX = this.targetX
    }

    const ds = this.targetScale - this.currentScale
    if (Math.abs(ds) > 0.001) {
      this.currentScale += ds * lerp
      animating = true
    } else {
      this.currentScale = this.targetScale
    }

    if (this.sweepState) {
      this.sweepState.elapsed += dt
      const rawT = Math.min(this.sweepState.elapsed / this.sweepState.duration, 1)
      const eased = easeInOutCubic(rawT)
      this.currentY = this.sweepState.fromY + (this.sweepState.toY - this.sweepState.fromY) * eased
      if (rawT >= 1) {
        this.currentY = this.sweepState.toY
        this.sweepState = null
      } else {
        animating = true
      }
    } else {
      const dy = this.targetY - this.currentY
      if (Math.abs(dy) > 0.35) {
        this.currentY += dy * lerp
        animating = true
      } else {
        this.currentY = this.targetY
      }
    }

    const da = this.targetAlpha - this.currentAlpha
    if (Math.abs(da) > 0.005) {
      this.currentAlpha += da * lerp
      animating = true
    } else {
      this.currentAlpha = this.targetAlpha
    }

    const db = this.targetBrightness - this.currentBrightness
    if (Math.abs(db) > 0.005) {
      this.currentBrightness += db * lerp
      this.colorFilter?.brightness(this.currentBrightness, false)
      animating = true
    } else if (this.currentBrightness !== this.targetBrightness) {
      this.currentBrightness = this.targetBrightness
      this.colorFilter?.brightness(this.currentBrightness, false)
    }

    let offsetX = 0
    let offsetY = 0
    let rotation = 0
    let scaleMul = 1
    if (this.fx) {
      this.fx.elapsed += dt
      const sample = sampleEmotionFx(this.fx)
      offsetX = sample.x
      offsetY = sample.y
      rotation = sample.rotation
      scaleMul = sample.scaleMul
      if (sample.active) {
        animating = true
      } else {
        this.fx = null
      }
    }

    let breathY = 0
    let breathScale = 1
    if (this.spec?.isSpeaking) {
      this.breathPhase += dt * BREATH_SPEED
      breathY = Math.sin(this.breathPhase) * BREATH_AMPLITUDE_Y
      breathScale = 1 + Math.sin(this.breathPhase) * BREATH_SCALE_DELTA
      animating = true
    }

    if (this.badgeState && this.fxBadge) {
      this.badgeState.elapsed += dt
      const progress = this.badgeState.elapsed / this.badgeState.duration
      if (progress >= 1) {
        this.badgeState = null
        this.fxBadge.clear()
        this.fxBadge.visible = false
        this.fxBadge.alpha = 0
      } else {
        this.positionEmotionBadge()
        this.fxBadge.visible = true
        drawEmotionBadgeGraphic(this.fxBadge, this.badgeState.emotion, progress)
        animating = true
      }
    }

    this.root.x = this.currentX + offsetX
    this.root.y = this.currentY + offsetY + breathY
    this.root.rotation = rotation
    this.root.alpha = this.currentAlpha
    this.sprite.scale.set(
      this.currentScale * scaleMul * breathScale,
      this.currentScale * scaleMul * breathScale,
    )
    return animating
  }

  unmount(): void {
    this.mounted = false
    this.latestRequestId += 1
    if (this.sprite) {
      this.sprite.texture = this.pixi.Texture.EMPTY
    }
    if (this.activeUrl) {
      this.pool.releaseTexture(this.activeUrl)
      this.activeUrl = ''
    }
    this.fxBadge?.removeFromParent()
    this.fxBadge?.destroy()
    this.sprite?.removeFromParent()
    this.sprite?.destroy()
    this.root?.removeFromParent()
    this.root?.destroy()
    this.fxBadge = null
    this.sprite = null
    this.root = null
    this.colorFilter = null
    this.fx = null
    this.badgeState = null
    this.sweepState = null
  }

  private positionEmotionBadge(): void {
    if (!this.fxBadge || !this.sprite) return
    const texH = this.sprite.texture.height || 1
    const texW = this.sprite.texture.width || 1
    const renderedH = texH * this.currentScale
    const renderedW = texW * this.currentScale
    // Anchor gently beside the character's head/temple (~15% down from top of sprite).
    const side = this.spec?.slot?.startsWith('right') ? -1 : 1
    this.fxBadge.x = side * Math.min(Math.max(renderedW * 0.22, 52), 148)
    this.fxBadge.y = -renderedH * 0.85
  }

  private computeSlotX(slot: StageActorSpec['slot']): number {
    return this.viewport.width * getSlotNormalizedX(slot)
  }

  private recomputeScale(): void {
    if (!this.sprite || !this.spec) return
    const texH = this.sprite.texture.height || 1
    const texW = this.sprite.texture.width || 1
    const aspect = texH / Math.max(texW, 1)
    const fullBodyFactor = clamp01((aspect - 1.12) / 0.28)
    const isSolo = this.spec.slot === 'center'
    const fullHeightRatio = isSolo ? FULL_BODY_SOLO_HEIGHT_RATIO : FULL_BODY_MULTI_HEIGHT_RATIO
    const fullMaxWidthRatio = isSolo ? FULL_BODY_SOLO_MAX_WIDTH_RATIO : FULL_BODY_MULTI_MAX_WIDTH_RATIO
    const targetHeightRatio = BUST_HEIGHT_RATIO + (fullHeightRatio - BUST_HEIGHT_RATIO) * fullBodyFactor
    const maxWidthRatio = BUST_MAX_WIDTH_RATIO + (fullMaxWidthRatio - BUST_MAX_WIDTH_RATIO) * fullBodyFactor

    const maxHeight = this.viewport.height * targetHeightRatio
    const maxWidth = this.viewport.width * maxWidthRatio
    this.baseScale = Math.min(maxHeight / texH, maxWidth / texW)
    if (!Number.isFinite(this.baseScale) || this.baseScale <= 0) {
      this.baseScale = 1
    }
    this.targetScale = this.baseScale * (this.spec.isSpeaking ? SPEAKING_SCALE : 1)

    const renderedH = texH * this.targetScale
    const bustBottomY = this.viewport.height * 1.02
    const fullBodyBottomY = Math.max(
      bustBottomY,
      this.viewport.height * HEAD_TOP_MARGIN_RATIO + renderedH,
    )
    this.targetY = bustBottomY + (fullBodyBottomY - bustBottomY) * fullBodyFactor
    if (!this.currentY) {
      this.currentY = this.targetY
    }
  }

  private async loadSpriteTexture(
    url: string,
    fallbackUrl: string,
    requestId: number,
  ): Promise<void> {
    let loadedUrl = url
    let texture
    try {
      texture = await this.pool.acquireTexture(url)
    } catch {
      this.pool.releaseTexture(url)
      if (fallbackUrl && fallbackUrl !== url) {
        try {
          loadedUrl = fallbackUrl
          texture = await this.pool.acquireTexture(fallbackUrl)
        } catch {
          this.pool.releaseTexture(fallbackUrl)
          return
        }
      } else {
        return
      }
    }

    // Drop stale response if unmounted or superseded by a newer expression/actor update.
    if (!this.mounted || !this.sprite || requestId !== this.latestRequestId) {
      this.pool.releaseTexture(loadedUrl)
      return
    }

    const previousUrl = this.activeUrl
    this.activeUrl = loadedUrl
    this.sprite.texture = texture
    this.recomputeScale()
    this.sprite.scale.set(this.currentScale || this.targetScale, this.currentScale || this.targetScale)

    if (previousUrl && previousUrl !== loadedUrl) {
      this.pool.releaseTexture(previousUrl)
    }
  }
}
