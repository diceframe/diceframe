import { describe, expect, it } from 'vitest'
import de from '@/i18n/locales/de.json'
import en from '@/i18n/locales/en.json'
import ja from '@/i18n/locales/ja.json'
import ru from '@/i18n/locales/ru.json'
import zhCN from '@/i18n/locales/zh-CN.json'
import {
  WORKBENCH_ISSUE_CODES,
  WORKBENCH_LOCAL_ERROR_CODES,
  WORKBENCH_ROLL_ERROR_CODES,
  WORKBENCH_SERVER_ERROR_CODES,
  formatWorkbenchError,
  formatWorkbenchIssue,
  workbenchErrorMessageKey,
  workbenchIssueMessageKey,
  workbenchIssueParams,
  type WorkbenchFailure,
  type WorkbenchTranslateFn,
} from '../errors'
import type { Issue, IssueCode, WorkbenchErrorCode } from '../types.gen'

const LOCALES: Record<string, Record<string, unknown>> = {
  'zh-CN': zhCN as Record<string, unknown>,
  en: en as Record<string, unknown>,
  ja: ja as Record<string, unknown>,
  de: de as Record<string, unknown>,
  ru: ru as Record<string, unknown>,
}

function lookup(root: Record<string, unknown>, dotted: string): unknown {
  let cursor: unknown = root
  for (const part of dotted.split('.')) {
    if (!cursor || typeof cursor !== 'object' || Array.isArray(cursor)) return undefined
    cursor = (cursor as Record<string, unknown>)[part]
  }
  return cursor
}

const stubTranslate: WorkbenchTranslateFn = (key, params) => (
  params ? `${key}:${JSON.stringify(params)}` : key
)

