<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { prefetchRouteByName } from '@/router'
import {
  Bell, BookOpen, Brain, ChevronDown, Compass, FileText, FolderKanban, Gamepad2,
  Hammer, HelpCircle, LayoutGrid, Menu, Package, Palette, PanelLeftClose,
  PanelLeftOpen, Plus, Puzzle, QrCode, RefreshCw, Search, Settings, Shield, Users, X,
} from 'lucide-vue-next'
import BrandLogo from '@/components/BrandLogo.vue'
import DevicePairingModal from '@/components/common/DevicePairingModal.vue'
import PlaybookGuideModal from '@/components/common/PlaybookGuideModal.vue'
import ContextualGuide from '@/components/guide/ContextualGuide.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfDrawer from '@/components/ui/DfDrawer.vue'
import DfPopover from '@/components/ui/DfPopover.vue'
import AnnouncementModal from './AnnouncementModal.vue'
import DfAgentShell from '@/features/assistant/DfAgentShell.vue'
import CommandPalette from './CommandPalette.vue'
import StartupPrivacyModal from './StartupPrivacyModal.vue'
import ThemePanelDrawer from './ThemePanelDrawer.vue'
import UpdatePromptModal from './UpdatePromptModal.vue'
import V3UpgradeNoticeModal from './V3UpgradeNoticeModal.vue'
import { useGlobalNetworkActivity, useGlobalPageRefresh, useStartupFlow, useUiPreferences } from '@/composables'
import { useAppLocale } from '@/lib/i18n'
import { platformShortcut } from '@/lib/ruleDisplay'
import { useThemeState } from '@/lib/theme'
import { useGamesStore } from '@/stores/useGamesStore'
import { useSettingsStore } from '@/stores/useSettingsStore'
import { useUpdateStore } from '@/stores/useUpdateStore'

const route = useRoute()
const router = useRouter()
const { locale, t, options: localeOptions } = useAppLocale()
const { mode, previews } = useThemeState()
const gamesStore = useGamesStore()
const settingsStore = useSettingsStore()
const updateStore = useUpdateStore()
const { syncFromServer: syncUiPreferences } = useUiPreferences()
const { visible: networkBusy } = useGlobalNetworkActivity(220)
const { refreshing: pageRefreshing, triggerRefresh: triggerPageRefresh } = useGlobalPageRefresh(() => Promise.all([gamesStore.load(), settingsStore.load()]))

const collapsed = ref(false)
const mobileOpen = ref(false)
let mdQuery: MediaQueryList | null = null
// DfDrawer is md:hidden; leaving it open across the breakpoint would keep the
// page inert behind an invisible dialog, so close it when the viewport reaches md.
const onMdChange = (ev: MediaQueryListEvent) => { if (ev.matches) mobileOpen.value = false }
const paletteOpen = ref(false)
const themePanelOpen = ref(false)
const switcherOpen = ref(false)
const pairingModalOpen = ref(false)
const playbookOpen = ref(false)

const routeName = computed(() => String(route.name || ''))
const isPlayRoute = computed(() => route.name === 'play')
const aiReady = computed(() => settingsStore.hasConfiguredProvider)
const recentGames = computed(() => gamesStore.games.slice(0, 10))

const {
  updatePromptEnabled, announcementsOpen, announcementMarkdown, announcementStale,
  hasUnreadAnnouncement, onPrivacySettled, onUpdateSettled, fetchAnnouncement,
  openAnnouncements, closeAnnouncements,
} = useStartupFlow({ locale, routeName })

try {
  collapsed.value = localStorage.getItem('df_v3_sidebar_collapsed') === '1'
} catch { /* ignore */ }

function toggleCollapse() {
  collapsed.value = !collapsed.value
  try {
    localStorage.setItem('df_v3_sidebar_collapsed', collapsed.value ? '1' : '0')
  } catch { /* ignore */ }
}

