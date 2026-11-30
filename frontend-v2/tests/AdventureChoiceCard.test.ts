import { mount } from '@vue/test-utils'
import { afterEach, describe, expect, it } from 'vitest'

import AdventureChoiceCard from '../src/features/adventures/AdventureChoiceCard.vue'
import { choiceCardCopy } from '../src/features/adventures/choiceCardCopy'
import { pendingAdventureChoice } from '../src/features/adventures/pendingChoice'
import { i18n } from '../src/i18n'

const gate = {
  id: 'gate', type: 'decision', name: '岔路口', choice_mode: 'exclusive',
  transitions: [
    { to: 'bridge', choice_id: 'bridge_route', choice_label: '过桥' },
    { to: 'tunnel', choice_id: 'tunnel_route', choice_label: '走隧道' },
  ],
}
const proposal = { proposal_id: 'proposal-1', node_id: 'gate', reason: '队伍甩掉了追兵。', evidence_rounds: [3] }
const choice = { proposalId: 'proposal-1', node: gate, reason: '队伍甩掉了追兵。', evidenceRounds: [3] }

function projection(overrides: Record<string, unknown> = {}) {
  return {
    nodes: [gate, { id: 'bridge', type: 'scene', transitions: [] }],
    progress: { active_nodes: ['gate'], completion_suggestions: [proposal] },
    ...overrides,
  }
}

let wrapper: ReturnType<typeof mount> | undefined

describe('pendingAdventureChoice', () => {
  it('finds the proposal that waits on an active choice node', () => {
    expect(pendingAdventureChoice(projection())).toEqual(choice)
  })

  it('ignores proposals on parallel nodes, finished nodes and nodes without branches', () => {
    const parallel = { ...gate, choice_mode: 'parallel' }
    expect(pendingAdventureChoice(projection({ nodes: [parallel] }))).toBeNull()
    expect(pendingAdventureChoice(projection({ progress: { active_nodes: ['bridge'], completion_suggestions: [proposal] } }))).toBeNull()
    expect(pendingAdventureChoice(projection({ nodes: [{ ...gate, transitions: [{ to: 'bridge' }] }] }))).toBeNull()
    expect(pendingAdventureChoice(null)).toBeNull()
  })
})

describe('AdventureChoiceCard', () => {
  afterEach(() => {
    wrapper?.unmount()
    wrapper = undefined
  })

  it('offers every declared branch and reports the chosen one', async () => {
    i18n.global.locale.value = 'zh-CN'
    wrapper = mount(AdventureChoiceCard, {
      props: { choice: choice, isGm: true, busy: false },
      global: { plugins: [i18n] },
    })

    expect(wrapper.get('[data-testid="adventure-choice-card"]').text()).toContain('叙事者认为「岔路口」可以收束')
    expect(wrapper.get('[data-testid="adventure-choice-card-gate-bridge_route"]').text()).toBe('确认队伍选择: 过桥')

    await wrapper.get('[data-testid="adventure-choice-card-gate-tunnel_route"]').trigger('click')
    await wrapper.get('[data-testid="adventure-choice-card-open"]').trigger('click')

    expect(wrapper.emitted('choose')).toEqual([['tunnel_route']])
    expect(wrapper.emitted('openPanel')).toHaveLength(1)
  })

  it('shows a refusal where the choice was made and blocks while submitting', () => {
    wrapper = mount(AdventureChoiceCard, {
      props: { choice: choice, isGm: true, busy: true, error: 'selected choice conditions are not satisfied' },
      global: { plugins: [i18n] },
    })

    expect(wrapper.get('[role="alert"]').text()).toBe('selected choice conditions are not satisfied')
    expect(wrapper.get('[data-testid="adventure-choice-card-gate-bridge_route"]').attributes('disabled')).toBeDefined()
  })

  it('names the request, not a confirmation, for a player and ships every locale', () => {
    wrapper = mount(AdventureChoiceCard, {
      props: { choice: choice, isGm: false, busy: false },
      global: { plugins: [i18n] },
    })

    expect(wrapper.get('[data-testid="adventure-choice-card-gate-bridge_route"]').text()).toBe('提出路线选择: 过桥')
    for (const locale of ['zh-CN', 'en', 'ja', 'de', 'ru'] as const) {
      const copy = choiceCardCopy(locale)
      expect(copy.title).not.toBe('')
      expect(copy.body).toContain('{node}')
      expect(copy.body).toContain('{reason}')
      expect(copy.open).not.toBe('')
    }
  })
})
