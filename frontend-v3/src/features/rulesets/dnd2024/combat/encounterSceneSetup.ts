import { catalogApi } from '@/api/modules/catalog'
import { generationApi } from '@/api/endpoints'
import { createTokenDocument, makePlaceableId } from '@/features/tactical-scene/tacticalDocument'
import { generatedBackgroundAssetRef } from '@/features/tactical-scene/tacticalBackground'
import {
  buildProposalSceneDocument,
  type ProposalBackground,
  type TacticalSceneProposal,
} from '@/features/tactical-scene/tacticalSceneProposal'

export interface EncounterSetupPlayer {
  uid: string
  name: string
  hp?: number
  maxHp?: number
}

export interface EncounterSetupCompanion {
  id: string
  name: string
}

export interface EncounterSetupEnemy {
  id: string
  name: string
  size?: string
  hp?: number
  maxHp?: number
}

export interface PreparedEncounterScene {
  sceneId: string
  title: string
  usedAiLayout: boolean
  usedAiBackground: boolean
}

interface TokenEntry {
  token: Record<string, unknown>
  name: string
  disposition: number
  col: number
  row: number
  width: number
  height: number
  used: boolean
}

interface ActorPlan {
  kind: 'player' | 'companion' | 'enemy'
  id: string
  name: string
  disposition: 1 | -1
  footprint: number | null
  hp?: number
  maxHp?: number
}

const SIZE_FOOTPRINT: Record<string, number> = {
  tiny: 1,
  small: 1,
  medium: 1,
  large: 2,
  huge: 3,
  gargantuan: 4,
}

function footprintForSize(size?: string): number {
  return SIZE_FOOTPRINT[String(size || '').trim().toLowerCase()] || 1
}

function normalizeName(value: unknown): string {
  return String(value || '').trim().replace(/\s+/g, ' ').toLowerCase()
}

function cellKey(col: number, row: number): string {
  return `${col}:${row}`
}

function fitsGrid(col: number, row: number, width: number, height: number, cols: number, rows: number): boolean {
  return col >= 0 && row >= 0 && width >= 1 && height >= 1 && col + width <= cols && row + height <= rows
}

function cellSet(col: number, row: number, width: number, height: number): string[] {
  const keys: string[] = []
  for (let dy = 0; dy < height; dy += 1) {
    for (let dx = 0; dx < width; dx += 1) keys.push(cellKey(col + dx, row + dy))
  }
  return keys
}

function overlaps(occupied: Set<string>, col: number, row: number, width: number, height: number): boolean {
  return cellSet(col, row, width, height).some(key => occupied.has(key))
}

function occupy(occupied: Set<string>, col: number, row: number, width: number, height: number): void {
  for (const key of cellSet(col, row, width, height)) occupied.add(key)
}

function readTokenRows(
  tokens: Record<string, Record<string, unknown>>,
  cell: number,
): TokenEntry[] {
  return Object.entries(tokens).map(([key, token]) => {
    const pos = (token.position && typeof token.position === 'object' ? token.position : {}) as Record<string, unknown>
    const size = (token.size && typeof token.size === 'object' ? token.size : {}) as Record<string, unknown>
    const display = (token.display && typeof token.display === 'object' ? token.display : {}) as Record<string, unknown>
    const extensions = (token.extensions && typeof token.extensions === 'object' ? token.extensions : {}) as Record<string, unknown>
    const name = String(display.name || extensions.name || token.name || key)
    const numDisposition = Number(token.disposition)
    const disposition = Number.isFinite(numDisposition) ? Math.round(numDisposition) : 0
    return {
      token,
      name,
      disposition,
      col: Math.floor((Number(pos.x) || 0) / cell),
      row: Math.floor((Number(pos.y) || 0) / cell),
      width: Math.max(1, Math.ceil(Number(size.width) || 1)),
      height: Math.max(1, Math.ceil(Number(size.height) || 1)),
      used: false,
    }
  })
}

function findFreeCell(
  occupied: Set<string>,
  cols: number,
  rows: number,
  width: number,
  height: number,
  preferRight: boolean,
): { col: number; row: number } | null {
  const anchorCol = preferRight ? Math.max(0, cols - width - 1) : Math.min(1, Math.max(0, cols - width))
  const anchorRow = Math.max(0, Math.floor((rows - height) / 2))
  let best: { col: number; row: number } | null = null
  let bestScore = Number.POSITIVE_INFINITY
  for (let row = 0; row + height <= rows; row += 1) {
    for (let col = 0; col + width <= cols; col += 1) {
      if (overlaps(occupied, col, row, width, height)) continue
      const score = Math.abs(col - anchorCol) * 2 + Math.abs(row - anchorRow)
      if (score < bestScore) {
        bestScore = score
        best = { col, row }
      }
    }
  }
  return best
}

function actorRef(gameKey: string, kind: 'player' | 'companion' | 'enemy', id: string) {
  return {
    source_kind: 'game',
    source_id: gameKey,
    kind,
    id,
    digest: '',
  }
}

