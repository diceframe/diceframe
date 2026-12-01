import { computed, nextTick, ref, watch, type ComputedRef, type Ref } from 'vue'
import { api } from '@/api/client'
import type { GameDetail, PendingPayment, Player, RuleMeta } from '@/api/types'
import { isEconomyProposalActionable, isNonBlockingPersonalPurchase, nextEconomyProposal } from '@/features/play/economyPrompts'
import type { PlaySessionLifecycle } from '@/features/play/usePlaySessionLifecycle'
import { isAbortError } from '@/utils/abort'
import type { CurrencySystem } from '@/utils/currency'
import { currencyEditableUnitLabel } from '@/utils/currency'
import { currencyLabel } from '@/utils/ruleSchema'

export interface PlayEconomyOptions {
  session: PlaySessionLifecycle
  detail: Ref<GameDetail | null>
  players: Ref<Player[]>
  isGm: ComputedRef<boolean> | Ref<boolean>
  actorId: ComputedRef<string>
  ruleMeta: Ref<RuleMeta>
  refreshGame: (silent?: boolean) => Promise<boolean | undefined>
  t: (key: string, params?: Record<string, string | number>) => string
  formatError: (error: unknown) => string
  toast: {
    success: (message: string) => void
    error: (message: string) => void
  }
  focusEconomyCard: () => void
}

