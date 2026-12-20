import type { WorldSummary } from '@/api/types'

const TRACE_STATE_KEYS: Record<string, string> = {
  included: 'loreTraceIncluded',
  omitted: 'loreTraceOmitted',
}

const TRACE_REASON_KEYS: Record<string, string> = {
  keyword: 'loreReasonKeyword',
  not_a_candidate: 'loreReasonNotCandidate',
  constant: 'loreReasonConstant',
  recursive: 'loreReasonRecursive',
  budget: 'loreReasonBudget',
  hidden: 'loreReasonHidden',
  disabled: 'loreReasonDisabled',
  matched: 'loreReasonMatched',
  not_matched: 'loreReasonNotMatched',
  probability_rejected: 'loreReasonProbability',
}

const RECOVERY_STATUS_KEYS: Record<string, string> = {
  prepared: 'loreRecoveryStatusPrepared',
  undone: 'loreRecoveryStatusUndone',
  restored: 'loreRecoveryStatusRestored',
  applied: 'loreRecoveryStatusApplied',
}

export interface ReadableTraceTag {
  entryId: string
  entryLabel: string
  state: string
  stateLabel: string
  reason: string
  reasonLabel: string
  included: boolean
  rawTitle: string
}

export function formatTraceTag(
  row: Record<string, unknown>,
  t: (key: string) => string,
  entryNameById?: Map<string, string>,
): ReadableTraceTag {
  const entryId = String(row.entry_id || row.id || '')
  const state = String(row.final_state || row.state || 'candidate')
  const reason = String(row.reason_code || row.reason || '')
  const stateKey = TRACE_STATE_KEYS[state]
  const reasonKey = TRACE_REASON_KEYS[reason]
  const stateLabel = stateKey ? t(stateKey) : state
  const reasonLabel = reason ? (reasonKey ? t(reasonKey) : reason) : '—'
  const entryLabel = (entryId && entryNameById?.get(entryId)) || String(row.name || entryId || t('loreTraceHiddenEntry'))
  return {
    entryId: entryId || 'hidden',
    entryLabel,
    state,
    stateLabel,
    reason,
    reasonLabel,
    included: state === 'included' || row.included === true,
    rawTitle: `${state} · ${reason || '—'}`,
  }
}

export function recoveryStatusKey(status: string): string {
  return RECOVERY_STATUS_KEYS[status] || 'loreRecoveryStatusUnknown'
}

export function isWorldReadOnly(world: WorldSummary | null | undefined): boolean {
  if (!world) return false
  const rec = world as unknown as Record<string, unknown>
  if (rec.editable === false || rec.readonly === true || rec.read_only === true || rec.is_builtin === true) {
    return true
  }
  const source = String(rec.source || rec.origin || '').toLowerCase()
  if (source && source !== 'user') return true
  return false
}

export function serializeDraft(draft: Record<string, unknown> | null): string {
  if (!draft) return ''
  return JSON.stringify(draft)
}

export function isDraftDirty(
  draft: Record<string, unknown> | null,
  initialSnapshot: string,
): boolean {
  if (!draft) return false
  return serializeDraft(draft) !== initialSnapshot
}
