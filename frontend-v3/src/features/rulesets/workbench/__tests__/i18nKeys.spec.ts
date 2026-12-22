import { describe, expect, it } from 'vitest'
import zhCN from '@/i18n/locales/zh-CN.json'
import en from '@/i18n/locales/en.json'
import ja from '@/i18n/locales/ja.json'
import de from '@/i18n/locales/de.json'
import ru from '@/i18n/locales/ru.json'

const LOCALES: Record<string, unknown> = { 'zh-CN': zhCN, en, ja, de, ru }

const GROUPS: Record<string, string[]> = {
  workbenchPages: ['overview', 'features', 'spells', 'equipment', 'persona'],
  workbenchDepth: ['label', 'guided', 'full', 'workshop'],
  workbenchAutomation: ['deterministic', 'guided', 'reference'],
  workbenchSheet: [
    'empty',
    'loading',
    'unavailable',
    'counts',
    'staleHint',
    'bookmarkEmpty',
    'bookmarkIssue',
    'bookmarkNew',
    'pageAnnounced',
    'diffAdded',
    'diffChanged',
    'diffRemoved',
  ],
  workbenchPicker: [
    'searchPlaceholder',
    'recommended',
    'default',
    'unavailable',
    'atMax',
    'noResults',
    'selectedCount',
    'inspect',
    'expandAll',
    'collapseToRecommended',
    'guidedHint',
  ],
  workbenchWorkspace: [
    'required',
    'optional',
    'complete',
    'incomplete',
    'ready',
    'incompleteReadiness',
    'evaluating',
    'evaluatingFailed',
    'advancementReadOnly',
    'noRequirements',
    'reloadRequired',
    'reload',
    'retryEvaluate',
  ],
  workbenchAdvancement: [
    'asiAuto',
    'asiHint',
    'asiInvalid',
    'asiRemaining',
    'chainProgress',
    'chainTargetLabel',
    'completePending',
    'featureBindLabel',
    'featureBindPlaceholder',
    'featureOwned',
    'featurePickCount',
    'featurePoolNew',
    'featurePoolShortfall',
    'hostUnavailable',
    'hpFixed',
    'hpFixedValue',
    'hpMethodLabel',
    'hpRollInvalid',
    'hpRollLabel',
    'hpRolled',
    'issuesTitle',
    'maxLevel',
    'pendingInfoLine',
    'pendingInfoTitle',
    'pendingLevel',
    'pendingSpellExisting',
    'replaceAdd',
    'replaceClear',
    'replaceDrop',
    'replaceTitle',
    'spellBookHint',
    'spellCantrips',
    'spellCount',
    'spellFreeCast',
    'spellFreeCastPlaceholder',
    'spellGrants',
    'spellPrepared',
    'spellReplaceHint',
    'spellSpellbook',
    'unavailable',
    'unsupported',
  ],
  workbenchAbility: [
    'methodLabel',
    'recommendedAssign',
    'poolHint',
    'adjustedHint',
    'roll',
    'rolling',
    'reroll',
    'rerollConfirmTitle',
    'rerollConfirmBody',
    'pointBuyRemaining',
    'overBudget',
    'manualEntry',
    'manualInvalid',
    'historyTitle',
    'historyCount',
    'abandonRecord',
    'status.verified',
    'status.manual',
    'status.unverified',
    'status.not_applicable',
    'method.standard_array',
    'method.point_buy',
    'method.rolled',
  ],
  workbenchPersona: ['optionalHint', 'counter', 'overLimit', 'totalOverLimit'],
  workbenchDrawer: ['title', 'source'],
}

const CJK_RE = /[\u4e00-\u9fff]/
const PLACEHOLDER_RE = /\{[a-z]+\}/g

function lookup(dict: unknown, dotted: string): unknown {
  let cursor: unknown = dict
  for (const part of dotted.split('.')) {
    if (!cursor || typeof cursor !== 'object' || Array.isArray(cursor)) return undefined
    cursor = (cursor as Record<string, unknown>)[part]
  }
  return cursor
}

function groupLeafKeys(dict: unknown, group: string): string[] {
  const out: string[] = []
  function walk(node: unknown, prefix: string): void {
    if (typeof node === 'string') {
      out.push(prefix)
      return
    }
    if (node && typeof node === 'object' && !Array.isArray(node)) {
      for (const [key, value] of Object.entries(node as Record<string, unknown>)) {
        walk(value, prefix ? `${prefix}.${key}` : key)
      }
    }
  }
  walk((dict as Record<string, unknown>)[group], '')
  return out.sort()
}

function allLeaves(dict: unknown, group: string): Array<[string, string]> {
  const out: Array<[string, string]> = []
  function walk(node: unknown, prefix: string): void {
    if (typeof node === 'string') {
      out.push([prefix, node])
      return
    }
    if (node && typeof node === 'object' && !Array.isArray(node)) {
      for (const [key, value] of Object.entries(node as Record<string, unknown>)) {
        walk(value, prefix ? `${prefix}.${key}` : key)
      }
    }
  }
  walk((dict as Record<string, unknown>)[group], '')
  return out
}

function placeholders(value: string): string[] {
  return (value.match(PLACEHOLDER_RE) ?? []).sort()
}

describe('workbench locale groups', () => {
  it('defines every new workbench key with a non-empty string in all five locales', () => {
    const missing: string[] = []
    for (const [locale, dict] of Object.entries(LOCALES)) {
      for (const [group, keys] of Object.entries(GROUPS)) {
        for (const key of keys) {
          const value = lookup(dict, `${group}.${key}`)
          if (typeof value !== 'string' || value.trim().length === 0) {
            missing.push(`${locale}:${group}.${key}`)
          }
        }
      }
    }
    expect(missing).toEqual([])
  })

  it('keeps identical key sets for every new group across the five locales', () => {
    for (const group of Object.keys(GROUPS)) {
      const expected = groupLeafKeys(en, group)
      expect(expected.length).toBeGreaterThan(0)
      for (const [locale, dict] of Object.entries(LOCALES)) {
        expect({ locale, keys: groupLeafKeys(dict, group) }).toEqual({ locale, keys: expected })
      }
    }
  })

  it('has no CJK in English values and CJK in every Chinese value', () => {
    for (const [group] of Object.entries(GROUPS)) {
      for (const [key, value] of allLeaves(en, group)) {
        expect({ key, hasCjk: CJK_RE.test(value) }).toEqual({ key, hasCjk: false })
      }
      for (const [key, value] of allLeaves(zhCN, group)) {
        expect({ key, hasCjk: CJK_RE.test(value) }).toEqual({ key, hasCjk: true })
      }
    }
  })

  it('keeps interpolation placeholders identical across the five locales', () => {
    for (const [group, keys] of Object.entries(GROUPS)) {
      for (const key of keys) {
        const enValue = lookup(en, `${group}.${key}`) as string
        const expected = placeholders(enValue)
        for (const [locale, dict] of Object.entries(LOCALES)) {
          const value = lookup(dict, `${group}.${key}`) as string
          expect({ locale, key, placeholders: placeholders(value) }).toEqual({
            locale,
            key,
            placeholders: expected,
          })
        }
      }
    }
  })
})