export function fallbackEncounterProposal(title: string, description = ''): TacticalSceneProposal {
  const safeTitle = String(title || '').trim() || 'Battlemap'
  const detail = String(description || '').trim()
  return {
    title: safeTitle,
    description: detail,
    background_prompt: [
      'Strictly 90-degree top-down orthographic VTT tabletop RPG battlemap,',
      `encounter: ${safeTitle},`,
      detail ? `scene details: ${detail},` : '',
      'painterly high-detail lighting, atmospheric tactical terrain, NO grid lines, NO text, NO characters or tokens.',
    ].filter(Boolean).join(' '),
    grid: { columns: 16, rows: 12, cell_size: 100, distance: 5, units: 'ft', type: 'square' },
    tokens: [],
    walls: [],
    lights: [],
  }
}

export function bindEncounterActors(
  doc: Record<string, unknown>,
  params: {
    gameKey: string
    players: EncounterSetupPlayer[]
    companions?: EncounterSetupCompanion[]
    enemies: EncounterSetupEnemy[]
  },
): Record<string, unknown> {
  const grid = (doc.grid && typeof doc.grid === 'object' ? doc.grid : {}) as Record<string, unknown>
  const cell = Math.max(16, Math.round(Number(grid.size) || 100))
  const dimensions = (doc.dimensions && typeof doc.dimensions === 'object' ? doc.dimensions : {}) as Record<string, unknown>
  const cols = Math.max(1, Math.floor((Number(dimensions.width) || 1600) / cell))
  const rows = Math.max(1, Math.floor((Number(dimensions.height) || 1200) / cell))
  const placeables = (doc.placeables && typeof doc.placeables === 'object' ? doc.placeables : {}) as Record<string, Record<string, Record<string, unknown>>>
  if (!placeables.tokens || typeof placeables.tokens !== 'object') placeables.tokens = {}
  const tokens = placeables.tokens
  doc.placeables = placeables

  const entries = readTokenRows(tokens, cell)
  const plans: ActorPlan[] = [
    ...params.players.map(player => ({
      kind: 'player' as const,
      id: String(player.uid || ''),
      name: String(player.name || player.uid || 'Player'),
      disposition: 1 as const,
      footprint: 1,
      hp: player.hp,
      maxHp: player.maxHp,
    })),
    ...(params.companions || []).map(companion => ({
      kind: 'companion' as const,
      id: String(companion.id || ''),
      name: String(companion.name || companion.id || 'Companion'),
      disposition: 1 as const,
      footprint: 1,
    })),
    ...params.enemies.map(enemy => ({
      kind: 'enemy' as const,
      id: String(enemy.id || ''),
      name: String(enemy.name || enemy.id || 'Enemy'),
      disposition: -1 as const,
      footprint: enemy.size ? footprintForSize(enemy.size) : null,
      hp: enemy.hp,
      maxHp: enemy.maxHp,
    })),
  ].filter(plan => plan.id)

  const planned: Array<{ entry: TokenEntry; plan: ActorPlan }> = []
  for (const plan of plans) {
    const sideMatch = (entry: TokenEntry) => plan.kind === 'enemy' ? entry.disposition < 0 : entry.disposition > 0
    let entry = entries.find(candidate => (
      !candidate.used && sideMatch(candidate) && normalizeName(candidate.name) === normalizeName(plan.name)
    ))
    if (!entry) entry = entries.find(candidate => !candidate.used && sideMatch(candidate))
    if (!entry) {
      const id = makePlaceableId('tok')
      const footprint = plan.footprint ?? 1
      const token = createTokenDocument({
        canonical_id: id,
        name: plan.name,
        disposition: plan.disposition,
        position: { x: 0, y: 0 },
        size: { width: footprint, height: footprint },
      })
      tokens[id] = token
      entry = {
        token,
        name: plan.name,
        disposition: plan.disposition,
        col: 0,
        row: 0,
        width: footprint,
        height: footprint,
        used: true,
      }
      entries.push(entry)
    }
    entry.used = true
    planned.push({ entry, plan })
  }

  const occupied = new Set<string>()
  for (const entry of entries) {
    if (entry.used) continue
    if (fitsGrid(entry.col, entry.row, entry.width, entry.height, cols, rows)) {
      occupy(occupied, entry.col, entry.row, entry.width, entry.height)
    }
  }

  for (const { entry, plan } of planned) {
    const width = plan.footprint ?? entry.width
    const height = plan.footprint ?? entry.height
    entry.width = width
    entry.height = height
    const token = entry.token
    token.actor_ref = actorRef(params.gameKey, plan.kind, plan.id)
    token.disposition = plan.disposition
    const display = (token.display && typeof token.display === 'object' ? token.display : {}) as Record<string, unknown>
    token.display = { ...display, name: plan.name }
    const extensions = (token.extensions && typeof token.extensions === 'object' ? token.extensions : {}) as Record<string, unknown>
    token.extensions = { ...extensions, name: plan.name }
    token.size = { width, height }
    if (plan.hp && plan.hp > 0) {
      const bars = (token.bars && typeof token.bars === 'object' ? token.bars : {}) as Record<string, unknown>
      token.bars = { ...bars, hp: { value: plan.hp, max: Math.max(plan.hp, plan.maxHp || plan.hp) } }
    }
    let col = entry.col
    let row = entry.row
    const validExisting = fitsGrid(col, row, width, height, cols, rows)
      && !overlaps(occupied, col, row, width, height)
    if (!validExisting) {
      const spot = findFreeCell(occupied, cols, rows, width, height, plan.kind === 'enemy')
      if (!spot) throw new Error('encounter scene has no free cell for ' + plan.name)
      col = spot.col
      row = spot.row
      const pos = (token.position && typeof token.position === 'object' ? token.position : {}) as Record<string, unknown>
      token.position = { ...pos, x: col * cell, y: row * cell }
    }
    occupy(occupied, col, row, width, height)
  }
  return doc
}

