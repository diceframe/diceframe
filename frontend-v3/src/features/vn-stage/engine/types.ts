import type { CharacterPortrait, LogEntry, StorySegment } from '@/api/types'

export const CANONICAL_EMOTIONS = [
  'neutral',
  'happy',
  'shy',
  'angry',
  'sad',
  'surprised',
  'serious',
  'smug',
] as const

export type CanonicalEmotion = (typeof CANONICAL_EMOTIONS)[number]

const CANONICAL_EMOTION_SET = new Set<string>(CANONICAL_EMOTIONS)

export function normalizeEmotion(raw?: unknown): CanonicalEmotion {
  if (typeof raw !== 'string') return 'neutral'
  const normalized = raw.trim().toLowerCase()
  return CANONICAL_EMOTION_SET.has(normalized)
    ? (normalized as CanonicalEmotion)
    : 'neutral'
}

export const STAGE_SLOTS = [
  'center',
  'left',
  'right',
  'left13',
  'right13',
  'left14',
  'right14',
] as const

export type StageSlot = (typeof STAGE_SLOTS)[number]

/**
 * Adaptive 7-slot horizontal anchor ratios (0..1) inspired by WebGAL `getFigureBaseX`.
 * Keeps 1-4 active actors balanced across widescreen and narrow viewports.
 */
const SLOT_ANCHOR_X: Record<StageSlot, number> = {
  center: 0.5,
  left: 0.22,
  right: 0.78,
  left13: 0.32,
  right13: 0.68,
  left14: 0.14,
  right14: 0.86,
}

export function getSlotNormalizedX(slot: StageSlot): number {
  return SLOT_ANCHOR_X[slot]
}

export function assignStageSlots(count: number): StageSlot[] {
  if (count <= 0) return []
  if (count === 1) return ['center']
  if (count === 2) return ['left13', 'right13']
  if (count === 3) return ['left', 'center', 'right']
  if (count === 4) return ['left14', 'left13', 'right13', 'right14']
  const pool: StageSlot[] = ['left14', 'left', 'left13', 'center', 'right13', 'right', 'right14']
  if (count <= pool.length) {
    return pool.slice(0, count)
  }
  return Array.from({ length: count }, (_, idx) => pool[idx % pool.length]!)
}

export const STAGE_AMBIENT_PRESETS = [
  'none',
  'warm',
  'night',
  'rain',
  'snow',
  'sakura',
] as const

export type StageAmbientPreset = (typeof STAGE_AMBIENT_PRESETS)[number]

export interface Live2DControlPolicy {
  disabledExpressions?: string[]
  disabledMotions?: string[]
}

export type StageActorModelKind = 'standing_portrait' | 'avatar_card' | 'live2d'

export interface StageActorSpec {
  actorId: string
  displayName: string
  modelKind: StageActorModelKind
  baseUrl: string
  fallbackPortraitUrl?: string
  expressions?: Partial<Record<CanonicalEmotion, string>>
  emotion: CanonicalEmotion
  slot: StageSlot
  isSpeaking: boolean
  live2dControls?: Live2DControlPolicy
}

export interface StageViewport {
  width: number
  height: number
  scale: number
}

export interface StageActorRenderer {
  readonly kind: StageActorModelKind
  mount(parent: StageContainerLike, spec: StageActorSpec, viewport: StageViewport): Promise<void>
  update(spec: StageActorSpec, requestId: number): Promise<void>
  resize?(viewport: StageViewport): void
  tick?(deltaSeconds: number): boolean
  triggerEmotionFx(emotion: CanonicalEmotion): void
  triggerFullBodySweep?(): void
  setLipSyncAmplitude?(level: number): void
  unmount(): void
}

export interface VnBeatItem {
  id: string
  round: number
  index: number
  kind: 'narration' | 'dialogue'
  text: string
  speakerId?: string
  speakerName?: string
  emotion: CanonicalEmotion
  portrait?: CharacterPortrait | null
  voiceProfile?: string
}

export interface VnPlaybackState {
  beats: VnBeatItem[]
  currentIndex: number
  revealedChars: number
  isTyping: boolean
  isStreaming: boolean
  autoPlay: boolean
  skipTyping: boolean
  hideUi: boolean
  isAtTail: boolean
}

