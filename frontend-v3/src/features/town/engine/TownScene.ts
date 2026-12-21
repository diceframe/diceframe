import Phaser from 'phaser'
import { api } from '@/api/client'
import { townSound } from '../sound'
import { useTownStore } from '../store'
import type { MinimapEntityDot, OverlayAnchor, TownNpc } from '../types'
import {
  CharacterSprite,
  type CharacterMetrics,
  type FacingDirection,
  SPRITE_FRAME_HEIGHT,
  SPRITE_FRAME_WIDTH,
  computeCharacterMetrics,
} from './CharacterSprite'
import { MapManager, type TiledMapJson } from './MapManager'
import { PathfindingManager } from './PathfindingManager'
import { getWorldMapConfig } from './worldMaps'

const FALLBACK_SHEETS_BY_WORLD: Record<string, string[]> = {
  qingyun: [
    '/v2-assets/town-assets/worlds/qingyun/characters/shen_shuang/spritesheet.webp',
    '/v2-assets/town-assets/worlds/qingyun/characters/hua_niang/spritesheet.webp',
    '/v2-assets/town-assets/worlds/qingyun/characters/su_mochen/spritesheet.webp',
    '/v2-assets/town-assets/worlds/qingyun/characters/gu_qing/spritesheet.webp',
    '/v2-assets/town-assets/worlds/qingyun/characters/lu_weng/spritesheet.webp',
    '/v2-assets/town-assets/worlds/qingyun/characters/a_zhu/spritesheet.webp',
    '/v2-assets/town-assets/worlds/qingyun/characters/liu_shan/spritesheet.webp',
  ],
  mistbrook: [
    '/v2-assets/town-assets/worlds/mistbrook/characters/aelin/spritesheet.webp',
    '/v2-assets/town-assets/worlds/mistbrook/characters/maeve/spritesheet.webp',
    '/v2-assets/town-assets/worlds/mistbrook/characters/orik/spritesheet.webp',
    '/v2-assets/town-assets/worlds/mistbrook/characters/clara/spritesheet.webp',
    '/v2-assets/town-assets/worlds/mistbrook/characters/bram/spritesheet.webp',
    '/v2-assets/town-assets/worlds/mistbrook/characters/finn/spritesheet.webp',
    '/v2-assets/town-assets/worlds/mistbrook/characters/raven/spritesheet.webp',
  ],
}

const DEFAULT_FALLBACK_SHEET = FALLBACK_SHEETS_BY_WORLD.qingyun[0]

function resolveNpcSheetUrl(npc: TownNpc, themeId: string, idx: number): string {
  const raw = (npc.spriteSheetUrl || '').trim()
  if (raw && !raw.includes('/worlds/bianjing/') && !raw.includes('/worlds/pixel_hamlet/')) {
    return raw
  }
  const pool = FALLBACK_SHEETS_BY_WORLD[themeId] ?? FALLBACK_SHEETS_BY_WORLD.mistbrook
  const shortId = npc.id.replace(/^npc-/, '')
  const matched = pool.find((u) => u.includes(`/characters/${shortId}/`))
  return matched || pool[idx % pool.length]
}

function sheetKeyForUrl(url: string): string {
  let h = 2166136261
  for (let i = 0; i < url.length; i++) {
    h ^= url.charCodeAt(i)
    h = Math.imul(h, 16777619)
  }
  return `wx21_${(h >>> 0).toString(36)}`
}

interface RainDrop {
  x: number
  y: number
  len: number
  speed: number
}

export class TownScene extends Phaser.Scene {
  private mapManager = new MapManager()
  private pathfinder!: PathfindingManager
  private metrics!: CharacterMetrics

  private mapW = 2752
  private mapH = 1536
  private mapImage: Phaser.GameObjects.Image | null = null
  private hoverGfx!: Phaser.GameObjects.Graphics
  private propGfx!: Phaser.GameObjects.Graphics
  private weatherGfx!: Phaser.GameObjects.Graphics
  private atmosphereGfx!: Phaser.GameObjects.Graphics
  private charFxGfx!: Phaser.GameObjects.Graphics
  private entityLayer!: Phaser.GameObjects.Container

  private npcSprites = new Map<string, CharacterSprite>()
  private npcIdleCooldown = new Map<string, number>()
  private playerSprite: CharacterSprite | null = null
  private playerKbMoving = false
  private lastAvatarSheetUrl = ''

  private keys!: {
    W: Phaser.Input.Keyboard.Key
    A: Phaser.Input.Keyboard.Key
    S: Phaser.Input.Keyboard.Key
    D: Phaser.Input.Keyboard.Key
    UP: Phaser.Input.Keyboard.Key
    DOWN: Phaser.Input.Keyboard.Key
    LEFT: Phaser.Input.Keyboard.Key
    RIGHT: Phaser.Input.Keyboard.Key
  }

  private rainDrops: RainDrop[] = []
  private isDragging = false
  private dragMoved = false
  private dragStartX = 0
  private dragStartY = 0
  private camStartX = 0
  private camStartY = 0
  private minZoom = 0.42
  private targetZoom = 0.62

  private ready = false
  private destroyed = false
  private lastSpotlightId = ''
  private lastCameraCmdSeq = 0
  private lastNpcCount = 0
  private lastSceneVersion = -1
  private lastReplayIdx = -1
  private stepSoundTimer = 0
  private queuedSheetUrls = new Set<string>()
  private plotOverlayMap = new Map<string, Phaser.GameObjects.Image>()
  private plotOverlayUrlMap = new Map<string, string>()
  private propSpriteMap = new Map<string, Phaser.GameObjects.Image>()
  private propSpriteUrlMap = new Map<string, string>()
  private pendingTokenUrls = new Set<string>()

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

