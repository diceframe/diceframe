<script setup lang="ts">
import { computed } from 'vue'
import DfButton from '@/components/ui/DfButton.vue'
import type { GameDetail, PlayerSeat } from '@/api/types'
import type { JsonRecord } from '@/features/rulesets/api'
import { formatCurrencyAmount, type CurrencySystem } from '@/lib/currency'
import { useAppLocale } from '@/lib/i18n'
import { economyProposalActions, isPayerConfirmedProposal } from '@/pages/play/playActionPermissions'
import PlayPaymentHistory from './PlayPaymentHistory.vue'
import PlayPaymentProposalForm from './PlayPaymentProposalForm.vue'

const props = withDefaults(defineProps<{
  gameKey: string
  game: GameDetail | null
  players: PlayerSeat[]
  activeUserId: string
  isGm?: boolean
  busy?: boolean
  currencySystem?: CurrencySystem | null
  currencyFallbackLabel?: string
}>(), {
  isGm: false,
  busy: false,
  currencySystem: null,
  currencyFallbackLabel: '',
})

const emit = defineEmits<{
  refresh: []
  'resolve-payment': [paymentId: string, accepted: boolean]
}>()

const { t } = useAppLocale()
const rawGame = computed(() => (props.game || {}) as unknown as JsonRecord)
const gmUid = computed(() => String(rawGame.value.gm_uid || ''))

function paymentActions(pay: JsonRecord) {
  return economyProposalActions(pay, String(props.activeUserId || ''), gmUid.value, props.isGm)
}

function gmCannotConfirm(pay: JsonRecord): boolean {
  const actions = paymentActions(pay)
  return isPayerConfirmedProposal(pay) && actions.reject && !actions.approve
}

const pendingPayments = computed<JsonRecord[]>(() => {
  const list = rawGame.value.economy_proposals || rawGame.value.pending_payments || rawGame.value.payments
  return Array.isArray(list) ? (list as JsonRecord[]) : []
})

function formatProposalAmount(pay: JsonRecord): string {
  const fallback = String(pay.currency || props.currencyFallbackLabel || '')
  return formatCurrencyAmount(Number(pay.amount || 0), props.currencySystem, fallback)
}

function proposalRewards(pay: JsonRecord): string[] {
  if (!Array.isArray(pay.rewards)) return []
  return pay.rewards
    .map(item => (typeof item === 'string' ? item.trim() : (item && typeof item === 'object' ? String((item as Record<string, unknown>).name || '').trim() : '')))
    .filter(Boolean)
}
</script>

<template>
  <div class="space-y-4">
    <div v-if="isGm" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-4 space-y-3">
      <div class="text-xs font-semibold text-[var(--text-primary)]">{{ t('paymentCreateTitle') }}</div>
      <PlayPaymentProposalForm
        :game-key="gameKey"
        :players="players"
        :active-user-id="activeUserId"
        :currency-system="currencySystem"
        :currency-fallback-label="currencyFallbackLabel"
        @submitted="emit('refresh')"
      />
    </div>

    <div v-if="pendingPayments.length" class="space-y-2">
      <div
        v-for="(pay, idx) in pendingPayments"
        :key="String(pay.id || pay.payment_id || idx)"
        class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-4 py-3 flex flex-wrap items-center justify-between gap-2 text-xs"
      >
        <div>
          <strong class="text-[var(--text-primary)]">{{ pay.reason || pay.title || pay.id }}</strong>
          <span class="ml-2 font-mono text-[var(--accent-strong)]">{{ formatProposalAmount(pay) }}</span>
          <p v-if="proposalRewards(pay).length" class="mt-0.5 text-[11px] text-[var(--text-secondary)]">
            {{ t('gmPaymentRewards', { items: proposalRewards(pay).join(' · ') }) }}
          </p>
          <p v-if="gmCannotConfirm(pay)" class="mt-1 text-[11px] text-[var(--text-muted)]">{{ t('economyPayerConfirmOnlyHint') }}</p>
        </div>
        <div class="flex items-center gap-1.5">
          <DfButton
            v-if="paymentActions(pay).approve"
            size="xs"
            variant="primary"
            :loading="busy"
            @click="emit('resolve-payment', String(pay.id || pay.payment_id), true)"
          >
            {{ t('paymentApprove') }}
          </DfButton>
          <DfButton
            v-if="paymentActions(pay).reject"
            size="xs"
            variant="danger"
            :loading="busy"
            @click="emit('resolve-payment', String(pay.id || pay.payment_id), false)"
          >
            {{ t('paymentReject') }}
          </DfButton>
          <span v-if="!paymentActions(pay).actionable" class="text-[11px] text-[var(--text-muted)]">{{ t('waiting') }}</span>
        </div>
      </div>
    </div>

    <div class="space-y-2 pt-2 border-t border-[var(--border-subtle)]" data-testid="payment-history-section">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div>
          <div class="text-xs font-semibold text-[var(--text-primary)]">{{ t('paymentHistoryTitle') }}</div>
          <p class="text-[11px] text-[var(--text-muted)] mt-0.5">
            {{ isGm ? t('paymentHistorySubtitleGm') : t('paymentHistorySubtitleOwn') }}
          </p>
        </div>
      </div>
      <PlayPaymentHistory
        :game="game"
        :players="players"
        :is-gm="isGm"
        :active-user-id="activeUserId"
        :currency-system="currencySystem"
        :currency-fallback-label="currencyFallbackLabel"
      />
    </div>
  </div>
</template>
