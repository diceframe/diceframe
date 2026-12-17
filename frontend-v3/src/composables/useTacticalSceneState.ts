import { ref, type Ref } from 'vue'
import { catalogApi } from '@/api/modules/catalog'
import { errorMessage } from '@/api/client'
import type { TacticalSceneProjection } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

/**
 * Encapsulates tactical board scene listing, selection, optimistic revision tracking,
 * and token / wall / light / encounter mutations for PlayPage.
 */
export function useTacticalSceneState(gameKey: Ref<string>, onGameMutated?: () => Promise<void> | void) {
  const { t } = useAppLocale()
  const toast = useToastStore()

  const scenesList = ref<TacticalSceneProjection[]>([])
  const activeScene = ref<TacticalSceneProjection | null>(null)
  const activeSceneRevision = ref<number | undefined>(undefined)
  const creatingBoard = ref(false)

  async function loadTacticalScene(targetId?: string) {
    if (!gameKey.value) return
    try {
      const res = await catalogApi.tacticalScenes(gameKey.value)
      scenesList.value = res.scenes || []
      const id = targetId || res.active_scene_ref || scenesList.value[0]?.canonical_id
      if (id) {
        const detail = await catalogApi.tacticalSceneDetail(gameKey.value, id)
        activeScene.value = detail.scene || null
        activeSceneRevision.value = detail.revision ?? res.revision
      } else {
        activeScene.value = null
        activeSceneRevision.value = res.revision
      }
    } catch {
      activeScene.value = null
    }
  }

  async function createQuickBattle() {
    if (!gameKey.value) return
    creatingBoard.value = true
    try {
      await catalogApi.quickBattleScene(gameKey.value)
      await loadTacticalScene()
      toast.success(t('tacticalBoard'))
    } catch (err) {
      toast.error(errorMessage(err))
    } finally {
      creatingBoard.value = false
    }
  }

  async function selectScene(sceneId: string) {
    if (!gameKey.value) return
    try {
      await catalogApi.activateTacticalScene(gameKey.value, sceneId, activeSceneRevision.value)
      await loadTacticalScene(sceneId)
    } catch (err) {
      toast.error(errorMessage(err))
    }
  }

  async function importScene(file: File) {
    if (!gameKey.value) return
    try {
      const definition = JSON.parse(await file.text()) as Record<string, unknown>
      await catalogApi.importTacticalScene(gameKey.value, definition)
      toast.success(t('importSuccess'))
      await loadTacticalScene()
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
      await loadTacticalScene()
    } catch (err) {
      toast.error(errorMessage(err))
    }
  }

  async function moveToken(tokenId: string, x: number, y: number) {
    if (!gameKey.value || !activeScene.value) return
    try {
      const res = await catalogApi.updateTacticalToken(
        gameKey.value,
        activeScene.value.canonical_id,
        tokenId,
        { position: { x, y } },
        activeSceneRevision.value,
      )
      if (res.revision !== undefined) activeSceneRevision.value = res.revision
    } catch (err) {
      toast.error(errorMessage(err))
      await loadTacticalScene(activeScene.value.canonical_id)
    }
  }

  async function updateToken(tokenId: string, patch: Record<string, unknown>) {
    if (!gameKey.value || !activeScene.value) return
    try {
      await catalogApi.updateTacticalToken(gameKey.value, activeScene.value.canonical_id, tokenId, patch, activeSceneRevision.value)
      await loadTacticalScene(activeScene.value.canonical_id)
    } catch (err) {
      toast.error(errorMessage(err))
    }
  }

  async function addWall(payload: { endpoints: { x0: number; y0: number; x1: number; y1: number }; door?: number }) {
    if (!gameKey.value || !activeScene.value) return
    try {
      await catalogApi.addTacticalWall(gameKey.value, activeScene.value.canonical_id, payload, activeSceneRevision.value)
      await loadTacticalScene(activeScene.value.canonical_id)
    } catch (err) {
      toast.error(errorMessage(err))
    }
  }

  async function addLight(payload: { position: { x: number; y: number }; radius: { dim: number; bright: number }; color: string }) {
    if (!gameKey.value || !activeScene.value) return
    try {
      await catalogApi.addTacticalLight(gameKey.value, activeScene.value.canonical_id, payload, activeSceneRevision.value)
      await loadTacticalScene(activeScene.value.canonical_id)
    } catch (err) {
      toast.error(errorMessage(err))
    }
  }

  async function updateScene(patch: Record<string, unknown>) {
    if (!gameKey.value || !activeScene.value) return
    try {
      await catalogApi.updateTacticalScene(gameKey.value, activeScene.value.canonical_id, patch, activeSceneRevision.value)
      await loadTacticalScene(activeScene.value.canonical_id)
    } catch (err) {
      toast.error(errorMessage(err))
    }
  }

  async function addToken(payload: { name: string; disposition: 'friendly' | 'neutral' | 'hostile' }) {
    if (!gameKey.value || !activeScene.value) return
    try {
      const ox = activeScene.value.dimensions?.offset_x || 0
      const oy = activeScene.value.dimensions?.offset_y || 0
      const cell = activeScene.value.grid?.size || 100
      await catalogApi.addTacticalToken(gameKey.value, activeScene.value.canonical_id, {
        name: payload.name,
        disposition: payload.disposition,
        position: { x: ox + cell * 2, y: oy + cell * 2 },
        size: { width: 1, height: 1 },
      })
      await loadTacticalScene(activeScene.value.canonical_id)
    } catch (err) {
      toast.error(errorMessage(err))
    }
  }

  async function deleteToken(tokenId: string) {
    if (!gameKey.value || !activeScene.value) return
    try {
      await catalogApi.deleteTacticalToken(gameKey.value, activeScene.value.canonical_id, tokenId)
      await loadTacticalScene(activeScene.value.canonical_id)
    } catch (err) {
      toast.error(errorMessage(err))
    }
  }

  async function addEncounter(payload: { name: string; count: number; challenge_rating: string }) {
    if (!gameKey.value) return
    try {
      if (!activeScene.value) {
        await catalogApi.quickBattleScene(gameKey.value)
        await loadTacticalScene()
      }
      if (activeScene.value) {
        const ox = activeScene.value.dimensions?.offset_x || 0
        const oy = activeScene.value.dimensions?.offset_y || 0
        const cell = activeScene.value.grid?.size || 100
        for (let i = 0; i < payload.count; i++) {
          const res = await catalogApi.addTacticalToken(gameKey.value, activeScene.value.canonical_id, {
            name: payload.count > 1 ? `${payload.name} #${i + 1}` : payload.name,
            disposition: 'hostile',
            position: { x: ox + cell * (2 + (i % 5)), y: oy + cell * (2 + Math.floor(i / 5)) },
            size: { width: 1, height: 1 },
          })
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
    loadTacticalScene,
    createQuickBattle,
    selectScene,
    importScene,
    deleteScene,
    moveToken,
    updateToken,
    addWall,
    addLight,
    updateScene,
    addToken,
    deleteToken,
    addEncounter,
  }
}
