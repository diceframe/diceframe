import type { ModuleMarketItem } from './api'

export type MarketLocalCompatStatus = 'compatible' | 'incompatible' | 'system_agnostic' | 'unknown'

export function marketItemKey(item: Pick<ModuleMarketItem, 'id' | 'source_id' | 'source_key'>): string {
  if (item.source_key) return item.source_key
  const source = String(item.source_id || 'marketplace').trim() || 'marketplace'
  return `${source}:${item.id}`
}

/** Deduplicate entries strictly by (source_id, id); never merge same-ID packs across sources. */
export function dedupeMarketItems(items: ModuleMarketItem[]): ModuleMarketItem[] {
  const seen = new Set<string>()
  const out: ModuleMarketItem[] = []
  for (const item of items) {
    const key = marketItemKey(item)
    if (seen.has(key)) continue
    seen.add(key)
    out.push(item)
  }
  return out
}

/**
 * Return the local compatibility status without ever treating display tags or
 * declared ``ruleset_targets`` as proof of compatibility.
 */
export function localCompatStatus(item: ModuleMarketItem): MarketLocalCompatStatus {
  const status = item.local_compatibility?.status
  if (status === 'compatible' || status === 'incompatible' || status === 'system_agnostic' || status === 'unknown') {
    return status
  }
  if (item.system_agnostic === true && !(item.ruleset_requirements || []).length) {
    return 'system_agnostic'
  }
  return 'unknown'
}

export function localCompatBadgeKey(status: MarketLocalCompatStatus): string {
  switch (status) {
    case 'compatible': return 'modCompatCompatible'
    case 'incompatible': return 'modCompatIncompatible'
    case 'system_agnostic': return 'modCompatSystemAgnostic'
    default: return 'modCompatUnknown'
  }
}

export function localCompatBadgeClass(status: MarketLocalCompatStatus): string {
  switch (status) {
    case 'compatible': return 'bg-[var(--success-soft)] text-[var(--success)]'
    case 'incompatible': return 'bg-[var(--danger-soft)] text-[var(--danger)]'
    case 'system_agnostic': return 'bg-[var(--info-soft)] text-[var(--info)]'
    default: return 'bg-[var(--bg-surface-2)] text-[var(--text-muted)]'
  }
}
