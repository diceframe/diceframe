<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useOverlayLayer } from '@/composables/useOverlayLayer'
import { useRouter } from 'vue-router'
import {
  BookOpen,
  Brain,
  FolderKanban,
  Gamepad2,
  Globe,
  Hammer,
  LayoutGrid,
  Package,
  Plus,
  Puzzle,
  ScrollText,
  Search,
  Settings,
  Shield,
  Users,
  X,
} from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import {
  DialogContent,
  DialogDescription,
  DialogOverlay,
  DialogPortal,
  DialogRoot,
  DialogTitle,
  VisuallyHidden,
} from 'reka-ui'
import { usePeerEntryVisibility } from '@/composables'
import { useAppLocale } from '@/lib/i18n'
import { useGamesStore } from '@/stores/useGamesStore'

const props = defineProps<{ open: boolean }>()
const emit = defineEmits<{ close: [] }>()

const router = useRouter()
const { t } = useAppLocale()
const gamesStore = useGamesStore()
const { peerEntryVisible, loaded: peerLoaded, refresh: refreshPeerEntry } = usePeerEntryVisibility()

const query = ref('')
const activeIdx = ref(0)
const inputEl = ref<HTMLInputElement | null>(null)
const isOpen = computed(() => props.open)
const overlayStyle = useOverlayLayer(() => isOpen.value)

function onOpenChange(next: boolean) {
  if (!next) emit('close')
}

interface PaletteEntry {
  id: string
  group: 'nav' | 'games'
  label: string
  meta?: string
  to: string
  icon: unknown
}

const navEntries = computed<PaletteEntry[]>(() => {
  const nav: PaletteEntry[] = [
    { id: 'overview', group: 'nav', label: t('navOverview'), to: '/overview', icon: LayoutGrid },
    { id: 'create', group: 'nav', label: t('createNewGame'), to: '/create', icon: Plus },
    { id: 'play', group: 'nav', label: t('navPlay'), to: gamesStore.currentGameKey ? `/play?game=${encodeURIComponent(gamesStore.currentGameKey)}` : '/play', icon: Gamepad2 },
    { id: 'characters', group: 'nav', label: t('characterManagement'), to: '/characters', icon: Users },
    { id: 'lorebook', group: 'nav', label: t('lorebook'), to: '/lorebook', icon: BookOpen },
    { id: 'library', group: 'nav', label: t('contentLibrary'), to: '/library', icon: FolderKanban },
    { id: 'creator', group: 'nav', label: t('creatorStudio'), to: '/creator', icon: Hammer },
    { id: 'adventures', group: 'nav', label: t('adventuresLibrary'), to: '/adventures', icon: ScrollText },
    { id: 'modules', group: 'nav', label: t('modulesLibrary'), to: '/modules', icon: Package },
    { id: 'rules', group: 'nav', label: t('navRules'), to: '/rules', icon: Shield },
    { id: 'town', group: 'nav', label: t('navTownWorlds'), to: '/town', icon: Globe },
    { id: 'worlds', group: 'nav', label: t('worldsTitle'), to: '/worlds', icon: Globe },
    { id: 'memory', group: 'nav', label: t('memoryVault'), to: '/memory', icon: Brain },
    { id: 'logs', group: 'nav', label: t('gameDialogueLogs'), to: '/logs', icon: ScrollText },
    { id: 'join', group: 'nav', label: t('joinFriend'), to: '/join', icon: Users },
    ...(peerEntryVisible.value
      ? [{ id: 'peer', group: 'nav' as const, label: t('peerConnectTitle'), to: '/peer', icon: Globe }]
      : []),
    { id: 'plugins', group: 'nav', label: t('settingsSectionPlugins'), to: '/plugins', icon: Puzzle },
    { id: 'settings', group: 'nav', label: t('settings'), to: '/settings', icon: Settings },
  ]
  const q = query.value.trim().toLowerCase()
  if (!q) return nav
  return nav.filter(item => `${item.label} ${item.meta || ''}`.toLowerCase().includes(q))
})

const gameEntries = computed<PaletteEntry[]>(() => {
  const saves: PaletteEntry[] = gamesStore.games.map(g => ({
    id: `game:${g.game_key}`,
    group: 'games',
    label: g.world_name || g.game_key,
    meta: g.rule_name || g.rule_id || '',
    to: `/play?game=${encodeURIComponent(g.game_key)}`,
    icon: Gamepad2,
  }))
  const q = query.value.trim().toLowerCase()
  if (!q) return saves
  return saves.filter(item => `${item.label} ${item.meta || ''}`.toLowerCase().includes(q))
})

const entries = computed<PaletteEntry[]>(() => [...navEntries.value, ...gameEntries.value])

function select(item: PaletteEntry) {
  emit('close')
  void router.push(item.to)
}

function onDocumentKeydown(e: KeyboardEvent) {
  if (!props.open) return
  if (e.key === 'ArrowDown') {
    e.preventDefault()
    if (entries.value.length) activeIdx.value = (activeIdx.value + 1) % entries.value.length
  } else if (e.key === 'ArrowUp') {
    e.preventDefault()
    if (entries.value.length) activeIdx.value = (activeIdx.value - 1 + entries.value.length) % entries.value.length
  } else if (e.key === 'Enter') {
    e.preventDefault()
    const target = entries.value[activeIdx.value]
    if (target) select(target)
  }
}

