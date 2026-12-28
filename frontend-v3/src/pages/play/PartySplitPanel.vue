<script setup lang="ts">
import { computed, toRef } from 'vue'
import { Clock, Send } from 'lucide-vue-next'
import type { PlayViewerQuery } from '@/api/modules/games'
import type { PlayerSeat } from '@/api/types'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import { usePartySplits } from '@/features/play/usePartySplits'
import { useAppLocale } from '@/lib/i18n'

const props = withDefaults(defineProps<{
  gameKey: string
  players: PlayerSeat[]
  activeUserId?: string
  viewerQuery?: PlayViewerQuery
  refreshVersion?: number
  readonly?: boolean
}>(), {
  readonly: false,
})

const { t } = useAppLocale()
const {
  splitActive,
  groups,
  messages,
  draftText,
  recipientUid,
  busy,
  sendRemoteMessage,
} = usePartySplits({
  gameKey: toRef(props, 'gameKey'),
  activeUserId: toRef(props, 'activeUserId'),
  viewerQuery: toRef(props, 'viewerQuery'),
  refreshVersion: toRef(props, 'refreshVersion'),
})

const groupList = computed(() => Object.values(groups.value))
const isSeated = computed(() => Boolean(
  props.activeUserId && props.players.some(p => p.user_id && p.user_id === props.activeUserId),
))
const recipientOptions = computed(() => [
  { value: '', label: t('partySplitPickRecipient'), disabled: true },
  ...props.players
    .filter(p => p.user_id && p.user_id !== props.activeUserId)
    .map(p => ({ value: p.user_id, label: p.character_name || p.user_id })),
])

function formatClock(minutes: number): string {
  const m = Math.max(0, Math.floor(minutes))
  const hh = String(Math.floor(m / 60) % 24).padStart(2, '0')
  const mm = String(m % 60).padStart(2, '0')
  return `${hh}:${mm}`
}
</script>

<template>
  <!-- 04-UX.md UX-01: Render nothing unless party is split or seat has remote messages. -->
  <section
    v-if="splitActive || messages.length"
    class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 overflow-hidden text-xs"
    data-testid="party-split-panel"
  >
    <div class="px-3 py-2 border-b border-[var(--border-subtle)] flex items-center justify-between gap-2">
      <span class="inline-flex items-center gap-1.5 font-semibold text-[var(--text-primary)]">
        <Clock class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
        <span>{{ t('partySplitTitle') }}</span>
      </span>
      <span v-if="groupList.length" class="font-mono text-[11px] text-[var(--text-muted)]">
        {{ formatClock(groupList[0]!.clock_minute) }}
      </span>
    </div>

    <div class="p-2.5 space-y-2">
      <div
        v-for="grp in groupList"
        :key="grp.group_id"
        class="rounded-lg bg-[var(--bg-canvas)]/70 px-2.5 py-1.5 flex items-center justify-between gap-2"
        :data-testid="`party-subgroup-${grp.group_id}`"
      >
        <span class="font-medium text-[var(--text-primary)] truncate">{{ grp.location }}</span>
        <span class="font-mono text-[11px] text-[var(--text-muted)] shrink-0">{{ formatClock(grp.clock_minute) }}</span>
      </div>

      <div v-if="messages.length" class="space-y-1.5">
        <div
          v-for="msg in messages"
          :key="msg.message_id"
          class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/70 px-2.5 py-1.5 space-y-0.5"
          :data-testid="`remote-msg-${msg.message_id}`"
        >
          <div class="flex items-center justify-between gap-2 text-[10.5px] text-[var(--text-muted)]">
            <span>{{ msg.channel === 'telegram' ? t('partyChannelTelegram') : t('partyChannelMessage') }}</span>
            <span>{{ msg.delivered ? t('partySplitDelivered') : t('partySplitInTransit') }}</span>
          </div>
          <p class="text-[var(--text-primary)] whitespace-pre-wrap">{{ msg.text }}</p>
        </div>
      </div>

      <form v-if="!readonly && isSeated && splitActive && recipientOptions.length > 1" class="space-y-1.5 pt-1 border-t border-[var(--border-subtle)]" @submit.prevent="sendRemoteMessage">
        <DfSelect v-model="recipientUid" size="sm" :options="recipientOptions" />
        <div class="flex items-center gap-1.5">
          <DfInput v-model="draftText" size="sm" class="flex-1" :placeholder="t('partySplitMsgPlaceholder')" />
          <DfButton
            type="submit"
            size="sm"
            variant="outline"
            data-testid="party-split-send-btn"
            :disabled="busy || !recipientUid || !draftText.trim()"
          >
            <Send class="h-3.5 w-3.5" />
          </DfButton>
        </div>
      </form>
    </div>
  </section>
</template>
