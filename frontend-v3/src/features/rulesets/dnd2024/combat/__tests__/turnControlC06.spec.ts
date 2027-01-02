import { describe, expect, it } from 'vitest'
import {
  classifyTurnSubmitFailure,
  withRefetchedTurnReceipt,
} from '@/features/rulesets/turnRetry'
import {
  withTurnFences,
  type TurnControlProjection,
} from '../turnControlBridge'

describe('turnControlBridge C06 timeline, idempotency and retry classification', () => {
  const tc: TurnControlProjection = {
    actor_ref: 'enemy:g1',
    decision_session_id: 'sess-1',
    combat_revision: 7,
    controller_epoch: 3,
    can_control: true,
    timeline_id: 'tl-abc',
  }

  it('withTurnFences attaches timeline_id and stable caller idempotency_key', () => {
    const out = withTurnFences({ type: 'dodge', idempotency_key: 'key-keep' }, tc, 'enemy:g1')
    expect(out.timeline_id).toBe('tl-abc')
    expect(out.idempotency_key).toBe('key-keep')
    const out2 = withTurnFences({ type: 'dodge' }, tc, 'enemy:g1')
    expect(typeof out2.idempotency_key).toBe('string')
  })

  it('classifies refetchable transport/5xx/timeout vs human redecision 4xx', () => {
    expect(classifyTurnSubmitFailure(new TypeError('network down'))).toBe('refetch_receipt')
    expect(classifyTurnSubmitFailure({ status: 503, code: 'turn_control_save_failed' })).toBe('refetch_receipt')
    expect(classifyTurnSubmitFailure({ status: 408, code: 'REQUEST_TIMEOUT' })).toBe('refetch_receipt')
    expect(classifyTurnSubmitFailure({ status: 409, code: 'REWRITE_IN_PROGRESS' })).toBe('refetch_receipt')
    expect(classifyTurnSubmitFailure({ status: 422, code: 'choice_not_in_set' })).toBe('human_redecision')
    expect(classifyTurnSubmitFailure({ status: 422, code: 'timeline_mismatch' })).toBe('human_redecision')
    expect(classifyTurnSubmitFailure({ status: 422, code: 'stale_epoch' })).toBe('human_redecision')
    expect(classifyTurnSubmitFailure({ status: 403, code: 'gm_only' })).toBe('human_redecision')
  })

  it('withRefetchedTurnReceipt surfaces replayed outcome_receipt inline for GM panel', () => {
    const receipt = { receipt_ref: 'batch-9', intent_type: 'attack' }
    const res = withRefetchedTurnReceipt({
      ok: true,
      gameplay: { turn_control: { can_control: false, latest_receipt: null } },
      result: { replayed: true, outcome_receipt: receipt },
    })
    const t = (res.gameplay?.turn_control || {}) as Record<string, unknown>
    expect(t.latest_receipt).toMatchObject({ receipt_ref: 'batch-9' })
  })
})
