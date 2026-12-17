/**
 * True 21-Frame 4-Direction Animated CharacterSprite ported from MIT WorldX.
 * Uses 1024x1024 6x5 spritesheets (frameWidth=170, frameHeight=204):
 * - Frames 0..5: walk-left (flipX=true for walk-right)
 * - Frames 6..11: walk-down
 * - Frames 12..17: walk-up
 * - Frame 18: idle-down | Frame 19: idle-up | Frame 20: idle-left (flipX=true for idle-right)
 */

import Phaser from 'phaser'

export type FacingDirection = 'down' | 'up' | 'left' | 'right'

export const SPRITE_FRAME_WIDTH = 170
export const SPRITE_FRAME_HEIGHT = 204
export const SPRITE_WALK_FPS = 8

export interface CharacterMetrics {
  spriteWidth: number
  spriteHeight: number
  shadowWidth: number
  shadowHeight: number
  shadowOffsetY: number
  headOffsetPx: number
}

export function computeCharacterMetrics(mapWidth: number, mapHeight: number): CharacterMetrics {
  const spriteHeight = (mapWidth + mapHeight) * 0.04
  const spriteWidth = spriteHeight * (SPRITE_FRAME_WIDTH / SPRITE_FRAME_HEIGHT)
  return {
    spriteWidth,
    spriteHeight,
    shadowWidth: spriteWidth * 0.34,
    shadowHeight: Math.max(4, spriteWidth * 0.13),
    shadowOffsetY: Math.max(2, spriteWidth * 0.06),
    headOffsetPx: spriteHeight * 0.85 * 0.86,
  }
}

export class CharacterSprite extends Phaser.GameObjects.Container {
  readonly characterId: string
  readonly metrics: CharacterMetrics
  facing: FacingDirection = 'down'
  isMoving = false
  currentLocationId = 'main_area'

  private shadow: Phaser.GameObjects.Ellipse
  private spriteObj: Phaser.GameObjects.Sprite
  private textureKey = ''
  private hasSheet = false
  private isTokenMode = false
  private walkBouncePhase = 0
  private pathQueue: Array<{ x: number; y: number }> = []
  private onPathDone: (() => void) | null = null

  constructor(
    scene: Phaser.Scene,
    x: number,
    y: number,
    config: {
      characterId: string
      textureKey: string
      metrics: CharacterMetrics
      fallbackColor?: number
    },
  ) {
    super(scene, x, y)
    this.characterId = config.characterId
    this.metrics = config.metrics
    this.textureKey = config.textureKey

    this.shadow = scene.add.ellipse(
      0,
      config.metrics.shadowOffsetY,
      config.metrics.shadowWidth,
      config.metrics.shadowHeight,
      0x000000,
      0.38,
    )

    this.hasSheet = this.checkValidSheet(scene, config.textureKey)
    this.spriteObj = scene.add.sprite(0, 0, this.hasSheet ? config.textureKey : '__DEFAULT', this.hasSheet ? 18 : 0)
    this.spriteObj.setOrigin(0.5, 0.85)
    this.spriteObj.setDisplaySize(config.metrics.spriteWidth, config.metrics.spriteHeight)
    if (!this.hasSheet) {
      this.spriteObj.setVisible(false)
    } else {
      this.registerAnimations(config.textureKey)
      this.setIdle('down')
    }

    this.add([this.shadow, this.spriteObj])

    const hitW = config.metrics.spriteWidth * 0.72
    const hitH = config.metrics.spriteHeight * 0.92
    this.setInteractive({
      hitArea: new Phaser.Geom.Rectangle(-hitW / 2, -config.metrics.spriteHeight * 0.82, hitW, hitH),
      hitAreaCallback: Phaser.Geom.Rectangle.Contains,
      useHandCursor: true,
    })

    this.on('pointerover', () => {
      if (this.hasSheet) this.spriteObj.setTint(0xe0e7ff)
    })
    this.on('pointerout', () => {
      if (this.hasSheet) this.spriteObj.clearTint()
    })

    scene.add.existing(this)
    this.setDepth(y)
  }

