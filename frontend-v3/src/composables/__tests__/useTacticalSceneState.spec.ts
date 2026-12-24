import { nextTick, ref } from 'vue'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { TacticalSceneProjection } from '@/api/types'
import { useTacticalSceneState } from '../useTacticalSceneState'
import { useToastStore } from '@/stores/useToastStore'

const mockTacticalScenes = vi.fn()
const mockTacticalSceneDetail = vi.fn()
const mockUpdateTacticalToken = vi.fn()
const mockAddTacticalToken = vi.fn()
const mockUpdateTacticalScene = vi.fn()
const mockQuickBattleScene = vi.fn()
const mockActivateTacticalScene = vi.fn()
const mockDeleteTacticalScene = vi.fn()
const mockUpdateTacticalPlaceable = vi.fn()
const mockAddTacticalWall = vi.fn()
const mockAddTacticalLight = vi.fn()
const mockAddTacticalPlaceable = vi.fn()
const mockDeleteTacticalPlaceable = vi.fn()
const mockDeleteTacticalToken = vi.fn()
const mockUpdateTacticalTurn = vi.fn()
const mockImportTacticalScene = vi.fn()
const mockConvertMapBackgroundToTacticalScene = vi.fn()

vi.mock('@/api/modules/catalog', () => ({
  catalogApi: {
    tacticalScenes: (...args: unknown[]) => mockTacticalScenes(...args),
    tacticalSceneDetail: (...args: unknown[]) => mockTacticalSceneDetail(...args),
    updateTacticalToken: (...args: unknown[]) => mockUpdateTacticalToken(...args),
    addTacticalToken: (...args: unknown[]) => mockAddTacticalToken(...args),
    updateTacticalScene: (...args: unknown[]) => mockUpdateTacticalScene(...args),
    quickBattleScene: (...args: unknown[]) => mockQuickBattleScene(...args),
    activateTacticalScene: (...args: unknown[]) => mockActivateTacticalScene(...args),
    deleteTacticalScene: (...args: unknown[]) => mockDeleteTacticalScene(...args),
    updateTacticalPlaceable: (...args: unknown[]) => mockUpdateTacticalPlaceable(...args),
    addTacticalWall: (...args: unknown[]) => mockAddTacticalWall(...args),
    addTacticalLight: (...args: unknown[]) => mockAddTacticalLight(...args),
    addTacticalPlaceable: (...args: unknown[]) => mockAddTacticalPlaceable(...args),
    deleteTacticalPlaceable: (...args: unknown[]) => mockDeleteTacticalPlaceable(...args),
    deleteTacticalToken: (...args: unknown[]) => mockDeleteTacticalToken(...args),
    updateTacticalTurn: (...args: unknown[]) => mockUpdateTacticalTurn(...args),
    importTacticalScene: (...args: unknown[]) => mockImportTacticalScene(...args),
    convertMapBackgroundToTacticalScene: (...args: unknown[]) => mockConvertMapBackgroundToTacticalScene(...args),
  },
}))

function makeScene(id = 'scene-1', name = 'Hall'): TacticalSceneProjection {
  return {
    canonical_id: id,
    display_name: name,
    dimensions: { width: 1200, height: 800, padding: 0, offset_x: 0, offset_y: 0 },
    grid: { type: 'square', size: 100, distance: 5, units: 'ft' },
    environment: { darkness: 0, global_illumination: false },
    background: null,
    placeables: {
      tokens: {
        'tok-1': {
          canonical_id: 'tok-1',
          display: { name: 'Hero' },
          position: { x: 0, y: 0 },
          size: { width: 1, height: 1 },
          disposition: 1,
        },
      },
      walls: {},
      lights: {},
      notes: {},
    },
  }
}

async function waitUntil(predicate: () => boolean, tries = 40): Promise<void> {
  for (let i = 0; i < tries; i++) {
    if (predicate()) return
    await new Promise(resolve => setTimeout(resolve, 0))
  }
  throw new Error('waitUntil timed out')
}

