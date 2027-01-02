<script setup lang="ts">
import { computed, ref } from 'vue'
import {
  AlertTriangle,
  ArrowLeft,
  Compass,
  HelpCircle,
  ImagePlus,
  Maximize2,
  MessageSquare,
  Minimize2,
  Moon,
  PanelLeft,
  PanelRight,
  Smartphone,
  Sparkles,
  Square,
  Sun,
  Volume2,
  VolumeX,
} from 'lucide-vue-next'
import DfBadge from '@/components/ui/DfBadge.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfMoreMenu from '@/components/ui/DfMoreMenu.vue'
import type { DfMoreMenuItem } from '@/components/ui/moreMenu'
import PlaybookGuideModal from '@/components/common/PlaybookGuideModal.vue'
import PlayPageGuide from './PlayPageGuide.vue'
import PortraitImage from '@/components/PortraitImage.vue'
import type { GameDetail, PlayerSeat } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'

const props = defineProps<{
  game: GameDetail | null
  gameKey: string
  players: PlayerSeat[]
  ruleDisplayName: string
  sceneBackdropUrl: string
  mode: string
  boardOpen: boolean
  stageOpen?: boolean
  phoneUnread?: number
  cinemaMode: boolean
  dockSide: 'left' | 'right'
  isGm: boolean
  accessClosed: boolean
  sseDisconnected: boolean
  speakingKey?: string
  autoSpeak?: boolean
  unreadTableTalk?: number
}>()

const emit = defineEmits<{
  back: []
  'toggle-board': []
  'toggle-stage': []
  'open-phone': []
  'open-portraits': []
  'toggle-cinema': []
  'toggle-dock': []
  'toggle-theme': []
  'toggle-auto-speak': []
  'stop-audio': []
  'open-table-talk': []
  'open-mobile-drawer': []
  reconnect: []
  'force-advance': []
}>()

const { t } = useAppLocale()
const playbookOpen = ref(false)

const showPhoneEntry = computed(() => Boolean(props.game?.default_stage_view || (props.phoneUnread && props.phoneUnread > 0)))

const mobileMoreItems = computed<DfMoreMenuItem[]>(() => [
  {
    id: 'stage-view',
    label: props.stageOpen ? t('playToggleBubbleView') : t('playToggleStageView'),
    icon: Sparkles,
    iconClass: props.stageOpen ? 'text-[var(--accent-strong)]' : '',
    onSelect: () => emit('toggle-stage'),
  },
  ...(showPhoneEntry.value
    ? [{
        id: 'social-phone',
        label: t('playOpenSocialPhone'),
        icon: Smartphone,
        onSelect: () => emit('open-phone'),
      }]
    : []),
  ...(props.stageOpen
    ? [{
        id: 'portrait-studio',
        label: t('playOpenPortraitStudio'),
        icon: ImagePlus,
        onSelect: () => emit('open-portraits'),
      }]
    : []),
  {
    id: 'auto-speak',
    label: t('ttsAutoSpeak'),
    icon: props.autoSpeak ? Volume2 : VolumeX,
    iconClass: props.autoSpeak ? 'text-[var(--accent-strong)]' : 'text-[var(--text-muted)]',
    onSelect: () => emit('toggle-auto-speak'),
  },
  {
    id: 'cinema-mode',
    label: t('cinemaMode'),
    icon: props.cinemaMode ? Minimize2 : Maximize2,
    iconClass: props.cinemaMode ? 'text-[var(--accent-strong)]' : '',
    onSelect: () => emit('toggle-cinema'),
  },
  {
    id: 'playbook',
    label: t('playbookTitle'),
    icon: HelpCircle,
    onSelect: () => { playbookOpen.value = true },
  },
  {
    id: 'theme',
    label: props.mode === 'dark' ? t('lightMode') : t('darkMode'),
    icon: props.mode === 'dark' ? Sun : Moon,
    onSelect: () => emit('toggle-theme'),
  },
])
</script>

