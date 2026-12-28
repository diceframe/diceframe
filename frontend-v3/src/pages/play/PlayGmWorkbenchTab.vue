<script setup lang="ts">
import { ref } from 'vue'
import {
  AlertTriangle, BookMarked, BookOpen, Bot, Brain, Coins, Dices, FastForward, Image,
  KeyRound, Layers, RotateCcw, ScrollText, Settings2, Share2, Sparkles,
  UserCircle2, Users, Wrench,
} from 'lucide-vue-next'
import PlayGmCommandForm from './PlayGmCommandForm.vue'
import type { GameDetail, PlayerSeat } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import PlayAiSeatsModal from './PlayAiSeatsModal.vue'
import PlayBotBindModal from './PlayBotBindModal.vue'

defineProps<{
  game: GameDetail
  gameKey: string
  players: PlayerSeat[]
  busy?: boolean
}>()

const emit = defineEmits<{
  'force-advance': []
  'open-workbench': []
  'open-payment': []
  'toggle-pause': []
  'advance-round': []
  'rollback-round': []
  'open-manual-rolls': []
  'open-recap': []
  'open-storyboard': []
  'open-story-portraits': []
  'open-lorebook-select': []
  'open-invite': []
  'open-room-password': []
  'open-preferences': []
  'open-memory': []
  'open-lorebook': []
  'open-characters': []
  refresh: []
  'gm-command-ran': []
}>()

const { t } = useAppLocale()
const aiSeatsOpen = ref(false)
const botBindOpen = ref(false)
</script>

