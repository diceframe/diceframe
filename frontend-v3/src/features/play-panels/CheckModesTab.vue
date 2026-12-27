<script setup lang="ts">
import { computed, reactive, watch } from 'vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import type { PlayerSeat } from '@/api/types'
import type { JsonRecord } from '@/features/rulesets/api'
import { useAppLocale } from '@/lib/i18n'

const props = withDefaults(defineProps<{
  checkModesData: JsonRecord | null
  players: PlayerSeat[]
  activeUserId?: string
  isGm: boolean
  busy: boolean
}>(), {
  activeUserId: '',
})

const emit = defineEmits<{
  'check-mode': [userId: string, op: 'request' | 'grant' | 'reject' | 'clear', mode?: string, reason?: string]
}>()

const { t } = useAppLocale()

const selectedModes = reactive<Record<string, string>>({})
const reasonDrafts = reactive<Record<string, string>>({})

const checkModeSeats = computed<JsonRecord[]>(() =>
  Array.isArray(props.checkModesData?.seats) ? (props.checkModesData!.seats as JsonRecord[]) : [],
)

const displaySeats = computed<Array<{ uid: string; name: string; status: JsonRecord | undefined }>>(() => {
  if (checkModeSeats.value.length) {
    const rows = checkModeSeats.value
      .filter(seat => props.isGm || !props.activeUserId || String(seat.uid || seat.user_id) === props.activeUserId)
      .map((seat) => {
        const uid = String(seat.uid || seat.user_id || '')
        const player = props.players.find(p => p.user_id === uid)
        return {
          uid,
          name: String(seat.name || player?.character_name || player?.name || uid),
          status: seat,
        }
      })
      .filter(row => row.uid)
    if (rows.length) return rows
  }
  return props.players
    .filter(p => props.isGm || !props.activeUserId || p.user_id === props.activeUserId)
    .map(p => ({
      uid: p.user_id,
      name: String(p.character_name || p.name || p.user_id),
      status: checkModeSeats.value.find(s => String(s.uid || s.user_id) === p.user_id),
    }))
})

function modeLabel(mode: string, kind: string): string {
  if (kind === 'coc_bonus_penalty') {
    if (mode === 'advantage') return t('checkModeBonusDie')
    if (mode === 'disadvantage') return t('checkModePenaltyDie')
  }
  if (mode === 'advantage') return t('checkModeAdvantage')
  if (mode === 'disadvantage') return t('checkModeDisadvantage')
  if (mode === 'bonus_1') return `${t('checkModeBonusDie')} ×1`
  if (mode === 'bonus_2') return `${t('checkModeBonusDie')} ×2`
  if (mode === 'penalty_1') return `${t('checkModePenaltyDie')} ×1`
  if (mode === 'penalty_2') return `${t('checkModePenaltyDie')} ×2`
  return mode
}

function optionsForSeat(status?: JsonRecord): Array<{ value: string; label: string }> {
  const kind = String(status?.kind || '')
  const collected: string[] = []
  const pushMode = (m: unknown) => {
    const s = String(m || '').trim()
    if (s && !collected.includes(s)) collected.push(s)
  }

  const declared = status?.available_modes || status?.modes
  if (Array.isArray(declared)) {
    for (const item of declared) {
      if (typeof item === 'string') pushMode(item)
      else if (item && typeof item === 'object') pushMode((item as JsonRecord).mode || (item as JsonRecord).id)
    }
  }

  const previews = Array.isArray(status?.previews) ? (status!.previews as JsonRecord[]) : []
  for (const prev of previews) {
    pushMode(prev.mode)
    if (Array.isArray(prev.sources)) {
      for (const src of prev.sources as JsonRecord[]) pushMode(src?.mode)
    }
  }

  if (!collected.length) {
    collected.push('advantage', 'disadvantage')
  } else if (collected.length === 1 && (collected[0] === 'advantage' || collected[0] === 'disadvantage')) {
    collected.push(collected[0] === 'advantage' ? 'disadvantage' : 'advantage')
  }

  return collected.map(mode => ({ value: mode, label: modeLabel(mode, kind) }))
}