<template>
  <!-- Play Header -->
  <header data-guide-target="play-header" class="relative z-10 min-h-[54px] shrink-0 px-3 md:px-5 pt-[env(safe-area-inset-top)] border-b border-[var(--border-subtle)] bg-[var(--glass-bg-strong)] backdrop-blur-xl flex items-center justify-between gap-2 sm:gap-3">
    <div class="flex items-center gap-2 sm:gap-3 min-w-0 flex-1 py-1.5">
      <DfButton size="icon" variant="outline" class="shrink-0" :title="t('back')" :aria-label="t('back')" @click="emit('back')">
        <ArrowLeft class="h-4 w-4" />
      </DfButton>
      <DfButton
        v-if="game && !cinemaMode"
        size="icon"
        variant="outline"
        class="md:hidden relative shrink-0"
        data-testid="play-mobile-drawer-trigger"
        :title="t('playRailAriaLabel')"
        :aria-label="t('playRailAriaLabel')"
        @click="emit('open-mobile-drawer')"
      >
        <PanelLeft class="h-4 w-4" />
        <span v-if="unreadTableTalk && unreadTableTalk > 0" class="absolute top-1.5 right-1.5 h-2 w-2 rounded-full bg-[var(--danger)]" />
      </DfButton>
      <div class="min-w-0 flex-1">
        <h1 class="df-display text-[17px] font-bold text-[var(--text-primary)] truncate leading-tight">{{ game?.world_name || gameKey || t('navPlay') }}</h1>
        <p v-if="game" class="text-[11px] text-[var(--text-muted)] truncate">{{ ruleDisplayName }} · {{ t('roundLabel', { round: game.round_number || 1 }) }}</p>
      </div>
    </div>

    <div v-if="game?.table_surface?.turn_strip?.length" class="hidden lg:flex items-center gap-1.5 px-2 shrink-0">
      <span
        v-for="item in game.table_surface.turn_strip.slice(0, 8)"
        :key="item.id"
        :title="item.name"
        class="h-7 pl-1 pr-2.5 rounded-full border text-[11px] font-medium inline-flex items-center gap-1.5"
        :class="item.state === 'active'
          ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)] text-[var(--accent-strong)]'
          : item.state === 'submitted'
            ? 'border-[var(--success)]/50 bg-[var(--success-soft)] text-[var(--success)]'
            : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-muted)]'"
      >
        <PortraitImage :portrait="players.find(p => p.user_id === item.id || p.character_name === item.name)?.character_sheet?.portrait" :rule-id="game?.rule_id" :seed="item.id || item.name" :name="item.name" :size="20" class="shrink-0" />
        <span class="truncate max-w-[76px]">{{ item.name }}</span>
      </span>
    </div>

    <div class="flex items-center gap-1.5 shrink-0 py-1.5">
      <DfButton
        v-if="speakingKey"
        size="xs"
        variant="outline"
        class="!border-[var(--accent-border)] !bg-[var(--accent-soft)] !text-[var(--accent-strong)]"
        :title="t('stopSpeaking')"
        :aria-label="t('stopSpeaking')"
        @click="emit('stop-audio')"
      >
        <Square class="h-3 w-3 fill-current" />
        <span class="hidden sm:inline">{{ t('stopSpeaking') }}</span>
      </DfButton>
      <DfButton
        size="icon"
        variant="ghost"
        class="hidden sm:inline-flex"
        :title="t('ttsAutoSpeak')"
        :aria-label="t('ttsAutoSpeak')"
        :aria-pressed="Boolean(autoSpeak)"
        @click="emit('toggle-auto-speak')"
      >
        <Volume2 v-if="autoSpeak" class="h-4 w-4 text-[var(--accent-strong)]" />
        <VolumeX v-else class="h-4 w-4 text-[var(--text-muted)]" />
      </DfButton>
      <DfButton
        size="xs"
        :variant="unreadTableTalk ? 'accent-soft' : 'outline'"
        class="relative"
        :title="t('tabTableTalk')"
        :aria-label="t('tabTableTalk')"
        @click="emit('open-table-talk')"
      >
        <MessageSquare class="h-3.5 w-3.5" />
        <span class="hidden sm:inline">{{ t('tabTableTalk') }}</span>
        <span
          v-if="unreadTableTalk && unreadTableTalk > 0"
          class="ml-0.5 px-1.5 py-0.2 rounded-full bg-[var(--danger)] text-white text-[10px] font-bold leading-tight"
        >
          {{ unreadTableTalk > 9 ? '9+' : unreadTableTalk }}
        </span>
      </DfButton>
      <DfButton
        v-if="game"
        size="xs"
        :variant="stageOpen ? 'primary' : 'outline'"
        class="hidden sm:inline-flex"
        data-testid="play-toggle-stage-btn"
        :title="stageOpen ? t('playToggleBubbleView') : t('playToggleStageView')"
        :aria-label="stageOpen ? t('playToggleBubbleView') : t('playToggleStageView')"
        :aria-pressed="Boolean(stageOpen)"
        @click="emit('toggle-stage')"
      >
        <Sparkles class="h-3.5 w-3.5" aria-hidden="true" />
        <span class="hidden md:inline">{{ stageOpen ? t('playToggleBubbleView') : t('playToggleStageView') }}</span>
      </DfButton>
      <DfButton
        v-if="game && showPhoneEntry"
        size="xs"
        variant="outline"
        class="hidden sm:inline-flex relative"
        data-testid="play-open-phone-btn"
        :title="t('playOpenSocialPhone')"
        :aria-label="t('playOpenSocialPhone')"
        @click="emit('open-phone')"
      >
        <Smartphone class="h-3.5 w-3.5" aria-hidden="true" />
        <span class="hidden xl:inline">{{ t('playOpenSocialPhone') }}</span>
        <DfBadge v-if="phoneUnread && phoneUnread > 0" variant="danger" size="sm" data-testid="play-phone-unread-badge">
          {{ phoneUnread > 9 ? '9+' : phoneUnread }}
        </DfBadge>
      </DfButton>
      <DfButton
        v-if="game && stageOpen"
        size="icon"
        variant="ghost"
        class="hidden sm:inline-flex"
        data-testid="play-open-portraits-btn"
        :title="t('playOpenPortraitStudio')"
        :aria-label="t('playOpenPortraitStudio')"
        @click="emit('open-portraits')"
      >
        <ImagePlus class="h-4 w-4" aria-hidden="true" />
      </DfButton>
      <DfButton data-guide-target="play-board-toggle" size="xs" :variant="boardOpen ? 'primary' : 'outline'" :title="t('tacticalBoard')" :aria-label="t('tacticalBoard')" @click="emit('toggle-board')">
        <Compass class="h-3.5 w-3.5" />
        <span class="hidden sm:inline">{{ t('tacticalBoard') }}</span>
      </DfButton>
      <DfButton
        size="icon"
        variant="ghost"
        class="hidden sm:inline-flex"
        :title="t('cinemaMode')"
        :aria-label="t('cinemaMode')"
        @click="emit('toggle-cinema')"
      >
        <Minimize2 v-if="cinemaMode" class="h-4 w-4 text-[var(--accent-strong)]" />
        <Maximize2 v-else class="h-4 w-4" />
      </DfButton>
      <DfButton
        v-if="!cinemaMode"
        size="icon"
        variant="ghost"
        class="hidden md:inline-flex"
        :title="t('mirrorDock')"
        :aria-label="t('mirrorDock')"
        @click="emit('toggle-dock')"
      >
        <PanelRight v-if="dockSide === 'left'" class="h-4 w-4" />
        <PanelLeft v-else class="h-4 w-4" />
      </DfButton>
      <DfButton size="icon" variant="ghost" class="hidden sm:inline-flex" data-guide-target="help-button" :title="t('playbookTitle')" :aria-label="t('playbookTitle')" @click="playbookOpen = true">
        <HelpCircle class="h-4 w-4" />
      </DfButton>
      <DfButton
        size="icon"
        variant="ghost"
        class="hidden sm:inline-flex"
        :title="mode === 'dark' ? t('lightMode') : t('darkMode')"
        :aria-label="mode === 'dark' ? t('lightMode') : t('darkMode')"
        @click="emit('toggle-theme')"
      >
        <Sun v-if="mode === 'dark'" class="h-4 w-4" />
        <Moon v-else class="h-4 w-4" />
      </DfButton>
      <div class="sm:hidden">
        <DfMoreMenu :items="mobileMoreItems" icon-only size="xs" variant="ghost" :label="t('moreActions')" />
      </div>
    </div>
  </header>
  <PlayPageGuide v-if="game" />

  <!-- Atmospheric Scene Banner with Reconnect Now & Active Judgment Force-Advance -->
  <div
    v-if="game && !cinemaMode && !boardOpen"
    class="relative z-10 min-h-11 shrink-0 px-4 md:px-5 py-1.5 border-b border-[var(--border-subtle)] overflow-hidden flex flex-wrap items-center justify-between gap-2"
    :class="mode === 'dark' ? 'df-on-media' : 'bg-[var(--glass-bg)]'"
  >
    <div v-if="mode === 'dark'" class="pointer-events-none absolute inset-0 bg-cover bg-center opacity-35" :style="{ backgroundImage: `url('${sceneBackdropUrl}')` }" />
    <div v-if="mode === 'dark'" class="pointer-events-none absolute inset-0" style="background: var(--play-header-scrim);" />
    <div class="relative z-10 flex items-center gap-2.5 min-w-0 flex-1 overflow-hidden">
      <span class="text-[10.5px] font-bold uppercase tracking-wider text-[var(--accent-strong)] shrink-0">{{ t('currentScene') }}</span>
      <span class="text-xs truncate min-w-0 flex-1" :class="mode === 'dark' ? 'text-slate-200' : 'text-[var(--text-primary)]'">{{ game.scene || game.world_name }}</span>
    </div>
    <div class="relative z-10 flex items-center gap-2 shrink-0">
      <span v-if="accessClosed" class="px-2.5 py-0.5 rounded-full text-[10.5px] bg-[var(--danger-soft)] border border-[var(--danger)]/45 text-[var(--danger)]">
        {{ t('playerAccessClosedNotice') }}
      </span>
      <span v-else-if="sseDisconnected" class="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[10.5px] bg-[var(--warning-soft)] border border-[var(--warning)]/45 text-[var(--warning)]">
        <span>{{ t('sseReconnecting') }}</span>
        <button type="button" class="underline font-semibold cursor-pointer" @click="emit('reconnect')">{{ t('reconnectNow') }}</button>
      </span>
      <button
        v-if="isGm && game.state === 'active_judgment' && !game.pending_player_roll"
        type="button"
        class="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[10.5px] font-semibold bg-[var(--warning-soft)] border border-[var(--warning)]/50 text-[var(--warning)] hover:brightness-110 cursor-pointer"
        @click="emit('force-advance')"
      >
        <AlertTriangle class="h-3 w-3" />
        <span>{{ t('forceAdvance') }}</span>
      </button>
      <span class="px-2 py-0.5 rounded-full text-[10.5px] font-mono whitespace-nowrap bg-[var(--bg-surface-2)]/85 border border-[var(--border-subtle)] text-[var(--text-secondary)]">
        {{ t('roundLabel', { round: game.round_number || 1 }) }}
      </span>
    </div>
  </div>
  <PlaybookGuideModal :open="playbookOpen" @close="playbookOpen = false" />
</template>
