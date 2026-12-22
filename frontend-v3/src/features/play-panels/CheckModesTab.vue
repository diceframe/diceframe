<script setup lang="ts">
import { computed } from 'vue'
import DfButton from '@/components/ui/DfButton.vue'
import type { PlayerSeat } from '@/api/types'
import type { JsonRecord } from '@/features/rulesets/api'
import { useAppLocale } from '@/lib/i18n'

const props = defineProps<{
  checkModesData: JsonRecord | null
  players: PlayerSeat[]
  isGm: boolean
  busy: boolean
}>()

const emit = defineEmits<{
  'check-mode': [userId: string, op: 'request' | 'grant' | 'clear', mode?: string]
}>()

const { t } = useAppLocale()

const checkModeSeats = computed<JsonRecord[]>(() =>
  Array.isArray(props.checkModesData?.seats) ? (props.checkModesData!.seats as JsonRecord[]) : [],
)

function seatStatusFor(userId: string): JsonRecord | undefined {
  return checkModeSeats.value.find(s => String(s.uid || s.user_id) === userId)
}
</script>

<template>
  <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-4 space-y-3">
    <div
      v-for="p in players"
      :key="p.user_id"
      class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2.5 space-y-2 text-xs"
    >
      <div class="flex items-center justify-between gap-2">
        <strong class="text-[var(--text-primary)] truncate">{{ p.character_name || p.name || p.user_id }}</strong>
        <span
          v-if="seatStatusFor(p.user_id)?.active_mode || seatStatusFor(p.user_id)?.mode"
          class="px-2 py-0.5 rounded-full bg-[var(--accent-soft)] text-[var(--accent-strong)] font-mono text-[10.5px]"
        >
          {{ seatStatusFor(p.user_id)?.active_mode || seatStatusFor(p.user_id)?.mode }}
        </span>
        <span v-else class="text-[10.5px] text-[var(--text-muted)]">{{ t('none') }}</span>
      </div>
      <p v-if="seatStatusFor(p.user_id)?.pending_request" class="text-[11px] text-[var(--warning)]">
        {{ t('pendingRolls') }}: {{ (seatStatusFor(p.user_id)?.pending_request as JsonRecord)?.mode || '' }}
      </p>
      <div class="flex flex-wrap gap-1.5">
        <DfButton size="xs" variant="outline" :loading="busy" @click="emit('check-mode', p.user_id, 'request', 'advantage')">
          {{ t('checkModeRequest') }}
        </DfButton>
        <template v-if="isGm">
          <DfButton size="xs" variant="primary" :loading="busy" @click="emit('check-mode', p.user_id, 'grant', 'advantage')">
            {{ t('checkModeGrant') }}
          </DfButton>
          <DfButton size="xs" variant="ghost" :loading="busy" @click="emit('check-mode', p.user_id, 'clear')">
            {{ t('checkModeClear') }}
          </DfButton>
        </template>
      </div>
    </div>
  </div>
</template>
