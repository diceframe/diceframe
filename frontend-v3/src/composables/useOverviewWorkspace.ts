import { computed, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { gamesApi } from '@/api/modules/games'
import { errorMessage, extractFilename } from '@/api/client'
import { builtinSceneImageUrl, pruneGameSceneImageCache, resolveGameSceneImageUrl } from '@/api/sceneImages'
import type { GameSummary, SceneImageRef } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { stripNarrativeTags } from '@/lib/ruleDisplay'
import { useGamesStore } from '@/stores/useGamesStore'
import { useToastStore } from '@/stores/useToastStore'

const VIEW_MODE_KEY = 'df_v3_overview_mode'

export function useOverviewWorkspace() {
  const router = useRouter()
  const { t } = useAppLocale()
  const gamesStore = useGamesStore()
  const toast = useToastStore()

  const search = ref('')
  const statusFilter = ref<'all' | 'active' | 'paused'>('all')
  const sortMode = ref<'recent' | 'oldest' | 'name' | 'round'>('recent')
  const viewMode = ref<'grid' | 'list'>('grid')
  const busyKey = ref('')
  const exportingAll = ref(false)
  const batchMode = ref(false)
  const selectedKeys = ref<string[]>([])
  const coverUrls = reactive<Record<string, string>>({})

  try {
    const saved = localStorage.getItem(VIEW_MODE_KEY)
    if (saved === 'list' || saved === 'grid') viewMode.value = saved
  } catch { /* ignore */ }

  function setViewMode(next: 'grid' | 'list') {
    viewMode.value = next
    try { localStorage.setItem(VIEW_MODE_KEY, next) } catch { /* ignore */ }
  }

  function gameState(g: GameSummary): string {
    return String(g.state || '')
  }

  function isPaused(g: GameSummary): boolean {
    return gameState(g) === 'paused'
  }

  function stateLabel(g: GameSummary): string {
    const s = gameState(g)
    if (s === 'paused') return t('paused')
    if (s === 'ended') return t('gameStateEnded') || 'Ended'
    if (s === 'creating') return t('creating') || 'Creating'
    if (s === 'waiting') return t('waiting') || t('running')
    return t('running')
  }

  function gameRound(g: GameSummary): number {
    return Number(g.round_number ?? 0)
  }

  function gameSceneText(g: GameSummary): string {
    const cleaned = stripNarrativeTags(String(g.scene || g.last_recap || ''))
    return cleaned || g.game_key
  }

  function gameCover(g: GameSummary): string {
    return coverUrls[g.game_key] || builtinSceneImageUrl(g.scene_image?.id, g.rule_id || '')
  }

  async function resolveAllCovers(list: GameSummary[]) {
    pruneGameSceneImageCache(list.map(g => g.game_key))
    await Promise.all(
      list.map(async (g) => {
        const url = await resolveGameSceneImageUrl(g.game_key, g.rule_id || '', g.scene_image ?? null)
        coverUrls[g.game_key] = url
      }),
    )
  }

  watch(
    () => gamesStore.games,
    (list) => { void resolveAllCovers(list) },
    { immediate: true },
  )

  const sortedAndFilteredGames = computed(() => {
    const q = search.value.trim().toLowerCase()
    const list = gamesStore.games.filter((g) => {
      if (statusFilter.value === 'active' && isPaused(g)) return false
      if (statusFilter.value === 'paused' && !isPaused(g)) return false
      if (!q) return true
      return `${g.world_name || ''} ${g.game_key} ${g.rule_name || g.rule_id || ''} ${g.scene || ''} ${g.last_recap || ''}`
        .toLowerCase()
        .includes(q)
    })
    return [...list].sort((a, b) => {
      if (sortMode.value === 'name') {
        return String(a.world_name || a.game_key).localeCompare(String(b.world_name || b.game_key))
      }
      if (sortMode.value === 'round') {
        return gameRound(b) - gameRound(a)
      }
      const ta = Date.parse(String(a.last_activity || a.started_at || '')) || 0
      const tb = Date.parse(String(b.last_activity || b.started_at || '')) || 0
      return sortMode.value === 'oldest' ? ta - tb : tb - ta
    })
  })

  const hasActiveFilter = computed(() => Boolean(search.value.trim()) || statusFilter.value !== 'all')
  const featuredGame = computed<GameSummary | null>(
    () => gamesStore.activeGame || sortedAndFilteredGames.value[0] || gamesStore.games[0] || null,
  )
  const activeCount = computed(() => gamesStore.games.filter(g => !isPaused(g)).length)
  const totalRounds = computed(() => gamesStore.games.reduce((acc, g) => acc + gameRound(g), 0))

  function toggleSelect(key: string) {
    const idx = selectedKeys.value.indexOf(key)
    if (idx >= 0) selectedKeys.value.splice(idx, 1)
    else selectedKeys.value.push(key)
  }

  function enterGame(g: GameSummary) {
    if (batchMode.value) {
      toggleSelect(g.game_key)
      return
    }
    gamesStore.selectGame(g.game_key)
    void router.push({ name: 'play', query: { game: g.game_key } })
  }

  function selectAllVisible() {
    selectedKeys.value = sortedAndFilteredGames.value.map(g => g.game_key)
  }

  function invertSelection() {
    const visible = sortedAndFilteredGames.value.map(g => g.game_key)
    const set = new Set(selectedKeys.value)
    selectedKeys.value = visible.filter(k => !set.has(k))
  }

  async function handleImportSave(e: Event) {
    const file = (e.target as HTMLInputElement).files?.[0]
    if (!file) return
    try {
      const form = new FormData()
      form.append('file', file)
      const res = await gamesApi.importSave(form)
      await gamesStore.load()
      if (res.player_access_closed) toast.info(t('importClosedPlayerAccess'))
      else toast.success(t('importSuccess'))
      if (res.game_key) gamesStore.selectGame(res.game_key)
    } catch (err) {
      toast.error(errorMessage(err))
    } finally {
      ;(e.target as HTMLInputElement).value = ''
    }
  }

  async function batchDeleteSelected() {
    if (!selectedKeys.value.length) return
    const ok = await toast.confirm({
      title: t('deleteGame'),
      content: `${t('deleteSelected')} (${selectedKeys.value.length})?`,
      confirmText: t('delete'),
      danger: true,
    })
    if (!ok) return
    try {
      await gamesApi.batchDelete(selectedKeys.value)
      selectedKeys.value = []
      batchMode.value = false
      await gamesStore.load()
      toast.success(t('deleted'))
    } catch (err) {
      toast.error(errorMessage(err))
    }
  }

  async function togglePause(g: GameSummary) {
    busyKey.value = g.game_key
    try {
      if (isPaused(g)) await gamesApi.resume(g.game_key)
      else await gamesApi.pause(g.game_key)
      await gamesStore.load()
      toast.success(isPaused(g) ? t('resumed') : t('paused'))
    } catch (err) {
      toast.error(errorMessage(err))
    } finally {
      busyKey.value = ''
    }
  }

  async function restartGame(g: GameSummary) {
    const ok = await toast.confirm({
      title: t('restartAdventure'),
      content: t('restartConfirm', { name: g.world_name || g.game_key }),
      confirmText: t('confirm'),
      danger: true,
    })
    if (!ok) return
    busyKey.value = g.game_key
    try {
      await gamesApi.restart(g.game_key)
      await gamesStore.load()
      toast.success(t('restartAdventure'))
    } catch (err) {
      toast.error(errorMessage(err))
    } finally {
      busyKey.value = ''
    }
  }

  async function exportSave(g: GameSummary, silent = false) {
    try {
      const res = await gamesApi.exportSave(g.game_key)
      const blob = await res.blob()
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = extractFilename(res, `${g.world_name || g.game_key}.zip`)
      a.click()
      URL.revokeObjectURL(url)
      if (!silent) toast.success(t('export'))
    } catch (err) {
      toast.error(errorMessage(err))
    }
  }

  async function exportAllSaves() {
    if (!sortedAndFilteredGames.value.length || exportingAll.value) return
    exportingAll.value = true
    try {
      for (const g of sortedAndFilteredGames.value) {
        await exportSave(g, true)
        await new Promise(r => window.setTimeout(r, 250))
      }
      toast.success(t('exportAll'))
    } finally {
      exportingAll.value = false
    }
  }

  async function resetGame(g: GameSummary) {
    const ok = await toast.confirm({
      title: t('resetGame'),
      content: t('resetGameConfirm', { name: g.world_name || g.game_key }),
      confirmText: t('reset'),
      danger: true,
    })
    if (!ok) return
    busyKey.value = g.game_key
    try {
      await gamesApi.reset(g.game_key)
      await gamesStore.load()
      toast.success(t('gameReset'))
    } catch (err) {
      toast.error(errorMessage(err))
    } finally {
      busyKey.value = ''
    }
  }

  async function deleteGame(g: GameSummary) {
    const ok = await toast.confirm({
      title: t('deleteGame'),
      content: t('deleteGameConfirm', { name: g.world_name || g.game_key }),
      confirmText: t('delete'),
      danger: true,
    })
    if (!ok) return
    busyKey.value = g.game_key
    try {
      await gamesApi.remove(g.game_key)
      await gamesStore.load()
      toast.success(t('deleted'))
    } catch (err) {
      toast.error(errorMessage(err))
    } finally {
      busyKey.value = ''
    }
  }

  async function onCoverSaved(gameKey: string, refData: SceneImageRef) {
    const g = gamesStore.games.find(item => item.game_key === gameKey)
    if (g) g.scene_image = refData
    coverUrls[gameKey] = await resolveGameSceneImageUrl(gameKey, g?.rule_id || '', refData)
    await gamesStore.load()
  }

  return {
    search,
    statusFilter,
    sortMode,
    viewMode,
    busyKey,
    exportingAll,
    batchMode,
    selectedKeys,
    setViewMode,
    isPaused,
    stateLabel,
    gameRound,
    gameSceneText,
    gameCover,
    sortedAndFilteredGames,
    hasActiveFilter,
    featuredGame,
    activeCount,
    totalRounds,
    enterGame,
    toggleSelect,
    selectAllVisible,
    invertSelection,
    handleImportSave,
    batchDeleteSelected,
    togglePause,
    restartGame,
    exportSave,
    exportAllSaves,
    resetGame,
    deleteGame,
    onCoverSaved,
  }
}