const navGroups = computed(() => [
  {
    id: 'play',
    label: t('appNavGroupPlay'),
    items: [
      { to: '/overview', name: 'overview', label: t('navOverview'), icon: LayoutGrid },
      {
        to: gamesStore.currentGameKey ? `/play?game=${encodeURIComponent(gamesStore.currentGameKey)}` : '/play',
        name: 'play',
        label: t('navPlay'),
        icon: Gamepad2,
      },
    ],
  },
  {
    id: 'content',
    label: t('appNavGroupContent'),
    items: [
      { to: '/characters', name: 'characters', label: t('characterManagement'), icon: Users },
      { to: '/lorebook', name: 'lorebook', label: t('lorebook'), icon: BookOpen },
      { to: '/library', name: 'library', label: t('contentLibrary'), icon: FolderKanban },
      { to: '/modules', name: 'modules', label: t('modulesLibrary'), icon: Package },
      { to: '/rules', name: 'rules', label: t('navRules'), icon: Shield },
      { to: '/creator', name: 'creator', label: t('creatorStudio'), icon: Hammer },
    ],
  },
  {
    id: 'system',
    label: t('appNavGroupSystem'),
    items: [
      { to: '/memory', name: 'memory', label: t('memoryVault'), icon: Brain },
      { to: '/logs', name: 'logs', label: t('gameDialogueLogs'), icon: FileText },
      { to: '/plugins', name: 'plugins', label: t('settingsSectionPlugins'), icon: Puzzle },
      { to: '/settings', name: 'settings', label: t('settings'), icon: Settings },
    ],
  },
])

function isActive(name: string) {
  if (route.name === name) return true
  if (name === 'library' && route.name === 'adventures') return true
  if (name === 'lorebook' && route.name === 'worlds') return true
  if (name === 'modules' && (route.name === 'module-detail' || route.name === 'module-import-guide')) return true
  if (name === 'creator' && route.name === 'creator-studio') return true
  return false
}

function jumpToTable(gameKey: string) {
  switcherOpen.value = false
  mobileOpen.value = false
  gamesStore.selectGame(gameKey)
  void router.push({ name: 'play', query: { game: gameKey } })
}

function openMobilePairing() { mobileOpen.value = false; pairingModalOpen.value = true }
function openMobilePlaybook() { mobileOpen.value = false; playbookOpen.value = true }
function openMobileAnnouncements() { mobileOpen.value = false; void openAnnouncements() }

function onKeydown(e: KeyboardEvent) {
  if (isPlayRoute.value) return
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
    e.preventDefault()
    paletteOpen.value = !paletteOpen.value
  }
}

watch(isPlayRoute, (playing) => {
  if (playing) paletteOpen.value = false
})
watch(() => route.fullPath, () => {
  switcherOpen.value = false
  mobileOpen.value = false
})
watch(locale, () => { void fetchAnnouncement(false) })

onMounted(() => {
  window.addEventListener('keydown', onKeydown)
  if (typeof window !== 'undefined' && typeof window.matchMedia === 'function') {
    mdQuery = window.matchMedia('(min-width: 768px)')
    mdQuery.addEventListener?.('change', onMdChange)
  }
  if (!gamesStore.games.length) void gamesStore.load()
  void settingsStore.load().catch(() => null)
  void syncUiPreferences()
  void fetchAnnouncement(false)
})

onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKeydown)
  mdQuery?.removeEventListener?.('change', onMdChange)
})
</script>

