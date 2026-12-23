import type { TacticalSceneProjection } from '@/api/types'

export const WALL_BLOCKS_RESTRICTION = 20
export const TACTICAL_IMPORT_MAX_BYTES = 16 * 1024 * 1024
export const CANONICAL_ID_RE = /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,119}$/u

export const LIGHT_COLOR_PRESETS = [
  { key: 'torch', color: '#ffb85c' },
  { key: 'candle', color: '#ffd99a' },
  { key: 'moonlight', color: '#8ab8ff' },
  { key: 'arcane', color: '#b78bfa' },
  { key: 'emerald', color: '#4ade80' },
  { key: 'crimson', color: '#f87171' },
] as const

export type TokenBindKind = 'player' | 'enemy' | 'companion'

export interface TacticalActorRef {
  source_kind: string
  source_id: string
  kind: string
  id: string
  digest: string
}

export function cloneSceneDoc<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T
}

export function makePlaceableId(prefix: 'tok' | 'wall' | 'light' | 'note' | 'scene'): string {
  return `${prefix}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 6)}`
}

export function diceframeActorRef(gameKey: string, kind: TokenBindKind, id: string): TacticalActorRef {
  return { source_kind: 'diceframe', source_id: gameKey, kind, id, digest: '' }
}

export function dispositionToInt(val: number | string | undefined): number {
  if (typeof val === 'number' && Number.isFinite(val)) return Math.round(val)
  if (val === 'friendly') return 1
  if (val === 'hostile') return -1
  if (val === 'secret') return -2
  return 0
}

export function createBlankSceneDocument(canonicalId: string, displayName: string): Record<string, unknown> {
  return {
    schema_version: 1,
    kind: 'scene',
    canonical_id: canonicalId,
    display_name: displayName || canonicalId,
    navigation_name: '',
    source_ref: null,
    external_ids: {},
    ownership: {},
    sort: 0,
    background: null,
    foreground: null,
    thumbnail: null,
    dimensions: {
      width: 1400,
      height: 1000,
      padding: 0.25,
      offset_x: 0,
      offset_y: 0,
      initial_view: { x: 700, y: 500, zoom: 1 },
    },
    grid: { type: 'square', size: 100, scale: 1, units: '', color: '', alpha: 0.2, distance: 5 },
    environment: { darkness: 0, global_illumination: false, fog: { exploration: false, reset_policy: '' }, weather: '' },
    placeables: {
      tokens: {}, tiles: {}, walls: {}, lights: {}, sounds: {}, notes: {}, drawings: {}, templates: {}, regions: {},
    },
    levels: [],
    flags: {},
    extensions: {},
    provenance: {},
    revision: 0,
  }
}

export function createWallDocument(input: {
  canonical_id?: string
  endpoints: { x0: number; y0: number; x1: number; y1: number }
  direction?: number
  door?: number
  door_state?: number
  restrictions?: Partial<{ move: number; sight: number; sound: number; light: number }>
}): Record<string, unknown> {
  const door = Math.max(0, Math.min(2, Math.round(input.door ?? 0)))
  const doorState = door > 0 ? Math.max(0, Math.min(2, Math.round(input.door_state ?? 0))) : 0
  return {
    schema_version: 1,
    kind: 'wall',
    canonical_id: input.canonical_id || makePlaceableId('wall'),
    endpoints: {
      x0: Number(input.endpoints.x0) || 0,
      y0: Number(input.endpoints.y0) || 0,
      x1: Number(input.endpoints.x1) || 0,
      y1: Number(input.endpoints.y1) || 0,
    },
    direction: Math.max(0, Math.min(2, Math.round(input.direction ?? 0))),
    door,
    door_state: doorState,
    restrictions: {
      move: input.restrictions?.move ?? WALL_BLOCKS_RESTRICTION,
      sight: input.restrictions?.sight ?? WALL_BLOCKS_RESTRICTION,
      sound: input.restrictions?.sound ?? 0,
      light: input.restrictions?.light ?? 0,
    },
    external_ids: {},
    flags: {},
    extensions: {},
    provenance: {},
  }
}

