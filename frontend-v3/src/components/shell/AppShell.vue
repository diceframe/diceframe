<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import {
  Bell,
  BookOpen,
  Brain,
  ChevronDown,
  Compass,
  FileText,
  FolderKanban,
  Gamepad2,
  Hammer,
  LayoutGrid,
  Menu,
  Moon,
  Package,
  Palette,
  PanelLeftClose,
  PanelLeftOpen,
  Plus,
  Puzzle,
  QrCode,
  Search,
  Settings,
  Shield,
  Sun,
  Users,
  X,
} from 'lucide-vue-next'
import BrandLogo from '@/components/BrandLogo.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfQrCode from '@/components/common/DfQrCode.vue'
import DfAgentShell from '@/features/assistant/DfAgentShell.vue'
import CommandPalette from './CommandPalette.vue'
import ThemePanelDrawer from './ThemePanelDrawer.vue'
import UpdatePromptModal from './UpdatePromptModal.vue'
import { systemApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import { useAppLocale } from '@/lib/i18n'
import { renderMarkdown } from '@/lib/markdown'
import { platformShortcut } from '@/lib/ruleDisplay'
import { useThemeState } from '@/lib/theme'
import { useGamesStore } from '@/stores/useGamesStore'
import { useSettingsStore } from '@/stores/useSettingsStore'
import { useToastStore } from '@/stores/useToastStore'
import { useUpdateStore } from '@/stores/useUpdateStore'

const route = useRoute()
const router = useRouter()
const { locale, t, options: localeOptions } = useAppLocale()
const { mode, previews, toggleThemeMode } = useThemeState()
const gamesStore = useGamesStore()
const settingsStore = useSettingsStore()
const toast = useToastStore()
const updateStore = useUpdateStore()

const collapsed = ref(false)
const mobileOpen = ref(false)
const paletteOpen = ref(false)
const themePanelOpen = ref(false)
const switcherOpen = ref(false)
const announcementsOpen = ref(false)
const announcementMarkdown = ref('')
const announcementHash = ref('')
const announcementStale = ref(false)
const hasUnreadAnnouncement = ref(false)
const pairingModalOpen = ref(false)
const pairingCode = ref('')
const pairingAddresses = ref<Array<{ url: string; label?: string }>>([])
const pairingSelectedUrl = ref('')
const pairingBusy = ref(false)

const aiReady = computed(() => settingsStore.hasConfiguredProvider)
const recentGames = computed(() => gamesStore.games.slice(0, 10))
const pairingQrValue = computed(() => {
  if (!pairingCode.value) return ''
  const base = pairingSelectedUrl.value.trim().replace(/\/+$/, '')
  if (!base) return pairingCode.value
  return `${base}/#/login?pair=${encodeURIComponent(pairingCode.value)}`
})

function announcementReadKey() {
  return `trpg_announcement_read_${locale.value}`
}

async function fetchAnnouncement(markRead = false) {
  try {
    const res = await systemApi.announcements(locale.value)
    const md = String(res.content || '').trim()
    announcementMarkdown.value = md
    announcementHash.value = String(res.hash || '')
    announcementStale.value = Boolean(res.stale)
    if (markRead && announcementHash.value) {
      try { localStorage.setItem(announcementReadKey(), announcementHash.value) } catch { /* ignore */ }
      hasUnreadAnnouncement.value = false
    } else if (md && announcementHash.value) {
      try {
        hasUnreadAnnouncement.value = localStorage.getItem(announcementReadKey()) !== announcementHash.value
      } catch {
        hasUnreadAnnouncement.value = false
      }
    }
  } catch {
    announcementMarkdown.value = ''
  }
}

async function openAnnouncements() {
  announcementsOpen.value = true
  await fetchAnnouncement(true)
}

async function openQuickPairing() {
  pairingCode.value = ''
  pairingModalOpen.value = true
  pairingBusy.value = true
  try {
    const [pairRes, netRes] = await Promise.allSettled([
      systemApi.createPairing(),
      systemApi.networkAddresses(),
    ])
    if (pairRes.status === 'fulfilled') {
      pairingCode.value = String(pairRes.value.code || pairRes.value.url || '')
    } else {
      toast.error(errorMessage(pairRes.reason))
    }
    if (netRes.status === 'fulfilled') {
      const list = netRes.value.addresses || []
      pairingAddresses.value = list
      if (!pairingSelectedUrl.value && list.length) {
        pairingSelectedUrl.value = list[0].url
      }
    }
    if (!pairingSelectedUrl.value) {
      pairingSelectedUrl.value = window.location.origin
    }
  } finally {
    pairingBusy.value = false
  }
}

try {
  collapsed.value = localStorage.getItem('df_v3_sidebar_collapsed') === '1'
} catch { /* ignore */ }

function toggleCollapse() {
  collapsed.value = !collapsed.value
  try {
    localStorage.setItem('df_v3_sidebar_collapsed', collapsed.value ? '1' : '0')
  } catch { /* ignore */ }
}

const isPlayRoute = computed(() => route.name === 'play')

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
  if (name === 'modules' && route.name === 'module-detail') return true
  if (name === 'creator' && route.name === 'creator-studio') return true
  return false
}

