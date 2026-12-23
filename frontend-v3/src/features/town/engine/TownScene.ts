import Phaser from 'phaser'
import { api } from '@/api/client'
import { useTownStore } from '../store'
import {
  CharacterSprite,
  type CharacterMetrics,
  SPRITE_FRAME_HEIGHT,
  SPRITE_FRAME_WIDTH,
  computeCharacterMetrics,
} from './CharacterSprite'
import { MapManager, type TiledMapJson } from './MapManager'
import { PathfindingManager } from './PathfindingManager'
import { getWorldMapConfig } from './worldMaps'
import {
  DEFAULT_FALLBACK_SHEET,
  resolveBackgroundUrl,
  resolveNpcSheetUrl,
  resolveSceneThemeKey,
  resolveTmjUrl,
  sheetKeyForUrl,
  type RainDrop,
} from './sceneAssets'
import {
  choreographSpotlight,
  spawnOrSyncNpcs,
  spawnPlayerAvatar,
  updateNpcs,
  updatePlayer,
} from './sceneEntities'
import { updateWeather } from './sceneEnvironment'
import type { TownSceneHost, TownSceneKeys } from './sceneHost'
import { setupPointerControls, syncLayer1PlotOverrides, updateCamera } from './sceneInteraction'
import { publishProjectionFrame } from './sceneProjection'

export class TownScene extends Phaser.Scene implements TownSceneHost {
  mapManager = new MapManager()
  pathfinder!: PathfindingManager
  metrics!: CharacterMetrics

  mapW = 2752
  mapH = 1536
  private mapImage: Phaser.GameObjects.Image | null = null
  hoverGfx!: Phaser.GameObjects.Graphics
  propGfx!: Phaser.GameObjects.Graphics
  weatherGfx!: Phaser.GameObjects.Graphics
  atmosphereGfx!: Phaser.GameObjects.Graphics
  charFxGfx!: Phaser.GameObjects.Graphics
  entityLayer!: Phaser.GameObjects.Container

  npcSprites = new Map<string, CharacterSprite>()
  npcIdleCooldown = new Map<string, number>()
  playerSprite: CharacterSprite | null = null
  playerKbMoving = false
  lastAvatarSheetUrl = ''

  keys!: TownSceneKeys

  rainDrops: RainDrop[] = []
  isDragging = false
  dragMoved = false
  dragStartX = 0
  dragStartY = 0
  camStartX = 0
  camStartY = 0
  minZoom = 0.42
  targetZoom = 0.62

  ready = false
  destroyed = false
  lastSpotlightId = ''
  lastCameraCmdSeq = 0
  lastNpcCount = 0
  lastSceneVersion = -1
  lastReplayIdx = -1
  stepSoundTimer = 0
  queuedSheetUrls = new Set<string>()
  plotOverlayMap = new Map<string, Phaser.GameObjects.Image>()
  plotOverlayUrlMap = new Map<string, string>()
  propSpriteMap = new Map<string, Phaser.GameObjects.Image>()
  propSpriteUrlMap = new Map<string, string>()
  pendingTokenUrls = new Set<string>()

  constructor() {
    super('TownScene')
  }

  create() {
    const store = useTownStore()
    const town = store.activeTown
    if (!town) return

    this.cameras.main.setBackgroundColor('#0c1220')
    this.entityLayer = this.add.container(0, 0).setDepth(10)
    this.hoverGfx = this.add.graphics().setDepth(6)
    this.propGfx = this.add.graphics().setDepth(8)
    this.atmosphereGfx = this.add.graphics().setScrollFactor(0).setDepth(910)
    this.charFxGfx = this.add.graphics().setDepth(915)
    this.weatherGfx = this.add.graphics().setScrollFactor(0).setDepth(940)

    for (let i = 0; i < 85; i++) {
      this.rainDrops.push({
        x: -500 + Math.random() * 2700,
        y: -420 + Math.random() * 1900,
        len: 14 + Math.random() * 10,
        speed: 480 + Math.random() * 180,
      })
    }

    const kb = this.input.keyboard!
    this.keys = {
      W: kb.addKey(Phaser.Input.Keyboard.KeyCodes.W, false),
      A: kb.addKey(Phaser.Input.Keyboard.KeyCodes.A, false),
      S: kb.addKey(Phaser.Input.Keyboard.KeyCodes.S, false),
      D: kb.addKey(Phaser.Input.Keyboard.KeyCodes.D, false),
      UP: kb.addKey(Phaser.Input.Keyboard.KeyCodes.UP, false),
      DOWN: kb.addKey(Phaser.Input.Keyboard.KeyCodes.DOWN, false),
      LEFT: kb.addKey(Phaser.Input.Keyboard.KeyCodes.LEFT, false),
      RIGHT: kb.addKey(Phaser.Input.Keyboard.KeyCodes.RIGHT, false),
    }

    setupPointerControls(this)
    this.scale.on('resize', () => this.updateMinZoom())
    this.events.once(Phaser.Scenes.Events.SHUTDOWN, () => {
      this.destroyed = true
    })
    this.events.once(Phaser.Scenes.Events.DESTROY, () => {
      this.destroyed = true
    })

    void this.bootWorldAsync()
  }