    this.setupPointerControls()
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
    const themeKey = town.themeId === 'qingyun' || town.themeId === 'bianjing' ? 'qingyun' : 'mistbrook'
    const rawTmj = town.tmjUrl || ''
    const tmjUrl =
      rawTmj && !rawTmj.includes('/worlds/bianjing/') && !rawTmj.includes('/worlds/pixel_hamlet/')
        ? rawTmj
        : `/v2-assets/town-assets/worlds/${themeKey}/map.tmj`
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
    const rawBg = town.mapUrl || ''
    const bgUrl =
      rawBg && !rawBg.includes('/worlds/bianjing/') && !rawBg.includes('/worlds/pixel_hamlet/') && !rawBg.includes('/world_map.png')
        ? rawBg
        : getWorldMapConfig(themeKey).mapUrl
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

      this.spawnOrSyncNpcs()
      this.spawnPlayerAvatar()
      this.syncLayer1PlotOverrides()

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

  private ensureSheetLoaded(url: string, onReady: (texKey: string) => void): void {
    const cleanUrl = url || DEFAULT_FALLBACK_SHEET
    const key = sheetKeyForUrl(cleanUrl)
    if (this.textures.exists(key)) {
      onReady(key)
      return
    }
    if (!this.queuedSheetUrls.has(key)) {
      this.queuedSheetUrls.add(key)
      this.load.spritesheet(key, cleanUrl, {
        frameWidth: SPRITE_FRAME_WIDTH,
        frameHeight: SPRITE_FRAME_HEIGHT,
      })
      this.load.once('complete', () => {
        if (!this.destroyed && this.textures.exists(key)) {
          onReady(key)
        }
      })
      this.load.start()
    } else {
      this.load.once('complete', () => {
        if (!this.destroyed && this.textures.exists(key)) {
          onReady(key)
        }
      })
    }
  }

  /** Render any single portrait image into a brass-framed RPG standee token texture in Phaser. */
  private ensurePortraitTokenLoaded(portraitUrl: string, accentHex: string, onReady: (tokenKey: string) => void): void {
    const tokenKey = `tok_${sheetKeyForUrl(portraitUrl)}`
    if (this.textures.exists(tokenKey)) {
      onReady(tokenKey)
      return
    }
    if (this.pendingTokenUrls.has(tokenKey)) return
    this.pendingTokenUrls.add(tokenKey)
    const img = new Image()
    img.crossOrigin = 'anonymous'
    img.onload = () => {
      this.pendingTokenUrls.delete(tokenKey)
      if (this.destroyed || this.textures.exists(tokenKey)) {
        if (!this.destroyed && this.textures.exists(tokenKey)) onReady(tokenKey)
        return
      }
      const w = 140
      const h = 160
      const canvas = document.createElement('canvas')
      canvas.width = w
      canvas.height = h
      const ctx = canvas.getContext('2d')
      if (!ctx) return
      // Brass standee pedestal at feet
      ctx.fillStyle = '#4a2e14'
      ctx.beginPath()
      ctx.ellipse(w / 2, h - 16, 42, 13, 0, 0, Math.PI * 2)
      ctx.fill()
      ctx.strokeStyle = '#e7c275'
      ctx.lineWidth = 3
      ctx.stroke()
      // Portrait circular medallion body
      const cx = w / 2
      const cy = 72
      const r = 54
      ctx.save()
      ctx.beginPath()
      ctx.arc(cx, cy, r, 0, Math.PI * 2)
      ctx.closePath()
      ctx.clip()
      const s = Math.min(img.width, img.height)
      const sx = (img.width - s) / 2
      const sy = (img.height - s) / 2
      ctx.drawImage(img, sx, sy, s, s, cx - r, cy - r, r * 2, r * 2)
      ctx.restore()
      // Outer warm brass double rim + accent ring
      ctx.strokeStyle = '#3b2410'
      ctx.lineWidth = 7
      ctx.beginPath()
      ctx.arc(cx, cy, r + 2, 0, Math.PI * 2)
      ctx.stroke()
      ctx.strokeStyle = accentHex || '#e7c275'
      ctx.lineWidth = 4
      ctx.beginPath()
      ctx.arc(cx, cy, r + 2, 0, Math.PI * 2)
      ctx.stroke()
      this.textures.addCanvas(tokenKey, canvas)
      onReady(tokenKey)
    }
    img.onerror = () => {
      this.pendingTokenUrls.delete(tokenKey)
    }
    img.src = portraitUrl
  }

  private spawnOrSyncNpcs(): void {
    const store = useTownStore()
    const town = store.activeTown
    if (!town) return

    this.lastNpcCount = town.npcs.length
    const seen = new Set<string>()

    const themeKey = town.themeId === 'qingyun' || town.themeId === 'bianjing' ? 'qingyun' : 'mistbrook'
    town.npcs.forEach((npc: TownNpc, idx: number) => {
      seen.add(npc.id)
      const wantsToken = Boolean(npc.avatarUrl && (npc.spriteSheetUrl?.startsWith('token:') || !npc.spriteSheetUrl))
      const sheetUrl = resolveNpcSheetUrl(npc, themeKey, idx)
      const sheetKey = sheetKeyForUrl(sheetUrl)

      let sp = this.npcSprites.get(npc.id)
      if (!sp) {
        const startPos = this.resolveInitialNpcPos(npc)
        sp = new CharacterSprite(this, startPos.x, startPos.y, {
          characterId: npc.id,
          textureKey: sheetKey,
          metrics: this.metrics,
        })
        sp.currentLocationId = npc.locationId || 'main_area'
        sp.on('pointerdown', (pointer: Phaser.Input.Pointer) => {
          if (pointer.leftButtonDown()) {
            this.isDragging = false
            this.dragMoved = false
            store.inspectNpc(npc.id, true)
            townSound.click()
          }
        })
        this.entityLayer.add(sp)
        this.npcSprites.set(npc.id, sp)
        this.npcIdleCooldown.set(npc.id, 3.2 + (idx % 5) * 1.3)
      }

      if (wantsToken && npc.avatarUrl) {
        this.ensurePortraitTokenLoaded(npc.avatarUrl, npc.accentColor || '#d4a656', (tk) => sp?.applyTokenTexture(tk))
      } else if (this.textures.exists(sheetKey)) {
        sp.applyLoadedSheet(sheetKey)
      } else {
        this.ensureSheetLoaded(sheetUrl, (loadedKey) => sp?.applyLoadedSheet(loadedKey))
      }
    })

    for (const [id, sp] of Array.from(this.npcSprites.entries())) {
      if (!seen.has(id)) {
        sp.destroy()
        this.npcSprites.delete(id)
      }
    }
  }

