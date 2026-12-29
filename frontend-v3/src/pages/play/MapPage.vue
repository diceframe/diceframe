<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowLeft, Grid3x3, Map as MapIcon } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfLoadingState from '@/components/ui/DfLoadingState.vue'
import DfPageShell from '@/components/ui/DfPageShell.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import MapGraphPanel from './MapGraphPanel.vue'
import { errorMessage, getCurrentGameKey, hasAccessToken, isPlayerShareLocation, setCurrentGameKey } from '@/api/client'
import { catalogApi, gamesApi } from '@/api/endpoints'
import type { GameDetail, GameSummary } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { buildGameOptions } from '@/features/play/gameOptions'
import { useToastStore } from '@/stores/useToastStore'

const route = useRoute()
const router = useRouter()
const { t } = useAppLocale()
const toast = useToastStore()

const games = ref<GameSummary[]>([])
const guestGame = ref<GameDetail | null>(null)
const gameKey = ref(String(route.query.game || getCurrentGameKey() || ''))
const converting = ref(false)
const loading = ref(true)
const loadError = ref('')
let loadSeq = 0

const isGuestView = computed(() =>
  Boolean(route.query.share || route.query.user) || (!hasAccessToken() && isPlayerShareLocation()),
)

const selectedGame = computed(() =>
  games.value.find(g => g.game_key === gameKey.value) || guestGame.value || null,
)

const isGm = computed(() => {
  if (route.query.share) return false
  const routeUser = String(route.query.user || '').trim()
  if (!routeUser && hasAccessToken()) return true
  if (routeUser && selectedGame.value?.gm_uid) return routeUser === selectedGame.value.gm_uid
  return false
})

const backToPlayQuery = computed(() => ({
  ...(gameKey.value ? { game: gameKey.value } : {}),
  ...(route.query.share ? { share: String(route.query.share) } : {}),
  ...(route.query.user ? { user: String(route.query.user) } : {}),
  ...(route.query.delegate ? { delegate: String(route.query.delegate) } : {}),
}))

const gameOptions = computed(() => buildGameOptions(games.value))

async function loadGames() {
  const seq = ++loadSeq
  loading.value = true
  loadError.value = ''
  try {
    if (isGuestView.value) {
      const requested = String(route.query.game || getCurrentGameKey() || '')
      gameKey.value = requested
      if (!requested) return
      const detail = await gamesApi.detail(requested)
      if (seq !== loadSeq) return
      guestGame.value = detail
      return
    }
    const res = await gamesApi.list()
    if (seq !== loadSeq) return
    games.value = res.games || []
    const requested = String(route.query.game || getCurrentGameKey() || '')
    gameKey.value = games.value.some(g => g.game_key === requested)
      ? requested
      : games.value[0]?.game_key || ''
  } catch (err) {
    if (seq !== loadSeq) return
    loadError.value = errorMessage(err)
  } finally {
    if (seq === loadSeq) loading.value = false
  }
}

function onSelectGame(nextKey: string | number) {
  const key = String(nextKey)
  gameKey.value = key
  if (key) {
    setCurrentGameKey(key)
    void router.replace({ query: { ...route.query, game: key } })
  }
}

async function convertToTacticalScene() {
  if (!gameKey.value || converting.value) return
  converting.value = true
  try {
    await catalogApi.convertMapBackgroundToTacticalScene(gameKey.value)
    toast.success(t('tacticalMapConverted'))
    void router.push({ name: 'tactical-scene', query: { game: gameKey.value } })
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    converting.value = false
  }
}

watch(() => String(route.query.game || ''), (val) => {
  if (val && val !== gameKey.value && games.value.some(g => g.game_key === val)) {
    gameKey.value = val
  }
})

onMounted(() => { void loadGames() })
</script>

<template>
  <DfPageShell :title="t('mapWorkspaceTitle')" eyebrow="WORLD ATLAS" :subtitle="selectedGame?.world_name || gameKey || t('chooseSavePrompt')">
    <template #actions>
      <div class="flex flex-wrap items-center gap-2">
        <div v-if="gameOptions.length > 1" class="w-52">
          <DfSelect :model-value="gameKey" :options="gameOptions" @update:model-value="onSelectGame" />
        </div>
        <DfButton
          v-if="isGm && gameKey"
          size="sm"
          variant="outline"
          :loading="converting"
          @click="convertToTacticalScene"
        >
          <MapIcon class="h-3.5 w-3.5" />
          <span>{{ t('tacticalConvertFromMap') }}</span>
        </DfButton>
        <DfButton
          v-if="isGm && gameKey"
          size="sm"
          variant="outline"
          @click="router.push({ name: 'tactical-scene', query: { game: gameKey } })"
        >
          <Grid3x3 class="h-3.5 w-3.5" />
          <span>{{ t('tacticalBoard') }}</span>
        </DfButton>
        <DfButton size="sm" variant="ghost" @click="router.push({ name: 'play', query: Object.keys(backToPlayQuery).length ? backToPlayQuery : undefined })">
          <ArrowLeft class="h-3.5 w-3.5" />
          <span>{{ t('backToStory') }}</span>
        </DfButton>
      </div>
    </template>

    <DfLoadingState
      :loading="loading"
      :loaded="!loading && !loadError"
      :error="loadError"
      variant="list"
      :count="3"
      @retry="loadGames"
    >
      <div v-if="gameKey" class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4 sm:p-5">
        <MapGraphPanel :game-key="gameKey" :is-gm="isGm" :readonly="Boolean(route.query.share && route.query.delegate !== '1')" :active-user-id="String(route.query.user || '')" />
      </div>
      <div v-else class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-8 text-center text-xs text-[var(--text-muted)]">
        {{ t('chooseSavePrompt') }}
      </div>
    </DfLoadingState>
  </DfPageShell>
</template>
