import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { i18n } from '@/lib/i18n'
import type { CurrencySystem } from '@/lib/currency'
import type { PlayerSeat } from '@/api/types'
import { playDeepApi } from '@/features/rulesets/api'
import PlayPaymentProposalModal from '../PlayPaymentProposalModal.vue'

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

describe('PlayPaymentProposalModal', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    i18n.global.locale.value = 'zh-CN'
    vi.restoreAllMocks()
  })

  it('converts editable display currency to canonical integer and parses up to 8 items with blank reason', async () => {
    const createSpy = vi.spyOn(playDeepApi, 'createPayment').mockResolvedValue({ ok: true })
    const wrapper = mount(PlayPaymentProposalModal, {
      props: {
        open: true,
        gameKey: 'g1',
        players: PLAYERS,
        activeUserId: 'p1',
        currencySystem: USD_SYSTEM,
        initialPayerUid: 'p1',
        initialRecipientUid: 'p2',
      },
      global: {
        plugins: [i18n],
        stubs: {
          DfModal: { template: '<div><slot /></div>', props: ['open', 'title'] },
        },
      },
    })

    expect(wrapper.text()).toContain(i18n.global.t('paymentProposalHelp'))
    expect(wrapper.text()).toContain('Dollar')

    await wrapper.find('[data-testid="payment-amount-input"]').setValue('12.50')
    await wrapper.find('[data-testid="payment-items-input"]').setValue('长剑、药水,火把\n绳索,1,2,3,4,多余项')
    await wrapper.find('[data-testid="payment-proposal-form"]').trigger('submit')

    expect(createSpy).toHaveBeenCalledTimes(1)
    expect(createSpy).toHaveBeenCalledWith('g1', {
      payer_uid: 'p1',
      recipient_uid: 'p2',
      source: 'gm_manual',
      amount: 1250,
      reason: '',
      items: ['长剑', '药水', '火把', '绳索', '1', '2', '3', '4'],
    })
    expect(wrapper.emitted('refresh')).toBeTruthy()
    expect(wrapper.emitted('update:open')?.[0]).toEqual([false])
  })

  it('locks payer and recipient in selfCheckout mode and submits player_self with initialItems', async () => {
    const createSpy = vi.spyOn(playDeepApi, 'createPayment').mockResolvedValue({ ok: true })
    const wrapper = mount(PlayPaymentProposalModal, {
      props: {
        open: true,
        gameKey: 'g1',
        players: PLAYERS,
        activeUserId: 'p2',
        selfCheckout: true,
        initialPayerUid: 'p2',
        initialItems: ['手电筒 × 2'],
      },
      global: {
        plugins: [i18n],
        stubs: {
          DfModal: { template: '<div><slot /></div>', props: ['open', 'title'] },
        },
      },
    })

    expect(wrapper.find('[data-testid="payment-payer-select"]').attributes('disabled')).toBeDefined()
    expect(wrapper.find('[data-testid="payment-recipient-select"]').attributes('disabled')).toBeDefined()
    expect((wrapper.find('[data-testid="payment-items-input"]').element as HTMLInputElement).value).toBe('手电筒 × 2')

    await wrapper.find('[data-testid="payment-amount-input"]').setValue('30')
    await wrapper.find('[data-testid="payment-proposal-form"]').trigger('submit')

    expect(createSpy).toHaveBeenCalledWith('g1', {
      payer_uid: 'p2',
      recipient_uid: 'p2',
      source: 'player_self',
      amount: 30,
      reason: '',
      items: ['手电筒 × 2'],
    })
  })
})
