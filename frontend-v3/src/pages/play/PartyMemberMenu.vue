<script setup lang="ts">
import { computed } from 'vue'
import { Bot, Link2, MoreHorizontal, PauseCircle, Pencil, PlayCircle, User, UserX } from 'lucide-vue-next'
import DfMoreMenu from '@/components/ui/DfMoreMenu.vue'
import type { DfMoreMenuItem } from '@/components/ui/moreMenu'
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

const isGmSeat = computed(() => Boolean(props.gmUid && props.player.user_id === props.gmUid))
const isAi = computed(() => props.player.control?.mode === 'ai')
const canKick = computed(() =>
  props.memberCount > 1
  && props.player.user_id !== props.currentUserId
  && props.player.user_id !== props.gmUid,
)

const items = computed<DfMoreMenuItem[]>(() => {
  const list: DfMoreMenuItem[] = []
  if (!isGmSeat.value) {
    list.push({
      id: 'copy-link',
      label: t('controlLink'),
      icon: Link2,
      iconClass: 'text-[var(--accent-strong)]',
      disabled: props.busy,
      onSelect: () => emit('copy-link', props.player.user_id),
    })
  }
  list.push({
    id: 'edit',
    label: t('edit'),
    icon: Pencil,
    iconClass: 'text-[var(--accent-strong)]',
    disabled: props.busy,
    onSelect: () => emit('edit', props.player),
  })
  if (props.player.user_id !== props.currentUserId) {
    list.push({
      id: 'away',
      label: props.away ? t('resume') : t('away'),
      icon: props.away ? PlayCircle : PauseCircle,
      iconClass: props.away ? 'text-[var(--success)]' : 'text-[var(--warning)]',
      disabled: props.busy,
      onSelect: () => emit('set-away', props.player.user_id, !props.away),
    })
  }
  if (isAi.value && !props.player.control?.temporary) {
    list.push({
      id: 'control-human',
      label: t('controlStopAi'),
      icon: User,
      iconClass: 'text-[var(--info)]',
      disabled: props.busy,
      onSelect: () => emit('set-control', props.player.user_id, 'human'),
    })
  } else if (!isAi.value) {
    list.push({
      id: 'control-ai',
      label: t('controlSetAi'),
      icon: Bot,
      iconClass: 'text-[var(--info)]',
      disabled: props.busy,
      onSelect: () => emit('set-control', props.player.user_id, 'ai'),
    })
  }
  if (canKick.value) {
    list.push({
      id: 'kick',
      label: t('kick'),
      icon: UserX,
      danger: true,
      dividerBefore: true,
      disabled: props.busy,
      onSelect: () => emit('kick', props.player.user_id),
    })
  }
  return list
})
</script>

<template>
  <DfMoreMenu v-if="isGm" :items="items" width="w-44">
    <template #trigger>
      <button
        type="button"
        class="h-7 w-7 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] grid place-items-center text-[var(--text-muted)] hover:border-[var(--accent-border)] hover:text-[var(--accent-strong)] cursor-pointer disabled:opacity-50"
        :disabled="busy"
        :title="t('memberActionsTitle')"
        :aria-label="t('memberActionsTitle')"
        data-testid="party-member-menu"
      >
        <MoreHorizontal class="h-3.5 w-3.5" />
      </button>
    </template>
  </DfMoreMenu>
</template>
