<script setup lang="ts">
import { computed, onActivated, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import {
  BookOpen, CheckSquare, Compass, Download, ImagePlus, LayoutGrid, Link2, List, LogIn,
  MoreHorizontal, Pause, Play, Plus, Puzzle, RefreshCw, RotateCcw, Search, Settings,
  Sparkles, Trash2, Upload, Users,
} from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfLoadingState from '@/components/ui/DfLoadingState.vue'
import DfPageShell from '@/components/ui/DfPageShell.vue'
import DfPopover from '@/components/ui/DfPopover.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import PortraitImage from '@/components/PortraitImage.vue'
import JoinFriendModal from '@/components/common/JoinFriendModal.vue'
import GameCoverModal from './GameCoverModal.vue'
import QuickAiSetupModal from './QuickAiSetupModal.vue'
import SetupChecklistBanner from './SetupChecklistBanner.vue'
import QuickStarterCards from '@/features/create/QuickStarterCards.vue'
import type { GameSummary } from '@/api/types'
import { useOverviewWorkspace, usePeerEntryVisibility } from '@/composables'
import { useAppLocale } from '@/lib/i18n'
import { useThemeState } from '@/lib/theme'
import { useGamesStore } from '@/stores/useGamesStore'
import { useSettingsStore } from '@/stores/useSettingsStore'

const SETUP_DISMISS_KEY = 'diceframe:onboarding:setup:v1'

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
const coverModalGame = ref<GameSummary | null>(null)
const importInput = ref<HTMLInputElement | null>(null)
const setupDismissed = ref(false)

try {
  const storedSetup = localStorage.getItem(SETUP_DISMISS_KEY)
  setupDismissed.value = storedSetup === 'dismissed' || storedSetup === 'closed'
} catch { /* ignore */ }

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

function refreshOverview() {
  void gamesStore.load()
  void settingsStore.load()
  void refreshPeerEntry()
}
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

      <!-- Cinematic Full-Bleed Hero Banner (Adaptive Dark Obsidian / Light Luminous Parchment) -->
      <section
        class="df-hero-frame df-corner-ornaments relative rounded-2xl overflow-hidden min-h-[240px] md:min-h-[262px] flex flex-col justify-between p-6 md:p-7"
        :class="mode === 'dark' ? 'df-on-media' : 'border border-[var(--border-default)]'"
      >
        <div
          class="pointer-events-none absolute inset-0 bg-cover bg-center scale-[1.02]"
          :style="{ backgroundImage: `url('${featuredGame ? gameCover(featuredGame) : previews.login}')` }"
        />
        <div
          class="pointer-events-none absolute inset-0"
          :style="mode === 'dark'
            ? 'background: radial-gradient(circle at 78% 22%, var(--ambient-orb-1), transparent 52%), linear-gradient(102deg, rgba(7,10,18,0.94) 0%, rgba(11,16,28,0.74) 48%, rgba(7,10,18,0.4) 100%), linear-gradient(180deg, rgba(7,10,18,0.18) 0%, rgba(7,10,18,0.88) 100%);'
            : 'background: linear-gradient(102deg, rgba(252,249,243,0.95) 0%, rgba(250,246,238,0.84) 50%, rgba(248,244,235,0.42) 100%), linear-gradient(180deg, rgba(252,249,243,0.28) 0%, rgba(248,244,235,0.92) 100%);'"
        />
        <div v-if="mode === 'dark'" class="pointer-events-none df-ambient-glow df-starlight-dust absolute inset-0" />

        <!-- Top Hero Bar -->
        <div class="relative z-10 flex flex-wrap items-center justify-between gap-3">
          <div class="inline-flex items-center gap-2.5">
            <span v-if="showEyebrow" class="df-eyebrow">CAMPAIGN SANCTUARY</span>
            <span v-if="featuredGame" class="df-liquid-pill px-3 py-1 rounded-full text-[11.5px] font-medium text-[var(--accent-strong)]">
              {{ featuredGame.rule_name || featuredGame.rule_id }} · {{ t('roundLabel', { round: gameRound(featuredGame) }) }}
            </span>
          </div>

          <div class="flex flex-wrap items-center gap-2">
            <DfButton
              size="sm"
              variant="outline"
              :class="mode === 'dark' ? 'bg-black/45 text-slate-100 border-white/15 hover:text-white' : 'bg-white/80 text-[var(--text-primary)] border-[var(--border-default)] hover:bg-white'"
              @click="joinFriendOpen = true"
            >
              <Link2 class="h-4 w-4" />
              <span>{{ t('joinFriend') }}</span>
            </DfButton>
            <DfButton
              size="sm"
              variant="outline"
              :class="mode === 'dark' ? 'bg-black/45 text-slate-100 border-white/15 hover:text-white' : 'bg-white/80 text-[var(--text-primary)] border-[var(--border-default)] hover:bg-white'"
              @click="importInput?.click()"
            >
              <Upload class="h-4 w-4" />
              <span>{{ t('importSave') }}</span>
            </DfButton>
            <DfButton
              size="sm"
              variant="outline"
              :class="mode === 'dark' ? 'bg-black/45 text-slate-100 border-white/15 hover:text-white' : 'bg-white/80 text-[var(--text-primary)] border-[var(--border-default)] hover:bg-white'"
              :loading="gamesStore.loading"
              @click="gamesStore.load()"
            >
              <RefreshCw class="h-4 w-4" />
              <span>{{ t('refresh') }}</span>
            </DfButton>
          </div>
        </div>

        <!-- Main Hero Content & Stats -->
        <div class="relative z-10 flex flex-col lg:flex-row lg:items-end justify-between gap-5 pt-6">
          <div class="max-w-2xl space-y-3">
            <h1
              class="df-display text-[30px] md:text-[36px] font-bold leading-tight drop-shadow-sm"
              :class="mode === 'dark' ? 'text-white' : 'text-[var(--text-primary)]'"
            >
              {{ featuredGame ? (featuredGame.world_name || featuredGame.game_key) : t('welcomeHeroTitle') }}
            </h1>
            <p
              class="text-[15px] leading-relaxed line-clamp-2"
              :class="mode === 'dark' ? 'text-slate-200/90' : 'text-[var(--text-secondary)]'"
            >
              {{ featuredGame ? (featuredGame.last_recap || featuredGame.scene || t('overviewSubtitle')) : t('welcomeHeroDesc') }}
            </p>
            <!-- Party Preview Strip when available -->
            <div v-if="featuredGame?.party_preview?.length" class="flex items-center gap-2 pt-0.5">
              <div class="flex -space-x-2">
                <PortraitImage
                  v-for="(m, idx) in featuredGame.party_preview.slice(0, 4)"
                  :key="m.user_id || idx"
                  :portrait="m.portrait"
                  :rule-id="featuredGame.rule_id"
                  :seed="m.user_id || m.character_name"
                  :name="m.character_name"
                  :size="28"
                  class="ring-1 ring-[var(--accent-border)]"
                />
              </div>
              <span class="text-xs truncate" :class="mode === 'dark' ? 'text-slate-200/85' : 'text-[var(--text-secondary)]'">
                {{ featuredGame.party_preview.map(m => m.character_name).filter(Boolean).join(' · ') }}
              </span>
            </div>

            <div class="flex flex-wrap items-center gap-3 pt-2.5">
              <DfButton v-if="featuredGame" variant="primary" size="lg" @click="enterGame(featuredGame)">
                <Play class="h-4 w-4" />
                <span>{{ t('continueAdventure') }}</span>
              </DfButton>
              <DfButton
                :variant="featuredGame ? 'outline' : 'primary'"
                size="lg"
                :class="featuredGame
                  ? (mode === 'dark'
                    ? 'bg-black/50 text-slate-100 border-white/25 hover:bg-black/70 hover:text-white hover:border-[var(--accent-strong)]'
                    : 'bg-white/85 text-[var(--text-primary)] border-[var(--border-default)] hover:bg-white hover:border-[var(--accent-strong)]')
                  : ''"
                @click="router.push('/create')"
              >
                <Plus class="h-4 w-4" />
                <span>{{ t('createNewGame') }}</span>
              </DfButton>
              <DfButton v-if="settingsStore.loaded && !settingsStore.hasConfiguredProvider" variant="accent-soft" size="lg" @click="quickAiOpen = true">
                <Sparkles class="h-4 w-4" />
                <span>{{ t('quickAiSetup') }}</span>
              </DfButton>
            </div>
          </div>

          <!-- Liquid Glass Telemetry Strip -->
          <div class="grid grid-cols-2 sm:grid-cols-4 gap-3 shrink-0">
            <div class="df-liquid-pill rounded-2xl px-4 py-3 min-w-[108px]">
              <div class="text-[11px] uppercase tracking-wider" :class="mode === 'dark' ? 'text-slate-200/80' : 'text-[var(--text-muted)]'">{{ t('statsCampaigns') }}</div>
              <div class="df-display text-2xl font-bold tabular-nums mt-0.5" :class="mode === 'dark' ? 'df-illuminated-text' : 'text-[var(--text-primary)]'">{{ gamesStore.games.length }}</div>
            </div>
            <div class="df-liquid-pill rounded-2xl px-4 py-3 min-w-[108px]">
              <div class="text-[11px] uppercase tracking-wider" :class="mode === 'dark' ? 'text-slate-200/80' : 'text-[var(--text-muted)]'">{{ t('statsActive') }}</div>
              <div class="df-display text-2xl font-bold tabular-nums mt-0.5" :class="mode === 'dark' ? 'text-emerald-300' : 'text-emerald-700'">{{ activeCount }}</div>
            </div>
            <div class="df-liquid-pill rounded-2xl px-4 py-3 min-w-[108px]">
              <div class="text-[11px] uppercase tracking-wider" :class="mode === 'dark' ? 'text-slate-200/80' : 'text-[var(--text-muted)]'">{{ t('statsTotalRounds') }}</div>
              <div class="df-display text-2xl font-bold text-[var(--accent-strong)] tabular-nums mt-0.5">{{ totalRounds }}</div>
            </div>
            <button
              type="button"
              class="df-liquid-pill rounded-2xl hover:border-[var(--accent-strong)] px-4 py-3 min-w-[122px] text-left cursor-pointer transition-colors"
              @click="settingsStore.hasConfiguredProvider ? router.push('/settings?section=api') : (quickAiOpen = true)"
            >
              <div class="text-[11px] uppercase tracking-wider" :class="mode === 'dark' ? 'text-slate-200/80' : 'text-[var(--text-muted)]'">{{ t('statsAiStatus') }}</div>
              <div v-if="settingsStore.loaded" class="text-sm font-bold mt-1.5 inline-flex items-center gap-1.5" :class="settingsStore.hasConfiguredProvider ? (mode === 'dark' ? 'text-emerald-300' : 'text-emerald-700') : 'text-[var(--accent-strong)]'">
                <span class="h-2 w-2 rounded-full" :class="settingsStore.hasConfiguredProvider ? 'bg-emerald-500' : 'bg-[var(--accent-strong)]'" />
                <span>{{ settingsStore.hasConfiguredProvider ? t('ready') : t('unconfigured') }}</span>
              </div>
              <div v-else class="mt-2 h-4 w-14 rounded bg-[var(--bg-surface-3)]/80 animate-pulse" />
            </button>
          </div>
        </div>
      </section>

      <!-- Campaign Gallery Toolbar with Sort + Full Batch Controls + Export All -->
      <div class="df-glass-panel flex flex-wrap items-center justify-between gap-3 rounded-xl p-3">
        <div class="flex flex-wrap items-center gap-2.5 flex-1 min-w-[240px]">
          <div class="relative flex-1 min-w-[180px] max-w-[340px]">
            <Search class="h-3.5 w-3.5 text-[var(--text-muted)] absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
            <input
              v-model="search"
              type="search"
              :placeholder="`${t('search')}…`"
              class="h-9 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/85 pl-9 pr-3 text-[13px] text-[var(--text-primary)] placeholder:text-[var(--text-muted)] outline-none focus:border-[var(--accent-border)]"
            />
          </div>

          <div class="inline-flex items-center rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/85 p-0.5">
            <button
              v-for="tab in (['all', 'active', 'paused'] as const)"
              :key="tab"
              type="button"
              class="h-8 px-3 rounded-md text-xs font-medium transition-colors cursor-pointer"
              :class="statusFilter === tab
                ? 'bg-[var(--bg-active)] text-[var(--accent-strong)] font-semibold'
                : 'text-[var(--text-muted)] hover:text-[var(--text-primary)]'"
              @click="statusFilter = tab"
            >
              {{ tab === 'all' ? t('all') : tab === 'active' ? t('running') : t('paused') }}
            </button>
          </div>

          <div class="w-36 shrink-0">
            <DfSelect v-model="sortMode" size="sm">
              <option value="recent">{{ t('sortRecent') }}</option>
              <option value="oldest">{{ t('sortOldest') }}</option>
              <option value="name">{{ t('sortName') }}</option>
              <option value="round">{{ t('sortRound') }}</option>
            </DfSelect>
          </div>
        </div>

        <div class="flex flex-wrap items-center gap-2">
          <template v-if="batchMode">
            <DfButton size="xs" variant="outline" @click="selectAllVisible">{{ t('selectAll') }}</DfButton>
            <DfButton size="xs" variant="outline" @click="invertSelection">{{ t('invertSelection') }}</DfButton>
            <DfButton size="xs" variant="ghost" @click="selectedKeys = []">{{ t('clearSelection') }}</DfButton>
            <DfButton v-if="selectedKeys.length" size="xs" variant="danger" @click="batchDeleteSelected">
              <Trash2 class="h-3.5 w-3.5" />
              <span>{{ t('deleteSelected') }} ({{ selectedKeys.length }})</span>
            </DfButton>
          </template>
          <DfButton
            v-if="gamesStore.games.length"
            size="xs"
            :variant="batchMode ? 'primary' : 'outline'"
            @click="batchMode = !batchMode; selectedKeys = []"
          >
            <CheckSquare class="h-3.5 w-3.5" />
            <span>{{ batchMode ? t('cancel') : t('batchSelect') }}</span>
          </DfButton>
          <DfButton
            v-if="!batchMode && sortedAndFilteredGames.length > 1"
            size="xs"
            variant="outline"
            :loading="exportingAll"
            @click="exportAllSaves"
          >
            <Download class="h-3.5 w-3.5" />
            <span class="hidden sm:inline">{{ t('exportAll') }}</span>
          </DfButton>

          <div class="inline-flex items-center rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/85 p-0.5">
            <button
              type="button"
              class="h-8 w-8 rounded-md grid place-items-center transition-colors cursor-pointer"
              :class="viewMode === 'grid' ? 'bg-[var(--bg-active)] text-[var(--accent-strong)]' : 'text-[var(--text-muted)] hover:text-[var(--text-primary)]'"
              @click="setViewMode('grid')"
            >
              <LayoutGrid class="h-4 w-4" />
            </button>
            <button
              type="button"
              class="h-8 w-8 rounded-md grid place-items-center transition-colors cursor-pointer"
              :class="viewMode === 'list' ? 'bg-[var(--bg-active)] text-[var(--accent-strong)]' : 'text-[var(--text-muted)] hover:text-[var(--text-primary)]'"
              @click="setViewMode('list')"
            >
              <List class="h-4 w-4" />
            </button>
          </div>
        </div>
      </div>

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
              <div class="pointer-events-none absolute inset-0" style="background: linear-gradient(180deg, rgba(10,14,24,0.62) 0%, rgba(10,14,24,0.92) 100%);" />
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

        <!-- GRID MODE: Poster-Grade Full-Bleed Artwork Cards (Adaptive Dark Obsidian / Light Luminous Parchment) -->
        <div v-else-if="viewMode === 'grid'" class="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-5">
          <article
            v-for="g in sortedAndFilteredGames"
            :key="g.game_key"
            class="group relative rounded-2xl border bg-[var(--bg-surface-1)] min-h-[244px] flex flex-col justify-between p-5 transition-all hover:-translate-y-0.5 hover:shadow-2xl cursor-pointer"
            :class="[
              mode === 'dark' ? 'df-on-media' : '',
              selectedKeys.includes(g.game_key)
                ? 'border-[var(--accent-strong)] ring-2 ring-[var(--accent-soft)]'
                : 'border-[var(--border-subtle)] hover:border-[var(--accent-border)]',
            ]"
            @click="enterGame(g)"
          >
            <div class="pointer-events-none absolute inset-0 rounded-2xl overflow-hidden">
              <div class="absolute inset-0 bg-cover bg-center transition-transform duration-500 group-hover:scale-105" :style="{ backgroundImage: `url('${gameCover(g)}')` }" />
              <div
                class="absolute inset-0"
                :style="mode === 'dark'
                  ? 'background: linear-gradient(180deg, rgba(8,11,19,0.48) 0%, rgba(8,11,19,0.72) 48%, rgba(8,11,19,0.96) 100%);'
                  : 'background: linear-gradient(180deg, rgba(252,249,243,0.38) 0%, rgba(250,246,238,0.82) 46%, rgba(248,244,235,0.97) 100%);'"
              />
            </div>

            <div class="relative z-10 flex items-center justify-between gap-2">
              <div class="flex items-center gap-2 min-w-0">
                <input v-if="batchMode" type="checkbox" :checked="selectedKeys.includes(g.game_key)" class="accent-[var(--accent)]" @click.stop="toggleSelect(g.game_key)" />
                <span
                  class="inline-flex items-center px-2.5 py-0.5 rounded-md backdrop-blur-md border text-[11px] font-medium truncate max-w-[210px]"
                  :class="mode === 'dark'
                    ? 'bg-black/55 border-white/14 text-slate-200'
                    : 'bg-white/82 border-[var(--border-default)] text-[var(--text-primary)]'"
                >
                  {{ g.rule_name || g.rule_id || g.game_key }}
                </span>
              </div>
              <div class="flex items-center gap-1.5" @click.stop>
                <span
                  class="inline-flex items-center px-2.5 py-0.5 rounded-md text-[11px] font-medium border"
                  :class="isPaused(g)
                    ? (mode === 'dark' ? 'bg-black/55 border-white/14 text-slate-300' : 'bg-white/82 border-[var(--border-default)] text-[var(--text-secondary)]')
                    : (mode === 'dark' ? 'bg-emerald-500/20 border-emerald-400/35 text-emerald-300' : 'bg-emerald-100/90 border-emerald-500/40 text-emerald-800')"
                >
                  {{ stateLabel(g) }}
                </span>

                <DfPopover align="end" width="w-52">
                  <template #trigger>
                    <button
                      type="button"
                      class="h-7 w-7 rounded-md border grid place-items-center cursor-pointer"
                      :class="mode === 'dark'
                        ? 'bg-black/55 border-white/15 text-slate-200 hover:bg-black/80'
                        : 'bg-white/85 border-[var(--border-default)] text-[var(--text-primary)] hover:bg-white'"
                    >
                      <MoreHorizontal class="h-4 w-4" />
                    </button>
                  </template>
                  <div class="space-y-0.5">
                    <button type="button" class="w-full flex items-center gap-2 px-2.5 h-8 rounded-lg text-xs text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] cursor-pointer" @click="togglePause(g)">
                      <Play v-if="isPaused(g)" class="h-3.5 w-3.5" />
                      <Pause v-else class="h-3.5 w-3.5" />
                      <span>{{ isPaused(g) ? t('resume') : t('pause') }}</span>
                    </button>
                    <button type="button" class="w-full flex items-center gap-2 px-2.5 h-8 rounded-lg text-xs text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] cursor-pointer" @click="coverModalGame = g">
                      <ImagePlus class="h-3.5 w-3.5" />
                      <span>{{ t('changeCover') }}</span>
                    </button>
                    <button type="button" class="w-full flex items-center gap-2 px-2.5 h-8 rounded-lg text-xs text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] cursor-pointer" @click="exportSave(g)">
                      <Download class="h-3.5 w-3.5" />
                      <span>{{ t('export') }}</span>
                    </button>
                    <button type="button" class="w-full flex items-center gap-2 px-2.5 h-8 rounded-lg text-xs text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] cursor-pointer" @click="restartGame(g)">
                      <RefreshCw class="h-3.5 w-3.5" />
                      <span>{{ t('restartAdventure') }}</span>
                    </button>
                    <button type="button" class="w-full flex items-center gap-2 px-2.5 h-8 rounded-lg text-xs text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] cursor-pointer" @click="resetGame(g)">
                      <RotateCcw class="h-3.5 w-3.5" />
                      <span>{{ t('reset') }}</span>
                    </button>
                    <div class="my-1 border-t border-[var(--border-subtle)]" />
                    <button type="button" class="w-full flex items-center gap-2 px-2.5 h-8 rounded-lg text-xs text-[var(--danger)] hover:bg-[var(--danger-soft)] cursor-pointer" @click="deleteGame(g)">
                      <Trash2 class="h-3.5 w-3.5" />
                      <span>{{ t('delete') }}</span>
                    </button>
                    <div v-if="g.total_llm_calls || g.total_tokens || g.seed_code" class="mt-1 pt-1.5 px-2.5 border-t border-[var(--border-subtle)] text-[10.5px] font-mono text-[var(--text-muted)] space-y-0.5">
                      <div>LLM {{ g.total_llm_calls || 0 }} · Token {{ g.total_tokens || 0 }}</div>
                      <div v-if="g.seed_code" class="truncate">{{ g.seed_code }}</div>
                    </div>
                  </div>
                </DfPopover>
              </div>
            </div>

            <div class="relative z-10 space-y-3 pt-10">
              <div>
                <h2
                  class="df-display text-[19px] font-bold leading-snug line-clamp-1 group-hover:text-[var(--accent-strong)] transition-colors"
                  :class="mode === 'dark' ? 'text-white' : 'text-[var(--text-primary)]'"
                >
                  {{ g.world_name || g.game_key }}
                </h2>
                <p class="text-[12.5px] line-clamp-2 mt-1" :class="mode === 'dark' ? 'text-slate-300/85' : 'text-[var(--text-secondary)]'">
                  {{ gameSceneText(g) }}
                </p>
              </div>
              <div class="flex items-center justify-between gap-2 pt-1">
                <div class="flex items-center gap-3 text-[12px] tabular-nums" :class="mode === 'dark' ? 'text-slate-300/85' : 'text-[var(--text-secondary)]'">
                  <span>{{ t('roundLabel', { round: gameRound(g) }) }}</span>
                  <span class="inline-flex items-center gap-1">
                    <Users class="h-3.5 w-3.5" />
                    {{ g.player_count ?? g.party_preview?.length ?? 0 }}/{{ g.max_players || 6 }}
                  </span>
                  <span v-if="g.party_preview?.length" class="inline-flex -space-x-1.5 ml-1">
                    <PortraitImage
                      v-for="(m, idx) in g.party_preview.slice(0, 3)"
                      :key="m.user_id || idx"
                      :portrait="m.portrait"
                      :rule-id="g.rule_id"
                      :seed="m.user_id || m.character_name"
                      :name="m.character_name"
                      :size="22"
                      class="ring-1 ring-[var(--accent-border)]"
                    />
                  </span>
                </div>
                <DfButton size="sm" variant="primary" @click.stop="enterGame(g)">
                  <span>{{ t('enterGame') }}</span>
                  <LogIn class="h-3.5 w-3.5" />
                </DfButton>
              </div>
            </div>
          </article>
        </div>

        <!-- LIST MODE: Full-bleed horizontal banner cards (Adaptive Dark/Light + Portraits + Telemetry) -->
        <div v-else class="space-y-3">
          <article
            v-for="g in sortedAndFilteredGames"
            :key="g.game_key"
            class="group relative rounded-2xl border bg-[var(--bg-surface-1)] px-5 py-4 flex flex-wrap sm:flex-nowrap items-center justify-between gap-4 transition-all cursor-pointer"
            :class="[
              mode === 'dark' ? 'df-on-media' : '',
              selectedKeys.includes(g.game_key)
                ? 'border-[var(--accent-strong)] ring-2 ring-[var(--accent-soft)]'
                : 'border-[var(--border-subtle)] hover:border-[var(--accent-border)]',
            ]"
            @click="enterGame(g)"
          >
            <div class="pointer-events-none absolute inset-0 rounded-2xl overflow-hidden">
              <div class="absolute inset-0 bg-cover bg-center" :class="mode === 'dark' ? 'opacity-75' : 'opacity-45'" :style="{ backgroundImage: `url('${gameCover(g)}')` }" />
              <div
                class="absolute inset-0"
                :style="mode === 'dark'
                  ? 'background: linear-gradient(90deg, rgba(8,11,19,0.96) 0%, rgba(8,11,19,0.82) 52%, rgba(8,11,19,0.58) 100%);'
                  : 'background: linear-gradient(90deg, rgba(252,249,243,0.97) 0%, rgba(250,246,238,0.90) 56%, rgba(248,244,235,0.68) 100%);'"
              />
            </div>

            <div class="relative z-10 min-w-0 flex-1 flex items-center gap-3">
              <input v-if="batchMode" type="checkbox" :checked="selectedKeys.includes(g.game_key)" class="accent-[var(--accent)] shrink-0" @click.stop="toggleSelect(g.game_key)" />
              <div class="min-w-0 flex-1 space-y-1">
                <h2 class="df-display text-[17px] font-bold truncate group-hover:text-[var(--accent-strong)]" :class="mode === 'dark' ? 'text-white' : 'text-[var(--text-primary)]'">{{ g.world_name || g.game_key }}</h2>
                <p class="text-[12.5px] truncate" :class="mode === 'dark' ? 'text-slate-300/80' : 'text-[var(--text-secondary)]'">{{ gameSceneText(g) }}</p>
                <div class="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11.5px] tabular-nums" :class="mode === 'dark' ? 'text-slate-300/75' : 'text-[var(--text-muted)]'">
                  <span>{{ t('roundLabel', { round: gameRound(g) }) }}</span>
                  <span class="inline-flex items-center gap-1"><Users class="h-3 w-3" />{{ g.player_count ?? g.party_preview?.length ?? 0 }}/{{ g.max_players || 6 }}</span>
                  <span v-if="g.party_preview?.length" class="inline-flex -space-x-1.5">
                    <PortraitImage v-for="(m, idx) in g.party_preview.slice(0, 3)" :key="m.user_id || idx" :portrait="m.portrait" :rule-id="g.rule_id" :seed="m.user_id || m.character_name" :name="m.character_name" :size="20" class="ring-1 ring-[var(--accent-border)]" />
                  </span>
                  <span v-if="g.total_llm_calls || g.total_tokens" class="font-mono text-[10.5px]">{{ t('llmCallsLabel') }} {{ g.total_llm_calls || 0 }} · {{ t('tokensLabel') }} {{ g.total_tokens || 0 }}</span>
                  <span v-if="g.seed_code" class="font-mono text-[10.5px] truncate max-w-[140px]">{{ t('seed') }} {{ g.seed_code }}</span>
                </div>
              </div>
            </div>

            <div class="relative z-10 flex items-center gap-2 shrink-0" @click.stop>
              <span class="hidden md:inline-flex items-center px-2.5 h-7 rounded-md border text-[11.5px]" :class="mode === 'dark' ? 'bg-black/55 border-white/14 text-slate-200' : 'bg-white/85 border-[var(--border-default)] text-[var(--text-primary)]'">
                {{ g.rule_name || g.rule_id || g.game_key }}
              </span>
              <span
                class="inline-flex items-center px-2.5 h-7 rounded-md text-[11.5px] border"
                :class="isPaused(g)
                  ? (mode === 'dark' ? 'bg-black/55 border-white/14 text-slate-300' : 'bg-white/85 border-[var(--border-default)] text-[var(--text-secondary)]')
                  : (mode === 'dark' ? 'bg-emerald-500/20 border-emerald-400/35 text-emerald-300' : 'bg-emerald-100/90 border-emerald-500/40 text-emerald-800')"
              >
                {{ stateLabel(g) }}
              </span>
              <DfButton size="sm" variant="primary" @click="enterGame(g)"><span>{{ t('enterGame') }}</span><LogIn class="h-3.5 w-3.5" /></DfButton>
              <DfPopover align="end" width="w-48">
                <template #trigger>
                  <button type="button" class="h-8 w-8 rounded-lg border grid place-items-center cursor-pointer" :class="mode === 'dark' ? 'bg-black/55 border-white/15 text-slate-200 hover:bg-black/80' : 'bg-white/85 border-[var(--border-default)] text-[var(--text-primary)] hover:bg-white'">
                    <MoreHorizontal class="h-4 w-4" />
                  </button>
                </template>
                <div class="space-y-0.5">
                  <button type="button" class="w-full flex items-center gap-2 px-2.5 h-8 rounded-lg text-xs text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] cursor-pointer" @click="togglePause(g)"><Play v-if="isPaused(g)" class="h-3.5 w-3.5" /><Pause v-else class="h-3.5 w-3.5" /><span>{{ isPaused(g) ? t('resume') : t('pause') }}</span></button>
                  <button type="button" class="w-full flex items-center gap-2 px-2.5 h-8 rounded-lg text-xs text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] cursor-pointer" @click="coverModalGame = g"><ImagePlus class="h-3.5 w-3.5" /><span>{{ t('changeCover') }}</span></button>
                  <button type="button" class="w-full flex items-center gap-2 px-2.5 h-8 rounded-lg text-xs text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] cursor-pointer" @click="exportSave(g)"><Download class="h-3.5 w-3.5" /><span>{{ t('export') }}</span></button>
                  <button type="button" class="w-full flex items-center gap-2 px-2.5 h-8 rounded-lg text-xs text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] cursor-pointer" @click="restartGame(g)"><RefreshCw class="h-3.5 w-3.5" /><span>{{ t('restartAdventure') }}</span></button>
                  <button type="button" class="w-full flex items-center gap-2 px-2.5 h-8 rounded-lg text-xs text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] cursor-pointer" @click="resetGame(g)"><RotateCcw class="h-3.5 w-3.5" /><span>{{ t('reset') }}</span></button>
                  <div class="my-1 border-t border-[var(--border-subtle)]" />
                  <button type="button" class="w-full flex items-center gap-2 px-2.5 h-8 rounded-lg text-xs text-[var(--danger)] hover:bg-[var(--danger-soft)] cursor-pointer" @click="deleteGame(g)"><Trash2 class="h-3.5 w-3.5" /><span>{{ t('delete') }}</span></button>
                </div>
              </DfPopover>
            </div>
          </article>
        </div>
      </DfLoadingState>
    </template>

    <JoinFriendModal v-model:open="joinFriendOpen" :peer-available="peerEntryVisible" />
    <QuickAiSetupModal :open="quickAiOpen" @close="quickAiOpen = false" @saved="gamesStore.load()" />
    <GameCoverModal :game="coverModalGame" :preview-url="coverModalGame ? gameCover(coverModalGame) : ''" @close="coverModalGame = null" @saved="onCoverSaved" />
  </DfPageShell>
</template>
