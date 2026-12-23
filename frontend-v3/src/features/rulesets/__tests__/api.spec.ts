import { beforeEach, describe, expect, it, vi } from 'vitest'

const mockApi = vi.fn()

vi.mock('@/api/client', () => ({
  api: (...args: unknown[]) => mockApi(...args),
  apiBlob: vi.fn(),
}))

vi.mock('@/lib/gestureEntropy', () => ({
  sampleGestureEntropy: () => ({ entropy: 'abc123', entropySource: 'timing' }),
}))

import { rulesetsApi } from '../api'

describe('rulesetsApi.submitIntent', () => {
  beforeEach(() => {
    mockApi.mockReset()
    mockApi.mockResolvedValue({ ok: true })
  })

  it('keeps the exact payload for adventure commands without injecting entropy', async () => {
    await rulesetsApi.submitIntent('g1', {
      type: 'adventure.choice.request',
      node_id: 'gate',
      choice_id: 'bridge_route',
    })
    expect(mockApi).toHaveBeenCalledTimes(1)
    const init = mockApi.mock.calls[0]?.[1] as { body?: string } | undefined
    expect(JSON.parse(String(init?.body || '{}'))).toEqual({
      type: 'adventure.choice.request',
      node_id: 'gate',
      choice_id: 'bridge_route',
    })
  })

  it('still attaches gesture entropy to gameplay intents', async () => {
    await rulesetsApi.submitIntent('g1', {
      type: 'combat.end',
      intent_id: 'intent-1',
      expected_version: 2,
    })
    const init = mockApi.mock.calls[0]?.[1] as { body?: string } | undefined
    const body = JSON.parse(String(init?.body || '{}')) as Record<string, unknown>
    expect(body.type).toBe('combat.end')
    expect(body.entropy).toBe('abc123')
    expect(body.entropy_source).toBe('timing')
  })
})
