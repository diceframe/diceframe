import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import type { ShortRecoveryRow } from './RestExtraOptionsSection.vue'

export interface PreparedSpellCandidate {
  ref: string
  name: string
  level?: number
}

export function extractHitDiceRows(resources: JsonRecord): Array<{ die: string; available: number }> {
  const raw = (resources.hit_dice as Record<string, unknown> | undefined) || {}
  return Object.entries(raw)
    .map(([die, val]) => ({ die, available: Math.max(0, Number(val || 0)) }))
    .filter(row => row.available > 0)
}

export function extractSpellSlotPills(
  spellOptionsRes: JsonRecord | null,
  resources: JsonRecord,
  sheet: JsonRecord,
): Array<{ level: string; current: number; max: number }> {
  const raw = (spellOptionsRes?.slots || resources.spell_slots || sheet.spell_slots) as Record<string, unknown> | undefined
  if (!raw || typeof raw !== 'object') return []
  return Object.entries(raw)
    .map(([lvl, val]) => {
      if (val && typeof val === 'object') {
        const rec = val as JsonRecord
        return { level: lvl, current: Number(rec.current ?? rec.remaining ?? 0), max: Number(rec.max ?? rec.total ?? 0) }
      }
      const n = Number(val)
      return Number.isFinite(n) ? { level: lvl, current: n, max: n } : null
    })
    .filter((x): x is { level: string; current: number; max: number } => Boolean(x && x.max > 0))
}

export function extractRitualList(ritualOptionsRes: JsonRecord | null): JsonRecord[] {
  const raw = ritualOptionsRes?.ritual_options
    || ritualOptionsRes?.rituals
    || ritualOptionsRes?.options
    || ritualOptionsRes?.items
  return Array.isArray(raw) ? (raw as JsonRecord[]) : []
}

export function extractPreparedCandidates(spellInfo: JsonRecord | null): PreparedSpellCandidate[] {
  const raw = Array.isArray(spellInfo?.leveled_spells)
    ? spellInfo?.leveled_spells
    : spellInfo?.leveled_candidates
  return Array.isArray(raw) ? (raw as PreparedSpellCandidate[]) : []
}

export function extractPreparedSwapLimit(spellInfo: JsonRecord | null): unknown {
  const policy = spellInfo?.policy as JsonRecord | null | undefined
  if (policy && policy.long_rest_replace !== undefined && policy.long_rest_replace !== null) {
    return policy.long_rest_replace
  }
  return spellInfo?.prepared_swap_limit
}

export function normalizeTerrainOptions(terrainSpec: JsonRecord | null): Array<{ value: string; label: string }> {
  const raw = terrainSpec?.options
  if (!Array.isArray(raw)) return []
  return raw
    .map((opt) => {
      if (typeof opt === 'string') return { value: opt, label: opt }
      if (opt && typeof opt === 'object') {
        const rec = opt as JsonRecord
        const value = String(rec.id ?? rec.value ?? '')
        const label = String(rec.name ?? rec.label ?? value)
        return value ? { value, label } : null
      }
      return null
    })
    .filter((item): item is { value: string; label: string } => Boolean(item && item.value))
}

export function buildShortRecoveryPayload(
  rows: ShortRecoveryRow[],
  recoverySlots: Record<string, Record<number, number>>,
  recoveryPoints: Record<string, number>,
): Record<string, { slots?: Record<string, number>; points?: number }> {
  const recovery: Record<string, { slots?: Record<string, number>; points?: number }> = {}
  for (const item of rows) {
    const rid = String(item.resource_id || '')
    if (!rid) continue
    if (item.mode === 'points') {
      const pts = Math.max(0, Math.floor(Number(recoveryPoints[rid] || 0)))
      if (pts > 0) recovery[rid] = { points: pts }
    } else {
      const picked = recoverySlots[rid] || {}
      const slots: Record<string, number> = {}
      for (const [lvl, count] of Object.entries(picked)) {
        const n = Math.max(0, Math.floor(Number(count || 0)))
        if (n > 0) slots[lvl] = n
      }
      if (Object.keys(slots).length) recovery[rid] = { slots }
    }
  }
  return recovery
}
