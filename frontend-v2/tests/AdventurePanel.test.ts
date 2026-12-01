import { mount, flushPromises } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const { api, submitRulesetIntent } = vi.hoisted(() => ({
  api: vi.fn(),
  submitRulesetIntent: vi.fn(),
}))

vi.mock('../src/api/client', () => ({ api }))
vi.mock('../src/api/rulesets', () => ({ submitRulesetIntent }))
vi.mock('vue-router', () => ({ useRouter: () => ({ push: vi.fn() }) }))

import AdventurePanel from '../src/components/play/AdventurePanel.vue'
import { i18n } from '../src/i18n'

const suggestion = {
  proposal_id: 'proposal-1',
  node_id: 'gate',
  reason: '队伍已经找到钥匙并打开大门。',
  evidence_rounds: [1],
}
const secondSuggestion = {
  ...suggestion,
  proposal_id: 'proposal-2',
  node_id: 'gate-2',
  reason: '队伍已经完成第二道门。',
}

function response(withSuggestion = true) {
  return {
    ok: true,
    adventure: {
      binding: { adventure_id: 'test:adventure', version: '1.0.0' },
      available: true,
      format: 'diceframe:adventure-graph-v2',
      projection: {
        chapters: [{ id: 'chapter', name: '第一章' }],
        nodes: [{ id: 'gate', type: 'scene', chapter_id: 'chapter', name: '石门' }],
        objectives: [],
        milestones: [],
        progress: {
          active_nodes: ['gate'],
          completion_suggestions: withSuggestion ? [suggestion] : [],
        },
      },
    },
  }
}

function responseWithSuggestions(suggestions: typeof suggestion[]) {
  const value = response(false)
  value.adventure.projection.progress.completion_suggestions = suggestions
  return value
}

let wrappers: ReturnType<typeof mount>[] = []

