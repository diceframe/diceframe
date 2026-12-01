import { ref, type Ref } from 'vue'
import { api } from '@/api/client'
import type { CharacterPortrait, RulesetCombatTarget } from '@/api/types'

interface GameCharactersResponse {
  players?: Array<{
    user_id: string
    character_name?: string
    character_sheet?: { portrait?: CharacterPortrait | null } | null
  }>
  npcs?: Array<{
    npc_id?: string
    id?: string
    card_id?: string
    name?: string
    character_name?: string
    portrait?: CharacterPortrait | null
  }>
}

function portraitLookupKey(actorId: string, name: string): string[] {
  const keys = [actorId]
  const bare = actorId.includes(':') ? actorId.split(':').slice(1).join(':') : actorId
  if (bare && bare !== actorId) keys.push(`enemy:${bare}`)
  if (name) keys.push(`name:${name.trim().toLowerCase()}`)
  return keys
}

/**
 * Pure display helper for D&D 2024 combat tokens: resolves actor portraits from
 * the current game's `/characters` roster without inventing any combat state.
 */
export function useCombatPortraits(gameKeyRef: Ref<string>) {
  const combatPortraits = ref<Record<string, CharacterPortrait | null>>({})
  const portraitLoadedFor = ref('')
  // Monotonic generation: switches (including A -> B -> A) and reset() must
  // discard a response that started earlier, not just compare game keys.
  let requestSeq = 0

  function portraitForActor(actor: RulesetCombatTarget): CharacterPortrait | null {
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
    const gameKey = gameKeyRef.value
    if (!gameKey || portraitLoadedFor.value === gameKey) return
    const seq = ++requestSeq
    portraitLoadedFor.value = gameKey
    try {
      const response = await api<GameCharactersResponse>(`/games/${encodeURIComponent(gameKey)}/characters`)
      if (seq !== requestSeq || gameKeyRef.value !== gameKey) return
      const map: Record<string, CharacterPortrait | null> = {}
      for (const player of response.players || []) {
        const portrait = player.character_sheet?.portrait
        if (!portrait?.kind) continue
        map[`player:${player.user_id}`] = portrait
        if (player.character_name) map[`name:${player.character_name.trim().toLowerCase()}`] = portrait
      }
      for (const npc of response.npcs || []) {
        const portrait = npc.portrait
        if (!portrait?.kind) continue
        const id = String(npc.npc_id || npc.id || npc.card_id || '')
        if (id) map[`enemy:${id}`] = portrait
        const npcName = String(npc.character_name || npc.name || '').trim()
        if (npcName) map[`name:${npcName.toLowerCase()}`] = portrait
      }
      combatPortraits.value = map
    } catch {
      // 头像只是装饰：拉不到就保持首字母块，并允许下次重试。
      if (seq === requestSeq && gameKeyRef.value === gameKey) portraitLoadedFor.value = ''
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
