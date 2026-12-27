import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { i18n } from '@/lib/i18n'
import type { CurrencySystem } from '@/lib/currency'
import type { GameDetail, PlayerSeat } from '@/api/types'
import PlayInlineProposals from '../PlayInlineProposals.vue'

const USD_SYSTEM: CurrencySystem = {
  base_unit: 'cent',
  display_unit: 'dollar',
  units: [
    { id: 'cent', name: 'Cent', rate: 1 },
    { id: 'dollar', name: 'Dollar', symbol: '$', rate: 100 },
  ],
}

const PLAYERS: PlayerSeat[] = [
  { user_id: 'p1', character_name: 'Alice' },
  { user_id: 'p2', character_name: 'Bob' },
]

describe('PlayInlineProposals', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    i18n.global.locale.value = 'zh-CN'
    vi.restoreAllMocks()
  })

  it('renders pending_purchase_quotes for GM (create bill) and payer (self checkout)', async () => {
    const game = {
      game_key: 'g1',
      gm_uid: 'gm',
      pending_purchase_quotes: [
        { payer_uid: 'p1', target: '手电筒', quantity: 2 },
      ],
    } as unknown as GameDetail

    const gmWrapper = mount(PlayInlineProposals, {
      props: { gameKey: 'g1', game, players: PLAYERS, actorId: 'gm', isGm: true },
      global: { plugins: [i18n] },
    })
    expect(gmWrapper.find('[data-testid="inline-purchase-quote"]').text()).toContain('Alice')
    expect(gmWrapper.find('[data-testid="inline-purchase-quote"]').text()).toContain('手电筒 × 2')
    await gmWrapper.find('[data-testid="quote-gm-bill-btn"]').trigger('click')
    expect(gmWrapper.emitted('open-payment-quote')?.[0]).toEqual([
      { payerUid: 'p1', items: ['手电筒 × 2'], selfCheckout: false },
    ])

    const payerWrapper = mount(PlayInlineProposals, {
      props: { gameKey: 'g1', game, players: PLAYERS, actorId: 'p1', isGm: false },
      global: { plugins: [i18n] },
    })
    await payerWrapper.find('[data-testid="quote-self-checkout-btn"]').trigger('click')
    expect(payerWrapper.emitted('open-payment-quote')?.[0]).toEqual([
      { payerUid: 'p1', items: ['手电筒 × 2'], selfCheckout: true },
    ])

    const otherWrapper = mount(PlayInlineProposals, {
      props: { gameKey: 'g1', game, players: PLAYERS, actorId: 'p2', isGm: false },
      global: { plugins: [i18n] },
    })
    expect(otherWrapper.find('[data-testid="inline-purchase-quote"]').exists()).toBe(false)
  })

  it('shows payer/recipient, rewards, currency formatting, and respects isGm override for reward approval', () => {
    const game = {
      game_key: 'g1',
      gm_uid: 'other_gm',
      economy_proposals: [
        {
          id: 'pay-1',
          kind: 'payment',
          status: 'pending',
          approval_policy: 'payer',
          payer_uid: 'p1',
          recipient_uid: 'p2',
          amount: 1550,
          reason: '旅店住宿',
          rewards: [{ name: '房卡', category: 'item' }, '热汤'],
        },
        {
          id: 'rew-1',
          kind: 'reward',
          status: 'pending',
          approval_policy: 'gm',
          recipient_uid: 'p2',
          amount: 500,
          reason: '线索悬赏',
        },
      ],
    } as unknown as GameDetail

    // Owner GM whose actorId !== gm_uid still sees gm-policy rewards
    const gmWrapper = mount(PlayInlineProposals, {
      props: {
        gameKey: 'g1',
        game,
        players: PLAYERS,
        actorId: 'owner_admin',
        isGm: true,
        currencySystem: USD_SYSTEM,
      },
      global: { plugins: [i18n] },
    })
    const cards = gmWrapper.findAll('[data-testid="inline-economy-proposal"]')
    expect(cards).toHaveLength(2)
    expect(cards[0]!.text()).toContain(i18n.global.t('paymentPendingTitle'))
    expect(cards[0]!.text()).toContain('Alice')
    expect(cards[0]!.text()).toContain('Bob')
    expect(cards[0]!.text()).toContain('$15.50')
    expect(cards[0]!.text()).toContain('房卡 · 热汤')
    expect(cards[1]!.text()).toContain(i18n.global.t('economyRewardTitle'))
    expect(cards[1]!.text()).toContain('Bob')
    expect(cards[1]!.text()).toContain('$5.00')
  })
})
