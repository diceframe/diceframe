import { computed, ref, watch, type Ref } from 'vue'
import { catalogApi } from '@/api/modules/catalog'
import { errorMessage } from '@/api/client'
import type { TacticalSceneProjection } from '@/api/types'
import {
  createLightDocument,
  createNoteDocument,
  createSceneHistory,
  createTokenDocument,
  createWallDocument,
  inspectTacticalImportFile,
  mergeLightPatch,
  mergeSceneDocument,
  mergeTokenPatch,
  mergeWallPatch,
  nextDoorToggleState,
} from '@/features/tactical-scene/tacticalDocument'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import { createTacticalSceneGate } from '@/features/tactical-scene/tacticalSceneGate'
import type { ManualTurnTracker } from '@/features/tactical-scene/tacticalTurn'

/**
 * Encapsulates tactical board scene listing, selection, optimistic revision tracking,
 * document-level Undo/Redo history (tokens, walls, doors, lights, grid, environment),
 * and canonical placeable / import / map-conversion mutations.
 */
export function useTacticalSceneState(gameKey: Ref<string>, onGameMutated?: () => Promise<void> | void) {
  const { t } = useAppLocale()
  const toast = useToastStore()

  const scenesList = ref<TacticalSceneProjection[]>([])
  const activeScene = ref<TacticalSceneProjection | null>(null)
  const activeSceneRevision = ref<number | undefined>(undefined)
  const creatingBoard = ref(false)
  const historyTick = ref(0)

  const history = createSceneHistory<TacticalSceneProjection>(50)
  const canUndo = computed(() => {
    void historyTick.value
    return history.canUndo()
  })
  const canRedo = computed(() => {
    void historyTick.value
    return history.canRedo()
  })
  const undoCount = computed(() => {
    void historyTick.value
    return history.undoCount()
  })
  const redoCount = computed(() => {
    void historyTick.value
    return history.redoCount()
  })

  const gate = createTacticalSceneGate(() => gameKey.value)

  function pushDocumentSnapshot(scene: TacticalSceneProjection | null = activeScene.value) {
    if (!scene) return
    history.push(scene)
    historyTick.value += 1
  }

  function clearHistory() {
    history.clear()
    historyTick.value += 1
  }

  watch(gameKey, () => {
    gate.reset()
    scenesList.value = []
    activeScene.value = null
    activeSceneRevision.value = undefined
    creatingBoard.value = false
    clearHistory()
  }, { flush: 'sync' })

  function loadTacticalScene(
    targetId?: string,
    resetHistory = false,
    options: { silent?: boolean } = {},
  ): Promise<void> {
    const key = gameKey.value
    if (!key) return Promise.resolve()
    const prevId = activeScene.value?.canonical_id || ''
    return gate.trackLoad(key, async (isCurrentLoad) => {
      try {
        const res = await catalogApi.tacticalScenes(key)
        if (!isCurrentLoad()) return
        scenesList.value = res.scenes || []
        const id = targetId || res.active_scene_ref || scenesList.value[0]?.canonical_id
        if (id) {
          const detail = await catalogApi.tacticalSceneDetail(key, id)
          if (!isCurrentLoad()) return
          activeScene.value = detail.scene || null
          activeSceneRevision.value = detail.revision ?? res.revision
          if (resetHistory || (prevId && prevId !== id)) clearHistory()
        } else {
          activeScene.value = null
          activeSceneRevision.value = res.revision
          clearHistory()
        }
      } catch (err) {
        if (!isCurrentLoad()) return
        if (!options.silent) toast.error(errorMessage(err))
      }
    })
  }

  async function applyHistoryStep(direction: 'undo' | 'redo') {
    if (!activeScene.value) return
    await gate.runForGame(async (key, targetEpoch) => {
      const scene = activeScene.value
      if (!scene) return
      const target = direction === 'undo' ? history.peekUndo() : history.peekRedo()
      if (!target) return
      try {
        const fullDoc = mergeSceneDocument(target, {})
        const res = await catalogApi.updateTacticalScene(key, scene.canonical_id, fullDoc, activeSceneRevision.value)
        if (!gate.isCurrent(key, targetEpoch)) return
        if (res.revision !== undefined) activeSceneRevision.value = res.revision
        // Consume the history stack only after the server accepted the snapshot.
        if (direction === 'undo') history.undo(scene)
        else history.redo(scene)
        historyTick.value += 1
        await loadTacticalScene(scene.canonical_id)
      } catch (err) {
        if (!gate.isCurrent(key, targetEpoch)) return
        toast.error(errorMessage(err))
        await loadTacticalScene(scene.canonical_id, false, { silent: true })
      }
    })
  }

  async function undo() {
    if (!activeScene.value) return
    await applyHistoryStep('undo')
  }

  async function redo() {
    if (!activeScene.value) return
    await applyHistoryStep('redo')
  }

  async function createQuickBattle() {
    if (!gameKey.value) return
    await gate.runForGame(async (key, targetEpoch) => {
      creatingBoard.value = true
      try {
        await catalogApi.quickBattleScene(key)
        if (!gate.isCurrent(key, targetEpoch)) return
        await loadTacticalScene(undefined, true)
        if (!gate.isCurrent(key, targetEpoch)) return
        toast.success(t('tacticalBoard'))
      } catch (err) {
        if (!gate.isCurrent(key, targetEpoch)) return
        toast.error(errorMessage(err))
      } finally {
        if (gate.isCurrent(key, targetEpoch)) creatingBoard.value = false
      }
    })
  }

  async function convertMapBackground() {
    if (!gameKey.value) return
    await gate.runForGame(async (key, targetEpoch) => {
      creatingBoard.value = true
      try {
        const res = await catalogApi.convertMapBackgroundToTacticalScene(key)
        if (!gate.isCurrent(key, targetEpoch)) return
        const sceneId = res.scene_id || res.scene?.canonical_id
        if (sceneId) {
          await loadTacticalScene(sceneId, true)
        } else {
          await loadTacticalScene(undefined, true)
        }
        if (!gate.isCurrent(key, targetEpoch)) return
        toast.success(t('tacticalMapConverted'))
      } catch (err) {
        if (!gate.isCurrent(key, targetEpoch)) return
        toast.error(errorMessage(err))
      } finally {
        if (gate.isCurrent(key, targetEpoch)) creatingBoard.value = false
      }
    })
  }

  async function selectScene(sceneId: string) {
    if (!gameKey.value) return
    await gate.runForGame(async (key, targetEpoch) => {
      try {
        const latest = await catalogApi.tacticalScenes(key)
        if (!gate.isCurrent(key, targetEpoch)) return
        scenesList.value = latest.scenes || []
        await catalogApi.activateTacticalScene(key, sceneId, latest.revision)
        if (!gate.isCurrent(key, targetEpoch)) return
        await loadTacticalScene(sceneId, true)
      } catch (err) {
        if (!gate.isCurrent(key, targetEpoch)) return
        toast.error(errorMessage(err))
      }
    })
  }

  async function importScene(file: File) {
    if (!gameKey.value) return
    await gate.runForGame(async (key, targetEpoch) => {
      try {
        const inspected = await inspectTacticalImportFile(file)
        if (!gate.isCurrent(key, targetEpoch)) return
        if (!inspected.ok) {
          toast.error(t(inspected.errorKey))
          return
        }
        await catalogApi.importTacticalScene(key, inspected.payload)
        if (!gate.isCurrent(key, targetEpoch)) return
        toast.success(t('importSuccess'))
        await loadTacticalScene(undefined, true)
      } catch (err) {
        if (!gate.isCurrent(key, targetEpoch)) return
        toast.error(errorMessage(err))
      }
    })
  }

  async function deleteScene(sceneId: string) {
    if (!gameKey.value) return
    const ok = await toast.confirm({ title: t('delete'), content: sceneId, danger: true })
    if (!ok) return
    await gate.runForGame(async (key, targetEpoch) => {
      try {
        await catalogApi.deleteTacticalScene(key, sceneId, activeSceneRevision.value)
        if (!gate.isCurrent(key, targetEpoch)) return
        toast.success(t('deleted'))
        await loadTacticalScene(undefined, true)
      } catch (err) {
        if (!gate.isCurrent(key, targetEpoch)) return
        toast.error(errorMessage(err))
      }
    })
  }

  async function mutateActiveScene(
    op: (scene: TacticalSceneProjection, sceneId: string, key: string) => Promise<unknown>,
    reloadOnError = false,
  ) {
    if (!gameKey.value || !activeScene.value) return
    await gate.runForGame(async (key, targetEpoch) => {
      const scene = activeScene.value
      if (!scene) return
      const sceneId = scene.canonical_id
      try {
        const res = await op(scene, sceneId, key)
        if (!gate.isCurrent(key, targetEpoch)) return
        if (res === undefined) return
        if (res && typeof res === 'object' && typeof (res as Record<string, unknown>).revision === 'number') {
          activeSceneRevision.value = Number((res as Record<string, unknown>).revision)
        }
        // Only record an undo snapshot after the server accepted the mutation.
        pushDocumentSnapshot(scene)
        await loadTacticalScene(sceneId)
      } catch (err) {
        if (!gate.isCurrent(key, targetEpoch)) return
        toast.error(errorMessage(err))
        if (reloadOnError) await loadTacticalScene(sceneId, false, { silent: true })
      }
    })
  }

  async function moveToken(tokenId: string, x: number, y: number) {
    if (!activeScene.value?.placeables?.tokens?.[tokenId]) return
    await mutateActiveScene((scene, id, key) => {
      const existing = scene.placeables?.tokens?.[tokenId] as unknown as Record<string, unknown> | undefined
      if (!existing) return Promise.resolve(undefined)
      return catalogApi.updateTacticalToken(key, id, tokenId, mergeTokenPatch(existing, { position: { x, y } }), activeSceneRevision.value)
    }, true)
  }

  async function updateToken(tokenId: string, patch: Record<string, unknown>) {
    if (!activeScene.value?.placeables?.tokens?.[tokenId]) return
    await mutateActiveScene((scene, id, key) => {
      const existing = scene.placeables?.tokens?.[tokenId] as unknown as Record<string, unknown> | undefined
      if (!existing) return Promise.resolve(undefined)
      return catalogApi.updateTacticalToken(key, id, tokenId, mergeTokenPatch(existing, patch), activeSceneRevision.value)
    })
  }

  async function addWall(payload: {
    endpoints: { x0: number; y0: number; x1: number; y1: number }
    door?: number
    door_state?: number
    direction?: number
    restrictions?: Partial<{ move: number; sight: number; sound: number; light: number }>
  }) {
    await mutateActiveScene((_scene, id, key) => (
      catalogApi.addTacticalWall(key, id, createWallDocument(payload), activeSceneRevision.value)
    ))
  }

  async function updateWall(wallId: string, patch: Record<string, unknown>) {
    if (!activeScene.value?.placeables?.walls?.[wallId]) return
    await mutateActiveScene((scene, id, key) => {
      const existing = scene.placeables?.walls?.[wallId] as unknown as Record<string, unknown> | undefined
      if (!existing) return Promise.resolve(undefined)
      return catalogApi.updateTacticalPlaceable(key, id, 'walls', wallId, mergeWallPatch(existing, patch), activeSceneRevision.value)
    })
  }

  async function toggleDoor(wallId: string) {
    const precheck = activeScene.value?.placeables?.walls?.[wallId] as unknown as Record<string, unknown> | undefined
    if (!precheck || Number(precheck.door || 0) <= 0) return
    await mutateActiveScene((scene, id, key) => {
      const existing = scene.placeables?.walls?.[wallId] as unknown as Record<string, unknown> | undefined
      if (!existing || Number(existing.door || 0) <= 0) return Promise.resolve(undefined)
      const patch = { door_state: nextDoorToggleState(Number(existing.door_state ?? existing.ds ?? 0)) }
      return catalogApi.updateTacticalPlaceable(key, id, 'walls', wallId, mergeWallPatch(existing, patch), activeSceneRevision.value)
    })
  }

  async function deleteWall(wallId: string) {
    await mutateActiveScene((_scene, id, key) => (
      catalogApi.deleteTacticalPlaceable(key, id, 'walls', wallId, activeSceneRevision.value)
    ))
  }

  async function addLight(payload: { position: { x: number; y: number }; radius?: { dim?: number; bright?: number }; color?: string }) {
    await mutateActiveScene((_scene, id, key) => (
      catalogApi.addTacticalLight(key, id, createLightDocument(payload), activeSceneRevision.value)
    ))
  }

  async function updateLight(lightId: string, patch: Record<string, unknown>) {
    if (!activeScene.value?.placeables?.lights?.[lightId]) return
    await mutateActiveScene((scene, id, key) => {
      const existing = scene.placeables?.lights?.[lightId] as unknown as Record<string, unknown> | undefined
      if (!existing) return Promise.resolve(undefined)
      return catalogApi.updateTacticalPlaceable(key, id, 'lights', lightId, mergeLightPatch(existing, patch), activeSceneRevision.value)
    })
  }

  async function deleteLight(lightId: string) {
    await mutateActiveScene((_scene, id, key) => (
      catalogApi.deleteTacticalPlaceable(key, id, 'lights', lightId, activeSceneRevision.value)
    ))
  }

  async function addNote(text: string, position = { x: 320, y: 260 }) {
    if (!text.trim()) return
    await mutateActiveScene((_scene, id, key) => (
      catalogApi.addTacticalPlaceable(
        key,
        id,
        'notes',
        createNoteDocument({ text: text.trim(), position }),
        activeSceneRevision.value,
      )
    ))
  }

  async function updateScene(patch: Record<string, unknown>) {
    if (!activeScene.value) return
    await mutateActiveScene((scene, id, key) => {
      const fullDoc = mergeSceneDocument(scene, patch)
      return catalogApi.updateTacticalScene(key, id, fullDoc, activeSceneRevision.value)
    })
  }

  async function addToken(payload: { name: string; disposition: 'friendly' | 'neutral' | 'hostile' }) {
    if (!activeScene.value) return
    await mutateActiveScene((scene, id, key) => {
      const ox = scene.dimensions?.offset_x || 0
      const oy = scene.dimensions?.offset_y || 0
      const cell = scene.grid?.size || 100
      const doc = createTokenDocument({
        name: payload.name,
        disposition: payload.disposition,
        position: { x: ox + cell * 2, y: oy + cell * 2 },
        size: { width: 1, height: 1 },
      })
      return catalogApi.addTacticalToken(key, id, doc, activeSceneRevision.value)
    })
  }

  async function deleteToken(tokenId: string) {
    await mutateActiveScene((_scene, id, key) => (
      catalogApi.deleteTacticalToken(key, id, tokenId, activeSceneRevision.value)
    ))
  }

  async function setTurn(turn: ManualTurnTracker | null) {
    await mutateActiveScene((_scene, id, key) => (
      catalogApi.updateTacticalTurn(key, id, turn ?? null, activeSceneRevision.value)
    ))
  }

  async function addEncounter(payload: { name: string; count: number; challenge_rating?: string }) {
    if (!gameKey.value) return
    await gate.runForGame(async (key, targetEpoch) => {
      try {
        if (!activeScene.value) {
          await catalogApi.quickBattleScene(key)
          if (!gate.isCurrent(key, targetEpoch)) return
          await loadTacticalScene(undefined, true)
          if (!gate.isCurrent(key, targetEpoch)) return
        }
        const scene = activeScene.value
        if (!scene) {
          toast.error(t('requestFailed'))
          return
        }
        const sceneId = scene.canonical_id
        const ox = scene.dimensions?.offset_x || 0
        const oy = scene.dimensions?.offset_y || 0
        const cell = scene.grid?.size || 100
        const count = Math.max(0, Math.floor(Number(payload.count) || 0))
        let revision = activeSceneRevision.value
        for (let i = 0; i < count; i++) {
          if (!gate.isCurrent(key, targetEpoch)) return
          const doc = createTokenDocument({
            name: count > 1 ? `${payload.name} #${i + 1}` : payload.name,
            disposition: 'hostile',
            position: { x: ox + cell * (2 + (i % 5)), y: oy + cell * (2 + Math.floor(i / 5)) },
            size: { width: 1, height: 1 },
          })
          const res = await catalogApi.addTacticalToken(key, sceneId, doc, revision)
          if (!gate.isCurrent(key, targetEpoch)) return
          if (typeof res?.revision === 'number') {
            revision = Number(res.revision)
            activeSceneRevision.value = revision
          }
        }
        pushDocumentSnapshot(scene)
        await loadTacticalScene(sceneId)
        if (!gate.isCurrent(key, targetEpoch)) return
        toast.success(t('addEncounter'))
        await onGameMutated?.()
      } catch (err) {
        if (!gate.isCurrent(key, targetEpoch)) return
        toast.error(errorMessage(err))
        const sceneId = activeScene.value?.canonical_id
        await loadTacticalScene(sceneId, false, { silent: true })
      }
    })
  }

  return {
    scenesList,
    activeScene,
    activeSceneRevision,
    creatingBoard,
    canUndo,
    canRedo,
    undoCount,
    redoCount,
    undo,
    redo,
    clearHistory,
    loadTacticalScene,
    createQuickBattle,
    convertMapBackground,
    selectScene,
    importScene,
    deleteScene,
    moveToken,
    updateToken,
    addWall,
    updateWall,
    toggleDoor,
    deleteWall,
    addLight,
    updateLight,
    deleteLight,
    addNote,
    updateScene,
    addToken,
    deleteToken,
    addEncounter,
    setTurn,
  }
}
