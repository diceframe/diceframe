import { ref } from 'vue'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '@/api/apiError'
import { usePlayRulesetGameplay } from '../usePlayRulesetGameplay'

const mockAvailableActions = vi.fn()
const mockSubmitIntent = vi.fn()

vi.mock('@/api/modules/rulesetGameplay', () => ({
  rulesetGameplayApi: {
    availableActions: (...args: unknown[]) => mockAvailableActions(...args),
    submitIntent: (...args: unknown[]) => mockSubmitIntent(...args),
    resolveDecision: vi.fn(),
  },
}))

describe('usePlayRulesetGameplay C06 turn idempotency and retry', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    mockAvailableActions.mockReset()
    mockSubmitIntent.mockReset()
    mockAvailableActions.mockResolvedValue({ ok: true, gameplay: { state_version: 9, turn_control: {} } })
  })

  it('attaches a stable idempotency_key and refetches original receipt on network loss', async () => {
    const gameKey = ref('g-c06')
    const onRefresh = vi.fn()
    const receipt = { receipt_ref: 'batch-r1', intent_type: 'dodge', ledger_confirmed: true }
    mockSubmitIntent
      .mockRejectedValueOnce(new TypeError('Failed to fetch'))
      .mockResolvedValueOnce({
        ok: true,
        gameplay: { state_version: 10, turn_control: { latest_receipt: null } },
        result: { replayed: true, receipt_ref: 'batch-r1', outcome_receipt: receipt },
      })

    const state = usePlayRulesetGameplay(gameKey, onRefresh)
    await state.submitRulesetIntent({
      type: 'dodge', actor_id: 'enemy:g1', session_id: 'sess-1',
      combat_revision: 9, controller_epoch: 1, timeline_id: 'tl-1',
    })

    expect(mockSubmitIntent).toHaveBeenCalledTimes(2)
    const first = mockSubmitIntent.mock.calls[0]?.[1] as Record<string, unknown>
    const second = mockSubmitIntent.mock.calls[1]?.[1] as Record<string, unknown>
    expect(typeof first.idempotency_key).toBe('string')
    expect(String(first.idempotency_key).length).toBeGreaterThan(8)
    expect(second.idempotency_key).toBe(first.idempotency_key)
    expect(second.intent_id).toBe(first.intent_id)
    expect(second.session_id).toBe('sess-1')
    expect(second.combat_revision).toBe(9)
    expect((state.gameplayRes.value?.gameplay?.turn_control as Record<string, unknown>)?.latest_receipt).toMatchObject({ receipt_ref: 'batch-r1' })
  })

  it('treats 4xx choice_not_in_set as human redecision without blind write retry', async () => {
    const gameKey = ref('g-c06')
    mockSubmitIntent.mockRejectedValueOnce(new ApiError('not in set', 422, 'choice_not_in_set'))

    const state = usePlayRulesetGameplay(gameKey, vi.fn())
    await state.submitRulesetIntent({
      type: 'dodge', actor_id: 'enemy:g1', session_id: 'sess-1',
      combat_revision: 9, controller_epoch: 1,
    })

    expect(mockSubmitIntent).toHaveBeenCalledTimes(1)
    expect(mockAvailableActions).toHaveBeenCalled()
  })

  it('does not auto-retry timeline_mismatch or idempotency_conflict on 422', async () => {
    const gameKey = ref('g-c06')
    mockSubmitIntent
      .mockRejectedValueOnce(new ApiError('timeline', 422, 'timeline_mismatch'))
      .mockRejectedValueOnce(new ApiError('conflict', 422, 'idempotency_conflict'))

    const state = usePlayRulesetGameplay(gameKey, vi.fn())
    await state.submitRulesetIntent({ type: 'dodge', session_id: 's1' })
    await state.submitRulesetIntent({ type: 'dodge', session_id: 's1' })
    expect(mockSubmitIntent).toHaveBeenCalledTimes(2)
  })
})
