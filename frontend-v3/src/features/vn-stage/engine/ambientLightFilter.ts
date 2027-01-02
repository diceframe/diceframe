import type {
  StageAmbientPreset,
  StageContainerLike,
  StageGraphicsLike,
  StagePixiModule,
  StageViewport,
} from './types'

interface AmbientParticle {
  x: number
  y: number
  vx: number
  vy: number
  size: number
  alpha: number
  phase: number
  rot: number
}

interface PresetPalette {
  tintColor: number
  tintAlpha: number
  glowColor: number
  glowAlpha: number
  particleColor: number
  particleCount: number
}

const PRESET_PALETTES: Record<Exclude<StageAmbientPreset, 'none'>, PresetPalette> = {
  warm: {
    tintColor: 0xffd089,
    tintAlpha: 0.1,
    glowColor: 0xffe4b5,
    glowAlpha: 0.14,
    particleColor: 0xfff1d0,
    particleCount: 22,
  },
  night: {
    tintColor: 0x162447,
    tintAlpha: 0.24,
    glowColor: 0x5c85d6,
    glowAlpha: 0.1,
    particleColor: 0xd9e8ff,
    particleCount: 26,
  },
  rain: {
    tintColor: 0x26384d,
    tintAlpha: 0.18,
    glowColor: 0x8fb4d8,
    glowAlpha: 0.08,
    particleColor: 0xcbe4f9,
    particleCount: 44,
  },
  snow: {
    tintColor: 0xdce8f7,
    tintAlpha: 0.08,
    glowColor: 0xffffff,
    glowAlpha: 0.1,
    particleColor: 0xffffff,
    particleCount: 38,
  },
  sakura: {
    tintColor: 0xffd6e4,
    tintAlpha: 0.08,
    glowColor: 0xffc2d6,
    glowAlpha: 0.12,
    particleColor: 0xffb7cf,
    particleCount: 26,
  },
}

/**
 * Pure PixiJS Graphics ambient lighting and lightweight weather particle layer.
 * Uses subtle radial glow overlays so foreground character sprites blend seamlessly
 * into the active scene background without looking like pasted stickers.
 */
export class AmbientLightLayer {
  private readonly pixi: StagePixiModule
  private readonly backContainer: StageContainerLike
  private readonly overlayContainer: StageContainerLike
  private readonly backTint: StageGraphicsLike
  private readonly vignetteOverlay: StageGraphicsLike
  private readonly particleGraphics: StageGraphicsLike
  private readonly glowOverlay: StageGraphicsLike
  private preset: StageAmbientPreset = 'none'
  private vignetteActive = false
  private viewport: StageViewport = { width: 1280, height: 720, scale: 1 }
  private particles: AmbientParticle[] = []
  private elapsed = 0

  constructor(
    pixi: StagePixiModule,
    ambientBackLayer: StageContainerLike,
    lightingOverlayLayer: StageContainerLike,
  ) {
    this.pixi = pixi
    this.backContainer = ambientBackLayer
    this.overlayContainer = lightingOverlayLayer

    this.backTint = new pixi.Graphics()
    this.vignetteOverlay = new pixi.Graphics()
    this.particleGraphics = new pixi.Graphics()
    this.glowOverlay = new pixi.Graphics()

    this.backContainer.addChild(this.backTint, this.vignetteOverlay, this.particleGraphics)
    this.overlayContainer.addChild(this.glowOverlay)
    this.redrawVignette()
    this.redrawStaticLayers()
  }

  get hasVignette(): boolean {
    return this.vignetteActive
  }

  setVignetteActive(active: boolean): void {
    if (this.vignetteActive === active) return
    this.vignetteActive = active
    this.redrawVignette()
  }

  get currentPreset(): StageAmbientPreset {
    return this.preset
  }

  get hasActiveAnimation(): boolean {
    return this.preset !== 'none'
  }

  setPreset(preset: StageAmbientPreset): void {
    if (this.preset === preset) return
    this.preset = preset
    this.elapsed = 0
    this.seedParticles()
    this.redrawStaticLayers()
    this.drawParticles()
  }

  resize(viewport: StageViewport): void {
    this.viewport = { ...viewport }
    this.seedParticles()
    this.redrawVignette()
    this.redrawStaticLayers()
    this.drawParticles()
  }

  update(deltaSeconds: number): void {
    if (this.preset === 'none' || !this.particles.length) return
    const dt = Math.min(Math.max(deltaSeconds, 0), 0.1)
    this.elapsed += dt
    const { width, height } = this.viewport

    for (const p of this.particles) {
      p.phase += dt
      if (this.preset === 'rain') {
        p.x += p.vx * dt
        p.y += p.vy * dt
      } else if (this.preset === 'snow') {
        p.x += (p.vx + Math.sin(p.phase * 1.4) * 14) * dt
        p.y += p.vy * dt
      } else if (this.preset === 'sakura') {
        p.x += (p.vx + Math.sin(p.phase * 2.1) * 24) * dt
        p.y += p.vy * dt
        p.rot += dt * 1.8
      } else if (this.preset === 'warm') {
        p.x += Math.sin(p.phase * 0.7) * 6 * dt
        p.y += p.vy * dt
      } else {
        // night firefly / star twinkle
        p.x += Math.sin(p.phase * 0.5) * 4 * dt
        p.y += Math.cos(p.phase * 0.4) * 3 * dt
      }

      if (p.y > height + 24) {
        p.y = -18
        p.x = Math.random() * width
      } else if (p.y < -24) {
        p.y = height + 18
        p.x = Math.random() * width
      }
      if (p.x > width + 32) p.x = -24
      if (p.x < -32) p.x = width + 24
    }

    this.drawParticles()
  }

