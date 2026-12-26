import type { ModuleMarketItem } from './api'

export type ModuleSortMode = 'recommended' | 'newest' | 'downloads' | 'likes' | 'rating' | 'name'

function publishedTime(item: ModuleMarketItem): number {
  const parsed = Date.parse(item.published_at || '')
  return Number.isFinite(parsed) ? parsed : 0
}

function normalizeTag(raw: string): string {
  return String(raw || '').trim().toLowerCase().replace(/_/g, '-')
}

function primarySubtag(tag: string): string {
  return normalizeTag(tag).split('-')[0] || ''
}

/**
 * BCP-47 language affinity score for marketplace sorting (future-proof for any new locale):
 * - 3: exact locale match (e.g. `zh-CN` == `zh-CN`)
 * - 2: same primary language family (e.g. `zh-TW` / `zh` vs `zh-CN`)
 * - 1: universal / untagged pack (no `languages` declared)
 * - 0: tagged exclusively for other languages
 */
export function languageAffinityScore(
  languages: string[] | undefined,
  preferredLocale?: string,
): number {
  const pref = normalizeTag(preferredLocale || '')
  if (!pref) return 0
  const cleaned = (languages || []).map(normalizeTag).filter(Boolean)
  if (!cleaned.length) return 1
  if (cleaned.includes(pref)) return 3
  const prefPrimary = primarySubtag(pref)
  if (prefPrimary && cleaned.some(lang => primarySubtag(lang) === prefPrimary)) return 2
  return 0
}

function trustRank(item: ModuleMarketItem): number {
  return item.trust_level === 'official' ? 2 : item.trust_level === 'verified' ? 1 : 0
}

export function sortModuleMarketItems(
  list: ModuleMarketItem[],
  mode: ModuleSortMode,
  preferredLocale?: string,
): ModuleMarketItem[] {
  return [...list].sort((a, b) => {
    const langDiff = languageAffinityScore(b.languages, preferredLocale) - languageAffinityScore(a.languages, preferredLocale)
    if (mode === 'newest') {
      return publishedTime(b) - publishedTime(a)
        || langDiff
        || (b.stats?.downloads_total || 0) - (a.stats?.downloads_total || 0)
    }
    if (mode === 'downloads') {
      return (b.stats?.downloads_total || 0) - (a.stats?.downloads_total || 0)
        || langDiff
        || publishedTime(b) - publishedTime(a)
    }
    if (mode === 'likes') {
      return (b.stats?.likes || 0) - (a.stats?.likes || 0) || langDiff
    }
    if (mode === 'rating') {
      return (b.stats?.rating_average || b.stars || 0) - (a.stats?.rating_average || a.stars || 0) || langDiff
    }
    if (mode === 'name') {
      return a.name.localeCompare(b.name)
    }
    return langDiff
      || trustRank(b) - trustRank(a)
      || (b.stats?.downloads_total || 0) - (a.stats?.downloads_total || 0)
      || publishedTime(b) - publishedTime(a)
  })
}

export function pickHotShelfItems(
  list: ModuleMarketItem[],
  kind: 'newest' | 'downloads',
  preferredLocale?: string,
  limit = 3,
): ModuleMarketItem[] {
  if (!list.length || limit <= 0) return []
  const sorted = sortModuleMarketItems(list, kind, preferredLocale)
  if (!preferredLocale) return sorted.slice(0, limit)
  const matching = sorted.filter(item => languageAffinityScore(item.languages, preferredLocale) >= 2)
  if (matching.length >= limit) return matching.slice(0, limit)
  const pickedIds = new Set(matching.map(item => item.id))
  const rest = sorted.filter(item => !pickedIds.has(item.id))
  return [...matching, ...rest].slice(0, limit)
}

export function pickSpotlightPool(
  list: ModuleMarketItem[],
  preferredLocale?: string,
): ModuleMarketItem[] {
  const quality = list.filter(
    m => m.trust_level === 'official' || m.trust_level === 'verified' || (m.stats?.downloads_total || 0) > 0,
  )
  const base = quality.length >= 2 ? quality : list
  if (!preferredLocale) return base
  const matching = base.filter(m => languageAffinityScore(m.languages, preferredLocale) >= 2)
  return matching.length >= 1 ? matching : base
}
