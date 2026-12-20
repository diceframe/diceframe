<script setup lang="ts">
import { computed, ref } from 'vue'
import { Bot, Link2, MoreHorizontal, PauseCircle, Pencil, PlayCircle, User, UserX } from 'lucide-vue-next'
import DfPopover from '@/components/ui/DfPopover.vue'
import type { PlayerSeat } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'

const props = defineProps<{
  player: PlayerSeat
  isGm: boolean
  currentUserId?: string
  gmUid?: string
  memberCount: number
  away?: boolean
  busy?: boolean
}>()

const emit = defineEmits<{
  'copy-link': [uid: string]
  edit: [player: PlayerSeat]
  'set-away': [uid: string, away: boolean]
  'set-control': [uid: string, mode: 'ai' | 'human']
  kick: [uid: string]
}>()

const { t } = useAppLocale()
const open = ref(false)

const isGmSeat = computed(() => Boolean(props.gmUid && props.player.user_id === props.gmUid))
const isAi = computed(() => props.player.control?.mode === 'ai')
const canKick = computed(() =>
  props.memberCount > 1
  && props.player.user_id !== props.currentUserId
  && props.player.user_id !== props.gmUid,
)

function pick(fn: () => void) {
  open.value = false
  if (!props.isGm || props.busy) return
  fn()
}
</script>

<template>
  <DfPopover v-if="isGm" v-model:open="open" side="bottom" align="end" content-class="w-44 p-1 space-y-0.5">
    <template #trigger>
      <button
        type="button"
        class="h-7 w-7 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] grid place-items-center text-[var(--text-muted)] hover:border-[var(--accent-border)] hover:text-[var(--accent-strong)] cursor-pointer disabled:opacity-50"
        :disabled="busy"
        :title="t('memberActionsTitle')"
        data-testid="party-member-menu"
      >
        <MoreHorizontal class="h-3.5 w-3.5" />
      </button>
    </template>

    <button
      v-if="!isGmSeat"
      type="button"
      class="w-full h-8 px-2.5 rounded-lg flex items-center gap-2 text-xs text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] cursor-pointer"
      @click="pick(() => emit('copy-link', player.user_id))"
    >
      <Link2 class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
      <span>{{ t('controlLink') }}</span>
    </button>

    <button
      type="button"
      class="w-full h-8 px-2.5 rounded-lg flex items-center gap-2 text-xs text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] cursor-pointer"
      @click="pick(() => emit('edit', player))"
    >
      <Pencil class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
      <span>{{ t('edit') }}</span>
    </button>

    <button
      v-if="player.user_id !== currentUserId"
      type="button"
      class="w-full h-8 px-2.5 rounded-lg flex items-center gap-2 text-xs text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] cursor-pointer"
      @click="pick(() => emit('set-away', player.user_id, !away))"
    >
      <PlayCircle v-if="away" class="h-3.5 w-3.5 text-[var(--success)]" />
      <PauseCircle v-else class="h-3.5 w-3.5 text-[var(--warning)]" />
      <span>{{ away ? t('resume') : t('away') }}</span>
    </button>

    <button
      v-if="isAi && !player.control?.temporary"
      type="button"
      class="w-full h-8 px-2.5 rounded-lg flex items-center gap-2 text-xs text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] cursor-pointer"
      @click="pick(() => emit('set-control', player.user_id, 'human'))"
    >
      <User class="h-3.5 w-3.5 text-[var(--info)]" />
      <span>{{ t('controlStopAi') }}</span>
    </button>
    <button
      v-else-if="!isAi"
      type="button"
      class="w-full h-8 px-2.5 rounded-lg flex items-center gap-2 text-xs text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] cursor-pointer"
      @click="pick(() => emit('set-control', player.user_id, 'ai'))"
    >
      <Bot class="h-3.5 w-3.5 text-[var(--info)]" />
      <span>{{ t('controlSetAi') }}</span>
    </button>

    <div v-if="canKick" class="my-1 border-t border-[var(--border-subtle)]" />
    <button
      v-if="canKick"
      type="button"
      class="w-full h-8 px-2.5 rounded-lg flex items-center gap-2 text-xs text-[var(--danger)] hover:bg-[var(--danger-soft)] cursor-pointer"
      @click="pick(() => emit('kick', player.user_id))"
    >
      <UserX class="h-3.5 w-3.5" />
      <span>{{ t('kick') }}</span>
    </button>
  </DfPopover>
</template>
