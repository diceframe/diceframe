import type { Issue, WorkbenchErrorCode } from './types.gen'

/** Local failure codes exist only when no server workbench envelope was obtained. */
export const WORKBENCH_LOCAL_ERROR_CODES = [
  'network_error',
  'unauthorized',
  'invalid_response',
  'aborted',
] as const

export type WorkbenchLocalErrorCode = (typeof WORKBENCH_LOCAL_ERROR_CODES)[number]
export type WorkbenchFailureCode = WorkbenchErrorCode | WorkbenchLocalErrorCode

/** Mirrors the closed `error_codes` table in contract_schema(). */
export const WORKBENCH_SERVER_ERROR_CODES = [
  'content_version_mismatch',
  'draft_not_ready',
  'invalid_json',
  'invalid_request',
  'operation_id_reused',
  'plan_stale',
  'request_too_large',
  'rule_not_found',
  'ruleset_workbench_unavailable',
  'stale_revision',
  'target_not_found',
] as const satisfies readonly WorkbenchErrorCode[]

/** Code emitted by the legacy roll route when a ruleset has no workbench roll. */
export const WORKBENCH_ROLL_ERROR_CODES = ['ability_roll_unsupported'] as const

export const WORKBENCH_ISSUE_CODES = [
  'ability_roll_required',
  'ability_roll_mismatch',
  'ability_roll_invalid',
  'draft_invalid',
  'draft_limit_exceeded',
  'persona_invalid',
  'persona_over_limit',
  'option_unavailable',
] as const

type AssertExhaustive<T extends never> = T
/** Compile-time guard: adding a server error code must be mirrored here. */
export type WorkbenchServerErrorCodeCoverage = AssertExhaustive<
  Exclude<WorkbenchErrorCode, (typeof WORKBENCH_SERVER_ERROR_CODES)[number]>
>

const KNOWN_ERROR_CODES: ReadonlySet<string> = new Set<string>([
  ...WORKBENCH_SERVER_ERROR_CODES,
  ...WORKBENCH_ROLL_ERROR_CODES,
  ...WORKBENCH_LOCAL_ERROR_CODES,
])
const KNOWN_ISSUE_CODES: ReadonlySet<string> = new Set<string>(WORKBENCH_ISSUE_CODES)

export function workbenchErrorMessageKey(code: string): string {
  return KNOWN_ERROR_CODES.has(code) ? `workbenchErrors.${code}` : 'workbenchErrors.unknown'
}

export function workbenchIssueMessageKey(code: string): string {
  return KNOWN_ISSUE_CODES.has(code) ? `workbenchIssues.${code}` : 'workbenchIssues.unknown'
}

export function workbenchIssueParams(issue: Issue): Record<string, string | number | boolean | null> {
  return issue.params ?? {}
}

/** Failure snapshot stored on the store (`lastError`) and produced from request errors. */
export interface WorkbenchFailure {
  code: string
  httpStatus: number | null
  issues: Issue[]
  contractVersion: number | null
  /** Server-localized `error` string (fallback only; never the primary UI copy). */
  message: string
}

export type WorkbenchTranslateFn = (key: string, params?: Record<string, unknown>) => string

export function formatWorkbenchError(t: WorkbenchTranslateFn, failure: WorkbenchFailure): string {
  const key = workbenchErrorMessageKey(failure.code)
  if (key !== 'workbenchErrors.unknown') return t(key)
  const fallback = (failure.message ?? '').trim()
  return fallback || t('workbenchErrors.unknown')
}

export function formatWorkbenchIssue(t: WorkbenchTranslateFn, issue: Issue): string {
  const detail = typeof issue.message === 'string' ? issue.message.trim() : ''
  if (issue.code === 'draft_invalid' && detail) return detail
  const key = workbenchIssueMessageKey(issue.code)
  if (key !== 'workbenchIssues.unknown') return t(key, workbenchIssueParams(issue))
  return detail || t('workbenchIssues.unknown')
}