  private resolveInitialNpcPos(npc: TownNpc): { x: number; y: number } {
    if (typeof npc.pixelX === 'number' && typeof npc.pixelY === 'number' && npc.pixelX > 0 && npc.pixelY > 0) {
      const g = this.mapManager.pixelToGrid(npc.pixelX, npc.pixelY)
      const safe = this.mapManager.findNearestWalkable(g.gx, g.gy, 24)
      if (safe) return this.mapManager.gridToPixel(safe.gx, safe.gy)
    }
    return this.mapManager.getRandomWalkablePointInLocation(npc.locationId || 'main_area')
  }

  private spawnPlayerAvatar(): void {
    const store = useTownStore()
    const sheetUrl = store.avatarSpriteUrl || DEFAULT_FALLBACK_SHEET
    this.lastAvatarSheetUrl = sheetUrl
    const sheetKey = sheetKeyForUrl(sheetUrl)

    const centerGrid = this.mapManager.pixelToGrid(this.mapW * 0.48, this.mapH * 0.56)
    const safe = this.mapManager.findNearestWalkable(centerGrid.gx, centerGrid.gy, 40)
    const pos = safe ? this.mapManager.gridToPixel(safe.gx, safe.gy) : { x: this.mapW * 0.5, y: this.mapH * 0.56 }

    this.playerSprite?.destroy()
    this.playerSprite = new CharacterSprite(this, pos.x, pos.y, {
      characterId: '__player_avatar__',
      textureKey: sheetKey,
      metrics: this.metrics,
    })
    this.entityLayer.add(this.playerSprite)
    this.playerSprite.setVisible(store.avatarMode)
    if (sheetUrl.startsWith('token:')) {
      const portraitUrl = sheetUrl.slice('token:'.length)
      if (portraitUrl) {
        this.ensurePortraitTokenLoaded(portraitUrl, '#34d399', (tk) => this.playerSprite?.applyTokenTexture(tk))
      }
    } else {
      this.ensureSheetLoaded(sheetUrl, (k) => this.playerSprite?.applyLoadedSheet(k))
    }
  }

  private getBackingDpr(): number {
    const cssW = this.scale.canvas?.clientWidth || this.scale.width
    return Math.max(1, Math.min(2, this.scale.width / Math.max(1, cssW)))
  }

  private updateMinZoom(): void {
    const vw = Math.max(320, this.scale.width)
    const vh = Math.max(240, this.scale.height)
    const dpr = this.getBackingDpr()
    this.minZoom = Math.max(vw / this.mapW, vh / this.mapH, 0.36 * dpr)
    this.targetZoom = Math.max(this.minZoom, Math.min(1.85 * dpr, this.targetZoom))
    this.cameras.main.setBounds(0, 0, this.mapW, this.mapH)
  }

  private setupPointerControls(): void {
    const store = useTownStore()
    const cam = this.cameras.main

    this.input.on('pointerdown', (pointer: Phaser.Input.Pointer, over: Phaser.GameObjects.GameObject[]) => {
      if (!pointer.leftButtonDown()) return
      if (over.length > 0) return
      this.isDragging = true
      this.dragMoved = false
      this.dragStartX = pointer.x
      this.dragStartY = pointer.y
      this.camStartX = cam.scrollX
      this.camStartY = cam.scrollY
    })

    this.input.on('pointermove', (pointer: Phaser.Input.Pointer) => {
      if (this.ready && !this.isDragging) {
        this.updateInteractiveHover(cam.getWorldPoint(pointer.x, pointer.y))
      }
      if (!this.isDragging || !pointer.isDown) return
      const dx = pointer.x - this.dragStartX
      const dy = pointer.y - this.dragStartY
      if (Math.hypot(dx, dy) > 5) {
        this.dragMoved = true
        if (store.followedNpcId) store.followedNpcId = null
        cam.scrollX = this.camStartX - dx / cam.zoom
        cam.scrollY = this.camStartY - dy / cam.zoom
      }
    })

    this.input.on('pointerup', (pointer: Phaser.Input.Pointer) => {
      const wasDrag = this.dragMoved
      this.isDragging = false
      this.dragMoved = false
      if (!this.ready || wasDrag || pointer.rightButtonReleased()) return
      if (store.bookOpen || store.activeNpcId || store.godDirectorOpen || store.worldIntroOpen || store.dfImportOpen) {
        return
      }
      const wp = cam.getWorldPoint(pointer.x, pointer.y)
      this.handleWorldClick(wp.x, wp.y)
    })

    this.input.on('wheel', (_pointer: Phaser.Input.Pointer, _o: unknown, _dx: number, dy: number) => {
      if (store.bookOpen || store.godDirectorOpen || store.worldIntroOpen || store.dfImportOpen) return
      const factor = dy > 0 ? 0.9 : 1.11
      const dpr = this.getBackingDpr()
      this.targetZoom = Math.max(this.minZoom, Math.min(1.85 * dpr, this.targetZoom * factor))
    })
  }

  private updateInteractiveHover(wp: Phaser.Math.Vector2): void {
    this.hoverGfx.clear()
    // Highlight hovered interactive objects
    for (const obj of this.mapManager.interactiveObjects.values()) {
      if (wp.x >= obj.x && wp.x <= obj.x + obj.width && wp.y >= obj.y && wp.y <= obj.y + obj.height) {
        this.hoverGfx.lineStyle(3, 0xfbbf24, 0.92)
        this.hoverGfx.fillStyle(0xfbbf24, 0.12)
        this.hoverGfx.fillRoundedRect(obj.x, obj.y, obj.width, obj.height, 10)
        this.hoverGfx.strokeRoundedRect(obj.x, obj.y, obj.width, obj.height, 10)
        return
      }
    }
    // Highlight hovered enterable rooms (excluding main_area)
    for (const loc of this.mapManager.locations.values()) {
      if (loc.synthetic) continue
      if (wp.x >= loc.x && wp.x <= loc.x + loc.width && wp.y >= loc.y && wp.y <= loc.y + loc.height) {
        this.hoverGfx.lineStyle(2.5, 0x38bdf8, 0.72)
        this.hoverGfx.strokeRoundedRect(loc.x, loc.y, loc.width, loc.height, 10)
        return
      }
    }
  }

