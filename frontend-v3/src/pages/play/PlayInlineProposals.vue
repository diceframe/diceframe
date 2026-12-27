<script setup lang="ts">
import { computed, ref } from 'vue'
import { Check, Coins, Compass, GitBranch, Receipt, Sparkles, Swords, X } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import { errorMessage } from '@/api/client'
import { playDeepApi, rulesetsApi, type JsonRecord } from '@/features/rulesets/api'
import type { GameDetail, PlayerSeat } from '@/api/types'
import { formatCurrencyAmount, type CurrencySystem } from '@/lib/currency'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import { economyProposalActions, isPayerConfirmedProposal } from './playActionPermissions'

export interface PendingQuoteAction {
  payerUid: string
  items: string[]
  selfCheckout: boolean
}

const props = defineProps<{
  gameKey: string
  game: GameDetail | null
  players: PlayerSeat[]
  actorId?: string
  isGm: boolean
  currencySystem?: CurrencySystem | null
  currencyFallbackLabel?: string
  adventureChoices?: {
    nodeId: string
    nodeName: string
    reason?: string
    options: Array<{ choice_id: string; choice_label?: string }>
  } | null
  directorProposal?: JsonRecord | null
}>()

const emit = defineEmits<{
  refresh: []
  'open-combat': []
  'open-adventure': []
  'open-payment-quote': [quote: PendingQuoteAction]
}>()

const { t } = useAppLocale()
const toast = useToastStore()
const busyKey = ref('')

const rawGame = computed(() => (props.game || {}) as unknown as JsonRecord)

const gmUid = computed(() => String(rawGame.value.gm_uid || ''))
const actorId = computed(() => String(props.actorId || ''))

function paymentActions(pay: JsonRecord) {
  return economyProposalActions(pay, actorId.value, gmUid.value, props.isGm)
}

function gmCannotConfirm(pay: JsonRecord): boolean {
  const actions = paymentActions(pay)
  return isPayerConfirmedProposal(pay) && actions.reject && !actions.approve
}

interface PendingPurchaseQuote {
  payer_uid: string
  target: string
  quantity: number
}

const pendingPurchaseQuotes = computed<PendingPurchaseQuote[]>(() => {
  const raw = rawGame.value.pending_purchase_quotes
  if (!Array.isArray(raw)) return []
  return (raw as JsonRecord[])
    .filter(item => item && typeof item === 'object' && item.payer_uid && item.target)
    .map(item => ({
      payer_uid: String(item.payer_uid),
      target: String(item.target),
      quantity: Math.max(1, Math.round(Number(item.quantity || 1))),
    }))
    .filter(item => props.isGm || (Boolean(actorId.value) && item.payer_uid === actorId.value))
})

function quoteItemText(quote: PendingPurchaseQuote): string {
  return quote.quantity > 1 ? `${quote.target} × ${quote.quantity}` : quote.target
}

function openQuoteModal(quote: PendingPurchaseQuote, selfCheckout: boolean) {
  emit('open-payment-quote', {
    payerUid: quote.payer_uid,
    items: [quoteItemText(quote)],
    selfCheckout,
  })
}

function formatProposalAmount(pay: JsonRecord): string {
  const fallback = String(pay.currency || props.currencyFallbackLabel || '')
  return formatCurrencyAmount(Number(pay.amount || 0), props.currencySystem, fallback)
}

function rewardItemLabel(item: unknown): string {
  if (typeof item === 'string') return item.trim()
  if (item && typeof item === 'object') return String((item as Record<string, unknown>).name || '').trim()
  return ''
}

function proposalRewards(pay: JsonRecord): string[] {
  if (!Array.isArray(pay.rewards)) return []
  return pay.rewards.map(rewardItemLabel).filter(Boolean)
}

function showProposalRecipient(pay: JsonRecord): boolean {
  if (pay.kind === 'reward') return false
  const payer = String(pay.payer_uid || pay.uid || '')
  const recipient = String(pay.recipient_uid || '')
  return Boolean(recipient) && recipient !== payer
}

const pendingPayments = computed<JsonRecord[]>(() => {
  const list = rawGame.value.economy_proposals || rawGame.value.pending_payments || rawGame.value.payments
  if (!Array.isArray(list)) return []
  return (list as JsonRecord[])
    .filter(item => !item.status || item.status === 'pending')
    .filter(item => paymentActions(item).actionable)
})