  private async bootWorldAsync(): Promise<void> {
    const store = useTownStore()
    const town = store.activeTown
    if (!town || this.destroyed) return

    // 1. Load exact Tiled .tmj collision & regions (auto-resolves legacy saves to crisp hd21 TMJ)
    const themeKey = resolveSceneThemeKey(town.themeId)
    const tmjUrl = resolveTmjUrl(town.tmjUrl || '', themeKey)
    let loadedTmj = false
    if (tmjUrl) {
      try {
        if (tmjUrl.startsWith('/api/')) {
          const json = await api<TiledMapJson>(tmjUrl.slice(4))
          if (!this.destroyed && json?.layers) {
            this.mapManager.loadFromTiledJSON(json)
            loadedTmj = true
          }
        } else {
          const res = await fetch(tmjUrl)
          if (res.ok && !this.destroyed) {
            const json = (await res.json()) as TiledMapJson
            this.mapManager.loadFromTiledJSON(json)
            loadedTmj = true
          }
        }
      } catch {
        // Fallback below
      }
    }
    if (!loadedTmj) {
      this.mapManager.loadLegacyTheme(town.themeId || 'mistbrook')
    }

    if (this.destroyed) return

    this.mapW = this.mapManager.pixelWidth
    this.mapH = this.mapManager.pixelHeight
    this.metrics = computeCharacterMetrics(this.mapW, this.mapH)
    this.pathfinder = new PathfindingManager(this.mapManager)

    // 2. Queue background image + all 21-frame 4-direction spritesheets
    const bgUrl = resolveBackgroundUrl(
      town.mapUrl || '',
      themeKey,
      getWorldMapConfig(themeKey).mapUrl,
    )
    const bgKey = `bg_${sheetKeyForUrl(bgUrl)}`
    let needsLoad = false

    if (!this.textures.exists(bgKey)) {
      this.load.image(bgKey, bgUrl)
      needsLoad = true
    }

    const urlsToLoad = new Set<string>()
    const avatarUrl = store.avatarSpriteUrl || DEFAULT_FALLBACK_SHEET
    if (!avatarUrl.startsWith('token:')) urlsToLoad.add(avatarUrl)
    town.npcs.forEach((npc, idx) => {
      const sUrl = resolveNpcSheetUrl(npc, themeKey, idx)
      if (!sUrl.startsWith('token:')) urlsToLoad.add(sUrl)
    })

    for (const url of urlsToLoad) {
      const k = sheetKeyForUrl(url)
      if (!this.textures.exists(k) && !this.queuedSheetUrls.has(k)) {
        this.queuedSheetUrls.add(k)
        this.load.spritesheet(k, url, {
          frameWidth: SPRITE_FRAME_WIDTH,
          frameHeight: SPRITE_FRAME_HEIGHT,
        })
        needsLoad = true
      }
    }

    const finalize = () => {
      if (this.destroyed) return
      if (this.textures.exists(bgKey)) {
        this.textures.get(bgKey).setFilter(Phaser.Textures.FilterMode.LINEAR)
        this.mapImage?.destroy()
        this.mapImage = this.add.image(0, 0, bgKey).setOrigin(0, 0).setDisplaySize(this.mapW, this.mapH).setDepth(1)
      }

      spawnOrSyncNpcs(this)
      spawnPlayerAvatar(this)
      syncLayer1PlotOverrides(this)

      // Fit camera cleanly to cover viewport
      this.updateMinZoom()
      const dpr = this.getBackingDpr()
      this.targetZoom = Math.max(this.minZoom * 1.02, Math.min(0.82 * dpr, this.minZoom * 1.08))
      const cam = this.cameras.main
      cam.setBounds(0, 0, this.mapW, this.mapH)
      cam.setZoom(this.targetZoom)
      cam.centerOn(this.mapW * 0.5, this.mapH * 0.52)

      this.ready = true
    }

    if (needsLoad) {
      this.load.once('complete', finalize)
      this.load.start()
    } else {
      finalize()
    }
  }

  getBackingDpr(): number {
    const cssW = this.scale.canvas?.clientWidth || this.scale.width
    return Math.max(1, Math.min(2, this.scale.width / Math.max(1, cssW)))
  }

  updateMinZoom(): void {
    const vw = Math.max(320, this.scale.width)
    const vh = Math.max(240, this.scale.height)
    const dpr = this.getBackingDpr()
    this.minZoom = Math.max(vw / this.mapW, vh / this.mapH, 0.36 * dpr)
    this.targetZoom = Math.max(this.minZoom, Math.min(1.85 * dpr, this.targetZoom))
    this.cameras.main.setBounds(0, 0, this.mapW, this.mapH)
  }

  update(_time: number, deltaMs: number) {
    if (!this.ready) return
    const store = useTownStore()
    if (!store.activeTown) return

    const dt = Math.min(deltaMs, 50) / 1000
    if (store.activeTown.npcs.length !== this.lastNpcCount) {
      spawnOrSyncNpcs(this)
    }
    if (store.sceneVersion !== this.lastSceneVersion) {
      this.lastSceneVersion = store.sceneVersion
      syncLayer1PlotOverrides(this)
    }

    choreographSpotlight(this)
    updateNpcs(this, dt)
    updatePlayer(this, dt)
    updateCamera(this, dt)
    updateWeather(this, dt)
    publishProjectionFrame(this)
  }
}
