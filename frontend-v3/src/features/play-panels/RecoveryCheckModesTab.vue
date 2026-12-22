<script setup lang="ts">
import { computed, ref } from 'vue'
import DfButton from '@/components/ui/DfButton.vue'
import type { PlayerSeat } from '@/api/types'
import type { JsonRecord } from '@/features/rulesets/api'
import { useAppLocale } from '@/lib/i18n'

const props = defineProps<{
  recoveryData: JsonRecord | null
  checkModesData: JsonRecord | null
  players: PlayerSeat[]
  activeUserId: string
  isGm: boolean
  busy: boolean
}>()

const emit = defineEmits<{
  'recovery-action': [action: 'request' | 'approve' | 'reject' | 'claim' | 'reward' | 'luck', extra: JsonRecord]
  'check-mode': [userId: string, op: 'request' | 'grant' | 'clear', mode?: string]
}>()

const { t } = useAppLocale()
const recReason = ref('')
const rewardResourceKey = ref('')

const recoveryPending = computed<JsonRecord[]>(() => {
  const raw = props.recoveryData?.sources || props.recoveryData?.requests || props.recoveryData?.pending || props.recoveryData?.items
  if (Array.isArray(raw)) return raw as JsonRecord[]
  if (raw && typeof raw === 'object') return Object.values(raw as Record<string, JsonRecord>)
  return []
})

const intermissions = computed<JsonRecord[]>(() =>
  Array.isArray(props.recoveryData?.intermissions) ? (props.recoveryData!.intermissions as JsonRecord[]) : [],
)

const checkModeSeats = computed<JsonRecord[]>(() =>
  Array.isArray(props.checkModesData?.seats) ? (props.checkModesData!.seats as JsonRecord[]) : [],
)

function seatStatusFor(userId: string): JsonRecord | undefined {
  return checkModeSeats.value.find(s => String(s.uid || s.user_id) === userId)
}
</script>

<template>
  <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
    <!-- Resource Recovery -->
    <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-4 space-y-3">
      <div class="text-xs font-semibold text-[var(--text-primary)]">{{ t('playDeepTabRecovery') }}</div>
      <div class="flex gap-2">
        <input
          v-model="recReason"
          type="text"
          :placeholder="t('recoveryReasonPlaceholder')"
          class="flex-1 h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2.5 text-xs text-[var(--text-primary)] outline-none"
        >
        <DfButton
          size="xs"
          variant="primary"
          :loading="busy"
          @click="emit('recovery-action', 'request', { kind: 'overnight', actor_uid: activeUserId, reason: recReason.trim() })"
        >
          {{ t('recoveryRequest') }}
        </DfButton>
      </div>
      <div class="flex flex-wrap gap-1.5">
        <DfButton
          size="xs"
          variant="outline"
          :loading="busy"
          :disabled="!recoveryPending.length"
          @click="emit('recovery-action', 'claim', { source_id: String(recoveryPending[0]?.id || recoveryPending[0]?.source_id || '') })"
        >
          {{ t('recoveryClaim') }}
        </DfButton>
        <template v-if="isGm">
          <input
            v-model="rewardResourceKey"
            type="text"
            :placeholder="t('resourceKeyPlaceholder')"
            class="h-7 w-28 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2 text-xs font-mono text-[var(--text-primary)] outline-none"
          >
          <DfButton
            size="xs"
            variant="outline"
            :loading="busy"
            :disabled="!rewardResourceKey.trim()"
            @click="emit('recovery-action', 'reward', { actor_uid: activeUserId, resource_key: rewardResourceKey.trim(), resource_delta: 1, reason: recReason.trim() || t('recoveryReward') })"
          >
            {{ t('recoveryReward') }}
          </DfButton>
          <DfButton
            size="xs"
            variant="outline"
            :loading="busy"
            :disabled="!intermissions.length"
            @click="emit('recovery-action', 'luck', { intermission_id: String(intermissions[0]?.id || '') })"
          >
            {{ t('recoveryLuck') }}
          </DfButton>
        </template>
      </div>

      <div v-if="!recoveryPending.length" class="text-xs text-[var(--text-muted)]">{{ t('none') }}</div>
      <div
        v-for="(req, idx) in recoveryPending"
        :key="idx"
        class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2.5 flex items-center justify-between gap-2 text-xs"
      >
        <div class="min-w-0">
          <strong class="block text-[var(--text-primary)] truncate">{{ req.reason || req.kind || req.id || req.actor_uid }}</strong>
          <span v-if="req.status" class="text-[10.5px] font-mono text-[var(--text-muted)]">{{ req.status }}</span>
        </div>
        <div v-if="isGm" class="flex gap-1 shrink-0">
          <DfButton size="xs" variant="primary" :loading="busy" @click="emit('recovery-action', 'approve', { source_id: String(req.id || req.source_id || '') })">{{ t('recoveryApprove') }}</DfButton>
          <DfButton size="xs" variant="danger" :loading="busy" @click="emit('recovery-action', 'reject', { source_id: String(req.id || req.source_id || '') })">{{ t('recoveryReject') }}</DfButton>
        </div>
      </div>
    </div>

    <!-- Check Modes Negotiation (Structured Seats View) -->
    <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-4 space-y-3">
      <div class="text-xs font-semibold text-[var(--text-primary)]">{{ t('checkModeTitle') }}</div>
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
  </div>
</template>
