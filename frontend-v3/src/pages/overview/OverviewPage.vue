<script setup lang="ts">
import { computed, onActivated, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  BookOpen, Compass, Link2, Puzzle, Settings, Users,
} from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfLoadingState from '@/components/ui/DfLoadingState.vue'
import DfPageShell from '@/components/ui/DfPageShell.vue'
import JoinFriendModal from '@/components/common/JoinFriendModal.vue'
import RecentFriendRoomsSection from '@/components/common/RecentFriendRoomsSection.vue'
import GameCoverModal from './GameCoverModal.vue'
import OverviewGalleryToolbar from './OverviewGalleryToolbar.vue'
import OverviewHero from './OverviewHero.vue'
import OverviewSaveCard from './OverviewSaveCard.vue'
import QuickAiSetupModal from './QuickAiSetupModal.vue'
import SetupChecklistBanner from './SetupChecklistBanner.vue'
import QuickStarterCards from '@/features/create/QuickStarterCards.vue'
import type { GameSummary } from '@/api/types'
import { useOverviewWorkspace, usePeerEntryVisibility } from '@/composables'
import { useAppLocale } from '@/lib/i18n'
import { useThemeState } from '@/lib/theme'
import { useGamesStore } from '@/stores/useGamesStore'
import { useSettingsStore } from '@/stores/useSettingsStore'
import { buildSaveMoreItems } from './overviewSaveMenu'

const SETUP_DISMISS_KEY = 'diceframe:onboarding:setup:v1'

const route = useRoute()
const router = useRouter()
const { locale, t } = useAppLocale()
const showEyebrow = computed(() => locale.value === 'zh-CN' || locale.value === 'ja')
const { mode, previews } = useThemeState()
const gamesStore = useGamesStore()
const settingsStore = useSettingsStore()

const {
  search, statusFilter, sortMode, viewMode, exportingAll, batchMode, selectedKeys,
  setViewMode, isPaused, stateLabel, gameRound, gameSceneText, gameCover,
  sortedAndFilteredGames, hasActiveFilter, featuredGame, activeCount, totalRounds,
  enterGame, toggleSelect, selectAllVisible, invertSelection, handleImportSave,
  batchDeleteSelected, togglePause, restartGame, exportSave, exportAllSaves,
  resetGame, deleteGame, onCoverSaved,
} = useOverviewWorkspace()

const { peerEntryVisible, refresh: refreshPeerEntry } = usePeerEntryVisibility()
const quickAiOpen = ref(false)
const joinFriendOpen = ref(false)
const joinInitialInput = ref('')
const recentRoomsRef = ref<InstanceType<typeof RecentFriendRoomsSection> | null>(null)
const coverModalGame = ref<GameSummary | null>(null)
const importInput = ref<HTMLInputElement | null>(null)
const setupDismissed = ref(false)

try {
  const storedSetup = localStorage.getItem(SETUP_DISMISS_KEY)
  setupDismissed.value = storedSetup === 'dismissed' || storedSetup === 'closed'
} catch { /* ignore */ }

function saveMoreItems(g: GameSummary) {
  return buildSaveMoreItems({
    paused: isPaused(g),
    t,
    onPause: () => togglePause(g),
    onCover: () => { coverModalGame.value = g },
    onExport: () => exportSave(g),
    onRestart: () => restartGame(g),
    onReset: () => resetGame(g),
    onDelete: () => deleteGame(g),
  })
}

function dismissStandaloneSetup() {
  setupDismissed.value = true
  try { localStorage.setItem(SETUP_DISMISS_KEY, 'dismissed') } catch { /* ignore */ }
}

const standaloneSetupMode = computed(
  () => settingsStore.loaded && !settingsStore.hasConfiguredProvider && gamesStore.loaded && gamesStore.games.length === 0 && !setupDismissed.value,
)
const showOverviewStarters = computed(
  () => settingsStore.loaded && settingsStore.hasConfiguredProvider && gamesStore.loaded && gamesStore.games.length === 0,
)

const quickPortals = computed(() => [
  { to: '/characters', title: t('characterManagement'), desc: t('charactersSubtitle'), icon: Users, bg: previews['scene-dnd5e'] },
  { to: '/lorebook', title: t('lorebook'), desc: t('lorebookSubtitle'), icon: BookOpen, bg: previews['scene-freeform-fantasy'] },
  { to: '/worlds', title: t('worldsTitle'), desc: t('worldsEmpty'), icon: Compass, bg: previews['scene-freeform-wuxia'] },
  { to: '/plugins', title: t('settingsSectionPlugins'), desc: t('pluginsLead'), icon: Puzzle, bg: previews['scene-freeform-cyberpunk'] },
])

function onAiStatusClick() {
  if (settingsStore.hasConfiguredProvider) void router.push('/settings?section=api')
  else quickAiOpen.value = true
}

