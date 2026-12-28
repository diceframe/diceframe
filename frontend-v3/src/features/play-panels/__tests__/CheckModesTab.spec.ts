import { beforeEach, describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { i18n } from '@/lib/i18n'
import type { PlayerSeat } from '@/api/types'
import CheckModesTab from '../CheckModesTab.vue'

const PLAYERS: PlayerSeat[] = [
  { user_id: 'p1', character_name: 'Alice' },
]

describe('CheckModesTab', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'zh-CN'
  })

  it('populates mode options from seat previews and submits selected mode with optional reason', async () => {
    const checkModesData = {
      ok: true,
      revision: 2,
      run_id: 'r1',
      seats: [
        {
          uid: 'p1',
          name: 'Alice',
          kind: 'coc_bonus_penalty',
          context_id: 'round:2',
          previews: [
            { label: '奖励1', mode: 'bonus_1', sources: [] },
            { label: '惩罚2', mode: 'penalty_2', sources: [] },
          ],
        },
      ],
    }

    const wrapper = mount(CheckModesTab, {
      props: { checkModesData, players: PLAYERS, activeUserId: 'p1', isGm: false, busy: false },
      global: { plugins: [i18n] },
    })

    const select = wrapper.find('[data-testid="check-mode-select-p1"]')
    const optionValues = select.findAll('option').map(o => o.attributes('value'))
    expect(optionValues).toEqual(['bonus_1', 'penalty_2'])

    await select.setValue('penalty_2')
    await wrapper.find('[data-testid="check-mode-reason-p1"]').setValue('黑暗环境')
    await wrapper.find('[data-testid="check-mode-request-p1"]').trigger('click')

    expect(wrapper.emitted('check-mode')?.[0]).toEqual(['p1', 'request', 'penalty_2', '黑暗环境'])
  })

  it('shows GM approve (grant) and reject buttons for pending_request and falls back to standard modes when previews empty', async () => {
    const checkModesData = {
      ok: true,
      revision: 3,
      run_id: 'r1',
      seats: [
        {
          uid: 'p1',
          name: 'Alice',
          kind: 'd20_keep_high_low',
          context_id: 'combat:1:player:p1',
          previews: [],
          pending_request: { mode: 'disadvantage', reason: '昏暗照明' },
        },
      ],
    }

    const wrapper = mount(CheckModesTab, {
      props: { checkModesData, players: PLAYERS, activeUserId: 'gm', isGm: true, busy: false },
      global: { plugins: [i18n] },
    })

    const optionValues = wrapper.find('[data-testid="check-mode-select-p1"]').findAll('option').map(o => o.attributes('value'))
    expect(optionValues).toEqual(['advantage', 'disadvantage'])

    await wrapper.find('[data-testid="check-mode-approve-pending-p1"]').trigger('click')
    expect(wrapper.emitted('check-mode')?.[0]).toEqual(['p1', 'grant', 'disadvantage', '昏暗照明'])

    await wrapper.find('[data-testid="check-mode-reason-p1"]').setValue('火把已点燃')
    await wrapper.find('[data-testid="check-mode-reject-pending-p1"]').trigger('click')
    expect(wrapper.emitted('check-mode')?.[1]).toEqual(['p1', 'reject', undefined, '火把已点燃'])
  })
})