export function createLightDocument(input: {
  canonical_id?: string
  position: { x: number; y: number }
  radius?: { dim?: number; bright?: number }
  color?: string
  intensity?: number
  angle?: number
  hidden?: boolean
}): Record<string, unknown> {
  return {
    schema_version: 1,
    kind: 'light',
    canonical_id: input.canonical_id || makePlaceableId('light'),
    position: { x: Number(input.position.x) || 0, y: Number(input.position.y) || 0 },
    rotation: 0,
    elevation: 0,
    radius: {
      dim: Math.max(0, Number(input.radius?.dim ?? 30)),
      bright: Math.max(0, Number(input.radius?.bright ?? 15)),
    },
    color: input.color && /^#[0-9a-fA-F]{6}$/u.test(input.color) ? input.color : '#ffd27f',
    intensity: Math.max(0, Math.min(1, Number(input.intensity ?? 0.7))),
    angle: Math.max(0, Math.min(360, Number(input.angle ?? 360))),
    hidden: Boolean(input.hidden),
    provides_vision: false,
    blocked_by_walls: true,
    external_ids: {},
    flags: {},
    extensions: {},
    provenance: {},
  }
}

export function createTokenDocument(input: {
  canonical_id?: string
  name: string
  disposition: number | string
  position: { x: number; y: number; elevation?: number; level?: number }
  size?: { width?: number; height?: number }
}): Record<string, unknown> {
  return {
    schema_version: 1,
    kind: 'token',
    canonical_id: input.canonical_id || makePlaceableId('tok'),
    actor_ref: null,
    position: {
      x: Number(input.position.x) || 0,
      y: Number(input.position.y) || 0,
      elevation: Number(input.position.elevation ?? 0),
      level: Number(input.position.level ?? 0),
    },
    size: {
      width: Math.max(0.25, Number(input.size?.width ?? 1)),
      height: Math.max(0.25, Number(input.size?.height ?? 1)),
    },
    rotation: 0,
    texture: null,
    ring: {},
    alpha: 1,
    display: { name: input.name },
    disposition: dispositionToInt(input.disposition),
    hidden: false,
    locked: false,
    sight: {},
    detection_modes: [],
    light: {},
    bars: {},
    delta: {},
    external_ids: {},
    flags: {},
    extensions: { name: input.name },
    provenance: {},
  }
}

export function createNoteDocument(input: {
  canonical_id?: string
  position: { x: number; y: number }
  text: string
}): Record<string, unknown> {
  return {
    schema_version: 1,
    kind: 'note',
    canonical_id: input.canonical_id || makePlaceableId('note'),
    position: { x: Number(input.position.x) || 0, y: Number(input.position.y) || 0 },
    journal: { entry_id: null, page_id: null },
    text: input.text,
    text_color: '#f8fafc',
    font_size: 16,
    icon_size: 32,
    texture: null,
    elevation: 0,
    visible_globally: true,
    external_ids: {},
    flags: {},
    extensions: {},
    provenance: {},
  }
}

export function mergeSceneDocument(
  base: TacticalSceneProjection,
  patch: Record<string, unknown>,
): Record<string, unknown> {
  const full = cloneSceneDoc(base) as unknown as Record<string, unknown>
  return {
    schema_version: 1,
    kind: 'scene',
    ...full,
    ...patch,
    canonical_id: base.canonical_id,
    grid: patch.grid ? { ...(full.grid as Record<string, unknown>), ...(patch.grid as Record<string, unknown>) } : full.grid,
    environment: patch.environment
      ? { ...(full.environment as Record<string, unknown>), ...(patch.environment as Record<string, unknown>) }
      : full.environment,
  }
}

export function mergeWallPatch(
  existing: Record<string, unknown>,
  patch: Record<string, unknown>,
): Record<string, unknown> {
  const base = cloneSceneDoc(existing)
  const nextDoor = patch.door !== undefined ? Math.max(0, Math.min(2, Math.round(Number(patch.door)))) : Number(base.door ?? 0)
  const nextDoorState = nextDoor === 0
    ? 0
    : patch.door_state !== undefined
      ? Math.max(0, Math.min(2, Math.round(Number(patch.door_state))))
      : Number(base.door_state ?? 0)
  const baseRestr = (base.restrictions && typeof base.restrictions === 'object'
    ? base.restrictions
    : { move: WALL_BLOCKS_RESTRICTION, sight: WALL_BLOCKS_RESTRICTION, sound: 0, light: 0 }) as Record<string, number>
  const patchRestr = (patch.restrictions && typeof patch.restrictions === 'object'
    ? patch.restrictions
    : {}) as Record<string, number>
  return {
    schema_version: 1,
    kind: 'wall',
    ...base,
    ...patch,
    canonical_id: String(base.canonical_id),
    door: nextDoor,
    door_state: nextDoorState,
    endpoints: patch.endpoints
      ? { ...(base.endpoints as Record<string, number>), ...(patch.endpoints as Record<string, number>) }
      : base.endpoints,
    restrictions: {
      move: patchRestr.move ?? baseRestr.move ?? WALL_BLOCKS_RESTRICTION,
      sight: patchRestr.sight ?? baseRestr.sight ?? WALL_BLOCKS_RESTRICTION,
      sound: patchRestr.sound ?? baseRestr.sound ?? 0,
      light: patchRestr.light ?? baseRestr.light ?? 0,
    },
  }
}