function consumeDeepLinkInvite() {
  const incoming = typeof route.query.open_invite === 'string' ? route.query.open_invite.trim() : ''
  if (!incoming) return
  joinInitialInput.value = incoming
  joinFriendOpen.value = true
  const nextQuery = { ...route.query }
  delete nextQuery.open_invite
  void router.replace({ query: nextQuery })
}

function handleUpdateFriendRoomLink() {
  joinInitialInput.value = ''
  joinFriendOpen.value = true
}

function refreshOverview() {
  void gamesStore.load()
  void settingsStore.load()
  void refreshPeerEntry()
  recentRoomsRef.value?.reload()
  consumeDeepLinkInvite()
}
watch(() => route.query.open_invite, consumeDeepLinkInvite)
onMounted(refreshOverview)
onActivated(refreshOverview)
</script>

<template>
  <DfPageShell hide-header>
    <!-- Real .zip Save Archive Import Input -->
    <input ref="importInput" type="file" accept=".zip,application/zip" class="hidden" @change="handleImportSave" />

    <!-- Standalone First-Run Onboarding Stage (0 saves + unconfigured AI) -->
    <section v-if="standaloneSetupMode" class="max-w-[820px] mx-auto py-4 space-y-5">
      <div class="df-hero-frame df-corner-ornaments rounded-3xl bg-[var(--bg-surface-1)] p-6 sm:p-8 space-y-6">
        <div class="flex flex-wrap items-start justify-between gap-3">
          <div class="space-y-1.5">
            <p v-if="showEyebrow" class="df-eyebrow">FIRST TABLE SETUP</p>
            <h1 class="df-display text-2xl sm:text-3xl font-bold text-[var(--text-primary)]">{{ t('quickAiSetup') }}</h1>
            <p class="text-sm text-[var(--text-secondary)]">{{ t('quickAiSetupSubtitle') }}</p>
          </div>
          <DfButton size="xs" variant="ghost" @click="dismissStandaloneSetup">{{ t('skipToOverview') }}</DfButton>
        </div>

        <QuickAiSetupModal inline @saved="gamesStore.load()" />

        <div class="pt-4 border-t border-[var(--border-subtle)] flex flex-wrap items-center justify-between gap-3 text-xs">
          <div class="flex flex-wrap items-center gap-2">
            <DfButton size="xs" variant="outline" @click="joinFriendOpen = true">
              <Link2 class="h-3.5 w-3.5" />
              <span>{{ t('joinFriend') }}</span>
            </DfButton>
          </div>
          <DfButton size="xs" variant="ghost" @click="router.push('/settings?section=api')">
            <Settings class="h-3.5 w-3.5" />
            <span>{{ t('settings') }}</span>
          </DfButton>
        </div>
      </div>
    </section>

    <template v-else>
      <!-- Load Error Alert -->
      <div
        v-if="gamesStore.error"
        role="alert"
        class="rounded-xl border border-[color-mix(in_srgb,var(--danger)_35%,transparent)] bg-[var(--danger-soft)] px-4 py-3 flex items-center justify-between gap-3 text-xs text-[var(--danger)]"
      >
        <span>{{ gamesStore.error }}</span>
        <DfButton size="xs" variant="outline" @click="gamesStore.load(); settingsStore.load()">{{ t('refresh') }}</DfButton>
      </div>

      <!-- Guided Setup Checklist & Settings Retry Banner (P2-04) -->
      <SetupChecklistBanner
        :settings-loaded="settingsStore.loaded"
        :settings-loading="settingsStore.loading"
        :settings-error="gamesStore.error ? '' : settingsStore.error"
        :has-configured-provider="settingsStore.hasConfiguredProvider"
        :has-games="gamesStore.games.length > 0"
        @retry="settingsStore.load()"
        @create="router.push('/create')"
        @join="joinFriendOpen = true"
      />

      <QuickStarterCards v-if="showOverviewStarters" auto-load show-custom-link @open-custom="router.push('/create')" />

      <OverviewHero
        :featured-game="featuredGame"
        :mode="mode"
        :show-eyebrow="showEyebrow"
        :login-preview="previews.login"
        :games-count="gamesStore.games.length"
        :active-count="activeCount"
        :total-rounds="totalRounds"
        :games-loading="gamesStore.loading"
        :settings-loaded="settingsStore.loaded"
        :has-configured-provider="settingsStore.hasConfiguredProvider"
        :game-round="gameRound"
        :game-cover="gameCover"
        @join="joinInitialInput = ''; joinFriendOpen = true"
        @import="importInput?.click()"
        @refresh="gamesStore.load()"
        @create="router.push('/create')"
        @continue="enterGame"
        @quick-ai="quickAiOpen = true"
        @ai-status="onAiStatusClick"
      />

      <RecentFriendRoomsSection ref="recentRoomsRef" @update-link="handleUpdateFriendRoomLink" />

      <OverviewGalleryToolbar
        v-model:search="search"
        v-model:status="statusFilter"
        v-model:sort="sortMode"
        :view-mode="viewMode"
        :batch-mode="batchMode"
        :selected-count="selectedKeys.length"
        :has-games="gamesStore.games.length > 0"
        :can-export-all="sortedAndFilteredGames.length > 1"
        :exporting-all="exportingAll"
        @select-all="selectAllVisible"
        @invert-selection="invertSelection"
        @clear-selection="selectedKeys = []"
        @batch-delete="batchDeleteSelected"
        @toggle-batch="batchMode = !batchMode; selectedKeys = []"
        @export-all="exportAllSaves"
        @set-view-mode="setViewMode"
      />

      <DfLoadingState :loading="gamesStore.loading" :loaded="gamesStore.loaded" :error="''" variant="cards" :count="3" @retry="gamesStore.load()">
        <!-- Empty Search Result State -->
        <div
          v-if="!sortedAndFilteredGames.length && hasActiveFilter"
          class="df-glass-panel rounded-2xl py-14 px-6 text-center space-y-3"
        >
          <p class="text-sm font-semibold text-[var(--text-primary)]">{{ t('noResults') }}</p>
          <DfButton size="sm" variant="outline" @click="search = ''; statusFilter = 'all'">{{ t('clearSearch') }}</DfButton>
        </div>

        <!-- Empty Sanctuary Portals (only when literally 0 saves) -->
        <div v-else-if="!sortedAndFilteredGames.length" class="space-y-5">
          <div class="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
            <button
              v-for="portal in quickPortals"
              :key="portal.to"
              type="button"
              class="df-on-media group relative rounded-2xl overflow-hidden border border-[var(--border-subtle)] hover:border-[var(--accent-border)] min-h-[164px] p-5 text-left flex flex-col justify-between transition-all hover:-translate-y-0.5 shadow-lg cursor-pointer"
              @click="router.push(portal.to)"
            >
              <div class="pointer-events-none absolute inset-0 bg-cover bg-center transition-transform duration-500 group-hover:scale-105" :style="{ backgroundImage: `url('${portal.bg}')` }" />
              <div class="pointer-events-none absolute inset-0" style="background: var(--overview-portal-scrim);" />
              <div class="relative z-10 df-medallion h-11 w-11 rounded-xl grid place-items-center">
                <component :is="portal.icon" class="h-5 w-5" />
              </div>
              <div class="relative z-10 space-y-1.5 pt-7">
                <h3 class="df-display text-[18px] font-bold text-white group-hover:text-[var(--accent-strong)] transition-colors">{{ portal.title }}</h3>
                <p class="text-[13px] text-slate-300/90 line-clamp-2">{{ portal.desc }}</p>
              </div>
            </button>
          </div>
        </div>

        <!-- GRID MODE -->
        <div v-else-if="viewMode === 'grid'" class="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-5">
          <OverviewSaveCard
            v-for="g in sortedAndFilteredGames"
            :key="g.game_key"
            layout="grid"
            :game="g"
            :mode="mode"
            :selected="selectedKeys.includes(g.game_key)"
            :batch-mode="batchMode"
            :paused="isPaused(g)"
            :state-text="stateLabel(g)"
            :scene-text="gameSceneText(g)"
            :cover-url="gameCover(g)"
            :round="gameRound(g)"
            :more-items="saveMoreItems(g)"
            @enter="enterGame(g)"
            @toggle-select="toggleSelect(g.game_key)"
          />
        </div>

        <!-- LIST MODE -->
        <div v-else class="space-y-3">
          <OverviewSaveCard
            v-for="g in sortedAndFilteredGames"
            :key="g.game_key"
            layout="list"
            :game="g"
            :mode="mode"
            :selected="selectedKeys.includes(g.game_key)"
            :batch-mode="batchMode"
            :paused="isPaused(g)"
            :state-text="stateLabel(g)"
            :scene-text="gameSceneText(g)"
            :cover-url="gameCover(g)"
            :round="gameRound(g)"
            :more-items="saveMoreItems(g)"
            @enter="enterGame(g)"
            @toggle-select="toggleSelect(g.game_key)"
          />
        </div>
      </DfLoadingState>
    </template>

    <JoinFriendModal v-model:open="joinFriendOpen" :peer-available="peerEntryVisible" :initial-input="joinInitialInput" />
    <QuickAiSetupModal :open="quickAiOpen" @close="quickAiOpen = false" @saved="gamesStore.load()" />
    <GameCoverModal :game="coverModalGame" :preview-url="coverModalGame ? gameCover(coverModalGame) : ''" @close="coverModalGame = null" @saved="onCoverSaved" />
  </DfPageShell>
</template>