export interface VnStorySegmentInput extends StorySegment {
  emotion?: string
  voice_profile?: string
}

export interface VnBacklogEntry {
  key: string
  round: number
  beat: VnBeatItem
  sourceEntry?: LogEntry
}

/**
 * Minimal structural interfaces matching PixiJS v8 runtime objects.
 * Allows lazy dynamic imports of `pixi.js` and lightweight mocks in Vitest
 * without pulling PixiJS into the main application bundle.
 */
export interface StagePointLike {
  x: number
  y: number
  set(x: number, y?: number): void
}

export interface StageDisplayObjectLike {
  x: number
  y: number
  alpha: number
  rotation: number
  zIndex: number
  visible: boolean
  label?: string
  scale: StagePointLike
  filters: unknown[] | null
  destroy(options?: unknown): void
}

export interface StageContainerLike extends StageDisplayObjectLike {
  sortableChildren: boolean
  children: StageDisplayObjectLike[]
  addChild(...children: StageDisplayObjectLike[]): StageDisplayObjectLike
  removeChild<T extends StageDisplayObjectLike>(child: T): T
  removeFromParent(): void
}

export interface StageTextureLike {
  width: number
  height: number
  destroyed?: boolean
  destroy(destroySource?: boolean): void
}

export interface StageSpriteLike extends StageDisplayObjectLike {
  texture: StageTextureLike
  anchor: StagePointLike
  width: number
  height: number
  tint?: number
  removeFromParent(): void
}

export interface StageGraphicsLike extends StageDisplayObjectLike {
  clear(): this
  rect(x: number, y: number, w: number, h: number): this
  roundRect(x: number, y: number, w: number, h: number, radius: number): this
  circle(x: number, y: number, radius: number): this
  ellipse(x: number, y: number, halfWidth: number, halfHeight: number): this
  moveTo(x: number, y: number): this
  lineTo(x: number, y: number): this
  fill(style: unknown): this
  stroke(style: unknown): this
  removeFromParent(): void
}

export interface StageTextLike extends StageDisplayObjectLike {
  text: string
  anchor: StagePointLike
  style: unknown
  removeFromParent(): void
}

export interface StageColorMatrixFilterLike {
  brightness(value: number, multiply?: boolean): void
  reset(): void
}

export interface StageTickerLike {
  deltaMS: number
  started: boolean
  add(fn: (ticker: StageTickerLike) => void): void
  remove(fn: (ticker: StageTickerLike) => void): void
  start(): void
  stop(): void
}

export interface StageApplicationLike {
  canvas: HTMLCanvasElement
  stage: StageContainerLike
  ticker: StageTickerLike
  renderer: {
    resize(width: number, height: number): void
    render(options?: unknown): void
  }
  init(options: Record<string, unknown>): Promise<void>
  render(): void
  destroy(rendererDestroyOptions?: unknown, options?: unknown): void
}

export interface StagePixiModule {
  Application: new () => StageApplicationLike
  Container: new () => StageContainerLike
  Sprite: new (texture?: StageTextureLike) => StageSpriteLike
  Graphics: new () => StageGraphicsLike
  Text: new (options: { text: string; style?: Record<string, unknown> }) => StageTextLike
  ColorMatrixFilter: new () => StageColorMatrixFilterLike
  Assets: {
    load(url: string): Promise<StageTextureLike>
    unload?(url: string): Promise<void>
  }
  Texture: {
    EMPTY: StageTextureLike
    from?(source: unknown): StageTextureLike
  }
}

export interface Live2DModelHandle {
  displayObject: StageDisplayObjectLike
  setExpression?(name: string): void
  playMotion?(group: string, index?: number): void
  setLipSync?(amplitude: number): void
  resize?(viewport: StageViewport): void
  tick?(deltaSeconds: number): void
  destroy(): void
}

export interface Live2DRuntimeAdapter {
  loadModel(
    modelUrl: string,
    pixi: StagePixiModule,
  ): Promise<Live2DModelHandle>
}
