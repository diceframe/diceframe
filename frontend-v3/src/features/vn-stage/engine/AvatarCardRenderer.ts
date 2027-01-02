import { initials } from '@/utils/portraits'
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
  type StageTextLike,
  type StageViewport,
} from './types'

const SPEAKING_SCALE = 1.04
const SPEAKING_BRIGHTNESS = 1.0
const IDLE_BRIGHTNESS = 0.78

/**
 * Fallback translucent portrait card renderer for NPCs that only have square avatars
 * or initials, ensuring any game mode looks cohesive on the shared stage.
 */
export class AvatarCardRenderer implements StageActorRenderer {
  readonly kind = 'avatar_card' as const
  private readonly pixi: StagePixiModule
  private readonly pool: StageAssetPool
  private root: StageContainerLike | null = null
  private cardBg: StageGraphicsLike | null = null
  private avatarFrame: StageGraphicsLike | null = null
  private avatarSprite: StageSpriteLike | null = null
  private maskGraphics: StageGraphicsLike | null = null
  private initialsText: StageTextLike | null = null
  private nameText: StageTextLike | null = null
  private colorFilter: StageColorMatrixFilterLike | null = null
  private viewport: StageViewport = { width: 1280, height: 720, scale: 1 }
  private spec: StageActorSpec | null = null
  private activeUrl = ''
  private latestRequestId = 0
  private mounted = false
  private currentX = 0
  private targetX = 0
  private currentScale = 1
  private targetScale = 1
  private currentAlpha = 0
  private targetAlpha = 1
  private currentBrightness = SPEAKING_BRIGHTNESS
  private targetBrightness = SPEAKING_BRIGHTNESS
  private fx: EmotionFxState | null = null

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
    root.label = `avatar-card:${spec.actorId}`
    root.alpha = 0
    root.zIndex = spec.isSpeaking ? 20 : 10

    const cardBg = new this.pixi.Graphics()
    const avatarFrame = new this.pixi.Graphics()
    const avatarSprite = new this.pixi.Sprite(this.pixi.Texture.EMPTY)
    avatarSprite.anchor.set(0.5, 0.5)
    avatarSprite.visible = false

    const initialsText = new this.pixi.Text({
      text: initials(spec.displayName),
      style: {
        fill: 0xf8ca7a,
        fontSize: 52,
        fontWeight: '700',
        fontFamily: 'Inter, PingFang SC, sans-serif',
      },
    })
    initialsText.anchor.set(0.5, 0.5)

    const nameText = new this.pixi.Text({
      text: spec.displayName,
      style: {
        fill: 0xf6f8fc,
        fontSize: 18,
        fontWeight: '600',
        fontFamily: 'Inter, PingFang SC, sans-serif',
      },
    })
    nameText.anchor.set(0.5, 0.5)

    const filter = new this.pixi.ColorMatrixFilter()
    filter.brightness(spec.isSpeaking ? SPEAKING_BRIGHTNESS : IDLE_BRIGHTNESS, false)
    root.filters = [filter]

    root.addChild(cardBg, avatarFrame, avatarSprite, initialsText, nameText)
    parent.addChild(root)

    this.root = root
    this.cardBg = cardBg
    this.avatarFrame = avatarFrame
    this.avatarSprite = avatarSprite
    this.initialsText = initialsText
    this.nameText = nameText
    this.colorFilter = filter

    this.layoutCard()
    this.targetX = this.computeSlotX(spec.slot)
    this.currentX = this.targetX
    root.x = this.currentX
    root.y = this.computeBaseY()

