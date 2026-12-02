import { computed, ref, watch, type Ref } from 'vue'
import { useRouter } from 'vue-router'
import { useBoardProjection } from '@/features/tactical-scene/useBoardProjection'

/**
 * One tactical scene at a time is projected into the center play stage.
 * Ownership stays with the tactical-scene feature: this composable only holds
 * the play surface's selection state and the route to the scene manager.
 */
export function usePlayBoardStage(gameKey: Ref<string>, closeScenePanel: () => void) {
  const router = useRouter()
  const sceneId = ref('')
  const tokenId = ref<string | null>(null)
  const board = useBoardProjection(gameKey, sceneId)
  const active = computed(() => Boolean(sceneId.value))
  const manageHref = computed(() => router.resolve({
    path: '/tactical-scene',
    query: gameKey.value ? { game: gameKey.value } : undefined,
  }).href)

  function openBoard(nextSceneId: string) {
    closeScenePanel()
    tokenId.value = null
    sceneId.value = nextSceneId
  }
  function closeBoard() {
    sceneId.value = ''
    tokenId.value = null
  }
  watch(gameKey, closeBoard)

  return { sceneId, tokenId, board, active, manageHref, openBoard, closeBoard }
}