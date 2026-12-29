import { beforeEach, describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { i18n } from '@/lib/i18n'
import type { PlayerSeat } from '@/api/types'
import RecoveryTab from '../RecoveryTab.vue'

const PLAYERS: PlayerSeat[] = [
  { user_id: 'p1', character_name: 'Alice' },
  { user_id: 'p2', character_name: 'Bob' },
]

describe('RecoveryTab', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'zh-CN'
  })

  it('submits overnight and therapy requests strictly within backend whitelist without reason', async () => {
    const recoveryData = {
      ok: true,
      supported: true,
      actions: [{ id: 'overnight' }, { id: 'therapy' }],
      actors: [
        { uid: 'p1', name: 'Alice', eligible: true, skills: [] },
        { uid: 'p2', name: 'Bob', eligible: true, skills: [{ id: 'psychoanalysis', name: '精神分析' }] },
      ],
      sources: [],
      intermissions: [],
      blockers: [],
    }

    const wrapper = mount(RecoveryTab, {
      props: { recoveryData, players: PLAYERS, activeUserId: 'p1', isGm: false, busy: false },
      global: { plugins: [i18n] },
    })

    // Overnight request must NOT include reason
    await wrapper.find('[data-testid="recovery-request-btn"]').trigger('click')
    const overnightPayload = wrapper.emitted('recovery-action')?.[0]
    expect(overnightPayload).toEqual(['request', { kind: 'overnight', actor_uid: 'p1' }])
    expect('reason' in (overnightPayload?.[1] as Record<string, unknown>)).toBe(false)

    // Switch to therapy -> includes healer_uid & skill_id, still no reason
    await wrapper.find('[data-testid="recovery-kind-select"]').setValue('therapy')
    await wrapper.find('[data-testid="recovery-request-btn"]').trigger('click')
    const therapyPayload = wrapper.emitted('recovery-action')?.[1]
    expect(therapyPayload).toEqual([
      'request',
      { kind: 'therapy', actor_uid: 'p1', healer_uid: 'p2', skill_id: 'psychoanalysis' },
    ])
  })

  it('supports per-row claim, GM reward with actor/resource/dice, and specific intermission luck', async () => {
    const recoveryData = {
      ok: true,
      supported: true,
      managed_resources: ['sanity', 'luck'],
      actors: [
        { uid: 'p1', name: 'Alice', eligible: true, skills: [] },
        { uid: 'p2', name: 'Bob', eligible: true, skills: [] },
      ],
      sources: [
        { id: 'src-1', kind: 'overnight', actor_uid: 'p1', status: 'pending' },
        { id: 'src-2', kind: 'reward', actor_uid: 'p2', status: 'approved', resource_key: 'sanity', resource_delta: '1d6' },
      ],
      intermissions: [
        { id: 'int-1', round: 3 },
        { id: 'int-2', round: 6 },
      ],
      blockers: [],
    }

    const wrapper = mount(RecoveryTab, {
      props: { recoveryData, players: PLAYERS, activeUserId: 'p1', isGm: true, busy: false },
      global: { plugins: [i18n] },
    })

    // Claim specifically the second source (src-2), not hardcoded [0]
    await wrapper.find('[data-testid="recovery-claim-src-2"]').trigger('click')
    expect(wrapper.emitted('recovery-action')?.[0]).toEqual(['claim', { source_id: 'src-2' }])

    // GM Reward with dice formula and selected actor/resource
    await wrapper.find('[data-testid="recovery-reward-actor-select"]').setValue('p2')
    await wrapper.find('[data-testid="recovery-reward-resource-select"]').setValue('luck')
    await wrapper.find('[data-testid="recovery-reward-delta-input"]').setValue('1d6')
    await wrapper.find('[data-testid="recovery-reward-reason-input"]').setValue('关键线索')
    await wrapper.find('[data-testid="recovery-reward-submit-btn"]').trigger('click')
    expect(wrapper.emitted('recovery-action')?.[1]).toEqual([
      'reward',
      { actor_uid: 'p2', resource_key: 'luck', resource_delta: '1d6', reason: '关键线索' },
    ])

    // GM Luck with selected intermission_id
    await wrapper.find('[data-testid="recovery-intermission-select"]').setValue('int-1')
    await wrapper.find('[data-testid="recovery-luck-btn"]').trigger('click')
    expect(wrapper.emitted('recovery-action')?.[2]).toEqual(['luck', { intermission_id: 'int-1' }])
  })
})
