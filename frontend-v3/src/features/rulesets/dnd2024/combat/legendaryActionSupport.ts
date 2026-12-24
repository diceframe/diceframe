import type {
  RulesetCombatAction,
  RulesetCombatActor,
  RulesetLegendaryActionRow,
  RulesetLegendaryActionSkipRow,
} from '@/features/rulesets/contracts/playContract'

export interface LegendaryOptionGroup {
  actorId: string
  actorName: string
  usesLeft: number
  options: RulesetLegendaryActionRow[]
}

/** Stable option key: actor ids contain a colon, so `::` is the delimiter. */
export function legendaryOptionKey(actorId: string, optionId: string): string {
  return `${actorId}::${optionId}`
}

/** Group the GM projection's per-option rows by creature, keeping board order. */
export function legendaryGroups(actions: RulesetCombatAction[]): LegendaryOptionGroup[] {
  const groups = new Map<string, LegendaryOptionGroup>()
  for (const action of actions || []) {
    if (!action || action.type !== 'legendary_action') continue
    const row = action as unknown as RulesetLegendaryActionRow
    const actorId = String(row.actor_id || '')
    if (!actorId) continue
    let group = groups.get(actorId)
    if (!group) {
      group = {
        actorId,
        actorName: String(row.actor_name || actorId),
        usesLeft: Number(row.uses_left ?? 0),
        options: [],
      }
      groups.set(actorId, group)
    }
    group.usesLeft = Number(row.uses_left ?? group.usesLeft)
    group.options.push(row)
  }
  return [...groups.values()]
}

export function legendarySkipRow(actions: RulesetCombatAction[]): RulesetLegendaryActionSkipRow | null {
  for (const action of actions || []) {
    if (action?.type === 'legendary_action.skip') {
      return action as unknown as RulesetLegendaryActionSkipRow
    }
  }
  return null
}

/** Living targets as the server sees them (hp > 0, no dead condition). */
export function legendaryAliveTargets(
  targets: RulesetCombatActor[] | undefined,
): RulesetCombatActor[] {
  return (targets || []).filter((actor) => {
    if (!actor || !actor.actor_id) return false
    if (actor.is_dead) return false
    if (actor.conditions && Object.prototype.hasOwnProperty.call(actor.conditions, 'dead')) return false
    return Number(actor.hp ?? 1) > 0
  })
}

export function legendaryTargetLabel(actor: RulesetCombatActor): string {
  return `${actor.name || actor.actor_id} (HP ${actor.hp ?? '?'}/${actor.max_hp ?? '?'})`
}
