import { ref, watch } from 'vue'
import { charactersApi } from '@/api/endpoints'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import type { CharacterCard } from '@/api/types'

/**
 * Creates a starting-level (>1) card as a level-1 card and then runs the
 * advancement host over it level by level. `onCreated` fires once the newly
 * created card is final, whether the chain completed or the host was closed.
 */
export function useStartingLevelAdvancement(onCreated: () => void) {
  const open = ref(false)
  const cardId = ref('')
  const character = ref<JsonRecord | null>(null)
  const goalLevel = ref(0)

  function reset(): void {
    open.value = false
    cardId.value = ''
    character.value = null
    goalLevel.value = 0
  }

  watch(open, (value) => {
    if (value || !cardId.value) return
    reset()
    onCreated()
  })

  async function create(payload: Record<string, unknown>, targetLevel?: number): Promise<boolean> {
    const res = await charactersApi.createCard(payload)
    const created = (res?.card ?? null) as CharacterCard | null
    const id = String(created?.id || created?.card_id || '')
    const requested = Number(targetLevel ?? 1)
    const goal = Number.isFinite(requested) ? Math.floor(requested) : 1
    if (!id || goal <= 1) return false
    cardId.value = id
    goalLevel.value = Math.min(20, goal)
    character.value = {
      ...((created ?? {}) as unknown as JsonRecord),
      ...(payload as JsonRecord),
    }
    open.value = true
    return true
  }

  return { open, cardId, character, goalLevel, create, reset }
}