export function usePlayEconomy(options: PlayEconomyOptions) {
  const { session, detail, players, isGm, actorId, ruleMeta, refreshGame, t, formatError, toast, focusEconomyCard } = options

  const pendingPay = ref<PendingPayment | null>(null)
  const payResolving = ref(false)
  const dismissedPaymentIds = ref<Set<string>>(new Set())

  const showPaymentComposer = ref(false)
  const composerPayerUid = ref('')
  const composerInitialItems = ref<string[]>([])
  const composerSelfCheckout = ref(false)
  const composerRecipientUid = ref('')
  const paymentBusy = ref(false)

  const economyCurrencyName = computed(() => currencyLabel(ruleMeta.value))
  const economyCurrencySystem = computed<CurrencySystem | null>(() => ruleMeta.value.currency_system || null)
  const economyEditableUnitSuffix = computed(() => {
    // 奖励上限输入按可编辑单位解析（rate=3 等结构回退 base unit），标签必须一致。
    const name = currencyEditableUnitLabel(economyCurrencySystem.value)
    return name ? `（${name}）` : ''
  })

  const purchaseQuotes = computed(() => detail.value?.pending_purchase_quotes || [])
  const economyProposalList = computed(() => detail.value?.economy_proposals || [])
  const actionableEconomyProposals = computed(() => economyProposalList.value.filter(proposal => (
    isEconomyProposalActionable(
      proposal,
      actorId.value,
      String(detail.value?.gm_uid || ''),
    )
  )))
  const pendingEconomyCount = computed(() => actionableEconomyProposals.value.length)

  session.onSessionChange(() => {
    pendingPay.value = null
    payResolving.value = false
    dismissedPaymentIds.value = new Set()
    showPaymentComposer.value = false
    paymentBusy.value = false
  })

  watch(actionableEconomyProposals, (list) => {
    const activeIds = new Set(list.map(item => String(item.id || item.payment_id || '')).filter(Boolean))
    const currentId = String(pendingPay.value?.id || pendingPay.value?.payment_id || '')
    if (currentId && !activeIds.has(currentId)) pendingPay.value = null
    dismissedPaymentIds.value = new Set(
      [...dismissedPaymentIds.value].filter(id => activeIds.has(id)),
    )
    const mine = nextEconomyProposal(
      list,
      actorId.value,
      String(detail.value?.gm_uid || ''),
      dismissedPaymentIds.value,
    )
    const mineId = String(mine?.id || mine?.payment_id || '')
    if (mine && (!pendingPay.value || currentId !== mineId)) pendingPay.value = mine
  }, { immediate: true, deep: true })

  function quotePlayerName(uid?: string): string {
    return players.value.find(player => player.user_id === uid)?.character_name || uid || '—'
  }

  function economyPlayerName(uid?: string): string {
    if (!uid) return '—'
    return players.value.find(player => player.user_id === uid)?.character_name || uid
  }

  function openPaymentComposer() {
    const first = players.value[0]?.user_id || ''
    composerPayerUid.value = first
    composerRecipientUid.value = first
    composerInitialItems.value = []
    composerSelfCheckout.value = false
    showPaymentComposer.value = true
  }

  function openQuoteComposer(quote: { payer_uid: string; target: string; quantity: number }) {
    composerPayerUid.value = quote.payer_uid
    composerRecipientUid.value = quote.payer_uid
    composerInitialItems.value = Array.from(
      { length: Math.max(1, Math.min(8, quote.quantity)) },
      () => quote.target,
    )
    // 玩家只能给自己出价（服务端同样强制）；GM 代开时保持 gm_manual。
    composerSelfCheckout.value = !isGm.value && quote.payer_uid === actorId.value
    showPaymentComposer.value = true
  }

  async function createPaymentProposal(payload: {
    payer_uid: string
    recipient_uid: string
    amount: number
    reason: string
    items: string[]
  }) {
    if (!payload.payer_uid || payload.amount < 1) return
    await session.runExclusive('payment:create', async (snap) => {
      paymentBusy.value = true
      try {
        await api(`/games/${encodeURIComponent(snap.gameKey)}/payments`, {
          method: 'POST',
          body: JSON.stringify(composerSelfCheckout.value
            ? { ...payload, source: 'player_self' }
            : payload),
          signal: snap.signal,
        })
        if (!snap.isCurrent()) return
        showPaymentComposer.value = false
        await refreshGame(true)
        if (!snap.isCurrent()) return
        toast.success(t('paymentProposalCreated'))
      } catch (e: unknown) {
        if (isAbortError(e) || !snap.isCurrent()) return
        toast.error(formatError(e))
      } finally {
        if (snap.isCurrent()) paymentBusy.value = false
      }
    })
  }

  function postponePendingPay() {
    const id = String(pendingPay.value?.id || pendingPay.value?.payment_id || '')
    if (id) dismissedPaymentIds.value = new Set([...dismissedPaymentIds.value, id])
    pendingPay.value = null
  }

  function pendingEconomyDismissLabel(proposal: PendingPayment): string {
    return isNonBlockingPersonalPurchase(proposal) ? t('economyPostpone') : t('economyViewLater')
  }

  function pendingEconomyHelp(proposal: PendingPayment): string {
    if (isNonBlockingPersonalPurchase(proposal)) return t('economyPersonalPurchaseHelp')
    return proposal.kind === 'reward'
      ? t('economyRewardHelp')
      : t('gmPaymentHelp')
  }

  function reopenPendingEconomy() {
    const proposal = actionableEconomyProposals.value[0]
    if (!proposal) return
    const id = String(proposal.id || proposal.payment_id || '')
    if (id) {
      const next = new Set(dismissedPaymentIds.value)
      next.delete(id)
      dismissedPaymentIds.value = next
    }
    pendingPay.value = proposal
    void nextTick(() => focusEconomyCard())
  }

  async function resolvePay(accepted: boolean) {
    const p = pendingPay.value
    if (!p || !p.id || payResolving.value) return
    await session.runExclusive(`payment:resolve:${p.id}`, async (snap) => {
      payResolving.value = true
      try {
        const result = await api<{ committed?: boolean; awaiting_uids?: string[] }>(
          `/games/${encodeURIComponent(snap.gameKey)}/payments/${encodeURIComponent(p.id!)}`,
          { method: 'POST', body: JSON.stringify({ accepted }), signal: snap.signal },
        )
        if (!snap.isCurrent()) return
        const resolvedId = String(p.id || p.payment_id || '')
        if (resolvedId) {
          const next = new Set(dismissedPaymentIds.value)
          next.delete(resolvedId)
          dismissedPaymentIds.value = next
        }
        pendingPay.value = null
        await refreshGame()
        if (!snap.isCurrent()) return
        toast.success(accepted && result.committed === false
          ? t('economyApprovalRecorded')
          : accepted
            ? (p.kind === 'reward' ? t('economyRewardApproved') : t('paid'))
            : (p.kind === 'reward' ? t('economyRewardRejected') : t('paymentRejected')))
      } catch (e: unknown) {
        if (isAbortError(e) || !snap.isCurrent()) return
        toast.error(formatError(e))
        // 刷新 detail：若后端已自动取消该支付（如金币不足），pending 消失后 watch 不再重弹
        pendingPay.value = null
        await refreshGame().catch(() => undefined)
      } finally {
        if (snap.isCurrent()) payResolving.value = false
      }
    })
  }

  return {
    pendingPay,
    payResolving,
    showPaymentComposer,
    composerPayerUid,
    composerInitialItems,
    composerSelfCheckout,
    composerRecipientUid,
    paymentBusy,
    economyCurrencyName,
    economyCurrencySystem,
    economyEditableUnitSuffix,
    purchaseQuotes,
    pendingEconomyCount,
    quotePlayerName,
    economyPlayerName,
    openPaymentComposer,
    openQuoteComposer,
    createPaymentProposal,
    postponePendingPay,
    pendingEconomyDismissLabel,
    pendingEconomyHelp,
    reopenPendingEconomy,
    resolvePay,
  }
}
