import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import type { RulesetCombatAction, RulesetCombatSpell } from '@/features/rulesets/contracts/playContract'
import type { RulesetCommunications } from './commContract'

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

export function fieldSpellPayload(
  spell: RulesetCombatSpell,
  actorId: RulesetCombatAction['actor_id'],
  slotLevel: number,
  ritual: boolean,
  declarationLabel: string,
  targetId: string,
  removeCondition?: string,
  castingTimeMode = '',
): JsonRecord {
  const asRitual = ritual && Boolean(spell.ritual)
  const payload: JsonRecord = {
    type: 'cast_spell',
    actor_id: actorId,
    spell_ref: spell.spell_ref,
    slot_level: asRitual ? 0 : Number(slotLevel),
  }
  if (spell.adjudication && spell.required_targets) {
    payload.declarations = [{
      kind: spell.target_kind || 'object',
      label: declarationLabel.trim(),
    }]
  } else if (targetId) {
    payload.target_ids = [targetId]
  }
  if (castingTimeMode) payload.casting_time_mode = castingTimeMode
  if (asRitual) payload.ritual = true
  if (
    spell.remove_condition_choices?.length && removeCondition
    && spell.remove_condition_choices.includes(removeCondition)
  ) payload.remove_condition = removeCondition
  return payload
}

export function castingTimeModeLabelKey(modeId: string): string {
  if (modeId === 'overgrowth') return 'castingTimeModeOvergrowth'
  if (modeId === 'enrichment') return 'castingTimeModeEnrichment'
  return ''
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

export function hasFieldCommunications(
  communications: RulesetCommunications | null,
  isGm: boolean,
  sendingSlots: number[],
  bondSlots: number[],
): boolean {
  return Boolean(communications && (
    isGm || sendingSlots.length || bondSlots.length
    || communications.messages.length || communications.links.length
  ))
}

export function readFieldCommunications(gameplay: JsonRecord): RulesetCommunications | null {
  const communications = gameplay.communications
  return communications && typeof communications === 'object'
    ? (communications as unknown as RulesetCommunications)
    : null
}