function playerName(uid?: unknown): string {
  const s = String(uid || '')
  return props.players.find(p => p.user_id === s)?.character_name || s || t('player')
}

async function resolvePayment(paymentId: string, accepted: boolean) {
  if (!props.gameKey || !paymentId || busyKey.value) return
  busyKey.value = `pay:${paymentId}`
  try {
    await playDeepApi.resolvePayment(props.gameKey, paymentId, { accepted })
    toast.success(t('economyApprovalRecorded'))
    emit('refresh')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busyKey.value = ''
  }
}

async function chooseAdventureBranch(choiceId: string) {
  if (!props.gameKey || !props.adventureChoices || busyKey.value) return
  busyKey.value = `adv:${choiceId}`
  try {
    await rulesetsApi.submitIntent(props.gameKey, {
      type: props.isGm ? 'adventure.node.complete' : 'adventure.choice.request',
      node_id: props.adventureChoices.nodeId,
      choice_id: choiceId,
    })
    emit('refresh')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busyKey.value = ''
  }
}

const directorKind = computed(() => String(props.directorProposal?.kind || ''))
const directorConfidence = computed(() => {
  const v = Number(props.directorProposal?.confidence)
  return Number.isFinite(v) ? `${Math.round(Math.max(0, Math.min(1, v)) * 100)}%` : ''
})
const hasAny = computed(() =>
  pendingPayments.value.length > 0
  || pendingPurchaseQuotes.value.length > 0
  || Boolean(props.adventureChoices?.options.length)
  || Boolean(props.directorProposal && directorKind.value),
)
</script>

