import { computed, ref, type Ref } from 'vue'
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

  function pushDocumentSnapshot() {
    if (!activeScene.value) return
    history.push(activeScene.value)
    historyTick.value += 1
  }

  function clearHistory() {
    history.clear()
    historyTick.value += 1
  }

  async function loadTacticalScene(targetId?: string, resetHistory = false) {
    if (!gameKey.value) return
    const prevId = activeScene.value?.canonical_id || ''
    try {
      const res = await catalogApi.tacticalScenes(gameKey.value)
      scenesList.value = res.scenes || []
      const id = targetId || res.active_scene_ref || scenesList.value[0]?.canonical_id
      if (id) {
        const detail = await catalogApi.tacticalSceneDetail(gameKey.value, id)
        activeScene.value = detail.scene || null
        activeSceneRevision.value = detail.revision ?? res.revision
        if (resetHistory || (prevId && prevId !== id)) clearHistory()
      } else {
        activeScene.value = null
        activeSceneRevision.value = res.revision
        clearHistory()
      }
    } catch {
      activeScene.value = null
    }
  }

  async function applyHistorySnapshot(target: TacticalSceneProjection) {
    if (!gameKey.value || !activeScene.value) return
    try {
      const fullDoc = mergeSceneDocument(target, {})
      const res = await catalogApi.updateTacticalScene(
        gameKey.value,
        activeScene.value.canonical_id,
        fullDoc,
        activeSceneRevision.value,
      )
      if (res.revision !== undefined) activeSceneRevision.value = res.revision
      await loadTacticalScene(activeScene.value.canonical_id)
    } catch (err) {
      toast.error(errorMessage(err))
      await loadTacticalScene(activeScene.value.canonical_id)
    }
  }

  async function undo() {
    if (!activeScene.value) return
    const prev = history.undo(activeScene.value)
    historyTick.value += 1
    if (!prev) return
    await applyHistorySnapshot(prev)
  }

  async function redo() {
    if (!activeScene.value) return
    const next = history.redo(activeScene.value)
    historyTick.value += 1
    if (!next) return
    await applyHistorySnapshot(next)
  }

  async function createQuickBattle() {
    if (!gameKey.value) return
    creatingBoard.value = true
    try {
      await catalogApi.quickBattleScene(gameKey.value)
      await loadTacticalScene(undefined, true)
      toast.success(t('tacticalBoard'))
    } catch (err) {
      toast.error(errorMessage(err))
    } finally {
      creatingBoard.value = false
    }
  }

  async function convertMapBackground() {
    if (!gameKey.value) return
    creatingBoard.value = true
    try {
      const res = await catalogApi.convertMapBackgroundToTacticalScene(gameKey.value)
      const sceneId = res.scene_id || res.scene?.canonical_id
      if (sceneId) {
        await loadTacticalScene(sceneId, true)
      } else {
        await loadTacticalScene(undefined, true)
      }
      toast.success(t('tacticalMapConverted'))
    } catch (err) {
      toast.error(errorMessage(err))
    } finally {
      creatingBoard.value = false
    }
  }

  async function selectScene(sceneId: string) {
    if (!gameKey.value) return
    try {
      const latest = await catalogApi.tacticalScenes(gameKey.value)
      scenesList.value = latest.scenes || []
      await catalogApi.activateTacticalScene(gameKey.value, sceneId, latest.revision)
      await loadTacticalScene(sceneId, true)
    } catch (err) {
      toast.error(errorMessage(err))
    }
  }

  async function importScene(file: File) {
    if (!gameKey.value) return
    try {
      const inspected = await inspectTacticalImportFile(file)
      if (!inspected.ok) {
        toast.error(t(inspected.errorKey))
        return
      }
      await catalogApi.importTacticalScene(gameKey.value, inspected.payload)
      toast.success(t('importSuccess'))
      await loadTacticalScene(undefined, true)
    } catch (err) {
      toast.error(errorMessage(err))
    }
  }

  async function deleteScene(sceneId: string) {
    if (!gameKey.value) return
    const ok = await toast.confirm({ title: t('delete'), content: sceneId, danger: true })
    if (!ok) return
    try {
      await catalogApi.deleteTacticalScene(gameKey.value, sceneId, activeSceneRevision.value)
      toast.success(t('deleted'))
      await loadTacticalScene(undefined, true)
    } catch (err) {
      toast.error(errorMessage(err))
    }
  }

  async function mutateActiveScene(
    op: (sceneId: string) => Promise<{ revision?: number } | unknown>,
    reloadOnError = false,
  ) {
    if (!gameKey.value || !activeScene.value) return
    const sceneId = activeScene.value.canonical_id
    pushDocumentSnapshot()
    try {
      const res = await op(sceneId)
      if (res && typeof res === 'object' && typeof (res as Record<string, unknown>).revision === 'number') {
        activeSceneRevision.value = Number((res as Record<string, unknown>).revision)
      }
      await loadTacticalScene(sceneId)
    } catch (err) {
      toast.error(errorMessage(err))
      if (reloadOnError) await loadTacticalScene(sceneId)
    }
  }

  async function moveToken(tokenId: string, x: number, y: number) {
    const existing = activeScene.value?.placeables?.tokens?.[tokenId] as unknown as Record<string, unknown> | undefined
    if (!existing) return
    await mutateActiveScene(
      id => catalogApi.updateTacticalToken(gameKey.value, id, tokenId, mergeTokenPatch(existing, { position: { x, y } }), activeSceneRevision.value),
      true,
    )
  }

  async function updateToken(tokenId: string, patch: Record<string, unknown>) {
    const existing = activeScene.value?.placeables?.tokens?.[tokenId] as unknown as Record<string, unknown> | undefined
    if (!existing) return
    await mutateActiveScene(
      id => catalogApi.updateTacticalToken(gameKey.value, id, tokenId, mergeTokenPatch(existing, patch), activeSceneRevision.value),
    )
  }

  async function addWall(payload: {
    endpoints: { x0: number; y0: number; x1: number; y1: number }
    door?: number
    door_state?: number
    direction?: number
    restrictions?: Partial<{ move: number; sight: number; sound: number; light: number }>
  }) {
    await mutateActiveScene(
      id => catalogApi.addTacticalWall(gameKey.value, id, createWallDocument(payload), activeSceneRevision.value),
    )
  }

  async function updateWall(wallId: string, patch: Record<string, unknown>) {
    const existing = activeScene.value?.placeables?.walls?.[wallId] as unknown as Record<string, unknown> | undefined
    if (!existing) return
    await mutateActiveScene(
      id => catalogApi.updateTacticalPlaceable(gameKey.value, id, 'walls', wallId, mergeWallPatch(existing, patch), activeSceneRevision.value),
    )
  }

  async function toggleDoor(wallId: string) {
    const existing = activeScene.value?.placeables?.walls?.[wallId] as unknown as Record<string, unknown> | undefined
    if (!existing || Number(existing.door || 0) <= 0) return
    await updateWall(wallId, { door_state: nextDoorToggleState(Number(existing.door_state ?? existing.ds ?? 0)) })
  }

  async function deleteWall(wallId: string) {
    await mutateActiveScene(
      id => catalogApi.deleteTacticalPlaceable(gameKey.value, id, 'walls', wallId, activeSceneRevision.value),
    )
  }

  async function addLight(payload: { position: { x: number; y: number }; radius?: { dim?: number; bright?: number }; color?: string }) {
    await mutateActiveScene(
      id => catalogApi.addTacticalLight(gameKey.value, id, createLightDocument(payload), activeSceneRevision.value),
    )
  }

  async function updateLight(lightId: string, patch: Record<string, unknown>) {
    const existing = activeScene.value?.placeables?.lights?.[lightId] as unknown as Record<string, unknown> | undefined
    if (!existing) return
    await mutateActiveScene(
      id => catalogApi.updateTacticalPlaceable(gameKey.value, id, 'lights', lightId, mergeLightPatch(existing, patch), activeSceneRevision.value),
    )
  }

  async function deleteLight(lightId: string) {
    await mutateActiveScene(
      id => catalogApi.deleteTacticalPlaceable(gameKey.value, id, 'lights', lightId, activeSceneRevision.value),
    )
  }

  async function addNote(text: string, position = { x: 320, y: 260 }) {
    if (!text.trim()) return
    await mutateActiveScene(
      id => catalogApi.addTacticalPlaceable(gameKey.value, id, 'notes', createNoteDocument({ text: text.trim(), position }), activeSceneRevision.value),
    )
  }

  async function updateScene(patch: Record<string, unknown>) {
    if (!activeScene.value) return
    const fullDoc = mergeSceneDocument(activeScene.value, patch)
    await mutateActiveScene(
      id => catalogApi.updateTacticalScene(gameKey.value, id, fullDoc, activeSceneRevision.value),
    )
  }

  async function addToken(payload: { name: string; disposition: 'friendly' | 'neutral' | 'hostile' }) {
    if (!activeScene.value) return
    const ox = activeScene.value.dimensions?.offset_x || 0
    const oy = activeScene.value.dimensions?.offset_y || 0
    const cell = activeScene.value.grid?.size || 100
    const doc = createTokenDocument({
      name: payload.name,
      disposition: payload.disposition,
      position: { x: ox + cell * 2, y: oy + cell * 2 },
      size: { width: 1, height: 1 },
    })
    await mutateActiveScene(id => catalogApi.addTacticalToken(gameKey.value, id, doc, activeSceneRevision.value))
  }

  async function deleteToken(tokenId: string) {
    await mutateActiveScene(id => catalogApi.deleteTacticalToken(gameKey.value, id, tokenId, activeSceneRevision.value))
  }

  async function setTurn(turn: ManualTurnTracker | null) {
    await mutateActiveScene(id => catalogApi.updateTacticalTurn(gameKey.value, id, turn ?? null, activeSceneRevision.value))
  }

  async function addEncounter(payload: { name: string; count: number; challenge_rating?: string }) {
    if (!gameKey.value) return
    try {
      if (!activeScene.value) {
        await catalogApi.quickBattleScene(gameKey.value)
        await loadTacticalScene(undefined, true)
      }
      if (activeScene.value) {
        pushDocumentSnapshot()
        const ox = activeScene.value.dimensions?.offset_x || 0
        const oy = activeScene.value.dimensions?.offset_y || 0
        const cell = activeScene.value.grid?.size || 100
        for (let i = 0; i < payload.count; i++) {
          const doc = createTokenDocument({
            name: payload.count > 1 ? `${payload.name} #${i + 1}` : payload.name,
            disposition: 'hostile',
            position: { x: ox + cell * (2 + (i % 5)), y: oy + cell * (2 + Math.floor(i / 5)) },
            size: { width: 1, height: 1 },
          })
          const res = await catalogApi.addTacticalToken(
            gameKey.value,
            activeScene.value.canonical_id,
            doc,
            activeSceneRevision.value,
          )
          if (res && typeof (res as Record<string, unknown>).revision === 'number') {
            activeSceneRevision.value = Number((res as Record<string, unknown>).revision)
          }
        }
        await loadTacticalScene(activeScene.value.canonical_id)
      }
      toast.success(t('addEncounter'))
      await onGameMutated?.()
    } catch (err) {
      toast.error(errorMessage(err))
    }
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
