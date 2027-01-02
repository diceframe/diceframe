import { beforeEach, describe, expect, it, vi } from 'vitest'
import { buildProposalSceneDocument, type TacticalSceneProposal } from '@/features/tactical-scene/tacticalSceneProposal'
import { bindEncounterActors, fallbackEncounterProposal } from '../encounterSceneSetup'

const { proposeTacticalScene, generateProceduralTacticalScene, tacticalScenes, createTacticalScene, activateTacticalScene, generateImage, imageGenerationStatus } = vi.hoisted(() => ({
  proposeTacticalScene: vi.fn(),
  generateProceduralTacticalScene: vi.fn(),
  tacticalScenes: vi.fn(),
  createTacticalScene: vi.fn(),
  activateTacticalScene: vi.fn(),
  generateImage: vi.fn(),
  imageGenerationStatus: vi.fn(),
}))

vi.mock('@/api/modules/catalog', () => ({
  catalogApi: { proposeTacticalScene, generateProceduralTacticalScene, tacticalScenes, createTacticalScene, activateTacticalScene },
}))
vi.mock('@/api/endpoints', () => ({ generationApi: { generateImage, imageGenerationStatus } }))

import { prepareAiEncounterScene } from '../encounterSceneSetup'

function proposal(): TacticalSceneProposal {
  return {
    title: 'Warehouse Ambush',
    description: 'guards at crates',
    background_prompt: 'top-down warehouse battlemap',
    grid: { columns: 10, rows: 8, cell_size: 100, distance: 5, units: 'ft', type: 'square' },
    tokens: [
      { name: 'Hero', side: 'player', col: 1, row: 1, size: 1 },
      { name: 'Goblin', side: 'enemy', col: 8, row: 5, size: 1 },
      { name: 'Goblin', side: 'enemy', col: 8, row: 5, size: 1 },
      { name: 'Civilian', side: 'neutral', col: 3, row: 3, size: 1 },
    ],
    walls: [{ x1: 0, y1: 0, x2: 10, y2: 0, door: false }],
    lights: [{ col: 4, row: 4, bright: 2, dim: 5, color: '#ffd27f' }],
  }
}