describe('useTacticalSceneState', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
  })

  it('resets scene state on gameKey change and ignores in-flight loads from the previous game', async () => {
    const scene = makeScene('old-scene', 'Old')
    let resolveOld!: (value: unknown) => void
    mockTacticalScenes.mockImplementationOnce(() => new Promise(resolve => { resolveOld = resolve }))
    const gameKey = ref('g1')
    const state = useTacticalSceneState(gameKey)

    const load = state.loadTacticalScene()
    gameKey.value = 'g2'
    await nextTick()

    expect(state.scenesList.value).toEqual([])
    expect(state.activeScene.value).toBeNull()
    expect(state.undoCount.value).toBe(0)

    resolveOld({ scenes: [scene], active_scene_ref: 'old-scene', revision: 4 })
    await load

    expect(mockTacticalSceneDetail).not.toHaveBeenCalled()
    expect(state.scenesList.value).toEqual([])
    expect(state.activeScene.value).toBeNull()
  })

  it('keeps a load started right after switching gameKey (reset runs synchronously)', async () => {
    const newScene = makeScene('new-scene', 'New')
    mockTacticalScenes.mockResolvedValueOnce({ scenes: [newScene], active_scene_ref: 'new-scene', revision: 9 })
    mockTacticalSceneDetail.mockResolvedValueOnce({ scene: newScene, revision: 9 })
    const gameKey = ref('g1')
    const state = useTacticalSceneState(gameKey)

    gameKey.value = 'g2'
    await state.loadTacticalScene(undefined, true)

    expect(mockTacticalScenes).toHaveBeenCalledWith('g2')
    expect(state.activeScene.value?.canonical_id).toBe('new-scene')
    expect(state.activeSceneRevision.value).toBe(9)
  })

  it('keeps the newest scene when an older in-flight load resolves late', async () => {
    const oldScene = makeScene('old-scene', 'Old')
    const newScene = makeScene('new-scene', 'New')
    let resolveOldList!: (value: unknown) => void
    mockTacticalScenes
      .mockImplementationOnce(() => new Promise(resolve => { resolveOldList = resolve }))
      .mockResolvedValueOnce({ scenes: [newScene], active_scene_ref: 'new-scene', revision: 9 })
    mockTacticalSceneDetail.mockResolvedValueOnce({ scene: newScene, revision: 9 })

    const state = useTacticalSceneState(ref('g1'))
    const oldLoad = state.loadTacticalScene()
    const newLoad = state.loadTacticalScene()
    await newLoad

    expect(state.activeScene.value?.canonical_id).toBe('new-scene')
    expect(state.activeSceneRevision.value).toBe(9)

    resolveOldList({ scenes: [oldScene], active_scene_ref: 'old-scene', revision: 3 })
    await oldLoad

    expect(state.activeScene.value?.canonical_id).toBe('new-scene')
    expect(state.activeSceneRevision.value).toBe(9)
  })

  it('serializes mutations with fresh revisions and only records an undo snapshot after success', async () => {
    const scene = makeScene()
    let serverRevision = 5
    mockTacticalScenes.mockImplementation(async () => ({
      scenes: [scene],
      active_scene_ref: scene.canonical_id,
      revision: serverRevision,
    }))
    mockTacticalSceneDetail.mockImplementation(async () => ({
      scene: { ...scene },
      revision: serverRevision,
    }))

    const usedRevisions: number[] = []
    let releaseFirst!: () => void
    mockUpdateTacticalToken.mockImplementation((...args: unknown[]) => {
      usedRevisions.push(Number(args[4]))
      if (usedRevisions.length === 1) {
        return new Promise((resolve) => {
          releaseFirst = () => {
            serverRevision = 6
            resolve({ revision: 6 })
          }
        })
      }
      serverRevision = 7
      return Promise.resolve({ revision: 7 })
    })

    const state = useTacticalSceneState(ref('g1'))
    await state.loadTacticalScene()
    expect(state.activeSceneRevision.value).toBe(5)

    const first = state.moveToken('tok-1', 10, 20)
    await waitUntil(() => mockUpdateTacticalToken.mock.calls.length === 1)
    const second = state.moveToken('tok-1', 30, 40)
    await nextTick()
    expect(mockUpdateTacticalToken).toHaveBeenCalledTimes(1)

    releaseFirst()
    await first
    await waitUntil(() => mockUpdateTacticalToken.mock.calls.length === 2)
    expect(usedRevisions).toEqual([5, 6])

    await second
    expect(state.undoCount.value).toBe(2)

    // A failed mutation must not pollute the undo stack and must surface the error.
    const before = state.undoCount.value
    mockUpdateTacticalToken.mockRejectedValueOnce(new Error('revision conflict'))
    await state.moveToken('tok-1', 1, 1)
    const toast = useToastStore()
    expect(state.undoCount.value).toBe(before)
    expect(toast.items.some(item => item.kind === 'error' && item.text === 'revision conflict')).toBe(true)
  })

  it('commits undo history only after the server accepts the snapshot', async () => {
    const scene = makeScene()
    let serverRevision = 1
    mockTacticalScenes.mockImplementation(async () => ({
      scenes: [scene],
      active_scene_ref: scene.canonical_id,
      revision: serverRevision,
    }))
    mockTacticalSceneDetail.mockImplementation(async () => ({
      scene: { ...scene },
      revision: serverRevision,
    }))
    mockUpdateTacticalToken.mockImplementation(async () => {
      serverRevision += 1
      return { revision: serverRevision }
    })

    const state = useTacticalSceneState(ref('g1'))
    await state.loadTacticalScene()
    await state.moveToken('tok-1', 10, 20)
    expect(state.undoCount.value).toBe(1)

    mockUpdateTacticalScene.mockRejectedValueOnce(new Error('undo rejected'))
    await state.undo()
    expect(state.undoCount.value).toBe(1)
    expect(state.redoCount.value).toBe(0)

    mockUpdateTacticalScene.mockImplementation(async () => {
      serverRevision += 1
      return { revision: serverRevision }
    })
    await state.undo()
    expect(state.undoCount.value).toBe(0)
    expect(state.redoCount.value).toBe(1)
  })

  it('addEncounter records one snapshot only after every token succeeds and surfaces partial failure', async () => {
    const scene = makeScene()
    let serverRevision = 1
    mockTacticalScenes.mockResolvedValue({ scenes: [scene], active_scene_ref: scene.canonical_id, revision: serverRevision })
    mockTacticalSceneDetail.mockImplementation(async () => ({ scene: { ...scene }, revision: serverRevision }))
    mockAddTacticalToken.mockImplementation(async () => {
      serverRevision += 1
      return { revision: serverRevision }
    })

    const onMutated = vi.fn()
    const state = useTacticalSceneState(ref('g1'), onMutated)
    await state.loadTacticalScene()
    await state.addEncounter({ name: 'Goblin', count: 3 })
    expect(mockAddTacticalToken).toHaveBeenCalledTimes(3)
    expect(state.undoCount.value).toBe(1)
    expect(onMutated).toHaveBeenCalledTimes(1)

    mockAddTacticalToken
      .mockImplementationOnce(async () => {
        serverRevision += 1
        return { revision: serverRevision }
      })
      .mockRejectedValueOnce(new Error('batch failed'))
    const before = state.undoCount.value
    await state.addEncounter({ name: 'Orc', count: 2 })
    expect(state.undoCount.value).toBe(before)
    expect(onMutated).toHaveBeenCalledTimes(1)
    const toast = useToastStore()
    expect(toast.items.some(item => item.kind === 'error' && item.text === 'batch failed')).toBe(true)
  })
})
