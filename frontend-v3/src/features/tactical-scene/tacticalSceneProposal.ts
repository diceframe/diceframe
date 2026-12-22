import {
  createBlankSceneDocument,
  createLightDocument,
  createTokenDocument,
  createWallDocument,
  makePlaceableId,
} from './tacticalDocument'

export interface SceneProposalGrid {
  columns: number
  rows: number
  cell_size: number
  distance: number
  units: string
  type: string
}

export interface SceneProposalToken {
  name: string
  side: 'player' | 'companion' | 'enemy' | 'neutral' | string
  col: number
  row: number
  size: number
}

export interface SceneProposalWall {
  x1: number
  y1: number
  x2: number
  y2: number
  door: boolean
}

export interface SceneProposalLight {
  col: number
  row: number
  bright: number
  dim: number
  color: string
}

export interface TacticalSceneProposal {
  title: string
  description: string
  background_prompt: string
  grid: SceneProposalGrid
  tokens: SceneProposalToken[]
  walls: SceneProposalWall[]
  lights: SceneProposalLight[]
}

export interface ProposalBackground {
  asset_id: string
  digest: string
  source_path: string
  mime: string
}

function sideDisposition(side: string): number {
  if (side === 'player' || side === 'companion') return 1
  if (side === 'enemy') return -1
  return 0
}

export function buildProposalSceneDocument(
  proposal: TacticalSceneProposal,
  background: ProposalBackground | null = null,
): Record<string, unknown> {
  const grid = proposal.grid
  const columns = Math.max(1, Math.round(Number(grid.columns) || 16))
  const rows = Math.max(1, Math.round(Number(grid.rows) || 12))
  const cell = Math.max(16, Math.round(Number(grid.cell_size) || 100))
  const distance = Math.max(0, Number(grid.distance) || 5)
  const width = columns * cell
  const height = rows * cell
  const sceneId = makePlaceableId('scene')
  const doc = createBlankSceneDocument(sceneId, proposal.title || sceneId)
  doc.dimensions = {
    width,
    height,
    padding: 0,
    offset_x: 0,
    offset_y: 0,
    initial_view: { x: width / 2, y: height / 2, zoom: 1 },
  }
  doc.grid = {
    type: grid.type || 'square',
    size: cell,
    scale: 1,
    units: grid.units || 'ft',
    color: '',
    alpha: 0.25,
    distance,
  }
  doc.background = background
  const placeables = doc.placeables as Record<string, Record<string, unknown>>
  for (const token of proposal.tokens || []) {
    const tokenDoc = createTokenDocument({
      canonical_id: makePlaceableId('tok'),
      name: token.name || 'Token',
      disposition: sideDisposition(token.side),
      position: {
        x: Math.max(0, Math.min(columns - 1, Number(token.col) || 0)) * cell,
        y: Math.max(0, Math.min(rows - 1, Number(token.row) || 0)) * cell,
      },
      size: {
        width: Math.max(1, Math.min(3, Number(token.size) || 1)),
        height: Math.max(1, Math.min(3, Number(token.size) || 1)),
      },
    })
    placeables.tokens[String(tokenDoc.canonical_id)] = tokenDoc
  }
  for (const wall of proposal.walls || []) {
    const wallDoc = createWallDocument({
      canonical_id: makePlaceableId('wall'),
      endpoints: {
        x0: Math.max(0, Math.min(columns, Number(wall.x1) || 0)) * cell,
        y0: Math.max(0, Math.min(rows, Number(wall.y1) || 0)) * cell,
        x1: Math.max(0, Math.min(columns, Number(wall.x2) || 0)) * cell,
        y1: Math.max(0, Math.min(rows, Number(wall.y2) || 0)) * cell,
      },
      door: wall.door ? 1 : 0,
    })
    placeables.walls[String(wallDoc.canonical_id)] = wallDoc
  }
  for (const light of proposal.lights || []) {
    const lightDoc = createLightDocument({
      canonical_id: makePlaceableId('light'),
      position: {
        x: (Math.max(0, Math.min(columns - 1, Number(light.col) || 0)) + 0.5) * cell,
        y: (Math.max(0, Math.min(rows - 1, Number(light.row) || 0)) + 0.5) * cell,
      },
      radius: {
        dim: Math.max(0, Number(light.dim) || 0) * distance,
        bright: Math.max(0, Number(light.bright) || 0) * distance,
      },
      color: light.color || '#ffd27f',
    })
    placeables.lights[String(lightDoc.canonical_id)] = lightDoc
  }
  return doc
}