  private handleWorldClick(wx: number, wy: number): void {
    const store = useTownStore()
    const town = store.activeTown
    if (!town) return

    // Check interactive object click
    for (const obj of this.mapManager.interactiveObjects.values()) {
      if (wx >= obj.x && wx <= obj.x + obj.width && wy >= obj.y && wy <= obj.y + obj.height) {
        const meta = (town.interactiveObjects ?? []).find((o) => o.id === obj.objectId)
        store.notify(store.copy.v2.hoveredObjectToast(meta?.name || obj.name, meta?.description || ''))
        if (store.avatarMode && this.playerSprite) {
          const target = this.mapManager.getObjectInteractionPosition(obj.objectId)
          if (target) {
            const path = this.pathfinder.findPath(this.playerSprite.x, this.playerSprite.y, target.x, target.y)
            if (path && path.length > 0) this.playerSprite.setPath(path)
          }
        }
        townSound.click()
        return
      }
    }

    if (!store.avatarMode || !this.playerSprite) return

    const path = this.pathfinder.findPath(this.playerSprite.x, this.playerSprite.y, wx, wy)
    if (path && path.length > 0) {
      this.playerSprite.setPath(path)
      const end = path[path.length - 1]
      const ring = this.add.circle(end.x, end.y, 10, 0x10b981, 0).setStrokeStyle(3, 0x34d399, 0.92).setDepth(800)
      this.tweens.add({
        targets: ring,
        scale: 2.6,
        alpha: 0,
        duration: 400,
        ease: 'Cubic.Out',
        onComplete: () => ring.destroy(),
      })
    }
  }

  private choreographSpotlight(): void {
    const store = useTownStore()
    const town = store.activeTown
    if (!town) return

    // Replay mode sync
    if (store.replayMode) {
      if (store.replayIndex !== this.lastReplayIdx) {
        this.lastReplayIdx = store.replayIndex
        const frame = town.timelineHistory?.[store.replayIndex]
        if (frame?.event) {
          this.stageEventChoreography(frame.event)
        }
      }
      return
    }
    this.lastReplayIdx = -1

    const ev = town.activeSpotlight
    if (!ev || ev.id === this.lastSpotlightId) return
    this.lastSpotlightId = ev.id
    this.stageEventChoreography(ev)
  }

  private stageEventChoreography(ev: NonNullable<NonNullable<ReturnType<typeof useTownStore>['activeTown']>['activeSpotlight']>): void {
    const spA = this.npcSprites.get(ev.speakerAId)
    const spB = this.npcSprites.get(ev.speakerBId)

    // Pick meeting point from updated NPC story coordinates, spotlight location, or midpoint
    const storeTown = useTownStore().activeTown
    const npcAData = storeTown?.npcs.find((n) => n.id === ev.speakerAId)
    let anchor: { x: number; y: number }
    if (npcAData && typeof npcAData.pixelX === 'number' && typeof npcAData.pixelY === 'number' && npcAData.pixelX > 0) {
      const g = this.mapManager.pixelToGrid(npcAData.pixelX, npcAData.pixelY)
      const safe = this.mapManager.findNearestWalkable(g.gx, g.gy, 16)
      anchor = safe ? this.mapManager.gridToPixel(safe.gx, safe.gy) : { x: npcAData.pixelX, y: npcAData.pixelY }
    } else if (ev.locationId !== 'main_area') {
      anchor = this.mapManager.getRandomWalkablePointInLocation(ev.locationId)
    } else if (spA && spB) {
      anchor = { x: (spA.x + spB.x) * 0.5, y: (spA.y + spB.y) * 0.5 }
    } else {
      anchor = this.mapManager.getRandomWalkablePointInLocation('main_area')
    }

    // Generous dialogue spacing so sprites stand face-to-face cleanly without crowding
    const { posA, posB } = this.mapManager.findDialoguePairPositions(anchor, this.metrics.spriteHeight * 1.05)

    if (spA) {
      this.npcIdleCooldown.set(spA.characterId, 12)
      spA.currentLocationId = ev.locationId
      const pA = this.pathfinder.findPath(spA.x, spA.y, posA.x, posA.y)
      if (pA && pA.length > 0) {
        spA.setPath(pA, () => {
          if (spB) spA.faceTowards(spB.x, spB.y)
        })
      } else {
        spA.setPosition(posA.x, posA.y)
        spA.setDepth(posA.y)
        if (spB) spA.faceTowards(spB.x, spB.y)
      }
    }

    if (spB) {
      this.npcIdleCooldown.set(spB.characterId, 12)
      spB.currentLocationId = ev.locationId
      const pB = this.pathfinder.findPath(spB.x, spB.y, posB.x, posB.y)
      if (pB && pB.length > 0) {
        spB.setPath(pB, () => {
          if (spA) spB.faceTowards(spA.x, spA.y)
        })
      } else {
        spB.setPosition(posB.x, posB.y)
        spB.setDepth(posB.y)
        if (spA) spB.faceTowards(spA.x, spA.y)
      }
    }

    // Move ambient bystanders simultaneously to real rooms, coordinates, or interactive objects
    for (const mv of ev.ambientMoves ?? []) {
      const sp = this.npcSprites.get(mv.npcId)
      if (!sp || mv.npcId === ev.speakerAId || mv.npcId === ev.speakerBId) continue
      const mvAny = mv as { npcId: string; locationId?: string; objectId?: string; pixelX?: number; pixelY?: number }
      let goal: { x: number; y: number } | null = null
      if (typeof mvAny.pixelX === 'number' && typeof mvAny.pixelY === 'number') {
        const g = this.mapManager.pixelToGrid(mvAny.pixelX, mvAny.pixelY)
        const safe = this.mapManager.findNearestWalkable(g.gx, g.gy, 16)
        if (safe) goal = this.mapManager.gridToPixel(safe.gx, safe.gy)
      } else if (mvAny.objectId) {
        goal = this.mapManager.getObjectInteractionPosition(mvAny.objectId)
      } else if (mvAny.locationId) {
        goal = this.mapManager.getRandomWalkablePointInLocation(mvAny.locationId)
      }
      if (!goal) continue
      const p = this.pathfinder.findPath(sp.x, sp.y, goal.x, goal.y)
      if (p && p.length > 0) {
        sp.currentLocationId = mvAny.locationId || sp.currentLocationId
        sp.setPath(p)
        this.npcIdleCooldown.set(sp.characterId, 9)
      }
    }
  }

