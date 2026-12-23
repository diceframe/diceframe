import type Phaser from 'phaser'
import type { CharacterMetrics, CharacterSprite } from './CharacterSprite'
import type { MapManager } from './MapManager'
import type { PathfindingManager } from './PathfindingManager'
import type { RainDrop } from './sceneAssets'
import type { SceneTextureHost } from './sceneTextures'

export interface TownSceneKeys {
  W: Phaser.Input.Keyboard.Key
  A: Phaser.Input.Keyboard.Key
  S: Phaser.Input.Keyboard.Key
  D: Phaser.Input.Keyboard.Key
  UP: Phaser.Input.Keyboard.Key
  DOWN: Phaser.Input.Keyboard.Key
  LEFT: Phaser.Input.Keyboard.Key
  RIGHT: Phaser.Input.Keyboard.Key
}

export interface TownSceneHost extends Phaser.Scene, SceneTextureHost {
  mapManager: MapManager
  pathfinder: PathfindingManager
  metrics: CharacterMetrics

  mapW: number
  mapH: number
  hoverGfx: Phaser.GameObjects.Graphics
  propGfx: Phaser.GameObjects.Graphics
  weatherGfx: Phaser.GameObjects.Graphics
  atmosphereGfx: Phaser.GameObjects.Graphics
  charFxGfx: Phaser.GameObjects.Graphics
  entityLayer: Phaser.GameObjects.Container

  npcSprites: Map<string, CharacterSprite>
  npcIdleCooldown: Map<string, number>
  playerSprite: CharacterSprite | null
  playerKbMoving: boolean
  lastAvatarSheetUrl: string

  keys: TownSceneKeys

  rainDrops: RainDrop[]
  isDragging: boolean
  dragMoved: boolean
  dragStartX: number
  dragStartY: number
  camStartX: number
  camStartY: number
  minZoom: number
  targetZoom: number

  ready: boolean
  destroyed: boolean
  lastSpotlightId: string
  lastCameraCmdSeq: number
  lastNpcCount: number
  lastSceneVersion: number
  lastReplayIdx: number
  stepSoundTimer: number
  queuedSheetUrls: Set<string>
  plotOverlayMap: Map<string, Phaser.GameObjects.Image>
  plotOverlayUrlMap: Map<string, string>
  propSpriteMap: Map<string, Phaser.GameObjects.Image>
  propSpriteUrlMap: Map<string, string>
  pendingTokenUrls: Set<string>

  getBackingDpr(): number
  updateMinZoom(): void
}
