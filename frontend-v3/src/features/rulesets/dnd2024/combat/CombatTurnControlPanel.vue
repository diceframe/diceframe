<script setup lang="ts">
import { computed } from 'vue'
import DfBadge from '@/components/ui/DfBadge.vue'
import DfButton from '@/components/ui/DfButton.vue'
import type { TurnControlCommandAction } from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'
import {
  canControlCurrentTurn,
  receiptDamageTotal,
  receiptLabelKey,
  sequenceProgressOf,
  type TurnControlProjection,
} from './turnControlBridge'

const props = withDefaults(defineProps<{
  turnControl: TurnControlProjection | null
  currentActorId: string
  currentActorName?: string
  busy?: boolean
}>(), {
  currentActorName: '',
  busy: false,
})

const emit = defineEmits<{
  command: [action: TurnControlCommandAction, actorRef?: string]
}>()

const { t } = useAppLocale()

const canControl = computed(() => canControlCurrentTurn(props.turnControl, props.currentActorId))

const receipt = computed(() => {
  const tc = props.turnControl
  const value = tc?.latest_receipt || tc?.outcome_receipt
  return value && typeof value === 'object' && value.intent_type ? value : null
})

const checksCount = computed(() => (
  receipt.value && Array.isArray(receipt.value.checks) ? receipt.value.checks.length : 0
))
const damageTotal = computed(() => receiptDamageTotal(receipt.value))
const movesCount = computed(() => (
  receipt.value && Array.isArray(receipt.value.positions) ? receipt.value.positions.length : 0
))
// C03: live pausable multiattack sequence progress (current / remaining steps).
const sequenceProgress = computed(() => sequenceProgressOf(props.turnControl))
const sequenceStep = computed(() => Number(sequenceProgress.value?.completed_step_ids?.length || 0) + 1)
const sequenceTotal = computed(() => Number(sequenceProgress.value?.total_steps || 0))
const sequenceRemaining = computed(() => (
  Array.isArray(sequenceProgress.value?.remaining_steps) ? sequenceProgress.value!.remaining_steps.length : 0
))
</script>

<template>
  <div
    class="rounded-2xl border border-[var(--border-default)] bg-[var(--glass-bg-strong)] backdrop-blur-xl px-3 py-2.5 space-y-2 shadow-lg"
    data-testid="combat-turn-control-panel"
    :data-can-control="canControl ? 'true' : 'false'"
  >
    <div class="flex flex-wrap items-center justify-between gap-2">
      <div class="flex flex-wrap items-center gap-2 min-w-0">
        <DfBadge :variant="canControl ? 'accent' : 'neutral'" size="sm">
          {{ currentActorName || currentActorId }}
        </DfBadge>
        <span class="text-xs text-[var(--text-secondary)]">
          {{ t(canControl ? 'turnControlManualHint' : 'turnControlAutoHint') }}
        </span>
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <DfButton
          v-if="!canControl"
          size="xs"
          variant="primary"
          :loading="busy"
          data-testid="turn-control-takeover"
          @click="emit('command', 'takeover', currentActorId)"
        >
          {{ t('turnControlTakeover') }}
        </DfButton>
        <template v-else>
          <DfButton
            size="xs"
            variant="outline"
            :loading="busy"
            data-testid="turn-control-restore-turn"
            @click="emit('command', 'restore_for_turn', currentActorId)"
          >
            {{ t('turnControlRestoreTurn') }}
          </DfButton>
          <DfButton
            size="xs"
            variant="ghost"
            :loading="busy"
            data-testid="turn-control-restore-persistent"
            @click="emit('command', 'restore_persistent', currentActorId)"
          >
            {{ t('turnControlRestorePersistent') }}
          </DfButton>
        </template>
      </div>
    </div>

    <div
      v-if="receipt"
      class="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-lg bg-[var(--bg-surface-2)] px-2.5 py-1.5 text-[11.5px] text-[var(--text-secondary)]"
      data-testid="combat-turn-receipt"
      aria-live="polite"
    >
      <span class="font-semibold text-[var(--text-primary)]">{{ t('turnControlReceiptTitle') }}</span>
      <span class="text-[var(--accent-strong)]">{{ t(receiptLabelKey(String(receipt.intent_type || ''))) }}</span>
      <span v-if="checksCount">{{ t('turnControlChecks', { count: checksCount }) }}</span>
      <span v-if="damageTotal">{{ t('turnControlDamage', { count: damageTotal }) }}</span>
      <span v-if="movesCount">{{ t('turnControlPositions', { count: movesCount }) }}</span>
    </div>

    <div
      v-if="sequenceProgress"
      class="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-lg bg-[var(--bg-surface-2)] px-2.5 py-1.5 text-[11.5px] text-[var(--text-secondary)]"
      data-testid="combat-turn-sequence-progress"
      aria-live="polite"
    >
      <span class="font-semibold text-[var(--text-primary)]">{{ t('turnControlSequenceTitle') }}</span>
      <span class="text-[var(--accent-strong)]">{{ t('turnControlMultiattack') }}</span>
      <span>{{ t('turnControlSequenceStep', { current: sequenceStep, total: sequenceTotal }) }}</span>
      <span>{{ t('turnControlSequenceRemaining', { count: sequenceRemaining }) }}</span>
    </div>
  </div>
</template>
