<script setup lang="ts">
import { computed } from 'vue'
import { ReceiptText, RotateCcw } from 'lucide-vue-next'
import type { GameDetail, PlayerSeat } from '@/api/types'
import { formatCurrencyAmount, type CurrencySystem } from '@/lib/currency'
import { useAppLocale } from '@/lib/i18n'
import {
  currencyLabelForRecord,
  formatPaymentTime,
  paymentAmountPrefix,
  paymentKindKey,
  playerDisplayName,
  readPaymentHistory,
} from './paymentHistory'

const props = withDefaults(defineProps<{
  game: GameDetail | null
  players: PlayerSeat[]
  isGm?: boolean
  activeUserId?: string
  currencySystem?: CurrencySystem | null
  currencyFallbackLabel?: string
}>(), { isGm: false })

const { locale, t } = useAppLocale()
const records = computed(() => readPaymentHistory(props.game))

function payerName(uid?: string): string {
  return playerDisplayName(uid, props.players, t)
}

function recipientName(uid?: string): string {
  return playerDisplayName(uid, props.players, t)
}

function showRecipient(record: { kind: string; payer_uid: string; recipient_uid: string }): boolean {
  return record.kind !== 'refund'
    && Boolean(record.recipient_uid)
    && record.recipient_uid !== record.payer_uid
}
function formattedAmount(record: { kind: string; amount: number; payer_uid: string }): string {
  const fallback = props.currencyFallbackLabel || currencyLabelForRecord(record as Parameters<typeof currencyLabelForRecord>[0], props.game, props.players, t)
  return `${paymentAmountPrefix(record.kind)}${formatCurrencyAmount(record.amount, props.currencySystem, fallback)}`
}
</script>

<template>
  <div class="space-y-2" data-testid="payment-history">
    <div v-if="records.length" class="space-y-1.5">
      <article
        v-for="record in records"
        :key="record.id || record.proposal_id"
        class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-3 py-2.5 flex items-start gap-2.5 text-xs"
        :class="record.status === 'reversed' ? 'opacity-70' : ''"
        data-testid="payment-history-row"
      >
        <span
          class="mt-0.5 h-7 w-7 rounded-lg grid place-items-center shrink-0"
          :class="record.kind === 'refund'
            ? 'bg-[var(--success-soft)] text-[var(--success)]'
            : 'bg-[var(--accent-soft)] text-[var(--accent-strong)]'"
        >
          <component :is="record.kind === 'refund' ? RotateCcw : ReceiptText" class="h-3.5 w-3.5" />
        </span>

        <div class="min-w-0 flex-1">
          <div class="flex flex-wrap items-center gap-1.5">
            <span class="px-1.5 py-0.5 rounded bg-[var(--bg-surface-3)] text-[10.5px] font-medium text-[var(--text-secondary)]">
              {{ t(paymentKindKey(record.kind)) }}
            </span>
            <strong class="text-[var(--text-primary)] break-words">
              {{ record.reason || t('paymentHistoryNoReason') }}
            </strong>
            <span
              v-if="record.settlement_stage === 'deposit'"
              class="px-1.5 py-0.5 rounded bg-[var(--warning-soft)] text-[10px] text-[var(--warning)]"
            >
              {{ t('paymentHistoryDepositBadge') }}
            </span>
            <span
              v-if="record.status === 'reversed'"
              class="px-1.5 py-0.5 rounded bg-[var(--bg-surface-3)] text-[10px] text-[var(--text-muted)]"
            >
              {{ t('paymentHistoryStatusReversed') }}
            </span>
          </div>

          <p class="mt-1 text-[11px] text-[var(--text-muted)] flex flex-wrap items-center gap-x-1.5 gap-y-0.5">
            <span>
              {{ payerName(record.payer_uid) }}
              <template v-if="showRecipient(record)"> → {{ recipientName(record.recipient_uid) }}</template>
            </span>
            <span v-if="record.round">· {{ t('paymentHistoryRound', { round: record.round }) }}</span>
            <span v-if="formatPaymentTime(record.committed_at, locale)">· {{ formatPaymentTime(record.committed_at, locale) }}</span>
          </p>

          <p
            v-if="record.items.length"
            class="mt-1 text-[11px] text-[var(--text-secondary)] truncate"
            :title="record.items.join(' · ')"
          >
            {{ record.items.join(' · ') }}
          </p>
        </div>

        <strong
          class="font-mono tabular-nums shrink-0 text-[12.5px]"
          :class="record.kind === 'refund' ? 'text-[var(--success)]' : 'text-[var(--text-primary)]'"
        >
          {{ formattedAmount(record) }}
        </strong>
      </article>
    </div>

    <div
      v-else
      class="rounded-xl border border-dashed border-[var(--border-subtle)] px-4 py-8 text-center text-xs text-[var(--text-muted)] flex flex-col items-center gap-2"
      data-testid="payment-history-empty"
    >
      <ReceiptText class="h-5 w-5 opacity-60" />
      <span>{{ t('paymentHistoryEmpty') }}</span>
    </div>
  </div>
</template>
