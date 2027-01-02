import type { JsonRecord } from '@/api/modules/rulesetGameplay'

export type TurnSubmitRetryAction = 'refetch_receipt' | 'human_redecision'

export function turnIdempotencyKey(): string {
  return globalThis.crypto?.randomUUID?.()
    || `turn-${Date.now()}-${Math.random().toString(16).slice(2)}`
}

/**
 * Distinguish "original operation may have settled, safely refetch by same key"
 * from "server rejected before/without settlement, human must re-decide".
 */
export function classifyTurnSubmitFailure(err: unknown): TurnSubmitRetryAction {
  const status = err && typeof err === 'object' && 'status' in err
    ? Number((err as { status?: unknown }).status)
    : NaN
  if (!Number.isFinite(status) || status <= 0) {
    // Network loss / fetch failure: server may already have committed.
    return 'refetch_receipt'
  }
  if (status >= 500) return 'refetch_receipt'
  if (status === 408 || status === 409 || status === 429) return 'refetch_receipt'
  return 'human_redecision'
}

/** Project a replayed segment receipt into turn_control for inline GM display. */
export function withRefetchedTurnReceipt<T extends JsonRecord>(res: T): T {
  if (!res || typeof res !== 'object') return res
  const result = res.result as JsonRecord | null | undefined
  const gp = res.gameplay as JsonRecord | null | undefined
  const tc = gp?.turn_control as JsonRecord | null | undefined
  if (
    !result || result.replayed !== true
    || !result.outcome_receipt || typeof result.outcome_receipt !== 'object'
    || !gp || !tc || typeof tc !== 'object'
  ) {
    return res
  }
  const receipt = result.outcome_receipt as JsonRecord
  return {
    ...res,
    gameplay: {
      ...gp,
      turn_control: {
        ...tc,
        latest_receipt: receipt,
        outcome_receipt: receipt,
      },
    },
  }
}