export function nextDoorToggleState(currentState: number): number {
  return currentState === 1 ? 0 : 1
}

export function mergeLightPatch(
  existing: Record<string, unknown>,
  patch: Record<string, unknown>,
): Record<string, unknown> {
  const base = cloneSceneDoc(existing)
  const baseRadius = typeof base.radius === 'object' && base.radius
    ? (base.radius as Record<string, number>)
    : { dim: Number(base.radius ?? 30), bright: Number(base.radius ?? 30) * 0.5 }
  const patchRadius = patch.radius && typeof patch.radius === 'object' ? (patch.radius as Record<string, number>) : {}
  return {
    schema_version: 1,
    kind: 'light',
    ...base,
    ...patch,
    canonical_id: String(base.canonical_id),
    position: patch.position
      ? { ...(base.position as Record<string, number>), ...(patch.position as Record<string, number>) }
      : base.position,
    radius: {
      dim: Math.max(0, Number(patchRadius.dim ?? baseRadius.dim ?? 30)),
      bright: Math.max(0, Number(patchRadius.bright ?? baseRadius.bright ?? 15)),
    },
  }
}

export function mergeTokenPatch(
  existing: Record<string, unknown>,
  patch: Record<string, unknown>,
): Record<string, unknown> {
  const base = cloneSceneDoc(existing)
  const next: Record<string, unknown> = {
    schema_version: 1,
    kind: 'token',
    ...base,
    ...patch,
    canonical_id: String(base.canonical_id),
  }
  if (patch.position && typeof patch.position === 'object') {
    next.position = {
      elevation: 0,
      level: 0,
      ...(base.position as Record<string, unknown>),
      ...(patch.position as Record<string, unknown>),
    }
  }
  if (patch.size && typeof patch.size === 'object') {
    const s = patch.size as Record<string, unknown>
    next.size = {
      width: Math.max(0.25, Number(s.width ?? (base.size as Record<string, unknown>)?.width ?? 1)),
      height: Math.max(0.25, Number(s.height ?? (base.size as Record<string, unknown>)?.height ?? 1)),
    }
  }
  if (patch.disposition !== undefined) {
    next.disposition = dispositionToInt(patch.disposition as number | string)
  }
  if (typeof patch.name === 'string') {
    const trimmed = patch.name.trim()
    next.display = { ...((base.display as Record<string, unknown>) || {}), name: trimmed }
    next.extensions = { ...((base.extensions as Record<string, unknown>) || {}), name: trimmed }
    delete next.name
  }
  return next
}

export {
  convertUniversalVttToScene,
  inspectTacticalImportFile,
  isZipBytes,
  type InspectedImportResult,
} from './tacticalImportFormat'

export interface SceneHistoryManager<T> {
  push: (snapshot: T) => void
  peekUndo: () => T | null
  peekRedo: () => T | null
  undo: (current: T) => T | null
  redo: (current: T) => T | null
  clear: () => void
  canUndo: () => boolean
  canRedo: () => boolean
  undoCount: () => number
  redoCount: () => number
}

export function createSceneHistory<T>(limit = 50): SceneHistoryManager<T> {
  const undoStack: T[] = []
  const redoStack: T[] = []
  return {
    push(snapshot: T) {
      undoStack.push(cloneSceneDoc(snapshot))
      if (undoStack.length > limit) undoStack.shift()
      redoStack.length = 0
    },
    peekUndo(): T | null {
      const prev = undoStack[undoStack.length - 1]
      return prev ? cloneSceneDoc(prev) : null
    },
    peekRedo(): T | null {
      const next = redoStack[redoStack.length - 1]
      return next ? cloneSceneDoc(next) : null
    },
    undo(current: T): T | null {
      const prev = undoStack.pop()
      if (!prev) return null
      redoStack.push(cloneSceneDoc(current))
      if (redoStack.length > limit) redoStack.shift()
      return cloneSceneDoc(prev)
    },
    redo(current: T): T | null {
      const next = redoStack.pop()
      if (!next) return null
      undoStack.push(cloneSceneDoc(current))
      if (undoStack.length > limit) undoStack.shift()
      return cloneSceneDoc(next)
    },
    clear() {
      undoStack.length = 0
      redoStack.length = 0
    },
    canUndo: () => undoStack.length > 0,
    canRedo: () => redoStack.length > 0,
    undoCount: () => undoStack.length,
    redoCount: () => redoStack.length,
  }
}