<template>
  <div v-if="hasAny" class="space-y-2.5">
    <!-- Pending Purchase Quotes (Unpriced Intents) -->
    <article
      v-for="(quote, qIdx) in pendingPurchaseQuotes"
      :key="`quote-${quote.payer_uid}-${quote.target}-${qIdx}`"
      class="rounded-2xl border border-[var(--warning)]/45 bg-[var(--warning-soft)]/50 px-4 py-3 flex flex-wrap items-center justify-between gap-3 text-xs"
      data-testid="inline-purchase-quote"
    >
      <div class="min-w-0 flex-1 space-y-0.5">
        <div class="flex items-center gap-1.5 font-semibold text-[var(--warning)]">
          <Receipt class="h-3.5 w-3.5 shrink-0" />
          <span>{{ t('paymentPendingQuoteTitle') }}</span>
        </div>
        <p class="text-[var(--text-primary)]">
          {{ playerName(quote.payer_uid) }} · <strong>{{ quoteItemText(quote) }}</strong>
        </p>
      </div>
      <div class="flex items-center gap-1.5 shrink-0">
        <DfButton
          v-if="isGm"
          size="xs"
          variant="primary"
          data-testid="quote-gm-bill-btn"
          @click="openQuoteModal(quote, false)"
        >
          {{ t('paymentQuoteCreateForPlayer') }}
        </DfButton>
        <DfButton
          v-else-if="quote.payer_uid === actorId"
          size="xs"
          variant="outline"
          data-testid="quote-self-checkout-btn"
          @click="openQuoteModal(quote, true)"
        >
          {{ t('paymentQuoteSelfCheckout') }}
        </DfButton>
      </div>
    </article>

    <!-- Pending Economy Proposals -->
    <article
      v-for="(pay, idx) in pendingPayments"
      :key="String(pay.id || pay.payment_id || idx)"
      class="rounded-2xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/35 px-4 py-3 flex flex-wrap items-center justify-between gap-3 text-xs"
      data-testid="inline-economy-proposal"
    >
      <div class="min-w-0 flex-1 space-y-0.5">
        <div class="flex items-center gap-1.5 font-semibold text-[var(--accent-strong)]">
          <Coins class="h-3.5 w-3.5 shrink-0" />
          <span>{{ pay.kind === 'reward' ? t('economyRewardTitle') : t('paymentPendingTitle') }}</span>
        </div>
        <p class="text-[var(--text-primary)]">
          <template v-if="pay.kind === 'reward'">
            {{ playerName(pay.recipient_uid || pay.uid) }}
          </template>
          <template v-else>
            {{ playerName(pay.payer_uid || pay.uid) }}
            <template v-if="showProposalRecipient(pay)"> → {{ playerName(pay.recipient_uid) }}</template>
          </template>
          ·
          <strong class="font-mono text-[var(--accent-strong)]">{{ formatProposalAmount(pay) }}</strong>
          <span v-if="pay.reason" class="text-[var(--text-secondary)]"> — {{ pay.reason }}</span>
        </p>
        <p v-if="proposalRewards(pay).length" class="text-[11px] text-[var(--text-secondary)]" data-testid="inline-economy-rewards">
          {{ t('gmPaymentRewards', { items: proposalRewards(pay).join(' · ') }) }}
        </p>
        <p v-if="gmCannotConfirm(pay)" class="text-[11px] text-[var(--text-muted)]">{{ t('economyPayerConfirmOnlyHint') }}</p>
      </div>
      <div class="flex items-center gap-1.5 shrink-0">
        <DfButton
          v-if="paymentActions(pay).approve"
          size="xs"
          variant="primary"
          :loading="busyKey === `pay:${String(pay.id || pay.payment_id)}`"
          @click="resolvePayment(String(pay.id || pay.payment_id), true)"
        >
          <Check class="h-3.5 w-3.5" />
          <span>{{ t('approve') }}</span>
        </DfButton>
        <DfButton
          v-if="paymentActions(pay).reject"
          size="xs"
          variant="danger"
          :loading="busyKey === `pay:${String(pay.id || pay.payment_id)}`"
          @click="resolvePayment(String(pay.id || pay.payment_id), false)"
        >
          <X class="h-3.5 w-3.5" />
          <span>{{ t('reject') }}</span>
        </DfButton>
      </div>
    </article>

    <!-- Adventure Choice Card -->
    <article
      v-if="adventureChoices?.options.length"
      class="rounded-2xl border border-[var(--accent-border)] border-l-[3px] border-l-[var(--accent-strong)] bg-[var(--bg-surface-2)]/90 px-4 py-3 space-y-2 text-xs"
      data-testid="inline-adventure-choice"
    >
      <div class="flex flex-wrap items-center justify-between gap-2">
        <strong class="inline-flex items-center gap-1.5 text-[var(--accent-strong)]">
          <GitBranch class="h-3.5 w-3.5" />
          <span>{{ adventureChoices.nodeName }}</span>
        </strong>
        <button type="button" class="text-[11px] text-[var(--accent-strong)] hover:underline cursor-pointer" @click="emit('open-adventure')">
          {{ t('adventurePanelTitle') }}
        </button>
      </div>
      <p v-if="adventureChoices.reason" class="text-[var(--text-secondary)]">{{ adventureChoices.reason }}</p>
      <div class="flex flex-wrap gap-1.5">
        <DfButton
          v-for="opt in adventureChoices.options"
          :key="opt.choice_id"
          size="xs"
          variant="outline"
          :loading="busyKey === `adv:${opt.choice_id}`"
          @click="chooseAdventureBranch(opt.choice_id)"
        >
          {{ opt.choice_label || opt.choice_id }}
        </DfButton>
      </div>
    </article>

    <!-- Director Proposal Card -->
    <article
      v-if="directorProposal && directorKind"
      class="rounded-2xl border border-[var(--info)]/45 bg-[var(--info-soft)]/50 px-4 py-3 flex flex-wrap items-center justify-between gap-3 text-xs"
      data-testid="inline-director-proposal"
    >
      <div class="min-w-0 space-y-0.5">
        <div class="flex items-center gap-2">
          <span class="inline-flex items-center gap-1 font-bold text-[var(--info)] uppercase text-[10.5px]">
            <Sparkles class="h-3.5 w-3.5" />
            <span>{{ t('directorProposalLabel') }}</span>
          </span>
          <strong class="text-[var(--text-primary)]">{{ directorKind }}</strong>
        </div>
        <p v-if="directorConfidence" class="text-[11px] text-[var(--text-muted)]">
          {{ t('directorProposalConfidence') }} {{ directorConfidence }}
        </p>
      </div>
      <div class="flex items-center gap-1.5 shrink-0">
        <DfButton v-if="directorKind === 'combat'" size="xs" variant="primary" @click="emit('open-combat')">
          <Swords class="h-3.5 w-3.5" />
          <span>{{ t('combatToolsBtn') }}</span>
        </DfButton>
        <DfButton v-else-if="directorKind === 'party_decision' || directorKind === 'adventure_choice'" size="xs" variant="outline" @click="emit('open-adventure')">
          <Compass class="h-3.5 w-3.5" />
          <span>{{ t('adventurePanelTitle') }}</span>
        </DfButton>
      </div>
    </article>
  </div>
</template>