function pendingRequestOf(status?: JsonRecord): JsonRecord | null {
  if (!status) return null
  if (status.pending_request && typeof status.pending_request === 'object') {
    return status.pending_request as JsonRecord
  }
  const req = status.request
  if (req && typeof req === 'object' && String((req as JsonRecord).status || 'pending') === 'pending') {
    return req as JsonRecord
  }
  return null
}

function activeGrantOf(status?: JsonRecord): JsonRecord | null {
  if (!status) return null
  const grant = status.grant
  if (grant && typeof grant === 'object' && (grant as JsonRecord).mode) {
    return grant as JsonRecord
  }
  const fallbackMode = status.active_mode || status.mode
  if (fallbackMode) return { mode: String(fallbackMode) }
  return null
}

function previewsOf(status?: JsonRecord): JsonRecord[] {
  return Array.isArray(status?.previews) ? (status!.previews as JsonRecord[]) : []
}

watch(
  displaySeats,
  (rows) => {
    for (const row of rows) {
      const opts = optionsForSeat(row.status)
      const pending = pendingRequestOf(row.status)
      const pendingMode = String(pending?.mode || '')
      if (!selectedModes[row.uid] || !opts.some(o => o.value === selectedModes[row.uid])) {
        selectedModes[row.uid] = (pendingMode && opts.some(o => o.value === pendingMode))
          ? pendingMode
          : (opts[0]?.value || 'advantage')
      }
      if (reasonDrafts[row.uid] === undefined) {
        reasonDrafts[row.uid] = ''
      }
    }
  },
  { immediate: true, deep: true },
)

function resolveReason(uid: string, pendingReq?: JsonRecord | null): string {
  const draft = String(reasonDrafts[uid] || '').trim()
  if (draft) return draft
  const fromPending = String(pendingReq?.reason || '').trim()
  if (fromPending) return fromPending
  return t('checkModeDefaultReason')
}

function submitOp(uid: string, op: 'request' | 'grant' | 'reject' | 'clear', status?: JsonRecord, modeOverride?: string) {
  if (op === 'clear') {
    emit('check-mode', uid, 'clear')
    return
  }
  const pending = pendingRequestOf(status)
  const reason = resolveReason(uid, pending)
  if (op === 'reject') {
    emit('check-mode', uid, 'reject', undefined, reason)
    reasonDrafts[uid] = ''
    return
  }
  const mode = modeOverride || selectedModes[uid] || optionsForSeat(status)[0]?.value || 'advantage'
  emit('check-mode', uid, op, mode, reason)
  reasonDrafts[uid] = ''
}
</script>