  private updateNpcs(dt: number): void {
    const store = useTownStore()
    const town = store.activeTown
    const ev = town?.activeSpotlight
    const npcDataById = new Map((town?.npcs ?? []).map((n) => [n.id, n]))
    const possessId = town?.socialLinks?.possessNpcId || ''
    const companionId = town?.socialLinks?.companionNpcId || ''

    for (const [id, sp] of this.npcSprites.entries()) {
      // Possess mode: hide AI double while player walks in their shoes!
      if (possessId && id === possessId && store.avatarMode) {
        sp.setVisible(false)
        continue
      }
      sp.setVisible(true)

      // Companion Follow mode ("Come with me"): smoothly follow player avatar!
      if (companionId && id === companionId && store.avatarMode && this.playerSprite) {
        const dx = this.playerSprite.x - sp.x
        const dy = this.playerSprite.y - sp.y
        const dist = Math.hypot(dx, dy)
        if (dist > 64) {
          const step = Math.min(dist - 52, 138 * dt)
          const nx = sp.x + (dx / dist) * step
          const ny = sp.y + (dy / dist) * step
          sp.setPath([{ x: nx, y: ny }])
          sp.stepMovement(dt, 1.35)
        } else {
          sp.faceTowards(this.playerSprite.x, this.playerSprite.y)
        }
        continue
      }

      const isStar = Boolean(ev && (id === ev.speakerAId || id === ev.speakerBId))
      sp.stepMovement(dt, isStar ? 1.25 : 0.82)

      if (!sp.isMoving) {
        if (isStar && ev) {
          const otherId = id === ev.speakerAId ? ev.speakerBId : ev.speakerAId
          const other = this.npcSprites.get(otherId)
          if (other && !other.isMoving) sp.faceTowards(other.x, other.y)
          continue
        }
        const rem = (this.npcIdleCooldown.get(id) ?? 5) - dt
        if (rem <= 0) {
          this.npcIdleCooldown.set(id, 5.5 + Math.random() * 6.5)
          // Schedule & Rain-Shelter driven pathfinding (my_ai_town + Smallville behavior!)
          const nData = npcDataById.get(id)
          const goalLoc = nData?.currentGoal?.targetLocationId
          if (goalLoc && goalLoc !== sp.currentLocationId) {
            const dest = this.mapManager.getRandomWalkablePointInLocation(goalLoc)
            const pGoal = this.pathfinder.findPath(sp.x, sp.y, dest.x, dest.y)
            if (pGoal && pGoal.length > 0 && pGoal.length <= 72) {
              sp.currentLocationId = goalLoc
              sp.setPath(pGoal)
              continue
            }
          }
          const near = this.mapManager.getRandomWalkablePointNear(sp.x, sp.y, 240)
          if (near) {
            const p = this.pathfinder.findPath(sp.x, sp.y, near.x, near.y)
            if (p && p.length > 0 && p.length <= 28) {
              sp.setPath(p)
            }
          }
        } else {
          this.npcIdleCooldown.set(id, rem)
        }
      }
    }
  }

  private updatePlayer(dt: number): void {
    const store = useTownStore()
    if (!this.playerSprite) return

    this.playerSprite.setVisible(store.avatarMode)
    if (store.avatarSpriteUrl && store.avatarSpriteUrl !== this.lastAvatarSheetUrl) {
      this.lastAvatarSheetUrl = store.avatarSpriteUrl
      if (store.avatarSpriteUrl.startsWith('token:')) {
        const portraitUrl = store.avatarSpriteUrl.slice('token:'.length)
        if (portraitUrl) {
          this.ensurePortraitTokenLoaded(portraitUrl, '#34d399', (tk) => this.playerSprite?.applyTokenTexture(tk))
        }
      } else {
        this.ensureSheetLoaded(store.avatarSpriteUrl, (k) => this.playerSprite?.applyLoadedSheet(k))
      }
    }
    if (!store.avatarMode) return

    const blocked =
      store.bookOpen ||
      Boolean(store.activeNpcId) ||
      store.godDirectorOpen ||
      store.worldIntroOpen ||
      store.dfImportOpen ||
      store.diceCheckOpen ||
      store.worldForgeOpen ||
      store.aiSetupOpen ||
      store.endingModalOpen ||
      document.activeElement?.tagName === 'INPUT' ||
      document.activeElement?.tagName === 'TEXTAREA'

    let vx = 0
    let vy = 0
    if (!blocked) {
      if (this.keys.A.isDown || this.keys.LEFT.isDown) vx -= 1
      if (this.keys.D.isDown || this.keys.RIGHT.isDown) vx += 1
      if (this.keys.W.isDown || this.keys.UP.isDown) vy -= 1
      if (this.keys.S.isDown || this.keys.DOWN.isDown) vy += 1
    }

    if (vx !== 0 || vy !== 0) {
      if (this.playerSprite.hasPath()) {
        this.playerSprite.clearPathOnly()
      }
      const speed = Math.max(170, this.metrics.spriteHeight * 1.45)
      const len = Math.hypot(vx, vy)
      const nx = this.playerSprite.x + (vx / len) * speed * dt
      const ny = this.playerSprite.y + (vy / len) * speed * dt
      let moved = false
      if (this.mapManager.isPixelWalkable(nx, ny)) {
        this.playerSprite.setPosition(nx, ny)
        moved = true
      } else if (this.mapManager.isPixelWalkable(nx, this.playerSprite.y)) {
        this.playerSprite.x = nx
        moved = true
      } else if (this.mapManager.isPixelWalkable(this.playerSprite.x, ny)) {
        this.playerSprite.y = ny
        moved = true
      }
      const dir: FacingDirection =
        Math.abs(vx) >= Math.abs(vy) ? (vx < 0 ? 'left' : 'right') : vy < 0 ? 'up' : 'down'
      if (moved) {
        this.playerSprite.playWalk(dir)
        this.playerSprite.setDepth(this.playerSprite.y)
        this.playerKbMoving = true
        this.stepSoundTimer -= dt
        if (this.stepSoundTimer <= 0) {
          townSound.step()
          this.stepSoundTimer = 0.28
        }
      } else {
        this.playerKbMoving = false
        this.playerSprite.setIdle(dir)
      }
    } else if (this.playerSprite.hasPath()) {
      this.playerKbMoving = false
      this.playerSprite.stepMovement(dt, 1.35)
    } else if (this.playerKbMoving) {
      this.playerKbMoving = false
      this.playerSprite.setIdle(this.playerSprite.facing)
    }
  }

