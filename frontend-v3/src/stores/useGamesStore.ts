import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { gamesApi } from '@/api/endpoints'
import { errorMessage, getCurrentGameKey, setCurrentGameKey } from '@/api/client'
import type { GameSummary } from '@/api/types'

export const useGamesStore = defineStore('games', () => {
  const games = ref<GameSummary[]>([])
  const loading = ref(false)
  const error = ref('')
  const currentGameKey = ref(getCurrentGameKey())
  const activeGame = computed<GameSummary | null>(
    () => games.value.find(g => g.game_key === currentGameKey.value) || games.value[0] || null,
  )

  async function load() {
    loading.value = true
    error.value = ''
    try {
      const res = await gamesApi.list()
      games.value = res.games || []
      const exists = games.value.some(g => g.game_key === currentGameKey.value)
      if (!exists) {
        selectGame(games.value[0]?.game_key || '')
      }
    } catch (err) {
      error.value = errorMessage(err)
    } finally {
      loading.value = false
    }
  }

  function selectGame(gameKey: string) {
    currentGameKey.value = gameKey
    setCurrentGameKey(gameKey)
  }

  return { games, loading, error, currentGameKey, activeGame, load, selectGame }
})