  destroy(): void {
    this.particles = []
    this.backTint.removeFromParent()
    this.vignetteOverlay.removeFromParent()
    this.particleGraphics.removeFromParent()
    this.glowOverlay.removeFromParent()
    this.backTint.destroy()
    this.vignetteOverlay.destroy()
    this.particleGraphics.destroy()
    this.glowOverlay.destroy()
  }

  private redrawVignette(): void {
    // Smooth cinema radial vignette is rendered via CSS on VnStageView so edges
    // never show hard stepped Pixi rectangle seams across bright skies.
    this.vignetteOverlay.clear()
  }

  private seedParticles(): void {
    if (this.preset === 'none') {
      this.particles = []
      return
    }
    const palette = PRESET_PALETTES[this.preset]
    const { width, height } = this.viewport
    this.particles = Array.from({ length: palette.particleCount }, () => {
      const rand = Math.random()
      switch (this.preset) {
        case 'rain':
          return {
            x: Math.random() * width,
            y: Math.random() * height,
            vx: -110 - rand * 55,
            vy: 560 + rand * 220,
            size: 12 + rand * 16,
            alpha: 0.25 + rand * 0.35,
            phase: rand * Math.PI * 2,
            rot: 0,
          }
        case 'snow':
          return {
            x: Math.random() * width,
            y: Math.random() * height,
            vx: -8 + rand * 16,
            vy: 38 + rand * 48,
            size: 2 + rand * 3.2,
            alpha: 0.35 + rand * 0.45,
            phase: rand * Math.PI * 2,
            rot: 0,
          }
        case 'sakura':
          return {
            x: Math.random() * width,
            y: Math.random() * height,
            vx: -28 - rand * 22,
            vy: 36 + rand * 34,
            size: 4 + rand * 4,
            alpha: 0.48 + rand * 0.38,
            phase: rand * Math.PI * 2,
            rot: rand * Math.PI,
          }
        case 'warm':
          return {
            x: Math.random() * width,
            y: Math.random() * height,
            vx: 0,
            vy: -12 - rand * 14,
            size: 2 + rand * 2.8,
            alpha: 0.2 + rand * 0.35,
            phase: rand * Math.PI * 2,
            rot: 0,
          }
        default:
          return {
            x: Math.random() * width,
            y: Math.random() * height,
            vx: 0,
            vy: 0,
            size: 1.5 + rand * 2.2,
            alpha: 0.2 + rand * 0.55,
            phase: rand * Math.PI * 2,
            rot: 0,
          }
      }
    })
  }

  private redrawStaticLayers(): void {
    this.backTint.clear()
    this.glowOverlay.clear()

    if (this.preset === 'none') {
      this.particleGraphics.clear()
      return
    }

    const palette = PRESET_PALETTES[this.preset]
    const { width, height } = this.viewport

    this.backTint
      .rect(0, 0, width, height)
      .fill({ color: palette.tintColor, alpha: palette.tintAlpha })

    // Layered ambient glow circles simulate soft directional light bleeding across sprites.
    const cx = this.preset === 'warm' ? width * 0.8 : width * 0.5
    const cy = this.preset === 'night' ? height * 0.14 : height * 0.24
    const maxRadius = Math.max(width, height) * 0.72
    this.glowOverlay
      .circle(cx, cy, maxRadius)
      .fill({ color: palette.glowColor, alpha: palette.glowAlpha * 0.45 })
    this.glowOverlay
      .circle(cx, cy, maxRadius * 0.55)
      .fill({ color: palette.glowColor, alpha: palette.glowAlpha * 0.55 })
    this.glowOverlay
      .rect(0, height * 0.72, width, height * 0.28)
      .fill({ color: palette.tintColor, alpha: palette.tintAlpha * 0.65 })
  }

  private drawParticles(): void {
    this.particleGraphics.clear()
    if (this.preset === 'none' || !this.particles.length) return
    const palette = PRESET_PALETTES[this.preset]

    for (const p of this.particles) {
      if (this.preset === 'rain') {
        this.particleGraphics
          .moveTo(p.x, p.y)
          .lineTo(p.x - p.size * 0.22, p.y + p.size)
          .stroke({ width: 1.4, color: palette.particleColor, alpha: p.alpha })
      } else if (this.preset === 'sakura') {
        this.particleGraphics
          .ellipse(p.x, p.y, p.size * 1.15, p.size * 0.58)
          .fill({ color: palette.particleColor, alpha: p.alpha })
      } else if (this.preset === 'night') {
        const twinkle = 0.45 + 0.55 * Math.sin(this.elapsed * 2.2 + p.phase)
        this.particleGraphics
          .circle(p.x, p.y, p.size)
          .fill({ color: palette.particleColor, alpha: p.alpha * twinkle })
      } else {
        this.particleGraphics
          .circle(p.x, p.y, p.size)
          .fill({ color: palette.particleColor, alpha: p.alpha })
      }
    }
  }
}