  private updateCamera(dt: number): void {
    const store = useTownStore()
    const cam = this.cameras.main

    const cmd = store.cameraCommand
    const dpr = this.getBackingDpr()
    if (cmd && cmd.seq !== this.lastCameraCmdSeq) {
      this.lastCameraCmdSeq = cmd.seq
      if (cmd.kind === 'zoom_in') {
        this.targetZoom = Math.min(1.85 * dpr, this.targetZoom * 1.24)
      } else if (cmd.kind === 'zoom_out') {
        this.targetZoom = Math.max(this.minZoom, this.targetZoom * 0.8)
      } else if (cmd.kind === 'reset') {
        this.targetZoom = this.minZoom * 1.02
        cam.centerOn(this.mapW * 0.5, this.mapH * 0.52)
      } else if (cmd.kind === 'focus_npc' && cmd.npcId) {
        this.targetZoom = Math.max(this.targetZoom, Math.min(1.05 * dpr, this.minZoom * 1.48))
      } else if (cmd.kind === 'pan_norm' && typeof cmd.nx === 'number' && typeof cmd.ny === 'number') {
        cam.centerOn(cmd.nx * this.mapW, cmd.ny * this.mapH)
      }
    }

    const nextZoom = Phaser.Math.Linear(cam.zoom, this.targetZoom, Math.min(1, dt * 8.5))
    if (Math.abs(nextZoom - cam.zoom) > 0.0005) {
      cam.setZoom(nextZoom)
    }

    if (!this.isDragging) {
      let followPt: { x: number; y: number } | null = null
      if (store.followedNpcId) {
        const sp = this.npcSprites.get(store.followedNpcId)
        if (sp) followPt = { x: sp.x, y: sp.y - this.metrics.spriteHeight * 0.25 }
      } else if (store.avatarMode && this.playerSprite) {
        followPt = { x: this.playerSprite.x, y: this.playerSprite.y - this.metrics.spriteHeight * 0.2 }
      }
      if (followPt) {
        const curCx = cam.scrollX + cam.width * 0.5
        const curCy = cam.scrollY + cam.height * 0.5
        const rate = Math.min(1, dt * 5.4)
        cam.centerOn(Phaser.Math.Linear(curCx, followPt.x, rate), Phaser.Math.Linear(curCy, followPt.y, rate))
      }
    }
  }

