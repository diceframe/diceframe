import { ref } from 'vue'
import type { CharacterPortrait } from '@/api/types'
import { gamesApi } from '@/api/modules/games'

interface PortraitActor {
  actor_id: string
  name?: string
}

function portraitLookupKey(actorId: string, name?: string): string[] {
  const keys = [actorId]
  const bare = actorId.includes(':') ? actorId.split(':').slice(1).join(':') : actorId
  if (bare && bare !== actorId) keys.push(`enemy:${bare}`)
  if (name) keys.push(`name:${String(name).trim().toLowerCase()}`)
  return keys
}

/**
 * Pure display helper for D&D 2024 combat tokens: resolves actor portraits from
 * the current game's `/characters` roster without inventing any combat state.
 */
export function useCombatPortraits(gameKey: () => string) {
  const combatPortraits = ref<Record<string, CharacterPortrait | null>>({})
  const portraitLoadedFor = ref('')
  // Monotonic generation: switches (including A -> B -> A) and reset() must
  // discard a response that started earlier, not just compare game keys.
  let requestSeq = 0

  function portraitForActor(actor: PortraitActor): CharacterPortrait | null {
    for (const key of portraitLookupKey(actor.actor_id, actor.name)) {
      const hit = combatPortraits.value[key]
      if (hit?.kind) return hit
    }
    return null
  }

  function reset(): void {
    requestSeq += 1
    combatPortraits.value = {}
    portraitLoadedFor.value = ''
  }

  async function loadCombatPortraits(): Promise<void> {
    const key = gameKey()
    if (!key || portraitLoadedFor.value === key) return
    const seq = ++requestSeq
    portraitLoadedFor.value = key
    try {
      const response = await gamesApi.characters(key)
      if (seq !== requestSeq || gameKey() !== key) return
      const map: Record<string, CharacterPortrait | null> = {}
      for (const player of response.players || []) {
        const portrait = player.character_sheet?.portrait
        if (!portrait?.kind) continue
        map[`player:${player.user_id}`] = portrait
        if (player.character_name) map[`name:${String(player.character_name).trim().toLowerCase()}`] = portrait
      }
      for (const rawNpc of response.npcs || []) {
        const npc = rawNpc as Record<string, unknown>
        const portrait = npc.portrait as CharacterPortrait | null | undefined
        if (!portrait?.kind) continue
        const id = String(npc.npc_id || npc.id || npc.card_id || '')
        if (id) map[`enemy:${id}`] = portrait
        const npcName = String(npc.character_name || npc.name || '').trim()
        if (npcName) map[`name:${npcName.toLowerCase()}`] = portrait
      }
      combatPortraits.value = map
    } catch {
      // Portraits are decorative: keep initials blocks and allow a retry later.
      if (seq === requestSeq && gameKey() === key) portraitLoadedFor.value = ''
    }
  }

  return {
    combatPortraits,
    portraitLoadedFor,
    portraitForActor,
    loadCombatPortraits,
    reset,
  }
}
