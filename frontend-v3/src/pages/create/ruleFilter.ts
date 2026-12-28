import type { RuleSummary } from '@/api/types'

export type RuleSourceFilter = 'all' | 'builtin' | 'community'

/** Returns true for user-created custom rules or rules contributed by plugins/content packs/modules. */
export function isCommunityRule(rule: Pick<RuleSummary, 'custom' | 'plugin_id'>): boolean {
  return Boolean(rule.custom || String(rule.plugin_id || '').trim())
}

export function matchesRuleSource(
  rule: Pick<RuleSummary, 'custom' | 'plugin_id'>,
  filter: RuleSourceFilter,
): boolean {
  if (filter === 'all') return true
  const community = isCommunityRule(rule)
  return filter === 'community' ? community : !community
}

export function countRuleSources(rules: ReadonlyArray<Pick<RuleSummary, 'custom' | 'plugin_id'>>): {
  all: number
  builtin: number
  community: number
} {
  let community = 0
  for (const r of rules) {
    if (isCommunityRule(r)) community += 1
  }
  return {
    all: rules.length,
    builtin: rules.length - community,
    community,
  }
}
