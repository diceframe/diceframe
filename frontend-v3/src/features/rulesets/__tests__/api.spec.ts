import { beforeEach, describe, expect, it, vi } from 'vitest'

const mockApi = vi.fn()

vi.mock('@/api/client', () => ({
  api: (...args: unknown[]) => mockApi(...args),
  apiBlob: vi.fn(),
}))

vi.mock('@/lib/gestureEntropy', () => ({
  sampleGestureEntropy: () => ({ entropy: 'abc123', entropySource: 'timing' }),
}))

import { rulesetGameplayApi } from '@/api/modules/rulesetGameplay'
import { rulesetsApi } from '../api'

function calls() {
  return mockApi.mock.calls.map(([url, init]) => ({
    url,
    method: (init as { method?: string } | undefined)?.method,
    body: JSON.parse(String((init as { body?: string } | undefined)?.body || '{}')),
  }))
}

describe('ruleset gameplay API facades', () => {
  beforeEach(() => {
    mockApi.mockReset()
    mockApi.mockResolvedValue({ ok: true })
  })

  it.each([
    ['availableActions', ['g1']],
    ['planTemporaryEncounter', ['g1']],
    ['advanceCombatScheduler', ['g1']],
    ['resolveDecision', ['g1', 'd/1', { type: 'decision.resolve', decision_id: 'd/1' }]],
    ['restOptions', ['g1', 'u1']],
    ['spellOptions', ['g1', 'u1']],
    ['decideRest', ['g1', true, 'op-1']],
    ['ritualOptions', ['g1', 'u1']],
  ] as const)('delegates %s to the canonical gameplay module with the same request', async (method, args) => {
    await (rulesetGameplayApi[method] as (...a: readonly unknown[]) => Promise<unknown>)(...args)
    const canonical = calls()
    mockApi.mockReset()
    mockApi.mockResolvedValue({ ok: true })
    await (rulesetsApi[method] as (...a: readonly unknown[]) => Promise<unknown>)(...args)
    expect(calls()).toEqual(canonical)
  })

  it('keeps the exact payload for adventure commands without injecting entropy in both facades', async () => {
    const intent = {
      type: 'adventure.choice.request',
      node_id: 'gate',
      choice_id: 'bridge_route',
    }
    await rulesetsApi.submitIntent('g1', intent)
    expect(mockApi).toHaveBeenCalledTimes(1)
    expect(calls()).toEqual([
      { url: '/games/g1/intents', method: 'POST', body: intent },
    ])
    const fromFacade = calls()
    mockApi.mockReset()
    await rulesetGameplayApi.submitIntent('g1', intent)
    expect(calls()).toEqual(fromFacade)
  })

  it('still attaches gesture entropy to gameplay intents in both facades', async () => {
    const intent = { type: 'combat.end', intent_id: 'intent-1', expected_version: 2 }
    await rulesetsApi.submitIntent('g1', intent)
    expect(calls()).toEqual([
      {
        url: '/games/g1/intents',
        method: 'POST',
        body: { ...intent, entropy: 'abc123', entropy_source: 'timing' },
      },
    ])
    mockApi.mockReset()
    await rulesetGameplayApi.submitIntent('g1', intent)
    expect(calls()).toEqual([
      {
        url: '/games/g1/intents',
        method: 'POST',
        body: { ...intent, entropy: 'abc123', entropy_source: 'timing' },
      },
    ])
  })

  it('does not override caller-provided entropy in either facade', async () => {
    const intent = { type: 'combat.end', entropy: 'provided' }
    await rulesetsApi.submitIntent('g1', intent)
    expect(calls()).toEqual([{ url: '/games/g1/intents', method: 'POST', body: intent }])
    mockApi.mockReset()
    await rulesetGameplayApi.submitIntent('g1', intent)
    expect(calls()).toEqual([{ url: '/games/g1/intents', method: 'POST', body: intent }])
  })

  it('sets preview: true for previewIntent in both facades', async () => {
    const intent = { type: 'spell.cast', spell_ref: 'fireball' }
    await rulesetsApi.previewIntent('g1', intent)
    expect(calls()).toEqual([
      { url: '/games/g1/intents', method: 'POST', body: { ...intent, preview: true } },
    ])
    mockApi.mockReset()
    await rulesetGameplayApi.previewIntent('g1', intent)
    expect(calls()).toEqual([
      { url: '/games/g1/intents', method: 'POST', body: { ...intent, preview: true } },
    ])
  })

  it('keeps legacy rest and ritual body shapes on rulesetsApi', async () => {
    await rulesetsApi.submitRest('g1', 'u1', { rest: 'long' })
    await rulesetsApi.performRitual('g1', 'u1', { ritual_ref: 'alarm' })
    expect(calls()).toEqual([
      { url: '/games/g1/character/u1/rest', method: 'POST', body: { confirm_elapsed_time: true, rest: 'long' } },
      { url: '/games/g1/character/u1/ritual', method: 'POST', body: { confirm_elapsed_time: true, ritual_ref: 'alarm' } },
    ])
  })
})
