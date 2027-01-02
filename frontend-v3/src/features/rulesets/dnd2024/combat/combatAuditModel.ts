import type { JsonRecord } from '@/api/modules/rulesetGameplay'

export type AuditCategory = 'all' | 'movement' | 'attack' | 'condition' | 'spatial' | 'turn' | 'system'

export interface AuditFilter {
  category?: AuditCategory
  actor?: string
  query?: string
  chronological?: boolean
}

const CATEGORY_PATTERNS: Record<Exclude<AuditCategory, 'all'>, RegExp> = {
  movement: /move|teleport|reachable|door/,
  attack: /attack|damage|hit|miss|spell|heal|resource/,
  condition: /condition|cover|obscurement|surface|saving/,
  spatial: /cover|obscurement|door|surface|position/,
  turn: /turn|initiative|round/,
  system: /combat\.start|combat\.end|adjudication|error|rejected/,
}

export function auditCategoryOf(ev: JsonRecord): AuditCategory {
  const raw = String(ev.type || ev.code || '').toLowerCase()
  if (!raw) return 'system'
  for (const key of ['movement', 'attack', 'spatial', 'condition', 'turn', 'system'] as const) {
    if (CATEGORY_PATTERNS[key].test(raw)) return key
  }
  return 'system'
}

export function auditActors(events: JsonRecord[]): string[] {
  return Array.from(new Set(
    events.map(ev => String(ev.actor_name || ev.actor_id || '').trim()).filter(Boolean),
  ))
}

/** Pure filtering/replay over the authoritative server event list; never mutates events. */
export function filterAuditEvents(events: JsonRecord[], filter: AuditFilter = {}): JsonRecord[] {
  const category = filter.category || 'all'
  const actor = filter.actor || ''
  const query = (filter.query || '').trim().toLowerCase()
  const filtered = events.filter((ev) => {
    if (category !== 'all' && auditCategoryOf(ev) !== category) return false
    if (actor && String(ev.actor_name || ev.actor_id || '') !== actor) return false
    if (query) {
      const haystack = [String(ev.type || ''), String(ev.summary || ev.message || ''), String(ev.actor_name || '')]
        .join(' ').toLowerCase()
      if (!haystack.includes(query)) return false
    }
    return true
  })
  return filter.chronological ? filtered : [...filtered].reverse()
}

export function replayEntries(events: JsonRecord[]): Array<{ seq: number; event: JsonRecord }> {
  return events.map((event, index) => ({ seq: index + 1, event }))
}
