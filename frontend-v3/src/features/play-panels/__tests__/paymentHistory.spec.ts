import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import type { GameDetail, PlayerSeat } from '@/api/types'
import PlayPaymentHistory from '../PlayPaymentHistory.vue'
import {
  currencyLabelForRecord,
  formatPaymentTime,
  paymentAmountPrefix,
  paymentKindKey,
  playerDisplayName,
  readPaymentHistory,
} from '../paymentHistory'

const t = (key: string) => key

describe('payment history projection helpers', () => {
  it('normalizes server transaction rows and ignores malformed entries', () => {
    const game = {
      economy_transactions: [
        {
          id: 'tx-1',
          kind: 'purchase',
          status: 'committed',
          amount: 12,
          payer_uid: 'p1',
          recipient_uid: 'p1',
          reason: '长剑',
          items: ['长剑', ''],
          round: 3,
          committed_at: '2026-12-22T00:00:00Z',
        },
        null,
        'bad',
        { id: 'tx-2', amount: 'not-a-number' },
      ],
    } as unknown as GameDetail

    const rows = readPaymentHistory(game)
    expect(rows).toHaveLength(2)
    expect(rows[0]).toMatchObject({
      id: 'tx-1',
      kind: 'purchase',
      status: 'committed',
      settlement_stage: 'final',
      amount: 12,
      payer_uid: 'p1',
      items: ['长剑'],
      round: 3,
    })
    expect(rows[1]?.amount).toBe(0)
    expect(readPaymentHistory(null)).toEqual([])
  })

  it('maps kinds, amount signs and player names without hardcoded UI copy', () => {
    const players: PlayerSeat[] = [
      { user_id: 'p1', character_name: 'Aerin' },
      { user_id: 'p2', character_name: 'Bram' },
    ]
    expect(paymentKindKey('payment')).toBe('paymentHistoryKindPayment')
    expect(paymentKindKey('purchase')).toBe('paymentHistoryKindPurchase')
    expect(paymentKindKey('refund')).toBe('paymentHistoryKindRefund')
    expect(paymentAmountPrefix('refund')).toBe('+')
    expect(paymentAmountPrefix('payment')).toBe('-')
    expect(playerDisplayName('p1', players, t)).toBe('Aerin')
    expect(playerDisplayName('missing', players, t)).toBe('missing')
    expect(playerDisplayName('', players, t)).toBe('paymentHistoryWorld')
  })

  it('resolves the currency label from the payer sheet and formats timestamps safely', () => {
    const players: PlayerSeat[] = [{
      user_id: 'p1',
      character_name: 'Aerin',
      character_sheet: { currency: { amount: 30, label: '灵石' } },
    }]
    const record = readPaymentHistory({
      economy_transactions: [{ id: 'tx', kind: 'payment', amount: 5, payer_uid: 'p1' }],
    } as unknown as GameDetail)[0]!
    expect(currencyLabelForRecord(record, null, players, t)).toBe('灵石')
    expect(formatPaymentTime('', 'en')).toBe('')
    expect(formatPaymentTime('not-a-date', 'en')).toBe('')
    expect(formatPaymentTime('2026-12-22T00:00:00Z', 'en')).not.toBe('')
  })
})

describe('PlayPaymentHistory component', () => {
  it('renders settled rows and the empty state', () => {
    const players: PlayerSeat[] = [{
      user_id: 'p1',
      character_name: 'Aerin',
      character_sheet: { currency: { amount: 30, label: '灵石' } },
    }, { user_id: 'p2', character_name: 'Bram' }]
    const game = {
      economy_transactions: [{
        id: 'tx-1',
        kind: 'purchase',
        status: 'committed',
        settlement_stage: 'final',
        amount: 12,
        payer_uid: 'p1',
        recipient_uid: 'p2',
        reason: '长剑',
        items: ['长剑'],
        round: 2,
        committed_at: '2026-12-22T00:00:00Z',
      }],
    } as unknown as GameDetail

    const wrapper = mount(PlayPaymentHistory, {
      props: { game, players, isGm: true },
    })
    const rows = wrapper.findAll('[data-testid="payment-history-row"]')
    expect(rows).toHaveLength(1)
    expect(rows[0]!.text()).toContain('长剑')
    expect(rows[0]!.text()).toContain('-12')
    expect(rows[0]!.text()).toContain('灵石')
    expect(rows[0]!.text()).toContain('Aerin')
    expect(rows[0]!.text()).toContain('Bram')

    const empty = mount(PlayPaymentHistory, {
      props: { game: { game_key: 'g' } as GameDetail, players },
    })
    expect(empty.find('[data-testid="payment-history-empty"]').exists()).toBe(true)

    const multiUnit = mount(PlayPaymentHistory, {
      props: {
        game: {
          economy_transactions: [{ id: 'tx-usd', kind: 'purchase', status: 'committed', amount: 1250, payer_uid: 'p1', reason: '手电筒' }],
        } as unknown as GameDetail,
        players,
        currencySystem: {
          base_unit: 'cent',
          display_unit: 'dollar',
          units: [
            { id: 'cent', name: 'Cent', rate: 1 },
            { id: 'dollar', name: 'Dollar', symbol: '$', rate: 100 },
          ],
        },
      },
    })
    expect(multiUnit.find('[data-testid="payment-history-row"]').text()).toContain('-$12.50')
  })
})