describe('AdventurePanel completion reminders', () => {
  beforeEach(() => {
    localStorage.clear()
    i18n.global.locale.value = 'zh-CN'
    submitRulesetIntent.mockReset()
    submitRulesetIntent.mockResolvedValue({ ok: true })
    api.mockReset()
    api.mockImplementation(async (_path: string, _options?: unknown) => response(true))
  })

  afterEach(() => {
    wrappers.forEach(wrapper => wrapper.unmount())
    wrappers = []
    document.body.innerHTML = ''
  })

  it('keeps a badge after closing the floating notice and lets the GM ignore the pending suggestion', async () => {
    let dismissed = false
    api.mockImplementation(async (_path: string, _options?: unknown) => response(!dismissed))
    submitRulesetIntent.mockImplementation(async (_gameKey: string, intent: { type: string }) => {
      if (intent.type === 'adventure.completion_suggestion.dismiss') dismissed = true
      return { ok: true }
    })

    const wrapper = mount(AdventurePanel, {
      attachTo: document.body,
      props: { gameKey: 'web|room|bot', isGm: true },
      global: { plugins: [i18n] },
    })
    wrappers.push(wrapper)
    await flushPromises()

    expect(wrapper.get('[data-testid="adventure-suggestion-badge"]').text()).toBe('1')
    expect(document.body.querySelector('[data-testid="adventure-suggestion-toast"]')).toBeTruthy()
    ;(document.body.querySelector('[data-testid="adventure-suggestion-toast-close"]') as HTMLButtonElement).click()
    await flushPromises()
    expect(wrapper.element.querySelector('[data-testid="adventure-suggestion-badge"]')).toBeTruthy()

    await wrapper.get('[data-testid="adventure-panel-toggle"]').trigger('click')
    await flushPromises()
    expect(document.body.textContent).toContain(suggestion.reason)
    ;(document.body.querySelector('[data-testid="adventure-suggestion-ignore"]') as HTMLButtonElement).click()
    await flushPromises()

    expect(submitRulesetIntent).toHaveBeenCalledWith('web|room|bot', {
      type: 'adventure.completion_suggestion.dismiss',
      proposal_id: suggestion.proposal_id,
    })
    expect(wrapper.element.querySelector('[data-testid="adventure-suggestion-badge"]')).toBeNull()
  })

  it('never renders GM completion reminders in the player view', async () => {
    const wrapper = mount(AdventurePanel, {
      props: { gameKey: 'web|room|bot', isGm: false },
      global: { plugins: [i18n] },
    })
    wrappers.push(wrapper)
    await flushPromises()

    expect(wrapper.element.querySelector('[data-testid="adventure-suggestion-badge"]')).toBeNull()
    expect(document.body.querySelector('[data-testid="adventure-suggestion-toast"]')).toBeNull()
  })

  it('shows the next reminder after the current toast is closed', async () => {
    api.mockImplementation(async () => responseWithSuggestions([suggestion, secondSuggestion]))

    const wrapper = mount(AdventurePanel, {
      attachTo: document.body,
      props: { gameKey: 'web|room|bot', isGm: true },
      global: { plugins: [i18n] },
    })
    wrappers.push(wrapper)
    await flushPromises()

    expect(document.body.textContent).toContain('检查“石门”')
    ;(document.body.querySelector('[data-testid="adventure-suggestion-toast-close"]') as HTMLButtonElement).click()
    await flushPromises()

    expect(document.body.querySelector('[data-testid="adventure-suggestion-toast"]')?.getAttribute('data-proposal-id'))
      .toBe('proposal-2')
  })

  it('hands a proposal waiting on a choice node to the story area instead of the floating notice', async () => {
    let resolved = false
    const fork = () => ({
      ok: true,
      adventure: {
        binding: { adventure_id: 'test:adventure', version: '1.0.0' },
        available: true,
        format: 'diceframe:adventure-graph-v2',
        projection: {
          chapters: [{ id: 'chapter', name: '第一章' }],
          nodes: [{
            id: 'gate', type: 'decision', chapter_id: 'chapter', name: '岔路口', choice_mode: 'exclusive',
            transitions: [
              { to: 'bridge', choice_id: 'bridge_route', choice_label: '过桥' },
              { to: 'tunnel', choice_id: 'tunnel_route', choice_label: '走隧道' },
            ],
          }],
          objectives: [],
          milestones: [],
          progress: { active_nodes: ['gate'], completion_suggestions: resolved ? [] : [suggestion] },
        },
      },
    })
    api.mockImplementation(async () => fork())
    const wrapper = mount(AdventurePanel, {
      attachTo: document.body,
      props: { gameKey: 'web|room|bot', isGm: true },
      global: { plugins: [i18n] },
    })
    wrappers.push(wrapper)
    await flushPromises()

    expect(wrapper.emitted('pendingChoice')?.at(-1)?.[0]).toMatchObject({
      proposalId: 'proposal-1', node: { id: 'gate' }, reason: suggestion.reason,
    })
    expect(document.body.querySelector('[data-testid="adventure-suggestion-toast"]')).toBeNull()
    expect(wrapper.element.querySelector('[data-testid="adventure-suggestion-badge"]')).toBeNull()

    // The story area submits through the panel: one intent, one authority path.
    submitRulesetIntent.mockImplementation(async () => { resolved = true; return { ok: true } })
    expect(await wrapper.vm.completeNode('gate', 'tunnel_route')).toBe('')
    expect(submitRulesetIntent).toHaveBeenCalledWith('web|room|bot', {
      type: 'adventure.node.complete', node_id: 'gate', choice_id: 'tunnel_route',
    })
    expect(wrapper.emitted('pendingChoice')?.at(-1)?.[0]).toBeNull()
  })

  it('never hands a route to the player view', async () => {
    const wrapper = mount(AdventurePanel, {
      props: { gameKey: 'web|room|bot', isGm: false },
      global: { plugins: [i18n] },
    })
    wrappers.push(wrapper)
    await flushPromises()

    expect(wrapper.emitted('pendingChoice')?.every(([value]) => value === null)).toBe(true)
  })
})