<template>
  <div class="relative flex-1 min-h-0 h-full w-full overflow-hidden flex bg-[var(--bg-canvas)] text-[var(--text-primary)]">
    <!-- Grand Atmospheric Tabletop Backdrop (customizable in Settings -> Appearance) -->
    <div v-if="!isPlayRoute" class="pointer-events-none fixed inset-0 z-0 overflow-hidden">
      <div
        class="absolute inset-0 bg-cover bg-center scale-[1.03] transition-opacity duration-300"
        :class="mode === 'dark' ? 'opacity-[0.32]' : 'opacity-[0.22]'"
        :style="{ backgroundImage: `url('${previews.atmosphere}')` }"
      />
      <div
        class="absolute inset-0"
        :style="mode === 'dark'
          ? 'background: var(--app-backdrop-scrim-dark);'
          : 'background: var(--app-backdrop-scrim-light);'"
      />
      <div v-if="mode === 'dark'" class="df-ambient-glow df-starlight-dust absolute inset-0" />
    </div>

    <!-- Desktop Persistent Frosted Sidebar -->
    <aside
      v-if="!isPlayRoute"
      class="relative z-10 hidden md:flex flex-col shrink-0 border-r border-[var(--border-subtle)] bg-[var(--glass-bg-strong)] backdrop-blur-xl transition-[width] duration-150 select-none"
      :class="collapsed ? 'w-[70px]' : 'w-[258px]'"
    >
      <div class="h-[64px] px-4 flex items-center justify-between border-b border-[var(--border-subtle)]">
        <RouterLink to="/overview" class="flex items-center min-w-0">
          <BrandLogo :size="30" :with-text="!collapsed" />
        </RouterLink>
        <button
          v-if="!collapsed"
          type="button"
          class="h-8 w-8 rounded-lg grid place-items-center text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-hover)] cursor-pointer"
          :aria-label="t('collapseSidebar')"
          @click="toggleCollapse"
        >
          <PanelLeftClose class="h-4 w-4" />
        </button>
      </div>

      <div v-if="!collapsed" class="px-3.5 pt-4 pb-1">
        <DfButton variant="primary" size="md" class="w-full" @click="router.push('/create')">
          <Plus class="h-4 w-4" />
          <span>{{ t('createNewGame') }}</span>
        </DfButton>
      </div>

      <nav class="flex-1 overflow-y-auto px-3 py-4 space-y-5">
        <div v-for="group in navGroups" :key="group.id" class="space-y-1">
          <p
            v-if="!collapsed"
            class="px-3 pb-1 text-[11px] font-semibold uppercase tracking-[0.14em] text-[var(--text-muted)]"
          >
            {{ group.label }}
          </p>
          <RouterLink
            v-for="item in group.items"
            :key="item.name"
            :to="item.to"
            :title="collapsed ? item.label : undefined"
            class="relative flex items-center gap-3 h-[41px] rounded-xl px-3 text-[14.5px] font-medium transition-colors"
            @mouseenter="prefetchRouteByName(item.name)"
            @focus="prefetchRouteByName(item.name)"
            :class="[
              collapsed ? 'justify-center px-0' : '',
              isActive(item.name)
                ? 'bg-[var(--bg-active)] text-[var(--accent-strong)] font-semibold border border-[var(--accent-border)]/70 shadow-[inset_0_1px_0_var(--inset-highlight)]'
                : 'border border-transparent text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]',
            ]"
          >
            <component :is="item.icon" class="h-[18px] w-[18px] shrink-0" />
            <span v-if="!collapsed" class="truncate">{{ item.label }}</span>
            <span v-if="item.name === 'settings' && updateStore.hasAnyUpdate" class="h-2 w-2 rounded-full bg-[var(--danger)] shrink-0" :class="collapsed ? 'absolute top-2 right-2.5' : 'ml-auto'" />
          </RouterLink>
        </div>
      </nav>

      <!-- Active Campaign & AI Engine Status Pills at Sidebar Bottom -->
      <div v-if="!collapsed" class="p-3 border-t border-[var(--border-subtle)] space-y-2">
        <button
          v-if="gamesStore.activeGame"
          type="button"
          class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/75 hover:border-[var(--accent-border)] p-2.5 text-left transition-colors cursor-pointer group"
          @click="jumpToTable(gamesStore.activeGame.game_key)"
        >
          <div class="flex items-center justify-between gap-2">
            <span class="text-[10px] font-bold uppercase tracking-wider text-[var(--accent-strong)]">{{ t('currentCampaign') }}</span>
            <span class="h-1.5 w-1.5 rounded-full bg-[var(--success)]" />
          </div>
          <p class="text-[12.5px] font-semibold text-[var(--text-primary)] truncate mt-0.5 group-hover:text-[var(--accent-strong)]">
            {{ gamesStore.activeGame.world_name || gamesStore.activeGame.game_key }}
          </p>
        </button>

        <RouterLink
          to="/settings"
          class="flex items-center justify-between gap-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/55 px-3 py-2 text-[11.5px] hover:border-[var(--accent-border)] transition-colors"
        >
          <span class="text-[var(--text-muted)]">{{ t('statsAiStatus') }}</span>
          <span
            v-if="settingsStore.loaded"
            class="inline-flex items-center gap-1.5 font-semibold"
            :class="aiReady ? 'text-[var(--success)]' : 'text-[var(--warning)]'"
          >
            <span class="h-1.5 w-1.5 rounded-full" :class="aiReady ? 'bg-[var(--success)]' : 'bg-[var(--warning)]'" />
            <span>{{ aiReady ? t('ready') : t('unconfigured') }}</span>
          </span>
          <span v-else class="h-3 w-12 rounded bg-[var(--bg-surface-3)]/80 animate-pulse" />
        </RouterLink>
      </div>

      <div v-if="collapsed" class="p-2.5 border-t border-[var(--border-subtle)] flex justify-center">
        <button
          type="button"
          class="h-8 w-8 rounded-lg grid place-items-center text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-hover)] cursor-pointer"
          :aria-label="t('expandSidebar')"
          @click="toggleCollapse"
        >
          <PanelLeftOpen class="h-4 w-4" />
        </button>
      </div>
    </aside>

    <!-- Mobile Drawer (Full Quick Actions: Create, Town, Announcements, Pairing, Table Switcher) -->
    <DfDrawer
      :open="mobileOpen"
      :title="t('navigationMenu')"
      side="left"
      width="w-[280px] max-w-[85vw]"
      content-class="md:hidden bg-[var(--bg-surface-1)] border-[var(--border-subtle)]"
      overlay-class="bg-black/65 backdrop-blur-xs md:hidden"
      @close="mobileOpen = false"
    >
      <div class="h-[58px] px-4 flex items-center justify-between border-b border-[var(--border-subtle)]">
        <BrandLogo :size="28" />
        <button type="button" class="h-9 w-9 rounded-lg grid place-items-center text-[var(--text-muted)]" :aria-label="t('close')" @click="mobileOpen = false">
          <X class="h-4 w-4" aria-hidden="true" />
        </button>
      </div>

      <div class="px-3 pt-3 pb-2 space-y-2 border-b border-[var(--border-subtle)]">
        <DfButton variant="primary" size="sm" class="w-full" @click="mobileOpen = false; router.push('/create')">
          <Plus class="h-4 w-4" />
          <span>{{ t('createNewGame') }}</span>
        </DfButton>
        <div class="grid grid-cols-2 gap-1.5">
          <DfButton variant="outline" size="xs" class="w-full !h-auto flex-col py-1.5 px-1 gap-0.5 text-[11px] leading-tight" @click="mobileOpen = false; router.push('/town')">
            <Compass class="h-3.5 w-3.5 text-[var(--accent-strong)] shrink-0" />
            <span class="truncate max-w-full">{{ t('navTownWorlds') }}</span>
          </DfButton>
          <DfButton variant="outline" size="xs" class="w-full !h-auto flex-col py-1.5 px-1 gap-0.5 text-[11px] leading-tight relative" @click="openMobileAnnouncements">
            <Bell class="h-3.5 w-3.5 shrink-0" />
            <span class="truncate max-w-full">{{ t('announcementsTitle') }}</span>
            <span v-if="hasUnreadAnnouncement" class="absolute top-1 right-1.5 h-1.5 w-1.5 rounded-full bg-[var(--danger)]" />
          </DfButton>
          <DfButton variant="outline" size="xs" class="w-full !h-auto flex-col py-1.5 px-1 gap-0.5 text-[11px] leading-tight" @click="openMobilePairing">
            <QrCode class="h-3.5 w-3.5 shrink-0" />
            <span class="truncate max-w-full">{{ t('pairingTitle') }}</span>
          </DfButton>
          <DfButton variant="outline" size="xs" class="w-full !h-auto flex-col py-1.5 px-1 gap-0.5 text-[11px] leading-tight" @click="openMobilePlaybook">
            <HelpCircle class="h-3.5 w-3.5 shrink-0" />
            <span class="truncate max-w-full">{{ t('playbookTitle') }}</span>
          </DfButton>
        </div>
      </div>

      <nav class="flex-1 overflow-y-auto p-3 space-y-5">
        <div v-if="recentGames.length" class="space-y-1">
          <p class="px-2.5 pb-1 text-[10.5px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
            {{ t('recentTables') }}
          </p>
          <button
            v-for="g in recentGames.slice(0, 5)"
            :key="g.game_key"
            type="button"
            class="w-full flex items-center justify-between gap-2 h-8 rounded-lg px-2.5 text-left text-xs text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] cursor-pointer"
            @click="jumpToTable(g.game_key)"
          >
            <span class="truncate font-medium">{{ g.world_name || g.game_key }}</span>
            <span class="font-mono text-[10px] text-[var(--text-muted)] shrink-0">R{{ g.round_number || 1 }}</span>
          </button>
        </div>

        <div v-for="group in navGroups" :key="group.id" class="space-y-1">
          <p class="px-2.5 pb-1 text-[10.5px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">{{ group.label }}</p>
          <RouterLink
            v-for="item in group.items"
            :key="item.name"
            :to="item.to"
            class="flex items-center gap-2.5 h-[38px] rounded-xl px-3 text-[13.5px] font-medium"
            :class="isActive(item.name) ? 'bg-[var(--bg-active)] text-[var(--accent-strong)]' : 'text-[var(--text-secondary)]'"
          >
            <component :is="item.icon" class="h-4 w-4 shrink-0" />
            <span>{{ item.label }}</span>
            <span v-if="item.name === 'settings' && updateStore.hasAnyUpdate" class="ml-auto h-2 w-2 rounded-full bg-[var(--danger)] shrink-0" />
          </RouterLink>
        </div>
      </nav>
    </DfDrawer>

    <!-- Main Column -->
    <div class="relative z-10 flex-1 min-w-0 flex flex-col overflow-hidden">
      <div v-if="networkBusy" class="pointer-events-none absolute top-0 inset-x-0 z-[var(--z-overlay)] h-[2px] overflow-hidden bg-transparent">
        <div class="h-full w-full bg-gradient-to-r from-transparent via-[var(--accent-strong)] to-transparent animate-pulse" />
      </div>
      <header
        v-if="!isPlayRoute"
        class="min-h-[64px] shrink-0 pt-[env(safe-area-inset-top)] px-3 sm:px-6 md:px-8 border-b border-[var(--border-subtle)] bg-[var(--glass-bg)] backdrop-blur-xl flex items-center justify-between gap-2 sm:gap-4"
      >
        <div class="flex items-center gap-2 sm:gap-3 min-w-0 flex-1">
          <button
            type="button"
            class="relative md:hidden h-9 w-9 shrink-0 rounded-xl grid place-items-center text-[var(--text-secondary)] hover:bg-[var(--bg-hover)]"
            :aria-label="t('navigationMenu')"
            @click="mobileOpen = true"
          >
            <Menu class="h-5 w-5" />
            <span v-if="updateStore.hasAnyUpdate || hasUnreadAnnouncement" class="absolute top-1.5 right-1.5 h-2 w-2 rounded-full bg-[var(--danger)]" />
          </button>
          <button
            type="button"
            class="flex items-center gap-2 h-9 sm:h-10 px-3 sm:px-4 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/80 text-[13px] text-[var(--text-muted)] hover:border-[var(--accent-border)] hover:text-[var(--text-secondary)] transition-colors cursor-pointer min-w-0 flex-1 max-w-[380px]"
            @click="paletteOpen = true"
          >
            <Search class="h-4 w-4 shrink-0" />
            <span class="truncate flex-1 text-left">{{ t('search') }}…</span>
            <kbd class="hidden sm:inline-flex items-center px-2 py-0.5 rounded bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] text-[11px] font-mono text-[var(--text-muted)] shrink-0">{{ platformShortcut('K') }}</kbd>
          </button>
        </div>

        <div class="flex items-center gap-1.5 sm:gap-2 shrink-0">
          <!-- Header Quick Table Switcher -->
          <div v-if="recentGames.length" class="hidden lg:block">
            <DfPopover v-model:open="switcherOpen" align="end" width="w-64">
              <template #trigger>
                <DfButton variant="outline" size="sm">
                  <Gamepad2 class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
                  <span class="max-w-[130px] truncate">{{ gamesStore.activeGame?.world_name || t('recentTables') }}</span>
                  <ChevronDown class="h-3.5 w-3.5" />
                </DfButton>
              </template>
              <div class="space-y-0.5 max-h-80 overflow-y-auto">
                <button
                  v-for="g in recentGames"
                  :key="g.game_key"
                  type="button"
                  class="w-full px-2.5 py-2 rounded-lg text-left text-xs hover:bg-[var(--bg-hover)] flex items-center justify-between gap-2 cursor-pointer"
                  @click="jumpToTable(g.game_key)"
                >
                  <span class="truncate font-medium text-[var(--text-primary)]">{{ g.world_name || g.game_key }}</span>
                  <span class="font-mono text-[10.5px] text-[var(--text-muted)] shrink-0">R{{ g.round_number || 1 }}</span>
                </button>
              </div>
            </DfPopover>
          </div>

          <DfButton variant="outline" size="sm" class="hidden sm:inline-flex" @click="router.push('/town')">
            <Compass class="h-4 w-4 text-[var(--accent-strong)]" />
            <span>{{ t('navTownWorlds') }}</span>
          </DfButton>

          <DfButton variant="outline" size="icon" data-testid="global-page-refresh" :loading="pageRefreshing" :title="t('refresh')" :aria-label="t('refresh')" @click="triggerPageRefresh">
            <RefreshCw class="h-4 w-4" />
          </DfButton>

          <DfButton variant="outline" size="icon" class="hidden sm:inline-flex" data-guide-target="help-button" :title="t('playbookTitle')" :aria-label="t('playbookTitle')" @click="playbookOpen = true">
            <HelpCircle class="h-4 w-4" />
          </DfButton>

          <DfButton variant="outline" size="icon" class="relative hidden sm:inline-flex" :title="t('announcementsTitle')" @click="openAnnouncements">
            <Bell class="h-4 w-4" />
            <span v-if="hasUnreadAnnouncement" class="absolute top-1.5 right-1.5 h-2 w-2 rounded-full bg-[var(--danger)]" />
          </DfButton>

          <DfButton variant="outline" size="icon" class="hidden sm:inline-flex" :title="t('devicePairingTitle')" @click="pairingModalOpen = true">
            <QrCode class="h-4 w-4" />
          </DfButton>

          <div class="relative inline-flex items-center">
            <select
              v-model="locale"
              :aria-label="t('languageAriaLabel')"
              class="h-9 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/85 px-2.5 sm:px-3 py-0 text-[13px] text-[var(--text-secondary)] outline-none hover:border-[var(--border-default)] cursor-pointer"
            >
              <option v-for="opt in localeOptions" :key="opt.value" :value="opt.value">{{ opt.short }}</option>
            </select>
          </div>

          <DfButton
            variant="outline"
            size="icon"
            :title="t('visualAppearanceDrawer')"
            @click="themePanelOpen = true"
          >
            <Palette class="h-4 w-4 text-[var(--accent-strong)]" />
          </DfButton>
        </div>
      </header>

      <!-- Route Viewport with stable scrollbar gutter on desktop to prevent tab-switch jitter -->
      <main class="flex-1 min-h-0 overflow-y-auto md:[scrollbar-gutter:stable] pb-[env(safe-area-inset-bottom)]">
        <slot />
      </main>
    </div>

    <CommandPalette :open="paletteOpen && !isPlayRoute" @close="paletteOpen = false" />
    <ThemePanelDrawer :open="themePanelOpen" @close="themePanelOpen = false" />
    <StartupPrivacyModal @settled="onPrivacySettled" />
    <UpdatePromptModal :enabled="updatePromptEnabled" @settled="onUpdateSettled" />
    <V3UpgradeNoticeModal :enabled="updatePromptEnabled && !announcementsOpen" />
    <DevicePairingModal :open="pairingModalOpen" @close="pairingModalOpen = false" />
    <PlaybookGuideModal :open="playbookOpen" @close="playbookOpen = false" />
    <ContextualGuide />
    <DfAgentShell v-if="route.name !== 'creator-studio'" />

    <!-- Announcements Modal (Large Wide View + Outline) -->
    <AnnouncementModal
      :open="announcementsOpen"
      :markdown="announcementMarkdown"
      :stale="announcementStale"
      @close="closeAnnouncements"
    />
  </div>
</template>
