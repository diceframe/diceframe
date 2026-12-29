import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import type { RulesetCombatAction } from '@/features/rulesets/contracts/playContract'

export const FIELD_ACTION_TYPES = new Set(['cast_spell', 'activate_item', 'class_capability'])

export function capRowKey(row: RulesetCombatAction): string {
  return `${String(row.actor_id || '')}:${String(row.capability_id || '')}`
}

export function extractFieldActorOptions(actions: RulesetCombatAction[]): Array<{ value: string; label: string }> {
  const seen = new Map<string, string>()
  for (const act of actions) {
    const id = String(act.actor_id || '')
    if (!id || seen.has(id)) continue
    const matchTarget = (act.targets || []).find(tg => tg.actor_id === id)
    seen.set(id, String(matchTarget?.name || id.replace(/^player:/, '')))
  }
  return [...seen.entries()].map(([value, label]) => ({ value, label }))
}

export function extractCapabilityOptions(
  capability: RulesetCombatAction | null,
): Array<{ value: string | number; label: string }> {
  const payload = capability?.payload
  if (!payload || !Array.isArray(payload.options)) return []
  return payload.options.map((opt) => {
    if (opt && typeof opt === 'object') {
      const rec = opt as JsonRecord
      const val = String(rec.ref || rec.item_target || rec.item_ref || '')
      return { value: val, label: String(rec.name || val) }
    }
    return { value: opt as string | number, label: String(opt) }
  })
}

export function fieldCapabilityPayload(
  capability: RulesetCombatAction,
  targetId: string,
  value: string | number,
): JsonRecord {
  const extra: JsonRecord = {}
  if (capability.payload?.field && value !== '') extra[capability.payload.field] = value
  return {
    type: 'class_capability',
    actor_id: capability.actor_id,
    capability_id: capability.capability_id,
    ...(targetId ? { target_id: targetId } : {}),
    ...extra,
  }
}