<template>
  <div class="space-y-4 text-xs" data-testid="play-gm-workbench-tab">
    <div class="flex items-center justify-between gap-2 pb-2 border-b border-[var(--border-subtle)]">
      <span class="inline-flex items-center gap-1.5 font-semibold text-[var(--accent-strong)]">
        <Wrench class="h-3.5 w-3.5" />
        <span>{{ t('gmWorkbench') }}</span>
      </span>
      <span class="px-2 py-0.5 rounded-full bg-[var(--bg-surface-2)] font-mono text-[10px] text-[var(--text-muted)]">
        {{ game.state || 'active' }}
      </span>
    </div>

    <!-- Alert: Active Judgment Stuck -->
    <button
      v-if="game.state === 'active_judgment'"
      type="button"
      :disabled="busy"
      class="w-full h-9 px-3 rounded-xl border border-[var(--warning)]/60 bg-[var(--warning-soft)] text-xs font-semibold text-[var(--warning)] flex items-center justify-center gap-2 hover:brightness-110 cursor-pointer"
      @click="emit('force-advance')"
    >
      <AlertTriangle class="h-3.5 w-3.5" />
      <span>{{ t('forceAdvance') }}</span>
    </button>

    <!-- Group 1: Core Round & Table Control -->
    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/45 p-3 space-y-2">
      <div class="text-[10.5px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
        {{ t('gmGroupCoreControl') }}
      </div>
      <button
        type="button"
        class="w-full h-9 px-3 rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)] text-xs font-semibold text-[var(--accent-strong)] flex items-center justify-center gap-2 hover:brightness-110 cursor-pointer"
        @click="emit('open-workbench')"
      >
        <Layers class="h-3.5 w-3.5" />
        <span>{{ t('playDeepWorkbench') }}</span>
      </button>
      <button
        type="button"
        data-testid="gm-quick-payment-btn"
        class="w-full h-9 px-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 text-xs font-semibold text-[var(--text-primary)] flex items-center justify-center gap-2 hover:border-[var(--accent-border)] cursor-pointer"
        @click="emit('open-payment')"
      >
        <Coins class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
        <span>{{ t('createPaymentProposal') }}</span>
      </button>
      <button
        type="button"
        class="w-full h-9 px-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 text-xs font-semibold text-[var(--text-primary)] flex items-center justify-center gap-2 hover:border-[var(--accent-border)] cursor-pointer"
        @click="aiSeatsOpen = true"
      >
        <Bot class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
        <span>{{ t('aiSeat_title') }}</span>
      </button>
      <div class="grid grid-cols-3 gap-1.5">
        <button
          type="button"
          :disabled="busy"
          class="h-12 px-1.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] hover:border-[var(--accent-border)] flex flex-col items-center justify-center gap-1 cursor-pointer disabled:opacity-50"
          @click="emit('toggle-pause')"
        >
          <Sparkles class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
          <span class="text-[10.5px] truncate max-w-full">{{ game.state === 'paused' ? t('gmResumeGame') : t('pause') }}</span>
        </button>
        <button
          type="button"
          :disabled="busy"
          class="h-12 px-1.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] hover:border-[var(--accent-border)] flex flex-col items-center justify-center gap-1 cursor-pointer disabled:opacity-50"
          @click="emit('advance-round')"
        >
          <FastForward class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
          <span class="text-[10.5px] truncate max-w-full">{{ t('advanceRound') }}</span>
        </button>
        <button
          type="button"
          :disabled="busy"
          class="h-12 px-1.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] hover:border-[var(--warning)]/60 flex flex-col items-center justify-center gap-1 cursor-pointer disabled:opacity-50"
          @click="emit('rollback-round')"
        >
          <RotateCcw class="h-3.5 w-3.5 text-[var(--warning)]" />
          <span class="text-[10.5px] truncate max-w-full">{{ t('rollbackRound') }}</span>
        </button>
      </div>
    </section>

    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/45 p-3 space-y-2">
      <div class="text-[10.5px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
        {{ t('gmGroupHostCommand') }}
      </div>
      <PlayGmCommandForm :game-key="gameKey" :disabled="busy" @ran="emit('gm-command-ran')" />
    </section>

    <!-- Group 2: Checks & Narrative Visuals -->
    <section class="space-y-1.5">
      <div class="text-[10.5px] font-semibold uppercase tracking-wider text-[var(--text-muted)] px-0.5">
        {{ t('gmGroupNarrativeTools') }}
      </div>
      <div class="grid grid-cols-2 gap-1.5">
        <button type="button" class="h-10 px-2.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 hover:border-[var(--accent-border)] flex items-center gap-2 text-left cursor-pointer" @click="emit('open-manual-rolls')">
          <Dices class="h-3.5 w-3.5 text-[var(--accent-strong)] shrink-0" />
          <span class="truncate font-medium text-[var(--text-primary)]">{{ t('manualRollsTitle') }}</span>
        </button>
        <button type="button" class="h-10 px-2.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 hover:border-[var(--accent-border)] flex items-center gap-2 text-left cursor-pointer" @click="emit('open-recap')">
          <ScrollText class="h-3.5 w-3.5 text-[var(--accent-strong)] shrink-0" />
          <span class="truncate font-medium text-[var(--text-primary)]">{{ t('storyRecap') }}</span>
        </button>
        <button type="button" class="h-10 px-2.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 hover:border-[var(--accent-border)] flex items-center gap-2 text-left cursor-pointer" @click="emit('open-storyboard')">
          <Image class="h-3.5 w-3.5 text-[var(--accent-strong)] shrink-0" />
          <span class="truncate font-medium text-[var(--text-primary)]">{{ t('generateRoundIllustration') }}</span>
        </button>
        <button type="button" class="h-10 px-2.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 hover:border-[var(--accent-border)] flex items-center gap-2 text-left cursor-pointer" @click="emit('open-story-portraits')">
          <UserCircle2 class="h-3.5 w-3.5 text-[var(--accent-strong)] shrink-0" />
          <span class="truncate font-medium text-[var(--text-primary)]">{{ t('storyPortraits') }}</span>
        </button>
      </div>
    </section>

    <!-- Group 3: Room, Multiplayer & Lore -->
    <section class="space-y-1.5">
      <div class="text-[10.5px] font-semibold uppercase tracking-wider text-[var(--text-muted)] px-0.5">
        {{ t('gmGroupRoomSettings') }}
      </div>
      <div class="grid grid-cols-2 gap-1.5">
        <button type="button" class="h-10 px-2.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 hover:border-[var(--accent-border)] flex items-center gap-2 text-left cursor-pointer" @click="emit('open-invite')">
          <Share2 class="h-3.5 w-3.5 text-[var(--info)] shrink-0" />
          <span class="truncate font-medium text-[var(--text-primary)]">{{ t('multiplayerInvite') }}</span>
        </button>
        <button type="button" class="h-10 px-2.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 hover:border-[var(--accent-border)] flex items-center gap-2 text-left cursor-pointer" @click="emit('open-room-password')">
          <KeyRound class="h-3.5 w-3.5 text-[var(--info)] shrink-0" />
          <span class="truncate font-medium text-[var(--text-primary)]">{{ t('roomPassword') }}</span>
        </button>
        <button type="button" class="h-10 px-2.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 hover:border-[var(--accent-border)] flex items-center gap-2 text-left cursor-pointer" @click="emit('open-lorebook-select')">
          <BookOpen class="h-3.5 w-3.5 text-[var(--accent-strong)] shrink-0" />
          <span class="truncate font-medium text-[var(--text-primary)]">{{ t('lorebookSelectTitle') }}</span>
        </button>
        <button type="button" class="h-10 px-2.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 hover:border-[var(--accent-border)] flex items-center gap-2 text-left cursor-pointer" @click="emit('open-preferences')">
          <Settings2 class="h-3.5 w-3.5 text-[var(--accent-strong)] shrink-0" />
          <span class="truncate font-medium text-[var(--text-primary)]">{{ t('tabSessionPrefs') }}</span>
        </button>
        <button type="button" class="h-10 px-2.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 hover:border-[var(--accent-border)] flex items-center gap-2 text-left cursor-pointer" @click="botBindOpen = true">
          <Bot class="h-3.5 w-3.5 text-[var(--info)] shrink-0" />
          <span class="truncate font-medium text-[var(--text-primary)]">{{ t('botBind') }}</span>
        </button>
      </div>
    </section>

    <!-- Group 4: Quick Vault Shortcuts -->
    <section class="pt-2 border-t border-[var(--border-subtle)] space-y-1.5">
      <div class="text-[10.5px] font-semibold uppercase tracking-wider text-[var(--text-muted)] px-0.5">
        {{ t('gmGroupVaultShortcuts') }}
      </div>
      <div class="flex flex-wrap gap-1.5">
        <button type="button" class="h-8 px-2.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[11px] text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:border-[var(--accent-border)] inline-flex items-center gap-1.5 cursor-pointer" @click="emit('open-memory')">
          <Brain class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
          <span>{{ t('memoryVault') }}</span>
        </button>
        <button type="button" class="h-8 px-2.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[11px] text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:border-[var(--accent-border)] inline-flex items-center gap-1.5 cursor-pointer" @click="emit('open-lorebook')">
          <BookMarked class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
          <span>{{ t('lorebook') }}</span>
        </button>
        <button type="button" class="h-8 px-2.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[11px] text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:border-[var(--accent-border)] inline-flex items-center gap-1.5 cursor-pointer" @click="emit('open-characters')">
          <Users class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
          <span>{{ t('navCharacters') }}</span>
        </button>
      </div>
    </section>

    <PlayAiSeatsModal
      :open="aiSeatsOpen"
      :game-key="gameKey"
      :players="players"
      @close="aiSeatsOpen = false"
      @changed="emit('refresh')"
    />
    <PlayBotBindModal :open="botBindOpen" :game-key="gameKey" @close="botBindOpen = false" />
  </div>
</template>