  private checkValidSheet(scene: Phaser.Scene, key: string): boolean {
    if (!key || !scene.textures.exists(key)) return false
    const tex = scene.textures.get(key)
    return tex.frameTotal >= 21
  }

  applyLoadedSheet(newTextureKey: string): void {
    if (!this.scene || !this.checkValidSheet(this.scene, newTextureKey)) return
    this.textureKey = newTextureKey
    this.hasSheet = true
    this.isTokenMode = false
    this.spriteObj.setPosition(0, 0)
    this.spriteObj.setRotation(0)
    this.scene.textures.get(newTextureKey).setFilter(Phaser.Textures.FilterMode.LINEAR)
    this.registerAnimations(newTextureKey)
    this.spriteObj.setTexture(newTextureKey, 18)
    this.spriteObj.setDisplaySize(this.metrics.spriteWidth, this.metrics.spriteHeight)
    this.spriteObj.setVisible(true)
    if (this.isMoving) this.playWalk(this.facing)
    else this.setIdle(this.facing)
  }

  /** Zero-friction Portrait Token mode: renders any single portrait as a brass-framed RPG standee! */
  applyTokenTexture(tokenTextureKey: string): void {
    if (!this.scene || !this.scene.textures.exists(tokenTextureKey)) return
    this.textureKey = tokenTextureKey
    this.hasSheet = true
    this.isTokenMode = true
    this.spriteObj.stop()
    this.spriteObj.setTexture(tokenTextureKey)
    const tokenW = this.metrics.spriteWidth * 0.72
    const tokenH = tokenW * 1.15
    this.spriteObj.setDisplaySize(tokenW, tokenH)
    this.spriteObj.setFlipX(false)
    this.spriteObj.setPosition(0, 0)
    this.spriteObj.setRotation(0)
    this.spriteObj.setVisible(true)
  }

  private registerAnimations(key: string): void {
    const anims = this.scene.anims
    if (!anims.exists(`${key}:walk-left`)) {
      anims.create({
        key: `${key}:walk-left`,
        frames: anims.generateFrameNumbers(key, { start: 0, end: 5 }),
        frameRate: SPRITE_WALK_FPS,
        repeat: -1,
      })
    }
    if (!anims.exists(`${key}:walk-down`)) {
      anims.create({
        key: `${key}:walk-down`,
        frames: anims.generateFrameNumbers(key, { start: 6, end: 11 }),
        frameRate: SPRITE_WALK_FPS,
        repeat: -1,
      })
    }
    if (!anims.exists(`${key}:walk-up`)) {
      anims.create({
        key: `${key}:walk-up`,
        frames: anims.generateFrameNumbers(key, { start: 12, end: 17 }),
        frameRate: SPRITE_WALK_FPS,
        repeat: -1,
      })
    }
  }

  setIdle(dir: FacingDirection): void {
    this.facing = dir
    if (!this.hasSheet) return
    if (this.isTokenMode) {
      this.spriteObj.setPosition(0, 0)
      this.spriteObj.setRotation(0)
      return
    }
    this.spriteObj.stop()
    if (dir === 'down') {
      this.spriteObj.setFlipX(false)
      this.spriteObj.setFrame(18)
    } else if (dir === 'up') {
      this.spriteObj.setFlipX(false)
      this.spriteObj.setFrame(19)
    } else if (dir === 'left') {
      this.spriteObj.setFlipX(false)
      this.spriteObj.setFrame(20)
    } else {
      this.spriteObj.setFlipX(true)
      this.spriteObj.setFrame(20)
    }
  }