watch(() => props.open, (open) => {
  if (open) {
    document.addEventListener('keydown', onDocumentKeydown)
    query.value = ''
    activeIdx.value = 0
    if (!peerLoaded.value) void refreshPeerEntry()
  } else {
    document.removeEventListener('keydown', onDocumentKeydown)
  }
}, { immediate: true })

watch(entries, () => {
  activeIdx.value = 0
})

onBeforeUnmount(() => {
  document.removeEventListener('keydown', onDocumentKeydown)
})
</script>

<template>
  <DialogRoot :open="isOpen" @update:open="onOpenChange">
    <DialogPortal>
      <DialogOverlay class="fixed inset-0 z-[var(--z-modal)] bg-black/32 dark:bg-black/52" :style="overlayStyle" />
      <DialogContent
        class="fixed left-1/2 top-[max(0.75rem,env(safe-area-inset-top))] sm:top-[12vh] z-[var(--z-modal)] -translate-x-1/2 w-[calc(100vw-1.5rem)] sm:w-[calc(100vw-2rem)] max-w-[560px] max-h-[calc(100dvh-1.5rem-env(safe-area-inset-top)-env(safe-area-inset-bottom))] flex flex-col df-liquid-glass rounded-2xl overflow-hidden outline-none"
        :style="overlayStyle"
        aria-modal="true"
        :aria-label="t('appCmdPaletteTitle')"
      >
        <VisuallyHidden>
          <DialogTitle>{{ t('appCmdPaletteTitle') }}</DialogTitle>
          <DialogDescription>{{ t('appCmdPalettePlaceholder') }}</DialogDescription>
        </VisuallyHidden>
        <div class="flex items-center gap-2.5 px-4 h-12 shrink-0 border-b border-[var(--border-subtle)]">
          <Search class="h-4 w-4 text-[var(--text-muted)] shrink-0" />
          <input
            ref="inputEl"
            v-model="query"
            type="text"
            :placeholder="t('appCmdPalettePlaceholder')"
            class="flex-1 min-w-0 bg-transparent text-[16px] sm:text-[14px] text-[var(--text-primary)] placeholder:text-[var(--text-muted)] outline-none border-0"
          />
          <kbd class="hidden sm:inline-flex px-1.5 py-0.5 rounded bg-[var(--bg-surface-2)] border border-[var(--border-subtle)] text-[10.5px] font-mono text-[var(--text-muted)]">ESC</kbd>
          <DfButton variant="ghost" size="icon" class="sm:hidden h-8 w-8" :aria-label="t('close')" @click="emit('close')">
            <X class="h-4 w-4" aria-hidden="true" />
          </DfButton>
        </div>

        <div class="flex-1 min-h-0 max-h-[min(380px,calc(100dvh-6rem))] overflow-y-auto p-2 space-y-3">
          <section v-if="navEntries.length" class="space-y-0.5">
            <p class="px-3 pt-1 pb-1 text-[10.5px] font-semibold uppercase tracking-[0.14em] text-[var(--text-muted)]">
              {{ t('appCmdPaletteGroupPages') }}
            </p>
            <button
              v-for="(item, idx) in navEntries"
              :key="item.id"
              type="button"
              class="w-full flex items-center justify-start gap-3 h-9 px-3 rounded-lg text-left text-[13px] transition-colors cursor-pointer"
              :class="idx === activeIdx
                ? 'bg-[var(--bg-surface-2)] text-[var(--text-primary)]'
                : 'text-[var(--text-secondary)] hover:bg-[var(--bg-hover)]'"
              @mouseenter="activeIdx = idx"
              @click="select(item)"
            >
              <span class="h-6 w-6 rounded-md bg-[var(--bg-surface-2)] border border-[var(--border-subtle)] grid place-items-center shrink-0">
                <component :is="item.icon" class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
              </span>
              <span class="flex-1 truncate font-medium">{{ item.label }}</span>
              <span v-if="item.meta" class="text-[11px] text-[var(--text-muted)] truncate max-w-[140px]">{{ item.meta }}</span>
            </button>
          </section>

          <section v-if="gameEntries.length" class="space-y-0.5">
            <p class="px-3 pt-1 pb-1 text-[10.5px] font-semibold uppercase tracking-[0.14em] text-[var(--text-muted)]">
              {{ t('appCmdPaletteGroupSaves') }}
            </p>
            <button
              v-for="(item, idx) in gameEntries"
              :key="item.id"
              type="button"
              class="w-full flex items-center justify-start gap-3 h-9 px-3 rounded-lg text-left text-[13px] transition-colors cursor-pointer"
              :class="navEntries.length + idx === activeIdx
                ? 'bg-[var(--bg-surface-2)] text-[var(--text-primary)]'
                : 'text-[var(--text-secondary)] hover:bg-[var(--bg-hover)]'"
              @mouseenter="activeIdx = navEntries.length + idx"
              @click="select(item)"
            >
              <span class="h-6 w-6 rounded-md bg-[var(--bg-surface-2)] border border-[var(--border-subtle)] grid place-items-center shrink-0">
                <component :is="item.icon" class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
              </span>
              <span class="flex-1 truncate font-medium">{{ item.label }}</span>
              <span v-if="item.meta" class="text-[11px] text-[var(--text-muted)] truncate max-w-[140px]">{{ item.meta }}</span>
            </button>
          </section>

          <p v-if="!entries.length" class="py-8 text-center text-xs text-[var(--text-muted)]">
            {{ t('appCmdPaletteEmpty') }}
          </p>
        </div>
      </DialogContent>
    </DialogPortal>
  </DialogRoot>
</template>