describe('workbench error mapping', () => {
  it('maps every server error code, the roll code and every local code', () => {
    const everyServerCode: Record<WorkbenchErrorCode, true> = {
      content_version_mismatch: true,
      draft_not_ready: true,
      invalid_json: true,
      invalid_request: true,
      operation_id_reused: true,
      plan_stale: true,
      request_too_large: true,
      rule_not_found: true,
      ruleset_workbench_unavailable: true,
      stale_revision: true,
      target_not_found: true,
    }
    expect(WORKBENCH_SERVER_ERROR_CODES).toHaveLength(11)
    for (const code of Object.keys(everyServerCode) as WorkbenchErrorCode[]) {
      expect(WORKBENCH_SERVER_ERROR_CODES).toContain(code)
      expect(workbenchErrorMessageKey(code)).toBe(`workbenchErrors.${code}`)
    }
    for (const code of WORKBENCH_ROLL_ERROR_CODES) {
      expect(workbenchErrorMessageKey(code)).toBe(`workbenchErrors.${code}`)
    }
    for (const code of WORKBENCH_LOCAL_ERROR_CODES) {
      expect(workbenchErrorMessageKey(code)).toBe(`workbenchErrors.${code}`)
    }
  })

  it('falls back to the unknown error key for unrecognized or empty codes', () => {
    expect(workbenchErrorMessageKey('brand_new_server_code')).toBe('workbenchErrors.unknown')
    expect(workbenchErrorMessageKey('')).toBe('workbenchErrors.unknown')
    expect(workbenchErrorMessageKey('PLAN_STALE')).toBe('workbenchErrors.unknown')
  })

  it('maps issue codes, passes params through and falls back on unknown codes', () => {
    const everyIssueCode: Record<IssueCode, true> = {
      ability_roll_required: true,
      ability_roll_mismatch: true,
      ability_roll_invalid: true,
    }
    for (const code of Object.keys(everyIssueCode) as IssueCode[]) {
      expect(WORKBENCH_ISSUE_CODES).toContain(code)
    }
    expect(WORKBENCH_ISSUE_CODES).toHaveLength(8)
    for (const code of WORKBENCH_ISSUE_CODES) {
      expect(workbenchIssueMessageKey(code)).toBe(`workbenchIssues.${code}`)
    }
    expect(workbenchIssueMessageKey('future_issue')).toBe('workbenchIssues.unknown')
    expect(workbenchIssueParams({ code: 'x', params: { limit: 20, actual: 21 } })).toEqual({ limit: 20, actual: 21 })
    expect(workbenchIssueParams({ code: 'x' })).toEqual({})
  })

  it('has every mapped key present and non-empty in core locales and validates any community entries', () => {
    const expectedErrorKeys = new Set([
      ...WORKBENCH_SERVER_ERROR_CODES,
      ...WORKBENCH_ROLL_ERROR_CODES,
      ...WORKBENCH_LOCAL_ERROR_CODES,
      'unknown',
    ])
    const expectedIssueKeys = new Set([...WORKBENCH_ISSUE_CODES, 'unknown'])
    for (const code of expectedErrorKeys) {
      const zhVal = lookup(LOCALES['zh-CN'], `workbenchErrors.${code}`)
      const enVal = lookup(LOCALES.en, `workbenchErrors.${code}`)
      const hasCore = (typeof zhVal === 'string' && zhVal.trim().length > 0)
        || (typeof enVal === 'string' && enVal.trim().length > 0)
      expect(hasCore, `core workbenchErrors.${code}`).toBe(true)
    }
    for (const code of expectedIssueKeys) {
      const zhVal = lookup(LOCALES['zh-CN'], `workbenchIssues.${code}`)
      const enVal = lookup(LOCALES.en, `workbenchIssues.${code}`)
      const hasCore = (typeof zhVal === 'string' && zhVal.trim().length > 0)
        || (typeof enVal === 'string' && enVal.trim().length > 0)
      expect(hasCore, `core workbenchIssues.${code}`).toBe(true)
    }
    for (const [locale, catalog] of Object.entries(LOCALES)) {
      const errors = (catalog.workbenchErrors ?? {}) as Record<string, unknown>
      const issues = (catalog.workbenchIssues ?? {}) as Record<string, unknown>
      for (const [code, value] of Object.entries(errors)) {
        expect(expectedErrorKeys.has(code), `${locale} unexpected workbenchErrors.${code}`).toBe(true)
        expect(typeof value === 'string' && value.trim().length > 0, `${locale} workbenchErrors.${code}`).toBe(true)
      }
      for (const [code, value] of Object.entries(issues)) {
        expect(expectedIssueKeys.has(code), `${locale} unexpected workbenchIssues.${code}`).toBe(true)
        expect(typeof value === 'string' && value.trim().length > 0, `${locale} workbenchIssues.${code}`).toBe(true)
      }
    }
    // Existing shipped core entries must be real translations, not copies of each other.
    expect(lookup(LOCALES['zh-CN'], 'workbenchErrors.plan_stale')).not.toBe(lookup(LOCALES.en, 'workbenchErrors.plan_stale'))
    expect(lookup(LOCALES['zh-CN'], 'workbenchIssues.ability_roll_mismatch')).not.toBe(lookup(LOCALES.en, 'workbenchIssues.ability_roll_mismatch'))
  })

  it('keeps the legacy roll code and local codes out of the closed server table', () => {
    expect((WORKBENCH_SERVER_ERROR_CODES as readonly string[]).includes('ability_roll_unsupported')).toBe(false)
    for (const code of WORKBENCH_LOCAL_ERROR_CODES) {
      expect((WORKBENCH_SERVER_ERROR_CODES as readonly string[]).includes(code)).toBe(false)
    }
  })

  it('formats issues and failures with server-message fallbacks only for unknown codes', () => {
    const knownIssue: Issue = {
      code: 'draft_limit_exceeded',
      params: { limit: 20, actual: 21 },
    }
    expect(formatWorkbenchIssue(stubTranslate, knownIssue)).toBe('workbenchIssues.draft_limit_exceeded:{"limit":20,"actual":21}')
    expect(formatWorkbenchIssue(stubTranslate, { code: 'draft_invalid', field: 'class_ref', message: 'Choose a class' })).toBe('Choose a class')
    expect(formatWorkbenchIssue(stubTranslate, { code: 'draft_invalid', message: '   ' })).toBe('workbenchIssues.draft_invalid:{}')

    expect(formatWorkbenchIssue(stubTranslate, { code: 'future_issue', message: ' Engine said no ' })).toBe('Engine said no')
    expect(formatWorkbenchIssue(stubTranslate, { code: 'future_issue', message: '   ' })).toBe('workbenchIssues.unknown')
    expect(formatWorkbenchIssue(stubTranslate, { code: 'future_issue' })).toBe('workbenchIssues.unknown')

    const knownFailure: WorkbenchFailure = {
      code: 'plan_stale',
      httpStatus: 409,
      issues: [],
      contractVersion: 1,
      message: 'server fallback',
    }
    expect(formatWorkbenchError(stubTranslate, knownFailure)).toBe('workbenchErrors.plan_stale')

    const unknownFailure: WorkbenchFailure = { ...knownFailure, code: 'brand_new', message: 'Server detail' }
    expect(formatWorkbenchError(stubTranslate, unknownFailure)).toBe('Server detail')
    expect(formatWorkbenchError(stubTranslate, { ...knownFailure, code: 'brand_new', message: '' })).toBe('workbenchErrors.unknown')
  })
})
