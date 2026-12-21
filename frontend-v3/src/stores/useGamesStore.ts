import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { gamesApi } from '@/api/endpoints'
import { errorMessage, getCurrentGameKey, peekApiCache, setCurrentGameKey } from '@/api/client'
import type { GameSummary } from '@/api/types'

export const useGamesStore = defineStore('games', () => {
  const cached = peekApiCache<{ games?: GameSummary[] }>('/games')
  const games = ref<GameSummary[]>(cached?.games || [])
  const loading = ref(false)
  const loaded = ref(Boolean(cached))
  const error = ref('')
  const currentGameKey = ref(getCurrentGameKey())
  const activeGame = computed<GameSummary | null>(
    () => games.value.find(g => g.game_key === currentGameKey.value) || games.value[0] || null,
  )
  let inFlight: Promise<void> | null = null

  async function load() {
    if (inFlight) return inFlight
    loading.value = true
    error.value = ''
    inFlight = (async () => {
      try {
        const res = await gamesApi.list()
        games.value = res.games || []
        loaded.value = true
        const exists = games.value.some(g => g.game_key === currentGameKey.value)
        if (!exists) {
          selectGame(games.value[0]?.game_key || '')
        }
      } catch (err) {
        error.value = errorMessage(err)
      } finally {
        loading.value = false
        inFlight = null
      }
    })()
    return inFlight
  }

  function selectGame(gameKey: string) {
    currentGameKey.value = gameKey
    setCurrentGameKey(gameKey)
  }

  return { games, loading, loaded, error, currentGameKey, activeGame, load, selectGame }
})