    await this.update(spec, ++this.latestRequestId)
  }

  async update(spec: StageActorSpec, requestId: number): Promise<void> {
    if (!this.mounted || !this.root) return
    if (requestId < this.latestRequestId) return
    this.latestRequestId = requestId

    const prevEmotion = this.spec?.emotion
    this.spec = { ...spec }
    this.targetX = this.computeSlotX(spec.slot)
    this.targetScale = spec.isSpeaking ? SPEAKING_SCALE : 1
    this.targetAlpha = 1
    this.targetBrightness = spec.isSpeaking ? SPEAKING_BRIGHTNESS : IDLE_BRIGHTNESS
    this.root.zIndex = spec.isSpeaking ? 20 : 10

    if (this.nameText) this.nameText.text = spec.displayName
    if (this.initialsText) this.initialsText.text = initials(spec.displayName)
    this.layoutCard()

    if (prevEmotion && prevEmotion !== spec.emotion) {
      this.triggerEmotionFx(spec.emotion)
    }

    const desiredUrl = (spec.expressions?.[spec.emotion] || spec.baseUrl || '').trim()
    if (desiredUrl && desiredUrl !== this.activeUrl) {
      await this.loadAvatar(desiredUrl, requestId)
    } else if (!desiredUrl && this.avatarSprite && this.initialsText) {
      this.avatarSprite.visible = false
      this.initialsText.visible = true
    }
  }

  resize(viewport: StageViewport): void {
    this.viewport = { ...viewport }
    if (!this.root || !this.spec) return
    this.layoutCard()
    this.targetX = this.computeSlotX(this.spec.slot)
    this.currentX = this.targetX
    this.root.x = this.currentX
    this.root.y = this.computeBaseY()
  }

  triggerEmotionFx(emotion: CanonicalEmotion): void {
    this.fx = createEmotionFx(emotion)
  }

  tick(deltaSeconds: number): boolean {
    if (!this.mounted || !this.root) return false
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

    this.root.x = this.currentX + offsetX
    this.root.y = this.computeBaseY() + offsetY
    this.root.rotation = rotation
    this.root.alpha = this.currentAlpha
    this.root.scale.set(this.currentScale * scaleMul, this.currentScale * scaleMul)
    return animating
  }

  unmount(): void {
    this.mounted = false
    this.latestRequestId += 1
    if (this.activeUrl) {
      this.pool.releaseTexture(this.activeUrl)
      this.activeUrl = ''
    }
    this.cardBg?.removeFromParent()
    this.cardBg?.destroy()
    this.avatarFrame?.removeFromParent()
    this.avatarFrame?.destroy()
    this.avatarSprite?.removeFromParent()
    this.avatarSprite?.destroy()
    this.maskGraphics?.removeFromParent()
    this.maskGraphics?.destroy()
    this.initialsText?.removeFromParent()
    this.initialsText?.destroy()
    this.nameText?.removeFromParent()
    this.nameText?.destroy()
    this.root?.removeFromParent()
    this.root?.destroy()
    this.root = null
    this.cardBg = null
    this.avatarFrame = null
    this.avatarSprite = null
    this.maskGraphics = null
    this.initialsText = null
    this.nameText = null
    this.colorFilter = null
    this.fx = null
  }

  private computeSlotX(slot: StageActorSpec['slot']): number {
    return this.viewport.width * getSlotNormalizedX(slot)
  }

  private computeCardMetrics() {
    const h = Math.max(200, Math.min(320, this.viewport.height * 0.42))
    const w = Math.round(h * 0.72)
    return { w, h, avatarRadius: Math.round(Math.min(w, h) * 0.34) }
  }

  private computeBaseY(): number {
    return this.viewport.height * 0.56
  }

  private layoutCard(): void {
    if (!this.cardBg || !this.avatarFrame || !this.avatarSprite || !this.initialsText || !this.nameText) {
      return
    }
    const { w, h, avatarRadius } = this.computeCardMetrics()
    const isSpeaking = Boolean(this.spec?.isSpeaking)
    const borderColor = isSpeaking ? 0xf8ca7a : 0xffffff
    const borderAlpha = isSpeaking ? 0.65 : 0.2

    this.cardBg.clear()
    this.cardBg
      .roundRect(-w / 2, -h, w, h, 24)
      .fill({ color: 0x111827, alpha: 0.72 })
      .stroke({ width: isSpeaking ? 2.5 : 1.5, color: borderColor, alpha: borderAlpha })

    const avatarY = -h * 0.58
    this.avatarFrame.clear()
    this.avatarFrame
      .circle(0, avatarY, avatarRadius + 4)
      .fill({ color: 0x202c46, alpha: 0.9 })
      .stroke({ width: 2, color: borderColor, alpha: isSpeaking ? 0.85 : 0.3 })

    this.initialsText.x = 0
    this.initialsText.y = avatarY
    this.avatarSprite.x = 0
    this.avatarSprite.y = avatarY

    if (this.avatarSprite.visible && this.avatarSprite.texture.width > 0) {
      const targetSize = avatarRadius * 1.9
      const texMin = Math.min(this.avatarSprite.texture.width, this.avatarSprite.texture.height) || 1
      const scale = targetSize / texMin
      this.avatarSprite.scale.set(scale, scale)
    }

    this.nameText.x = 0
    this.nameText.y = -h * 0.16
  }

  private async loadAvatar(url: string, requestId: number): Promise<void> {
    let texture
    try {
      texture = await this.pool.acquireTexture(url)
    } catch {
      this.pool.releaseTexture(url)
      return
    }

    if (!this.mounted || !this.avatarSprite || !this.initialsText || requestId !== this.latestRequestId) {
      this.pool.releaseTexture(url)
      return
    }

    const previousUrl = this.activeUrl
    this.activeUrl = url
    this.avatarSprite.texture = texture
    this.avatarSprite.visible = true
    this.initialsText.visible = false
    this.layoutCard()

    if (previousUrl && previousUrl !== url) {
      this.pool.releaseTexture(previousUrl)
    }
  }
}
