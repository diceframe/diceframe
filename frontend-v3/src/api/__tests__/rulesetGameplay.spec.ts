import { beforeEach, describe, expect, it, vi } from 'vitest'

const mockApi = vi.fn()

vi.mock('@/api/client', () => ({
  api: (...args: unknown[]) => mockApi(...args),
  apiBlob: vi.fn(),
}))

vi.mock('@/lib/gestureEntropy', () => ({
  sampleGestureEntropy: () => ({ entropy: 'ent', entropySource: 'timing' }),
}))

import { rulesetGameplayApi } from '../modules/rulesetGameplay'

describe('rulesetGameplayApi canonical requests', () => {
  beforeEach(() => {
    mockApi.mockReset()
    mockApi.mockResolvedValue({ ok: true })
  })

  it('posts to the combat scheduler advance endpoint with an empty body', async () => {
    await rulesetGameplayApi.advanceCombatScheduler('g/1')
    expect(mockApi).toHaveBeenCalledWith('/games/g%2F1/combat/scheduler/advance', {
      method: 'POST',
      body: '{}',
    })
  })

  it('injects entropy only for non-adventure intents without entropy', async () => {
    await rulesetGameplayApi.submitIntent('g1', { type: 'combat.end' })
    await rulesetGameplayApi.submitIntent('g1', { type: 'adventure.node.complete' })
    expect(mockApi.mock.calls[0]?.[1]).toEqual({
      method: 'POST',
      body: JSON.stringify({ type: 'combat.end', entropy: 'ent', entropy_source: 'timing' }),
    })
    expect(mockApi.mock.calls[1]?.[1]).toEqual({
      method: 'POST',
      body: JSON.stringify({ type: 'adventure.node.complete' }),
    })
  })
})