  private updateWeather(dt: number): void {
    const store = useTownStore()
    const town = store.activeTown
    const mins = ((town?.minutesOfDay ?? 480) % 1440 + 1440) % 1440
    const isRainy = town?.weather === 'rainy'
    const isNight = mins >= 1170 || mins < 345
    const isDusk = mins >= 1020 && mins < 1170
    const isDawn = mins >= 345 && mins < 480

    // 0. World Props placed via World Forge (Built-in Transparent PNG Sprite First + Vector Fallback + Night Glow)
    const BUILTIN_PROP_URLS: Record<string, string> = {
      bench: '/v2-assets/town-assets/props/bench.webp',
      campfire: '/v2-assets/town-assets/props/campfire.webp',
      stall: '/v2-assets/town-assets/props/stall.webp',
      noticeboard: '/v2-assets/town-assets/props/noticeboard.webp',
      lantern_post: '/v2-assets/town-assets/props/lantern_post.webp',
    }
    this.propGfx.clear()
    const activeZone = town?.activeZoneId || 'main'
    const pulse = 0.88 + 0.12 * Math.sin(this.time.now * 0.008)
    const activePropIds = new Set<string>()
    for (const prop of town?.decorProps ?? []) {
      if ((prop.zoneId || 'main') !== activeZone) continue
      activePropIds.add(prop.id)
      const px = prop.x
      const py = prop.y
      const kind = prop.kind || 'bench'

      // Night light halo works for both PNG props and vector fallback props!
      if ((kind === 'campfire' || kind === 'lantern_post' || prop.isNightLight) && (isNight || isDusk)) {
        this.propGfx.fillStyle(kind === 'campfire' ? 0xff9d3b : 0xffcf6b, (isNight ? 0.24 : 0.14) * pulse)
        this.propGfx.fillCircle(px, py - 18, (kind === 'campfire' ? 80 : 68) * pulse)
      }

      const resolvedImgUrl = prop.imageUrl || BUILTIN_PROP_URLS[kind] || ''
      if (resolvedImgUrl) {
        // Subtle grounded contact shadow beneath every hand-painted transparent prop PNG
        this.propGfx.fillStyle(0x16100a, 0.24)
        this.propGfx.fillEllipse(px, py + 3, kind === 'stall' ? 76 : kind === 'bench' ? 54 : 44, 15)

        const imgKey = `prop_${sheetKeyForUrl(resolvedImgUrl)}`
        const prevUrl = this.propSpriteUrlMap.get(prop.id)
        const existingSprite = this.propSpriteMap.get(prop.id)
        if (!existingSprite || prevUrl !== resolvedImgUrl) {
          existingSprite?.destroy()
          this.propSpriteUrlMap.set(prop.id, resolvedImgUrl)
          const mountProp = () => {
            if (this.destroyed || !this.textures.exists(imgKey)) return
            const spr = this.add.image(px, py, imgKey).setOrigin(0.5, 0.86).setDepth(py)
            const targetH =
              kind === 'stall'
                ? 112
                : kind === 'lantern_post'
                  ? 96
                  : kind === 'noticeboard'
                    ? 84
                    : kind === 'campfire'
                      ? 72
                      : 66
            const scale = (targetH / Math.max(1, spr.height)) * (prop.scale || 1)
            spr.setScale(scale)
            this.propSpriteMap.set(prop.id, spr)
          }
          if (this.textures.exists(imgKey)) {
            mountProp()
          } else if (!this.queuedSheetUrls.has(imgKey)) {
            this.queuedSheetUrls.add(imgKey)
            this.load.image(imgKey, resolvedImgUrl)
            this.load.once('complete', mountProp)
            this.load.start()
          }
        } else {
          existingSprite.setPosition(px, py).setDepth(py)
        }
        continue
      }

      if (kind === 'campfire') {
        this.propGfx.fillStyle(0x4a3222, 0.92)
        this.propGfx.fillEllipse(px, py + 4, 34, 14)
        this.propGfx.fillStyle(0x6e4427, 0.98)
        this.propGfx.fillRect(px - 14, py, 28, 5)
        this.propGfx.fillRect(px - 4, py - 6, 8, 16)
        this.propGfx.fillStyle(0xf97316, 0.95)
        this.propGfx.fillCircle(px, py - 6, 11 * pulse)
        this.propGfx.fillStyle(0xfef08a, 0.96)
        this.propGfx.fillCircle(px, py - 8, 5.5 * pulse)
      } else if (kind === 'lantern_post') {
        this.propGfx.fillStyle(0x2d323e, 0.95)
        this.propGfx.fillRect(px - 2.5, py - 40, 5, 42)
        this.propGfx.fillRect(px - 2, py - 40, 12, 3.5)
        this.propGfx.fillStyle(isNight || isDusk ? 0xffd166 : 0xe2c785, 0.96)
        this.propGfx.fillRoundedRect(px + 3, py - 36, 10, 13, 3)
      } else if (kind === 'stall') {
        this.propGfx.fillStyle(0x6b4423, 0.95)
        this.propGfx.fillRoundedRect(px - 28, py - 12, 56, 20, 4)
        this.propGfx.fillStyle(0xc84b31, 0.95)
        this.propGfx.fillRoundedRect(px - 32, py - 34, 64, 18, 5)
        this.propGfx.fillStyle(0xf8edd5, 0.92)
        for (let sx = -24; sx <= 16; sx += 16) {
          this.propGfx.fillRect(px + sx, py - 34, 8, 18)
        }
      } else if (kind === 'noticeboard') {
        this.propGfx.fillStyle(0x5c3a1e, 0.96)
        this.propGfx.fillRect(px - 16, py - 24, 4, 28)
        this.propGfx.fillRect(px + 12, py - 24, 4, 28)
        this.propGfx.fillStyle(0x8c5c30, 0.98)
        this.propGfx.fillRoundedRect(px - 20, py - 32, 40, 22, 3)
        this.propGfx.fillStyle(0xfaf0d7, 0.95)
        this.propGfx.fillRect(px - 15, py - 28, 12, 13)
        this.propGfx.fillRect(px + 2, py - 27, 13, 11)
      } else {
        // Cozy wooden bench
        this.propGfx.fillStyle(0x3f2612, 0.85)
        this.propGfx.fillRect(px - 20, py + 2, 5, 10)
        this.propGfx.fillRect(px + 15, py + 2, 5, 10)
        this.propGfx.fillStyle(0x9a6534, 0.98)
        this.propGfx.fillRoundedRect(px - 24, py - 6, 48, 10, 3)
        this.propGfx.fillStyle(0x7c4e24, 0.95)
        this.propGfx.fillRoundedRect(px - 23, py - 15, 46, 7, 2)
      }
    }
    for (const [pid, spr] of Array.from(this.propSpriteMap.entries())) {
      if (!activePropIds.has(pid)) {
        spr.destroy()
        this.propSpriteMap.delete(pid)
        this.propSpriteUrlMap.delete(pid)
      }
    }

    // 1. Day/Night atmospheric sky-light tint (my_ai_town daylight curve, oversized for any zoom)
    this.atmosphereGfx.clear()
    if (isNight) {
      this.atmosphereGfx.fillStyle(0x101c3a, 0.26)
      this.atmosphereGfx.fillRect(-2000, -2000, 6000, 6000)
    } else if (isDusk) {
      this.atmosphereGfx.fillStyle(0xc25d27, 0.14)
      this.atmosphereGfx.fillRect(-2000, -2000, 6000, 6000)
    } else if (isDawn) {
      this.atmosphereGfx.fillStyle(0xf5b963, 0.08)
      this.atmosphereGfx.fillRect(-2000, -2000, 6000, 6000)
    }

    // 2. Character environmental acting: keep clean (never draw procedural vector umbrellas/lanterns on sprites)
    this.charFxGfx.clear()

    // 3. Rain streak particles (oversized screen range so edges stay full when zoomed out)
    this.weatherGfx.clear()
    if (!isRainy) return
    this.weatherGfx.lineStyle(1.5, 0xcbe8ff, 0.4)
    for (const d of this.rainDrops) {
      d.x -= d.speed * 0.22 * dt
      d.y += d.speed * dt
      if (d.y > this.scale.height + 420) {
        d.y = -420
        d.x = -500 + Math.random() * (this.scale.width + 1200)
      }
      this.weatherGfx.lineBetween(d.x, d.y, d.x - 4, d.y + d.len)
    }
  }