export async function prepareAiEncounterScene(params: {
  gameKey: string
  title: string
  description?: string
  players: EncounterSetupPlayer[]
  companions?: EncounterSetupCompanion[]
  enemies: EncounterSetupEnemy[]
  withBackground?: boolean
}): Promise<PreparedEncounterScene> {
  let canGenerateImage = false
  if (params.withBackground) {
    try {
      const status = await generationApi.imageGenerationStatus()
      canGenerateImage = Boolean(status?.available)
    } catch {
      canGenerateImage = false
    }
  }

  // When AI battlemap illustration is off or unavailable, generate a terrain-matched
  // procedural battlemap directly on the backend instead of falling back to a generic backdrop.
  if (!canGenerateImage) {
    try {
      const procedural = await catalogApi.generateProceduralTacticalScene(params.gameKey, {
        title: params.title || undefined,
        enemies: params.enemies.map(enemy => ({
          id: enemy.id,
          name: enemy.name,
          ...(enemy.size ? { size: enemy.size } : {}),
        })),
        activate: true,
      })
      const proceduralId = String(procedural?.scene_id || procedural?.scene?.canonical_id || '')
      if (procedural?.ok !== false && proceduralId) {
        return {
          sceneId: proceduralId,
          title: String(params.title || procedural.scene?.display_name || ''),
          usedAiLayout: false,
          usedAiBackground: false,
        }
      }
    } catch {
      // Fall through to legacy proposal / deterministic fallback below.
    }
  }

  const hint = [
    `Encounter: ${params.title || 'Battlemap'}`,
    params.description ? `Summary: ${params.description}` : '',
    `Enemies to place: ${params.enemies.map(enemy => enemy.name).join(', ')}`,
    `Party to place: ${params.players.map(player => player.name).join(', ')}`,
    `Companions to place: ${(params.companions || []).map(companion => companion.name).join(', ')}`,
  ].filter(Boolean).join('\n')

  let proposal: TacticalSceneProposal | null = null
  let usedAiLayout = false
  try {
    const res = await catalogApi.proposeTacticalScene(params.gameKey, hint)
    if (res?.proposal && typeof res.proposal === 'object') {
      proposal = res.proposal as unknown as TacticalSceneProposal
      usedAiLayout = true
    }
  } catch {
    proposal = null
  }
  if (!proposal) proposal = fallbackEncounterProposal(params.title, params.description)

  let background: ProposalBackground | null = null
  let usedAiBackground = false
  if (canGenerateImage) {
    try {
      const generated = await generationApi.generateImage(proposal.background_prompt, {
        purpose: 'map',
        aspect_ratio: '16:9',
      })
      const assetId = String(generated.asset_id || '')
      const url = String(generated.url || generated.image_url || '')
      const ref = generatedBackgroundAssetRef(assetId, url)
      if (ref) {
        background = ref
        usedAiBackground = true
      }
    } catch {
      background = null
    }
  }

  const doc = bindEncounterActors(buildProposalSceneDocument(proposal, background), {
    gameKey: params.gameKey,
    players: params.players,
    companions: params.companions,
    enemies: params.enemies,
  })
  const list = await catalogApi.tacticalScenes(params.gameKey)
  const created = await catalogApi.createTacticalScene(params.gameKey, doc, list.revision) as {
    scene_id?: string
    revision?: number
    scene?: { canonical_id?: string }
  }
  const sceneId = String(created.scene_id || created.scene?.canonical_id || doc.canonical_id || '')
  if (!sceneId) throw new Error('scene creation returned no id')
  const revision = typeof created.revision === 'number' ? created.revision : undefined
  await catalogApi.activateTacticalScene(params.gameKey, sceneId, revision)
  return {
    sceneId,
    title: String(proposal.title || params.title || ''),
    usedAiLayout,
    usedAiBackground,
  }
}