<template>
  <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-4 space-y-3">
    <div v-if="!displaySeats.length" class="text-xs text-[var(--text-muted)]">{{ t('noData') }}</div>
    <div
      v-for="seat in displaySeats"
      :key="seat.uid"
      class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3 space-y-2.5 text-xs"
      :data-testid="`check-mode-seat-${seat.uid}`"
    >
      <div class="flex items-center justify-between gap-2">
        <strong class="text-[var(--text-primary)] truncate">{{ seat.name }}</strong>
        <span
          v-if="activeGrantOf(seat.status)"
          class="px-2 py-0.5 rounded-full bg-[var(--accent-soft)] text-[var(--accent-strong)] font-mono text-[10.5px]"
          data-testid="check-mode-active-badge"
        >
          {{ modeLabel(String(activeGrantOf(seat.status)?.mode || ''), String(seat.status?.kind || '')) }}
        </span>
        <span v-else class="text-[10.5px] text-[var(--text-muted)]">{{ t('none') }}</span>
      </div>

      <p v-if="activeGrantOf(seat.status)?.reason" class="text-[11px] text-[var(--text-secondary)]">
        {{ activeGrantOf(seat.status)?.reason }}
      </p>

      <!-- Pending Request Box -->
      <div
        v-if="pendingRequestOf(seat.status)"
        class="rounded-lg border border-[var(--warning)]/40 bg-[var(--warning-soft)]/50 px-2.5 py-2 space-y-1.5"
        data-testid="check-mode-pending-box"
      >
        <p class="text-[11px] font-medium text-[var(--warning)]">
          {{ t('pendingRolls') }}:
          {{ modeLabel(String(pendingRequestOf(seat.status)?.mode || ''), String(seat.status?.kind || '')) }}
          <span v-if="pendingRequestOf(seat.status)?.reason" class="text-[var(--text-primary)] font-normal">
            — {{ pendingRequestOf(seat.status)?.reason }}
          </span>
        </p>
        <div v-if="isGm" class="flex flex-wrap gap-1.5">
          <DfButton
            size="xs"
            variant="primary"
            :loading="busy"
            :disabled="Boolean(seat.status?.blocked_reason)"
            :data-testid="`check-mode-approve-pending-${seat.uid}`"
            @click="submitOp(seat.uid, 'grant', seat.status, String(pendingRequestOf(seat.status)?.mode || ''))"
          >
            {{ t('checkModeGrant') }}
          </DfButton>
          <DfButton
            size="xs"
            variant="danger"
            :loading="busy"
            :disabled="Boolean(seat.status?.blocked_reason)"
            :data-testid="`check-mode-reject-pending-${seat.uid}`"
            @click="submitOp(seat.uid, 'reject', seat.status)"
          >
            {{ t('checkModeReject') }}
          </DfButton>
        </div>
      </div>

      <!-- Mode Selector & Optional Reason -->
      <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
        <DfSelect
          v-model="selectedModes[seat.uid]"
          size="xs"
          :options="optionsForSeat(seat.status)"
          :disabled="busy || Boolean(seat.status?.blocked_reason)"
          :aria-label="t('checkModeSelectLabel')"
          :data-testid="`check-mode-select-${seat.uid}`"
        />
        <DfInput
          v-model="reasonDrafts[seat.uid]"
          type="text"
          class="!h-8 !text-xs !rounded-lg !px-2.5"
          :disabled="busy || Boolean(seat.status?.blocked_reason)"
          :placeholder="t('checkModeReasonPlaceholder')"
          :data-testid="`check-mode-reason-${seat.uid}`"
        />
      </div>

      <p v-if="seat.status?.blocked_reason" class="text-[11px] text-[var(--text-muted)]">
        {{ seat.status.blocked_reason }}
      </p>

      <div v-if="previewsOf(seat.status).length" class="space-y-1 text-[11px] text-[var(--text-muted)]">
        <div v-for="(prev, pIdx) in previewsOf(seat.status)" :key="pIdx" class="truncate">
          {{ prev.label }}: {{ prev.mode ? modeLabel(String(prev.mode), String(seat.status?.kind || '')) : t('none') }}
        </div>
      </div>

      <div class="flex flex-wrap gap-1.5">
        <DfButton
          v-if="!isGm"
          size="xs"
          variant="outline"
          :loading="busy"
          :disabled="Boolean(seat.status?.blocked_reason)"
          :data-testid="`check-mode-request-${seat.uid}`"
          @click="submitOp(seat.uid, 'request', seat.status)"
        >
          {{ t('checkModeRequest') }}
        </DfButton>
        <template v-else>
          <DfButton
            size="xs"
            variant="primary"
            :loading="busy"
            :disabled="Boolean(seat.status?.blocked_reason)"
            :data-testid="`check-mode-grant-${seat.uid}`"
            @click="submitOp(seat.uid, 'grant', seat.status)"
          >
            {{ t('checkModeGrant') }}
          </DfButton>
          <DfButton
            size="xs"
            variant="ghost"
            :loading="busy"
            :disabled="Boolean(seat.status?.blocked_reason)"
            :data-testid="`check-mode-clear-${seat.uid}`"
            @click="submitOp(seat.uid, 'clear', seat.status)"
          >
            {{ t('checkModeClear') }}
          </DfButton>
        </template>
      </div>
    </div>
  </div>
</template>