  private publishProjectionFrame(): void {
    const store = useTownStore()
    const town = store.activeTown
    if (!town) return

    const cam = this.cameras.main
    const wv = cam.worldView
    const zoom = cam.zoom
    const dpr = this.getBackingDpr()
    const cssZoom = zoom / dpr
    const now = Date.now()
    const bubbles = store.activeBubbleMap

    const anchors: OverlayAnchor[] = []
    const dots: MinimapEntityDot[] = []

    for (const npc of town.npcs) {
      const sp = this.npcSprites.get(npc.id)
      if (!sp || !sp.visible) continue
      const sx = (sp.x - wv.x) * cssZoom
      const sy = (sp.y - this.metrics.headOffsetPx - wv.y) * cssZoom
      const activeB = bubbles[npc.id]
      const bubbleValid = Boolean(activeB && activeB.expiresAt > now)
      anchors.push({
        id: npc.id,
        name: npc.name,
        roleTitle: store.npcRoleLabel(npc),
        screenX: sx,
        screenY: sy,
        zoom: cssZoom,
        isSpeaking: bubbleValid,
        isFollowed: store.followedNpcId === npc.id,
        mood: npc.mood,
        statusText: npc.statusText || '',
        bubbleSpeech: bubbleValid ? activeB.speech : '',
        bubbleThought: bubbleValid ? activeB.innerThought : '',
      })
      dots.push({
        id: npc.id,
        nx: sp.x / this.mapW,
        ny: sp.y / this.mapH,
        color: npc.accentColor || '#60a5fa',
        isSpeaking: bubbleValid,
        isFollowed: store.followedNpcId === npc.id,
      })
    }

    if (store.avatarMode && this.playerSprite) {
      dots.push({
        id: 'player',
        nx: this.playerSprite.x / this.mapW,
        ny: this.playerSprite.y / this.mapH,
        color: '#22c55e',
        isPlayer: true,
      })

      // Find nearest interactable NPC or interactive object within 145px for diegetic [E] prompt
      let bestDist = 145
      let bestTarget: { targetType: 'npc' | 'object'; targetId: string; name: string; screenX: number; screenY: number } | null = null
      for (const npc of town.npcs) {
        const sp = this.npcSprites.get(npc.id)
        if (!sp) continue
        const d = Math.hypot(sp.x - this.playerSprite.x, sp.y - this.playerSprite.y)
        if (d < bestDist) {
          bestDist = d
          bestTarget = {
            targetType: 'npc',
            targetId: npc.id,
            name: npc.name,
            screenX: (sp.x - wv.x) * cssZoom,
            screenY: (sp.y - this.metrics.headOffsetPx - wv.y) * cssZoom,
          }
        }
      }
      for (const obj of town.interactiveObjects ?? []) {
        const pos = this.mapManager.getObjectInteractionPosition(obj.id)
        if (!pos) continue
        const ox = pos.x
        const oy = pos.y
        const d = Math.hypot(ox - this.playerSprite.x, oy - this.playerSprite.y)
        if (d < bestDist) {
          bestDist = d
          bestTarget = {
            targetType: 'object',
            targetId: obj.id,
            name: obj.name,
            screenX: (ox - wv.x) * cssZoom,
            screenY: (oy - 32 - wv.y) * cssZoom,
          }
        }
      }
      store.nearbyInteractable = bestTarget
    } else if (store.nearbyInteractable !== null) {
      store.nearbyInteractable = null
    }

    store.updateProjectionFrame(anchors, dots, {
      x: Math.max(0, wv.x / this.mapW),
      y: Math.max(0, wv.y / this.mapH),
      w: Math.min(1, wv.width / this.mapW),
      h: Math.min(1, wv.height / this.mapH),
      zoom: cssZoom,
    })
  }

  private syncLayer1PlotOverrides(): void {
    const store = useTownStore()
    const plots = store.activeTown?.buildingPlots ?? []
    for (const plot of plots) {
      const url = (plot.customImageUrl || '').trim()
      if (!url) continue
      const existingUrl = this.plotOverlayUrlMap.get(plot.id)
      if (existingUrl === url && this.plotOverlayMap.has(plot.id)) continue

      const texKey = `plot_tex_${plot.id}_${url.slice(-12).replace(/[^a-zA-Z0-9]/g, '')}`
      const placeImg = () => {
        if (this.destroyed || !this.textures.exists(texKey)) return
        const prev = this.plotOverlayMap.get(plot.id)
        if (prev) prev.destroy()
        const img = this.add.image(plot.x, plot.y, texKey)
        img.setOrigin(0.5, 1)
        const targetW = Math.max(120, plot.width * 1.15)
        const scale = targetW / Math.max(1, img.width)
        img.setScale(scale)
        img.setDepth(plot.y)
        this.plotOverlayMap.set(plot.id, img)
        this.plotOverlayUrlMap.set(plot.id, url)
      }

      if (this.textures.exists(texKey)) {
        placeImg()
      } else {
        this.load.image(texKey, url)
        this.load.once(`filecomplete-image-${texKey}`, placeImg)
        this.load.start()
      }
    }
  }

  update(_time: number, deltaMs: number) {
    if (!this.ready) return
    const store = useTownStore()
    if (!store.activeTown) return

    const dt = Math.min(deltaMs, 50) / 1000
    if (store.activeTown.npcs.length !== this.lastNpcCount) {
      this.spawnOrSyncNpcs()
    }
    if (store.sceneVersion !== this.lastSceneVersion) {
      this.lastSceneVersion = store.sceneVersion
      this.syncLayer1PlotOverrides()
    }

    this.choreographSpotlight()
    this.updateNpcs(dt)
    this.updatePlayer(dt)
    this.updateCamera(dt)
    this.updateWeather(dt)
    this.publishProjectionFrame()
  }
}
