import type { CharacterCard } from '@/api/types'
import { localizeAttrKey } from '@/lib/ruleDisplay'

export type CardSortBy = 'recent' | 'name' | 'level'
export type CardViewMode = 'grid' | 'list'
export type CardTab = 'library' | 'current' | 'vault'

export function cardId(c: CharacterCard): string {
  return String(c.card_id || c.id || '')
}

export function isPluginCard(c: CharacterCard): boolean {
  return Boolean((c as unknown as Record<string, unknown>).source_plugin)
}

export function isCardShared(c: CharacterCard): boolean {
  const rec = c as unknown as Record<string, unknown>
  return Boolean(rec.source_plugin || rec.owner_scope === 'shared')
}

export function cardTopStats(
  c: CharacterCard,
  t: (key: string) => string,
): Array<{ label: string; value: number }> {
  const sheet = ((c as unknown as Record<string, unknown>).character_sheet || {}) as Record<string, unknown>
  const attrs = (sheet.attributes || (c as unknown as Record<string, unknown>).attributes || {}) as Record<string, unknown>
  return Object.entries(attrs)
    .map(([k, v]) => ({ label: localizeAttrKey(k, t), value: Number(v) }))
    .filter(item => Number.isFinite(item.value))
    .sort((a, b) => b.value - a.value)
    .slice(0, 3)
}

export interface CardFilterOptions {
  search: string
  ruleFilter: string
  sortBy: CardSortBy
}

function parseCardTime(value: unknown): number {
  if (typeof value === 'number' && Number.isFinite(value) && value > 0) {
    return value < 10_000_000_000 ? value * 1000 : value
  }
  if (typeof value === 'string' && value.trim()) {
    const numeric = Number(value)
    if (Number.isFinite(numeric) && numeric > 0) {
      return numeric < 10_000_000_000 ? numeric * 1000 : numeric
    }
    const parsed = Date.parse(value)
    if (Number.isFinite(parsed) && parsed > 0) return parsed
  }
  return 0
}

/** Last activity time in ms; falls back to the timestamp embedded in new card ids. */
export function cardActivityTime(card: CharacterCard): number {
  const rec = card as unknown as Record<string, unknown>
  const stamped = parseCardTime(rec.updated_at)
    || parseCardTime(rec.created_at)
    || parseCardTime(rec.updatedAt)
    || parseCardTime(rec.createdAt)
  if (stamped) return stamped
  const match = /^card_(\d{16,})_/.exec(cardId(card))
  if (match) return Number(BigInt(match[1]) / 1_000_000n)
  return 0
}

export function filterAndSortCards(cards: CharacterCard[], options: CardFilterOptions): CharacterCard[] {
  const q = options.search.trim().toLowerCase()
  let list = cards.filter(c => {
    if (options.ruleFilter && c.rule_id !== options.ruleFilter) return false
    if (!q) return true
    return `${c.character_name} ${c.race || ''} ${c.class || ''} ${c.rule_id || ''} ${c.background || ''}`.toLowerCase().includes(q)
  })
  if (options.sortBy === 'recent') {
    list = list
      .map((card, index) => ({ card, index, time: cardActivityTime(card) }))
      .sort((a, b) => (b.time - a.time) || (a.index - b.index))
      .map(entry => entry.card)
  } else if (options.sortBy === 'name') {
    list = [...list].sort((a, b) => (a.character_name || '').localeCompare(b.character_name || ''))
  } else if (options.sortBy === 'level') {
    list = [...list].sort((a, b) => Number(b.card_preview?.level || b.level || 1) - Number(a.card_preview?.level || a.level || 1))
  }
  return list
}

export interface BatchShareSelection {
  targets: string[]
  skipped: number
}

/** Split selected cards into those eligible for batch share toggling and those skipped. */
export function selectBatchShareTargets(cards: CharacterCard[], selectedIds: string[]): BatchShareSelection {
  const byId = new Map(cards.map(c => [cardId(c), c]))
  const targets: string[] = []
  let skipped = 0
  for (const id of selectedIds) {
    const card = byId.get(id)
    if (!card) continue
    const rec = card as unknown as Record<string, unknown>
    const scope = String(rec.owner_scope || '')
    if (isPluginCard(card) || scope.startsWith('passport:')) {
      skipped += 1
      continue
    }
    targets.push(id)
  }
  return { targets, skipped }
}