  playWalk(dir: FacingDirection): void {
    this.facing = dir
    if (!this.hasSheet || this.isTokenMode) return
    const key =
      dir === 'left' || dir === 'right'
        ? `${this.textureKey}:walk-left`
        : dir === 'up'
          ? `${this.textureKey}:walk-up`
          : `${this.textureKey}:walk-down`
    this.spriteObj.setFlipX(dir === 'right')
    const cur = this.spriteObj.anims?.currentAnim?.key
    if (cur !== key || !this.spriteObj.anims.isPlaying) {
      this.spriteObj.play(key, true)
    }
  }

  faceTowards(tx: number, ty: number): void {
    const dx = tx - this.x
    const dy = ty - this.y
    const dir: FacingDirection =
      Math.abs(dx) >= Math.abs(dy) ? (dx < 0 ? 'left' : 'right') : dy < 0 ? 'up' : 'down'
    this.setIdle(dir)
  }

  setPath(waypoints: Array<{ x: number; y: number }>, onDone?: () => void): void {
    this.pathQueue = waypoints.map((p) => ({ x: p.x, y: p.y }))
    this.onPathDone = onDone ?? null
    this.isMoving = this.pathQueue.length > 0
    if (!this.isMoving) {
      this.setIdle(this.facing)
      this.onPathDone?.()
      this.onPathDone = null
    }
  }

  hasPath(): boolean {
    return this.pathQueue.length > 0
  }

  clearPathOnly(): void {
    this.pathQueue = []
    this.onPathDone = null
    this.isMoving = false
  }

  stopMoving(): void {
    this.pathQueue = []
    this.onPathDone = null
    this.isMoving = false
    this.setIdle(this.facing)
  }

  stepMovement(dt: number, speedMultiplier = 1): void {
    if (this.pathQueue.length === 0) {
      if (this.isMoving) {
        this.isMoving = false
        this.setIdle(this.facing)
        const cb = this.onPathDone
        this.onPathDone = null
        cb?.()
      }
      return
    }

    const speed = Math.max(96, this.metrics.spriteHeight * 1.15) * speedMultiplier
    const target = this.pathQueue[0]
    const dx = target.x - this.x
    const dy = target.y - this.y
    const dist = Math.hypot(dx, dy)

    // Look ahead up to 3 waypoints + apply 1.35x axis hysteresis to eliminate diagonal stair-step direction flicker
    const look = this.pathQueue[Math.min(2, this.pathQueue.length - 1)]
    const ldx = look.x - this.x
    const ldy = look.y - this.y
    const absX = Math.abs(ldx)
    const absY = Math.abs(ldy)
    let dir: FacingDirection = this.facing
    if (absX > 2 || absY > 2) {
      const currentlyHorizontal = this.facing === 'left' || this.facing === 'right'
      if (this.isMoving && currentlyHorizontal) {
        dir = absY > absX * 1.35 ? (ldy < 0 ? 'up' : 'down') : ldx < 0 ? 'left' : 'right'
      } else if (this.isMoving && !currentlyHorizontal) {
        dir = absX > absY * 1.35 ? (ldx < 0 ? 'left' : 'right') : ldy < 0 ? 'up' : 'down'
      } else {
        dir = absX >= absY ? (ldx < 0 ? 'left' : 'right') : ldy < 0 ? 'up' : 'down'
      }
    }
    this.playWalk(dir)
    if (this.isTokenMode) {
      this.walkBouncePhase += dt * 11 * speedMultiplier
      this.spriteObj.y = -Math.abs(Math.sin(this.walkBouncePhase)) * 7.5
      this.spriteObj.rotation = Math.sin(this.walkBouncePhase) * 0.065
    }

    if (dist <= speed * dt + 2) {
      this.setPosition(target.x, target.y)
      this.pathQueue.shift()
    } else {
      this.x += (dx / dist) * speed * dt
      this.y += (dy / dist) * speed * dt
    }
    this.setDepth(this.y)

    if (this.pathQueue.length === 0) {
      this.isMoving = false
      this.setIdle(this.facing)
      const cb = this.onPathDone
      this.onPathDone = null
      cb?.()
    }
  }
}