function onKeydown(e: KeyboardEvent) {
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
    e.preventDefault()
    paletteOpen.value = !paletteOpen.value
  }
}

watch(() => route.fullPath, () => {
  mobileOpen.value = false
})

watch(() => route.fullPath, () => { switcherOpen.value = false; mobileOpen.value = false })
watch(locale, () => { void fetchAnnouncement(false) })
onMounted(() => {
  window.addEventListener('keydown', onKeydown)
  if (!gamesStore.games.length) void gamesStore.load()
  void settingsStore.load().catch(() => null)
  void fetchAnnouncement(false)
})

onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKeydown)
})
</script>

<template>
  <div class="relative h-screen w-screen overflow-hidden flex bg-[var(--bg-canvas)] text-[var(--text-primary)]">
    <!-- Grand Atmospheric Tabletop Backdrop (customizable in Settings -> Appearance) -->
    <div v-if="!isPlayRoute" class="pointer-events-none fixed inset-0 z-0 overflow-hidden">
      <div
        class="absolute inset-0 bg-cover bg-center scale-[1.03] transition-opacity duration-300"
        :class="mode === 'dark' ? 'opacity-[0.22]' : 'opacity-[0.07]'"
        :style="{ backgroundImage: `url('${previews.atmosphere}')` }"
      />
      <div
        class="absolute inset-0"
        :style="mode === 'dark'
          ? 'background: radial-gradient(ellipse 72% 48% at 62% -10%, var(--ambient-orb-1), transparent 62%), radial-gradient(ellipse 52% 42% at 14% 96%, var(--ambient-orb-2), transparent 60%), linear-gradient(180deg, rgba(7,10,18,0.48) 0%, rgba(7,10,18,0.88) 58%, rgba(7,10,18,0.97) 100%);'
          : 'background: radial-gradient(ellipse 72% 48% at 62% -10%, var(--ambient-orb-1), transparent 60%), linear-gradient(180deg, rgba(244,241,234,0.68) 0%, rgba(244,241,234,0.92) 60%, rgba(244,241,234,0.98) 100%);'"
      />
      <div v-if="mode === 'dark'" class="df-ambient-glow df-starlight-dust absolute inset-0" />
    </div>

    <!-- Desktop Persistent Frosted Sidebar (Zero flicker across route changes) -->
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
          @click="toggleCollapse"
        >
          <PanelLeftClose class="h-4 w-4" />
        </button>
      </div>

      <!-- Primary Quick Launch CTA -->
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
            :class="[
              collapsed ? 'justify-center px-0' : '',
              isActive(item.name)
                ? 'bg-[var(--bg-active)] text-[var(--accent-strong)] font-semibold border border-[var(--accent-border)]/70 shadow-[inset_0_1px_0_rgba(255,255,255,0.08)]'
                : 'border border-transparent text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]',
            ]"
          >
            <component :is="item.icon" class="h-[18px] w-[18px] shrink-0" />
            <span v-if="!collapsed" class="truncate">{{ item.label }}</span>
            <span v-if="item.name === 'settings' && updateStore.hasAnyUpdate" class="ml-auto h-2 w-2 rounded-full bg-[var(--accent)] shrink-0" />
          </RouterLink>
        </div>
      </nav>

      <!-- Active Campaign & AI Engine Status Pills at Sidebar Bottom -->
      <div v-if="!collapsed" class="p-3 border-t border-[var(--border-subtle)] space-y-2">
        <button
          v-if="gamesStore.activeGame"
          type="button"
          class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/75 hover:border-[var(--accent-border)] p-2.5 text-left transition-colors cursor-pointer group"
          @click="router.push({ name: 'play', query: { game: gamesStore.activeGame.game_key } })"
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
          <span class="inline-flex items-center gap-1.5 font-semibold" :class="aiReady ? 'text-[var(--success)]' : 'text-[var(--warning)]'">
            <span class="h-1.5 w-1.5 rounded-full" :class="aiReady ? 'bg-[var(--success)]' : 'bg-[var(--warning)]'" />
            <span>{{ aiReady ? t('ready') : t('unconfigured') }}</span>
          </span>
        </RouterLink>
      </div>

      <div v-if="collapsed" class="p-2.5 border-t border-[var(--border-subtle)] flex justify-center">
        <button
          type="button"
          class="h-8 w-8 rounded-lg grid place-items-center text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-hover)] cursor-pointer"
          @click="toggleCollapse"
        >
          <PanelLeftOpen class="h-4 w-4" />
        </button>
      </div>
    </aside>

    <!-- Mobile Drawer -->
    <Teleport to="body">
      <div v-if="mobileOpen" class="fixed inset-0 z-50 md:hidden flex">
        <div class="fixed inset-0 bg-black/65 backdrop-blur-xs" @click="mobileOpen = false" />
        <aside class="relative z-10 w-[264px] bg-[var(--bg-surface-1)] border-r border-[var(--border-subtle)] flex flex-col">
          <div class="h-[58px] px-4 flex items-center justify-between border-b border-[var(--border-subtle)]">
            <BrandLogo :size="28" />
            <button type="button" class="h-7 w-7 rounded-md grid place-items-center text-[var(--text-muted)]" @click="mobileOpen = false">
              <X class="h-4 w-4" />
            </button>
          </div>
          <nav class="flex-1 overflow-y-auto p-3 space-y-5">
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
              </RouterLink>
            </div>
          </nav>
        </aside>
      </div>
    </Teleport>

    <!-- Main Column -->
    <div class="relative z-10 flex-1 min-w-0 flex flex-col overflow-hidden">
      <!-- Frosted Topbar (Hidden in PlayPage which owns its own immersive header) -->
      <header
        v-if="!isPlayRoute"
        class="h-[64px] shrink-0 px-3 sm:px-6 md:px-8 border-b border-[var(--border-subtle)] bg-[var(--glass-bg)] backdrop-blur-xl flex items-center justify-between gap-2 sm:gap-4"
      >
        <div class="flex items-center gap-2 sm:gap-3 min-w-0 flex-1">
          <button
            type="button"
            class="md:hidden h-9 w-9 shrink-0 rounded-xl grid place-items-center text-[var(--text-secondary)] hover:bg-[var(--bg-hover)]"
            @click="mobileOpen = true"
          >
            <Menu class="h-5 w-5" />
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
          <!-- Header Quick Table Switcher (Recent 10 Saves) -->
          <div v-if="recentGames.length" class="relative hidden lg:block">
            <DfButton variant="outline" size="sm" @click="switcherOpen = !switcherOpen">
              <Gamepad2 class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
              <span class="max-w-[130px] truncate">{{ gamesStore.activeGame?.world_name || t('recentTables') }}</span>
              <ChevronDown class="h-3.5 w-3.5" />
            </DfButton>
            <div v-if="switcherOpen" class="absolute right-0 mt-1.5 z-40 w-64 rounded-xl border border-[var(--border-default)] bg-[var(--bg-surface-1)] p-1.5 shadow-2xl space-y-0.5 max-h-80 overflow-y-auto">
              <button
                v-for="g in recentGames"
                :key="g.game_key"
                type="button"
                class="w-full px-2.5 py-2 rounded-lg text-left text-xs hover:bg-[var(--bg-hover)] flex items-center justify-between gap-2 cursor-pointer"
                @click="switcherOpen = false; gamesStore.selectGame(g.game_key); router.push({ name: 'play', query: { game: g.game_key } })"
              >
                <span class="truncate font-medium text-[var(--text-primary)]">{{ g.world_name || g.game_key }}</span>
                <span class="font-mono text-[10.5px] text-[var(--text-muted)] shrink-0">R{{ g.round_number || 1 }}</span>
              </button>
            </div>
          </div>

          <!-- Dedicated Standalone World Chronicles (Town) Entry — Decoupled from Tabletop Campaigns -->
          <DfButton variant="outline" size="sm" class="hidden sm:inline-flex" @click="router.push('/town')">
            <Compass class="h-4 w-4 text-[var(--accent-strong)]" />
            <span>{{ t('navTownWorlds') }}</span>
          </DfButton>

          <DfButton variant="ghost" size="icon" class="relative hidden sm:inline-flex" :title="t('announcementsTitle')" @click="openAnnouncements">
            <Bell class="h-4 w-4" />
            <span v-if="hasUnreadAnnouncement" class="absolute top-1.5 right-1.5 h-2 w-2 rounded-full bg-[var(--danger)]" />
          </DfButton>

          <DfButton variant="ghost" size="icon" class="hidden md:inline-flex" :title="t('devicePairingTitle')" @click="openQuickPairing">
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

      <!-- Route Viewport -->
      <main class="flex-1 min-h-0 overflow-y-auto">
        <slot />
      </main>
    </div>

    <CommandPalette :open="paletteOpen && !isPlayRoute" @close="paletteOpen = false" />
    <ThemePanelDrawer :open="themePanelOpen" @close="themePanelOpen = false" />
    <UpdatePromptModal />
    <DfAgentShell />

    <!-- Announcements Modal (Real Markdown + Stale Badge) -->
    <DfModal :open="announcementsOpen" :title="t('announcementsTitle')" width="max-w-lg" @close="announcementsOpen = false">
      <div class="space-y-3 max-h-[60vh] overflow-y-auto">
        <p v-if="announcementStale" class="text-[11px] text-[var(--warning)]">{{ t('announcementsStaleHint') }}</p>
        <p v-if="!announcementMarkdown" class="py-8 text-center text-xs text-[var(--text-muted)]">{{ t('none') }}</p>
        <div v-else class="df-prose text-xs" v-html="renderMarkdown(announcementMarkdown)" />
      </div>
    </DfModal>

    <!-- Quick Device Pairing QR Modal (With Real Reachable Address Picker) -->
    <DfModal :open="pairingModalOpen" :title="t('devicePairingTitle')" width="max-w-sm" @close="pairingModalOpen = false">
      <div class="flex flex-col items-center gap-3 py-2">
        <div v-if="pairingAddresses.length" class="w-full space-y-1">
          <label class="text-[11px] font-medium text-[var(--text-secondary)]">{{ t('pairingAddressLabel') }}</label>
          <DfSelect v-model="pairingSelectedUrl" size="xs">
            <option v-for="addr in pairingAddresses" :key="addr.url" :value="addr.url">
              {{ addr.label ? `${addr.label} · ${addr.url}` : addr.url }}
            </option>
          </DfSelect>
        </div>
        <p v-if="pairingBusy" class="text-xs text-[var(--text-muted)]">{{ t('loading') }}…</p>
        <template v-else-if="pairingQrValue">
          <div class="p-3 rounded-2xl bg-white shadow-lg">
            <DfQrCode :value="pairingQrValue" :size="184" />
          </div>
          <code class="text-[11px] font-mono text-[var(--accent-strong)] break-all text-center select-all">{{ pairingQrValue }}</code>
        </template>
      </div>
    </DfModal>
  </div>
</template>