describe('encounter scene setup', () => {
  beforeEach(() => {
    proposeTacticalScene.mockReset()
    generateProceduralTacticalScene.mockReset().mockResolvedValue({
      ok: true,
      scene_id: 'proc.swamp.12345678',
      theme: 'swamp',
      activated: true,
    })
    tacticalScenes.mockReset().mockResolvedValue({ scenes: [], revision: 7 })
    createTacticalScene.mockReset().mockResolvedValue({ scene_id: 'ai-scene-1', revision: 8 })
    activateTacticalScene.mockReset().mockResolvedValue({ ok: true })
    generateImage.mockReset()
    imageGenerationStatus.mockReset().mockResolvedValue({ enabled: true, available: true })
  })

  it('binds every party and enemy actor to a fitting non-overlapping token and fills missing tokens', () => {
    const doc = buildProposalSceneDocument(proposal())
    const bound = bindEncounterActors(doc, {
      gameKey: 'web|g|gm',
      players: [
        { uid: 'u1', name: 'Hero' },
        { uid: 'u2', name: 'Mage' },
      ],
      companions: [{ id: 'mira', name: 'Mira' }],
      enemies: [
        { id: 'goblin', name: 'Goblin', size: 'Medium', hp: 7 },
        { id: 'goblin-2', name: 'Goblin', size: 'Large', hp: 7 },
      ],
    })
    const placeables = bound.placeables as Record<string, Record<string, Record<string, unknown>>>
    const tokens = Object.values(placeables.tokens || {})
    const byActor = new Map(tokens
      .filter(tok => tok.actor_ref && typeof tok.actor_ref === 'object')
      .map(tok => {
        const ref = tok.actor_ref as Record<string, unknown>
        return [`${String(ref.kind)}:${String(ref.id)}`, tok]
      }))
    expect([...byActor.keys()].sort()).toEqual(['companion:mira', 'enemy:goblin', 'enemy:goblin-2', 'player:u1', 'player:u2'])
    expect(byActor.get('enemy:goblin-2')!.size).toEqual({ width: 2, height: 2 })
    expect(byActor.get('enemy:goblin')!.bars).toEqual({ hp: { value: 7, max: 7 } })
    expect(byActor.get('player:u2')!.disposition).toBe(1)
    const actorCells = [...byActor.values()].flatMap((tok) => {
      const pos = tok.position as { x: number; y: number }
      const size = tok.size as { width: number; height: number }
      const cells: string[] = []
      for (let dy = 0; dy < size.height; dy += 1) {
        for (let dx = 0; dx < size.width; dx += 1) {
          cells.push(`${Math.floor(pos.x / 100) + dx}:${Math.floor(pos.y / 100) + dy}`)
        }
      }
      return cells
    })
    expect(new Set(actorCells).size).toBe(actorCells.length)
    expect(actorCells.every((cell) => {
      const [col, row] = cell.split(':').map(Number)
      return col >= 0 && row >= 0 && col < 10 && row < 8
    })).toBe(true)
    expect(tokens.length).toBeGreaterThanOrEqual(5)
  })

  it('preserves the AI-proposed token footprint when the enemy has no explicit size', () => {
    const sized = proposal()
    sized.tokens = [
      { name: 'Hero', side: 'player', col: 1, row: 1, size: 1 },
      { name: 'Ogre', side: 'enemy', col: 7, row: 4, size: 2 },
    ]
    const doc = buildProposalSceneDocument(sized)
    const bound = bindEncounterActors(doc, {
      gameKey: 'web|g|gm',
      players: [{ uid: 'u1', name: 'Hero' }],
      enemies: [{ id: 'ogre', name: 'Ogre', hp: 20 }],
    })
    const tokens = Object.values((bound.placeables as Record<string, Record<string, Record<string, unknown>>>).tokens || {})
    const ogre = tokens.find(tok => (tok.actor_ref as Record<string, unknown> | null)?.id === 'ogre')
    expect(ogre?.size).toEqual({ width: 2, height: 2 })
  })

  it('uses procedural battlemap directly when background generation is disabled', async () => {
    const prepared = await prepareAiEncounterScene({
      gameKey: 'web|g|gm',
      title: 'Swamp Ambush',
      description: 'oozes rise from the mire',
      players: [{ uid: 'u1', name: 'Hero' }],
      enemies: [{ id: 'ooze', name: 'Glowing Ooze', size: 'Large', hp: 22 }],
      withBackground: false,
    })
    expect(prepared).toEqual({
      sceneId: 'proc.swamp.12345678',
      title: 'Swamp Ambush',
      usedAiLayout: false,
      usedAiBackground: false,
    })
    expect(generateProceduralTacticalScene).toHaveBeenCalledWith('web|g|gm', {
      title: 'Swamp Ambush',
      enemies: [{ id: 'ooze', name: 'Glowing Ooze', size: 'Large' }],
      activate: true,
    })
    expect(proposeTacticalScene).not.toHaveBeenCalled()
    expect(createTacticalScene).not.toHaveBeenCalled()
  })

  it('falls back to a deterministic layout and activates the complete encounter scene when procedural generation fails', async () => {
    generateProceduralTacticalScene.mockRejectedValueOnce(new Error('procedural failed'))
    proposeTacticalScene.mockRejectedValueOnce(new Error('llm offline'))
    const prepared = await prepareAiEncounterScene({
      gameKey: 'web|g|gm',
      title: 'Ambush',
      description: 'goblins block the road',
      players: [{ uid: 'u1', name: 'Hero' }],
      enemies: [{ id: 'goblin', name: 'Goblin', hp: 7 }],
      withBackground: false,
    })
    expect(prepared).toEqual({ sceneId: 'ai-scene-1', title: 'Ambush', usedAiLayout: false, usedAiBackground: false })
    expect(tacticalScenes).toHaveBeenCalledWith('web|g|gm')
    const createdDoc = createTacticalScene.mock.calls[0][1] as Record<string, unknown>
    const tokens = Object.values((createdDoc.placeables as Record<string, Record<string, Record<string, unknown>>>).tokens || {})
    expect(tokens).toHaveLength(2)
    expect(tokens.map(tok => (tok.actor_ref as Record<string, unknown>).kind).sort()).toEqual(['enemy', 'player'])
    expect(activateTacticalScene).toHaveBeenCalledWith('web|g|gm', 'ai-scene-1', 8)
  })

  it('keeps the scene usable when AI map image generation fails', async () => {
    proposeTacticalScene.mockResolvedValueOnce({ proposal: proposal() })
    generateImage.mockRejectedValueOnce(new Error('imagegen disabled'))
    const prepared = await prepareAiEncounterScene({
      gameKey: 'web|g|gm',
      title: 'Ambush',
      players: [{ uid: 'u1', name: 'Hero' }],
      enemies: [{ id: 'goblin', name: 'Goblin', hp: 7 }],
      withBackground: true,
    })
    expect(prepared.usedAiLayout).toBe(true)
    expect(prepared.usedAiBackground).toBe(false)
    const createdDoc = createTacticalScene.mock.calls[0][1] as Record<string, unknown>
    expect(createdDoc.background).toBeNull()
  })

  it('uses procedural battlemap and skips image generation when no image API is configured', async () => {
    imageGenerationStatus.mockResolvedValueOnce({ enabled: false, available: false })
    const prepared = await prepareAiEncounterScene({
      gameKey: 'web|g|gm',
      title: 'Ambush',
      players: [{ uid: 'u1', name: 'Hero' }],
      enemies: [{ id: 'goblin', name: 'Goblin', hp: 7 }],
      withBackground: true,
    })
    expect(prepared.sceneId).toBe('proc.swamp.12345678')
    expect(prepared.usedAiBackground).toBe(false)
    expect(generateProceduralTacticalScene).toHaveBeenCalledTimes(1)
    expect(generateImage).not.toHaveBeenCalled()
    expect(proposeTacticalScene).not.toHaveBeenCalled()
  })

  it('builds a fallback proposal with a clean 16:9 battlemap prompt and default grid', () => {
    const fallback = fallbackEncounterProposal('Road Ambush', 'goblins on a bridge')
    expect(fallback.grid).toMatchObject({ columns: 16, rows: 12, cell_size: 100, distance: 5 })
    expect(fallback.background_prompt).toContain('Road Ambush')
    expect(fallback.background_prompt).toContain('NO grid lines')
  })
})
