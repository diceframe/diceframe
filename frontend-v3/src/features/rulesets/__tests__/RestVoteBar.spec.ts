import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import RestVoteBar from '../RestVoteBar.vue'
import { rulesetGameplayApi } from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'

vi.mock('@/stores/useToastStore', () => ({
  useToastStore: () => ({ success: vi.fn(), error: vi.fn(), info: vi.fn(), warning: vi.fn() }),
}))

function session(over: Record<string, unknown> = {}) {
  return {
    status: 'collecting',
    rest: 'long',
    blocked: false,
    participants: [
      { user_id: 'u1', character_name: 'Aria', status: 'submitted', vote: 'agree' },
      { user_id: 'u2', character_name: 'Borin', status: 'waiting', vote: null },
    ],
    ...over,
  }
}

function mountBar(props: Record<string, unknown> = {}) {
  return mount(RestVoteBar, {
    props: {
      gameKey: 'g1',
      targetUid: 'u2',
      restType: 'long',
      revision: 3,
      session: session(),
      plans: [],
      busy: false,
      ...props,
    },
  })
}

describe('RestVoteBar', () => {
  beforeEach(() => {
    useAppLocale().locale.value = 'zh-CN'
    vi.restoreAllMocks()
  })

  it('shows every ballot state and casts the three vote types', async () => {
    const submit = vi.spyOn(rulesetGameplayApi, 'submitRest').mockResolvedValue({ ok: true })
    const wrapper = mountBar()
    expect(wrapper.text()).toContain('Aria')
    expect(wrapper.text()).toContain('未投票')

    await wrapper.find('[data-testid="rest-vote-agree"]').trigger('click')
    expect(wrapper.emitted('agree')).toHaveLength(1)
    expect(submit).not.toHaveBeenCalled()

    await wrapper.find('[data-testid="rest-vote-abstain"]').trigger('click')
    await flushPromises()
    expect(submit).toHaveBeenCalledWith(
      'g1', 'u2', 'long', {}, 3, expect.any(String), { vote: 'agree_abstain' },
    )

    await wrapper.find('[data-testid="rest-vote-disagree"]').trigger('click')
    await flushPromises()
    expect(submit).toHaveBeenLastCalledWith(
      'g1', 'u2', 'long', {}, 3, expect.any(String), { vote: 'disagree' },
    )
    expect(wrapper.emitted('refresh')?.length).toBeGreaterThanOrEqual(2)
    wrapper.unmount()
  })

  it('shows disagreement as blocking and offers the GM verdict only once the vote passes', async () => {
    const decide = vi.spyOn(rulesetGameplayApi, 'decideRest').mockResolvedValue({ ok: true })
    const blocked = mountBar({ session: session({ blocked: true, disagree_count: 1 }), isGm: true })
    expect(blocked.text()).toContain('有成员不同意')
    expect(blocked.find('[data-testid="rest-decide-approve"]').exists()).toBe(false)
    blocked.unmount()

    const playerWaiting = mountBar({ session: session({ status: 'awaiting_approval' }), isGm: false })
    expect(playerWaiting.text()).toContain('等待 GM 裁决')
    expect(playerWaiting.find('[data-testid="rest-decide-approve"]').exists()).toBe(false)
    expect(playerWaiting.find('[data-testid="rest-decide-reject"]').exists()).toBe(false)
    playerWaiting.unmount()

    const waiting = mountBar({ session: session({ status: 'awaiting_approval' }), isGm: true })
    expect(waiting.find('[data-testid="rest-vote-abstain"]').exists()).toBe(false)
    expect(waiting.text()).toContain('等待 GM 裁决')
    await waiting.find('[data-testid="rest-decide-approve"]').trigger('click')
    await flushPromises()
    expect(decide).toHaveBeenCalledWith('g1', true, expect.any(String))
    waiting.unmount()
  })

  it('lists open plans and pauses or resumes the selected character only', async () => {
    const pause = vi.spyOn(rulesetGameplayApi, 'pauseRestPlan').mockResolvedValue({ ok: true })
    const resume = vi.spyOn(rulesetGameplayApi, 'resumeRestPlan').mockResolvedValue({ ok: true })
    const wrapper = mountBar({
      session: null,
      plans: [
        { user_id: 'u1', character_name: 'Aria', rest: 'long', status: 'completed', remaining_minutes: 0 },
        { user_id: 'u2', character_name: 'Borin', rest: 'long', status: 'active', remaining_minutes: 240 },
      ],
    })
    expect(wrapper.find('[data-testid="rest-vote-bar"]').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('Aria')
    expect(wrapper.text()).toContain('Borin')
    expect(wrapper.text()).toContain('剩余 240 分钟')
    await wrapper.find('[data-testid="rest-plan-active"]').trigger('click')
    await flushPromises()
    expect(pause).toHaveBeenCalledWith('g1', 'u2')
    wrapper.unmount()

    const paused = mountBar({
      session: null,
      plans: [
        { user_id: 'u2', character_name: 'Borin', rest: 'short', status: 'paused', remaining_minutes: 30 },
      ],
    })
    expect(paused.text()).toContain('已暂停（保留进度）')
    await paused.find('[data-testid="rest-plan-paused"]').trigger('click')
    await flushPromises()
    expect(resume).toHaveBeenCalledWith('g1', 'u2')
    paused.unmount()
  })
})
